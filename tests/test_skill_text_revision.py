import json

from ComfyArt.bot.local_llm import _accept_skill_read, _skill_read_key


def test_guard_requires_fresh_first_page_only_for_the_changed_resource():
    cache = {}

    def read(skill_id, path, offset, revision):
        key = _skill_read_key("skill", dict(action="read", id=skill_id, path=path, offset=offset))
        page = dict(id=skill_id, path=path, offset=offset, text_revision=revision)
        return _accept_skill_read(cache, key, json.dumps(page))

    assert read("left", "layout", 0, "a")
    assert read("left", "layout", 12, "a")
    assert read("left", "type", 0, "b")
    assert read("right", "layout", 0, "c")
    assert not read("left", "layout", 24, "d")
    assert not read("left", "layout", 12, "d")
    assert read("left", "layout", 0, "d")
    assert read("left", "layout", 12, "d")
    assert not read("left", "type", 12, "e")
    assert not read("right", "layout", 12, "f")


def test_guard_restart_progress_tracks_the_new_boundaries():
    from ComfyArt.bot.run_budget import ProgressTracker, StepObservation

    tracker = ProgressTracker()
    for step, (edition, offset, size) in enumerate([("a", 0, 4), ("b", 0, 3), ("b", 3, 3), ("b", 6, 2)], 1):
        args = dict(action="read", id="kit", offset=offset)
        end = offset + size
        page = dict(id="kit", content="x" * size, text_revision=edition, offset=offset,
                    total_chars=8, has_more=end < 8, next_offset=end if end < 8 else None)
        obs = StepObservation("skill", _skill_read_key("skill", args), json.dumps(page))
        assert tracker.observe(step, [obs]) is None
        assert tracker.same_tool_run == 0


async def test_external_skill_edits_are_checked_at_dispatch(monkeypatch):
    from types import SimpleNamespace
    from ComfyArt.bot import local_llm
    from ComfyArt.bot.providers import TurnHandle

    provider = local_llm.LocalLlmProvider(base_url="http://unused.invalid/v1")
    turn = SimpleNamespace(chat_id="proof", user_text="check a guide", mcp_endpoint="unused")
    cache, calls, rows = {}, [], []
    loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "budget_loop": True}
    read = {"action": "read", "id": "proof", "path": "DESIGN.md"}
    tail = {**read, "offset": 4}
    color = "navy"

    async def bridge(session, endpoint, name, args):
        nonlocal color
        calls.append(dict(args))
        if args["action"] == "save":
            color = "rose"
            raise TimeoutError("save reply lost")
        if color is None:
            raise TimeoutError("read failed")
        if args["id"] == "builtin":
            return json.dumps({"id": "builtin", "instructions": "built in"}), []
        return json.dumps({"id": "proof", "path": "DESIGN.md", "offset": args.get("offset", 0),
                           "text_revision": color, "content": color}), []

    async def emit(event):
        if event.t == "tool_result":
            rows.append(event)

    async def dispatch(*batch):
        tools = [{"id": str(i), "function": {"name": "skill", "arguments": json.dumps(args)}}
                 for i, args in enumerate(batch)]
        return await provider._dispatch_tools(
            tools, session=None, turn=turn, emit=emit, handle=TurnHandle(), messages=[], done=[], lang="en",
            skill_cache=cache, loop=loop, gate=local_llm._PlanGate(), usage={}, llm_model="offline")

    monkeypatch.setattr(provider, "_mcp_call_tool", bridge)
    await dispatch(read, tail)
    color = "jade"
    await dispatch(tail)
    assert rows[-1].is_error and "offset=0" in rows[-1].text and "navy" not in rows[-1].text
    await dispatch(read, tail)
    assert [json.loads(row.text)["content"] for row in rows[-2:]] == ["jade", "jade"]
    color = None
    await dispatch(tail)
    assert rows[-1].is_error and "jade" not in rows[-1].text
    color = "sand"
    await dispatch(read)
    assert json.loads(rows[-1].text)["content"] == "sand"
    await dispatch({"action": "save", "id": "proof"}, read)
    assert rows[-2].is_error and json.loads(rows[-1].text)["content"] == "rose"
    assert loop["cache_hits"] == 0
    builtin = {"action": "read", "id": "builtin"}
    await dispatch(builtin, builtin)
    assert calls.count(builtin) == 1 and rows[-1].text.startswith("[cached]")
    assert loop["cache_hits"] == 1

    # Near the legacy A/B repeat limit, an edit is still a fresh result.
    loop.update(budget_loop=False, cache_hits=2, last_key="", repeat=0)
    color = "gold"
    assert await dispatch(read) is None
    latest = json.loads(rows[-1].text)
    assert latest["content"] == "gold" and latest["revision_notice"]
    assert loop["cache_hits"] == 2
    assert (await dispatch(read)).error
    assert rows[-1].text.startswith("[cached]") and "gold" in rows[-1].text


def test_pinned_definition():
    from ComfyArt.bot.local_llm import _skill_save_args

    cache = {}

    def read(skill_id, revision, **fields):
        page = dict(id=skill_id, name="Book", text_revision="body", definition_revision=revision, **fields)
        _accept_skill_read(cache, "skill\0" + skill_id, json.dumps(page))

    read("one", "first")
    read("one", "other", path="DESIGN.md")
    read("one", "tail", offset=30)
    assert _skill_save_args(cache, {"name": "Book"})["expected_revision"] == "first"
    read("two", "second")
    assert _skill_save_args(cache, {"name": "Book"})["expected_revision"] == ""
    assert _skill_save_args(cache, {"id": "one"})["expected_revision"] == "first"
    read("one", "fresh")
    assert _skill_save_args(cache, {"id": "one"})["expected_revision"] == "fresh"
    assert _skill_save_args(cache, {"name": "Other"}) == {"name": "Other"}
