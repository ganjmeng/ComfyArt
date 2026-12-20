"""Imported skill selection and native-only tool dispatch, with offline providers."""

import json

import pytest

from ComfyArt.api.bot_send import compose_provider_text
from ComfyArt.bot.agent_loop import _summarize
from ComfyArt.bot.skill_output import has_native_lock
from test_agent_budget_391 import Rig, calls, reply


IMPORTED = {"skill_id": "fold-card-2", "skill_name": "LinkedIn Banner"}


@pytest.mark.parametrize("goal", [
    "只用原生画板。请做两个可编辑画板。",
    "Use only native layers. Create two editable artboards.",
])
def test_imported_skill_honors_explicit_native_medium_without_a_board_count(goal):
    provider_text = compose_provider_text(goal, **IMPORTED)

    assert "action='read' and id='fold-card-2'" in provider_text
    assert has_native_lock(provider_text, goal)
    assert "one native editable artboard" not in provider_text.lower()


@pytest.mark.parametrize("context", [
    {},
    {"preset_prompt": "## Use only native layers.\nMake an editorial composition."},
    {"memory": "Use only native layers."},
    {"lines": ["[Attached file 1]", "Use only native layers."]},
])
def test_imported_skill_uses_only_the_brief_to_select_native_medium(context):
    goal = 'Design a folded card titled "Use only native layers."'
    provider_text = compose_provider_text(goal, **IMPORTED, **context)

    assert "action='read' and id='fold-card-2'" in provider_text
    assert not has_native_lock(provider_text, goal)
    assert "Output lock:" not in provider_text


def test_known_multi_image_skill_retains_its_declared_output_rules():
    goal = "Use only native layers. Make a three-ratio ad pack."
    provider_text = compose_provider_text(goal, skill_id="meta-ads-creative-director")

    assert "Output lock:" in provider_text
    assert not has_native_lock(provider_text, goal)


async def test_imported_native_turn_dispatches_canvas_tools_without_quoting(monkeypatch):
    goal = "Use only native layers. Create an editable artboard."
    create = {"width": 800, "height": 600}
    generate = {"prompt": "Folded card", "skill": "linkedin-banner"}
    edit = {"prompt": "Add a fold", "image": "shape:reference"}
    price_calls = []
    steps = [
        calls(("skill", {"action": "read", "id": IMPORTED["skill_id"]})),
        calls(
            ("quote_plan", {"steps": [
                {"text": "Generate", "tool": "generate_image", "arguments": generate},
                {"text": "Edit", "tool": "edit_image", "arguments": edit},
            ]}),
            ("generate_image", generate),
            ("edit_image", edit),
            ("create_frame", create),
        ),
        reply("I created the editable artboard."),
    ]
    for index, step in enumerate(steps):
        for call in step["choices"][0]["message"]["tool_calls"]:
            call["id"] = f"native-{index}-{call['id']}"
    rig = Rig(monkeypatch, lambda _, index: steps[min(index, len(steps) - 1)])

    async def record_price(*args):
        price_calls.append(args)
        return 0.0

    async def record_quote(*args):
        price_calls.append(args)
        return 0.0, "quote", "offline"

    async def list_tools(*_):
        return [{"name": name} for name in ("skill", "generate_image", "edit_image", "create_frame")]

    monkeypatch.setattr(rig.p, "_price_call", record_price)
    monkeypatch.setattr(rig.p, "_price_one", record_quote)
    monkeypatch.setattr(rig.p, "_mcp_list_tools", list_tools)

    await rig.send(compose_provider_text(goal, **IMPORTED), goal=goal)

    assert rig.mcp == [("skill", {"action": "read", "id": IMPORTED["skill_id"]}), ("create_frame", create)]
    assert not price_calls
    assert not rig.confirms


def test_slug_matching_a_display_name_does_not_inherit_its_recipe():
    goal = "只用原生画板。做两块可编辑画板。"
    request = compose_provider_text(goal, skill_id="包装设计")
    assert has_native_lock(request, goal)
    assert "one native editable artboard" not in request
    assert not has_native_lock(compose_provider_text(goal, skill_name="包装设计"), goal)


def test_multiline_quoted_copy_is_not_a_delivery_instruction():
    goal = "排印文字「工作流\n只用原生画板。\n第二讲」"
    assert not has_native_lock(compose_provider_text(goal, **IMPORTED), goal)


async def test_refused_generation_does_not_count_as_executed_work(monkeypatch):
    goal = "Use native shapes only. Export the artboard as PNG."
    script = [calls(("generate_image", {"prompt": "wrong medium"})), reply("No export yet.")]
    rig = Rig(monkeypatch, lambda _, n: script[min(n, 1)])
    result, events = await rig.send(compose_provider_text(goal, **IMPORTED), goal=goal)
    assert not rig.mcp
    assert any(e.t == "tool_result" and e.name == "generate_image" and e.detail == "cancelled" for e in events)
    assert result.run["self_check"]["missing"] == 1
    assert result.run["stop"]["code"] != "done"


@pytest.mark.parametrize("ask_first", [True, False])
async def test_native_question_batch_requires_fresh_mutation_arguments(monkeypatch, ask_first):
    goal = "Use only native layers. Add an editable title to the artboard."
    frame = "shape:board"
    question = {"questions": [{"id": "title", "prompt": "Pick a title", "options": [
        {"id": "north", "label": "North"}, {"id": "south", "label": "South"},
    ]}]}
    answer = {"status": "answered", "answers": {"title": {"selected": ["south"]}}}
    ask = ("ask_user", question)
    siblings = [
        ("export_artboard", {"id": frame, "width": 220, "height": 205}),
        ("get_canvas", {}),
        ("add_text", {"frame": frame, "text": "North", "x": 10, "y": 10}),
    ]
    batch = calls(*([ask, *siblings] if ask_first else [*siblings, ask]))
    batch["choices"][0]["message"]["content"] = "I exported North."
    call_ids = {c["function"]["name"]: c["id"] for c in batch["choices"][0]["message"]["tool_calls"]}
    edit = {"frame": frame, "text": "South", "x": 10, "y": 10}
    fresh = calls(("add_text", edit))
    fresh["choices"][0]["message"]["tool_calls"][0]["id"] = "fresh-title"
    read_result = {"shapes": [{"id": frame, "type": "frame"}]}
    responses = {"ask_user": answer, "get_canvas": read_result}
    steps = [batch, fresh, reply("I added the editable title South.")]
    rig = Rig(monkeypatch, lambda _, n: steps[min(n, 2)],
              mcp=lambda name, *_: json.dumps(responses.get(name, {"id": "shape:title"})))

    async def list_tools(*_):
        return [{"name": name} for name in call_ids]

    monkeypatch.setattr(rig.p, "_mcp_list_tools", list_tools)
    _, events = await rig.send(compose_provider_text(goal, **IMPORTED), goal=goal)

    assert all("I exported North." not in e.text for e in events if e.t == "delta")
    assert sorted(rig.mcp[:-1]) == sorted([ask, ("get_canvas", {})])
    assert rig.mcp[-1] == ("add_text", edit)
    results = [m for m in rig.requests[1] if m.get("role") == "tool"]
    assert sorted(m["tool_call_id"] for m in results) == sorted(call_ids.values())
    by_id = {m["tool_call_id"]: m["content"] for m in results}
    assert json.loads(by_id[call_ids["ask_user"]]) == answer
    assert json.loads(by_id[call_ids["get_canvas"]]) == read_result
    mixed = next(m for m in rig.requests[1] if m.get("tool_calls"))
    assert not mixed.get("content")
    summary = _summarize([[mixed, *results]])
    assert "South" in summary
    assert "export_artboard" not in summary and "add_text" not in summary


@pytest.mark.parametrize("read_first", [True, False], ids=["skill-first", "write-first"])
async def test_initial_partial_skill_read_defers_sibling_canvas_write(monkeypatch, read_first):
    goal = "Use only native layers. Add the title specified by the imported skill."
    read = {"action": "read", "id": IMPORTED["skill_id"]}
    stale = {"text": "North", "x": 10, "y": 10}
    fresh = {**stale, "text": "South"}
    # Browser cursors are UTF-16 code units. Only the last page names the title.
    pages = ("🟣" + "a" * 2998, "Use the exact title South.")

    def mcp(name, args, _):
        if name != "skill":
            return json.dumps({"id": "shape:title"})
        offset = args.get("offset", 0)
        return json.dumps({
            "id": read["id"], "name": IMPORTED["skill_name"],
            "content": pages[int(bool(offset))], "offset": offset,
            "total_chars": 3000 + len(pages[1]), "has_more": not offset,
            "next_offset": None if offset else 3000,
        }, ensure_ascii=False)

    siblings = [("skill", read), ("add_text", stale)]
    batch = calls(*(siblings if read_first else reversed(siblings)))
    batch["choices"][0]["message"]["content"] = "I added North."
    tail = {"action": "read", "name": IMPORTED["skill_name"], "offset": 3000}
    steps = [batch, calls(("add_text", {"text": "East"})),
             calls(("skill", tail), ("add_text", {"text": "West"})),
             calls(("add_text", fresh)), reply("I added South.")]
    for i, step in enumerate(steps):
        for call in step["choices"][0]["message"]["tool_calls"]:
            call["id"] = f"read-{i}-{call['id']}"
    rig = Rig(monkeypatch, steps, mcp=mcp)

    async def list_tools(*_):
        return [{"name": name} for name in ("skill", "add_text")]

    monkeypatch.setattr(rig.p, "_mcp_list_tools", list_tools)
    _, events = await rig.send(compose_provider_text(goal, **IMPORTED), goal=goal)
    assert rig.mcp == [("skill", read), ("skill", tail), ("add_text", fresh)]
    assert all("I added North." not in e.text for e in events if e.t == "delta")
    messages = rig.requests[3]
    results = [m for m in messages if m.get("role") == "tool"]
    assert sorted(m["tool_call_id"] for m in results) == [
        "read-0-t0", "read-0-t1", "read-1-t0", "read-2-t0", "read-2-t1"]
    assert pages[1] in next(m["content"] for m in results if m["tool_call_id"] == "read-2-t0")
    summary = _summarize([messages])
    assert all(word not in str(summary) for word in ("North", "East", "West"))


@pytest.mark.parametrize("budget_loop", [True, False])
async def test_selected_skill_read_precedes_quote_and_generation(monkeypatch, budget_loop):
    read = {"action": "read", "id": IMPORTED["skill_id"]}
    gen = {"prompt": "Unverified art"}
    batch = calls(("quote_plan", {"steps": [{"tool": "generate_image", "arguments": gen}]}),
                  ("generate_image", gen), ("mcp__comfyart__skill", read), ("get_canvas", {}))
    rig = Rig(monkeypatch, [batch, reply("Ready.")], policy={"agent.budget_loop": budget_loop},
              mcp=lambda *_: json.dumps({"id": read["id"], "instructions": "Ask first."}))

    async def unexpected(*args, **kwargs):
        pytest.fail("a speculative call was priced before reading the instructions")

    monkeypatch.setattr(rig.p, "_price_call", unexpected)
    monkeypatch.setattr(rig.p, "_price_one", unexpected)
    await rig.send(compose_provider_text("Prepare a draft.", **IMPORTED))
    assert rig.mcp == [("skill", read), ("get_canvas", {})]
    assert not rig.confirms


async def test_unread_skill_does_not_spin_on_discarded_writes(monkeypatch):
    read = {"action": "read", "id": IMPORTED["skill_id"]}
    page = {"id": read["id"], "content": "A", "offset": 0, "total_chars": 2,
            "next_offset": 1, "has_more": True}
    steps = [calls(("skill", read))] + [calls(("add_text", {"text": str(i)})) for i in range(5)]
    rig = Rig(monkeypatch, steps, mcp=lambda *_: json.dumps(page))
    result, _ = await rig.send(compose_provider_text("Add the title.", **IMPORTED))
    assert rig.mcp == [("skill", read)]
    assert result.run["stop"]["reason"] == "stuck"
    assert len(rig.requests) == 4


@pytest.mark.parametrize("budget_loop", [True, False])
async def test_native_follow_up_filters_catalog_and_rejects_stale_calls(bot_client, fake_provider, monkeypatch, budget_loop):
    from ComfyArt.bot.providers import TurnHandle
    from conftest import wait_bot_done
    from test_bot_send import _chat

    chat_id = (await _chat(bot_client))["id"]

    async def send(text, **fields):
        response = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={"text": text, **fields})
        assert response.status == 200
        await wait_bot_done(bot_client, chat_id)
        return fake_provider.last_turn

    await send("Design a stamp.", skill="Packaging", skill_id="stamp-kit")
    turn = await send("只用原生图层。加上校验标记。")
    assert "Output lock:" not in turn.user_text
    edit = {"text": "OK"}
    gen = {"prompt": "stamp"}
    batch = calls(("quote_plan", {"steps": [{"tool": "generate_image", "arguments": gen}]}),
                  ("generate_image", gen), ("add_text", edit))
    rig = Rig(monkeypatch, lambda _, n: reply("OK") if n else batch, policy={"agent.budget_loop": budget_loop})
    catalogs = []
    request = rig.p._request_json

    async def capture(*args, **kwargs):
        body = kwargs.get("json_body") or {}
        if "tools" in body:
            catalogs.append({t["function"]["name"] for t in body["tools"]})
        return await request(*args, **kwargs)

    async def no_price(*args, **kwargs):
        pytest.fail("native follow-up must not price a generation")

    monkeypatch.setattr(rig.p, "_request_json", capture)
    monkeypatch.setattr(rig.p, "_price_call", no_price)
    monkeypatch.setattr(rig.p, "_price_one", no_price)
    events = []

    async def emit(event):
        events.append(event)

    turn.model = "m"
    turn.mcp_endpoint = "http://x/mcp"
    turn.project_id = "local"
    res = await rig.p.send(turn, emit, TurnHandle())
    assert not res.error
    assert catalogs and all("add_text" in c and not c.intersection({"quote_plan", "generate_image"}) for c in catalogs)
    assert rig.mcp == [("add_text", edit)] and not rig.confirms
    stopped = {e.name for e in events if e.t == "tool_result" and e.detail == "cancelled" and e.not_dispatched}
    assert stopped == {"quote_plan", "generate_image"}


def test_native_follow_up_requires_current_instruction_and_eligible_selection():
    from ComfyArt.bot.skill_output import native_follow_up

    goal = "只用原生图层。加上校验标记。"
    assert native_follow_up({"skill_id": "logo-abstract"}, goal)
    assert native_follow_up({"name": "LinkedIn Banner"}, goal)
    assert native_follow_up({"skill_id": "包装设计"}, goal)
    assert not native_follow_up({"name": "包装设计"}, goal)
    assert not native_follow_up({"skill_id": "meta-ads-creative-director"}, goal)
    assert not native_follow_up(None, goal)
    assert not native_follow_up(IMPORTED, "Create a new photo.")
    assert not native_follow_up(IMPORTED, "标题是「只用原生图层」。")
