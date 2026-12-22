"""A later visual check needs the same constraints as the design step."""
import json

from ComfyArt.bot.agent_loop import _design_reads, compress
from ComfyArt.bot.run_budget import messages_tokens, resolve_policy


def step(uid, name, args, data):
    call = {"id": uid, "function": {"name": name, "arguments": json.dumps(args)}}
    return [{"role": "assistant", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": uid, "content": json.dumps(data)}]


def test_design_survives_compression_as_tool_data_only():
    rule = "Leave the binding edge unprinted."
    read = step("read", "skill", {"id": "atlas", "action": "read"}, {
        "id": "atlas", "design_review": {"path": "DESIGN.md", "text": "Grid. " * 40 + rule},
    })
    old = step("other", "skill", {"id": "map", "action": "read", "path": "DESIGN.md"},
               {"id": "map", "path": "DESIGN.md", "content": "Other brief"})
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    messages = [{"role": "user", "content": "Prepare the foldout"}] + read + old
    indices = []
    for i in range(2):
        messages += step(f"work{i}", "get_canvas", {}, {"note": "field note " * 2000})
        messages += step(f"view{i}", "view_canvas", {}, {"width": 860})
        messages, changed = compress(messages, window=4600, policy=policy, summary_indices=indices,
                                     active_skill="atlas")
        assert changed and messages_tokens(messages) <= 2760
        assert [m for m in messages if rule in str(m.get("content"))] == [read[1]]
        assert messages[messages.index(read[1]) - 1] == read[0]
        assert old[1] not in messages
    save = step("edit", "skill", {"action": "save", "id": "atlas"}, {"saved": "atlas"})
    result, _ = compress(messages + save + step("more", "get_canvas", {}, {"note": "fold " * 4000})
                         + step("done", "view_canvas", {}, {"width": 860}), window=4600,
                         policy=policy, summary_indices=indices, active_skill="atlas")
    assert read[1] not in result


def test_paged_design_reads_survive_repeated_compression_as_tool_data():
    skill_id = "booklet-layout"

    def read(uid, path, offset, marker):
        return step(uid, "skill", {
            "id": skill_id, "action": "read", "path": path, "offset": offset,
        }, {
            "id": skill_id, "path": path, "offset": offset, "content": marker,
        })

    old_marker = "Superseded booklet grid."
    old = read("old-grid", "DESIGN.md", 0, old_marker)
    pages = [
        read("grid", "DESIGN.md", 0, "Current booklet grid."),
        read("captions", "DESIGN.md", 80, "Keep captions on the baseline."),
        read("handoff", "implementation-handoff.md", 0, "Export with crop marks."),
    ]
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    messages = [{"role": "user", "content": "Prepare the booklet"}] + old
    for exchange in pages:
        messages.extend(exchange)
    indices = []
    for i in range(2):
        messages += step(f"work{i}", "get_canvas", {}, {"note": "field note " * 2000})
        messages += step(f"view{i}", "view_canvas", {}, {"width": 860})
        messages, changed = compress(messages, window=4600, policy=policy,
                                     summary_indices=indices, active_skill=skill_id)
        assert changed and messages_tokens(messages) <= 2760
        assert len(indices) == 1 and messages[indices[0]]["role"] == "user"
        summary = messages[indices[0]]["content"]
        assert old[0] not in messages and old[1] not in messages
        assert old_marker not in summary
        for exchange in pages:
            index = messages.index(exchange[0])
            assert messages[index:index + 2] == exchange
            assert json.loads(exchange[1]["content"])["content"] not in summary

    # A recent page already covers DESIGN.md. With room for just one more
    # exchange, keep the older checklist before another page of that document.
    checklist = step("check", "skill", {"name": skill_id, "action": "read", "path": "design-contract.md"},
                     {"id": skill_id, "path": "design-contract.md", "content": "Verify all folios."})
    groups = [checklist, *pages[:2]]
    room = max(messages_tokens(group) for group in groups)
    assert _design_reads(groups, 2, skill_id, room, policy["image_tokens"]) == {0}


def test_cached_design_reads_use_resolved_installation_and_keep_user_summary_clean():
    from ComfyArt.bot.local_llm import _CACHED_SKILL_NOTE

    active = "programme-2"
    name = "Programme"
    path = "design-contract.md"

    def replay(uid, installed, text, lang):
        pair = step(uid, "skill", {"action": "read", "name": name, "path": path},
                    {"id": installed, "name": name, "path": path, "content": text})
        pair[1]["content"] = _CACHED_SKILL_NOTE[lang] + pair[1]["content"]
        return pair

    old = replay("spring", active, "April colours", "zh")
    current = replay("summer", active, "August colours", "en")
    other = replay("namesake", "programme", "Winter colours", "zh")
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    messages = [{"role": "user", "content": "Prepare the programme"}] + old + current + other
    indices = []
    for i in range(2):
        messages += step(f"work{i}", "get_canvas", {}, {"note": "layout " * 4000})
        messages += step(f"view{i}", "view_canvas", {}, {"width": 880})
        messages, changed = compress(messages, window=4000, policy=policy,
                                     active_skill=active, summary_indices=indices)
        assert changed and messages_tokens(messages) <= 2400
        assert [m for m in messages if "colours" in str(m)] == [current[1]]
        assert messages[messages.index(current[1]) - 1] == current[0]
        assert "[cached]" not in messages[indices[0]]["content"]

    # A truncated replay for the pinned installation must not bring back
    # a different page or promote the fragment into the user summary.
    broken = step("partial", "skill", {"action": "read", "id": active, "path": path}, {})
    broken[1]["content"] = _CACHED_SKILL_NOTE["zh"] + '{"content":"Partial colours'
    messages += broken + step("more", "get_canvas", {}, {"note": "layout " * 4000})
    messages += step("last", "view_canvas", {}, {"width": 880})
    result, changed = compress(messages, window=4000, policy=policy, active_skill=active, summary_indices=indices)
    assert changed and "colours" not in str(result) and "[cached]" not in str(result)


def test_paged_root_brief_survives_repeated_compression_as_tool_data():
    active = "tide-card-2"
    name = "Tide Card"
    first = "Set tide heights in tabular figures.\n"
    last = "Leave a blank row for the keeper."
    def page(uid, offset, content, next_offset):
        return step(uid, "skill", {
            "action": "read", "name": name, "offset": offset, "limit": len(first),
        }, {
            "id": active, "name": name, "description": "", "files": [],
            "content": content, "offset": offset, "total_chars": len(first + last),
            "next_offset": next_offset, "has_more": next_offset is not None,
        })

    pages = [page("tide-first", 0, first, len(first)),
             page("tide-last", len(first), last, None)]
    messages = [{"role": "user", "content": "Prepare the tide card"}] + pages[0] + pages[1]
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    indices = []
    for i in range(2):
        messages += step(f"work{i}", "get_canvas", {}, {"note": "layout " * 4000})
        messages += step(f"view{i}", "view_canvas", {}, {"width": 820})
        messages, changed = compress(messages, window=4000, policy=policy,
                                     active_skill=active, summary_indices=indices)
        assert changed and messages_tokens(messages) <= 2400
        assert len(indices) == 1 and messages[indices[0]]["role"] == "user"
        summary = messages[indices[0]]["content"]
        for pair, body in zip(pages, (first, last)):
            assert pair[1] in messages
            index = messages.index(pair[1])
            assert messages[index - 1:index + 1] == pair
            assert body.strip() not in summary

    # If the entire brief cannot fit, retain its opening ahead of the tail.
    room = max(messages_tokens(pair) for pair in pages)
    assert _design_reads(pages, 2, active, room, policy["image_tokens"]) == {0}


def test_short_skill_instructions_never_become_user_text_after_save():
    args = {"action": "read", "id": "screen-print"}
    old = step("v1", "skill", args, {"id": args["id"], "instructions": "Apply a scarlet border."})
    save = step("save", "skill", {"action": "save", "id": args["id"]}, {"saved": True})
    new = step("v2", "skill", args, {"id": args["id"], "instructions": "Leave the margin blank."})
    messages = [{"role": "user", "content": "Prepare the print."}] + old + save + new
    messages += step("work", "get_canvas", {}, {"detail": "ink " * 5000})
    messages += step("end", "view_canvas", {}, {"width": 640})
    result, changed = compress(messages, window=4000, policy=resolve_policy(user={"verbatim_steps": 1}, env={}),
                               active_skill=args["id"])
    assert changed and "scarlet" not in str(result)
    assert [m for m in result if "margin" in str(m)] == [new[1]]
