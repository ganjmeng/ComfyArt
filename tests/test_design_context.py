"""A later visual check needs the same constraints as the design step."""
import json

from ComfyArt.bot.agent_loop import _design_reads, compress
from ComfyArt.bot.local_llm import turn_result_from_blocks
from ComfyArt.bot.run_budget import messages_tokens, resolve_policy


def step(uid, name, args, data):
    call = {"id": uid, "function": {"name": name, "arguments": json.dumps(args)}}
    return [{"role": "assistant", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": uid, "content": json.dumps(data)}]


def test_only_complete_guides_reachable_from_the_current_read_survive():
    def guide(path, target, **extra):
        args = {"id": "folio", "action": "read", "path": path}
        return step(path or "root", "skill", args, {
            "id": "folio", "path": path, "content" if path else "instructions": "Read " + target,
            "guide_line_offsets": {target: 0}, **extra,
        })

    root = guide("", "a/STYLE.md")
    style = guide("a/STYLE.md", "a/limits.md")
    rules = guide("a/limits.md", "a/STYLE.md")
    other = guide("limits.md", "limits.md")
    groups = [root, style, rules, other]
    assert _design_reads(groups, 4, "folio", 5000, 1024) == {0, 1, 2}
    budget = messages_tokens(root + style)
    assert _design_reads(groups, 4, "folio", budget, 1024) == {0, 1}
    assert _design_reads(groups, 4, "folio", budget - 1, 1024) == {0}
    partial = guide("a/STYLE.md", "a/limits.md", offset=0, total_chars=100, has_more=True, next_offset=16)
    assert _design_reads([root, partial, rules], 3, "folio", 5000, 1024) == {0}
    assert _design_reads(groups + [guide("", "new.md")], 5, "folio", 5000, 1024) == {4}


def test_review_tasks_survive_only_as_a_complete_read_of_the_active_skill():
    path = "review/print.md"
    args = {"id": "press", "action": "read", "path": path}
    data = {"id": "press", "path": path, "file_revision": "r1", "total_chars": 17}
    first = step("start", "skill", args, {
        **data, "offset": 0, "content": "𠮷\n- [", "has_more": True, "next_offset": 6,
        "first_unchecked_offset": 3,
    })
    last = step("end", "skill", {**args, "offset": 6}, {
        **data, "offset": 6, "content": " ] Check A.", "has_more": False,
    })
    cost = messages_tokens(first + last)
    groups = [first, last]
    assert _design_reads(groups, 2, "press", cost, 1024) == {0, 1}
    assert not _design_reads(groups, 2, "press", cost - 1, 1024)
    assert not _design_reads(groups, 2, "other", cost, 1024)
    assert not _design_reads([first], 1, "press", cost, 1024)


def test_linked_image_guide_survives_only_as_a_complete_tool_read():
    path = "styles/cut/STYLE.md"
    args = {"id": "paper", "action": "read", "path": path}
    data = {"id": "paper", "path": path, "total_chars": 8, "file_revision": "v2"}
    first = step("first", "skill", args, {
        **data, "image_paths": ["styles/cut/a.png"], "content": "Use ", "offset": 0,
        "has_more": True, "next_offset": 4,
    })
    last = step("last", "skill", {**args, "offset": 4}, {
        **data, "offset": 4, "content": "rim.", "has_more": False,
    })
    plain = step("plain", "skill", args, {"id": "paper", "path": path, "content": "Example."})
    groups = [first, last]
    cost = messages_tokens(first + last)
    assert _design_reads(groups, 2, "paper", cost, 1024) == {0, 1}
    assert not _design_reads(groups, 2, "paper", cost - 1, 1024)
    assert not _design_reads([first], 1, "paper", cost, 1024)
    assert not _design_reads([*groups, plain], 3, "paper", cost, 1024)


def test_design_and_linked_style_read_in_parallel_are_indivisible():
    path = "print/contrast.md"
    args = {"action": "read", "id": "set"}
    brief = step("brief", "skill", {**args, "path": "DESIGN.md"},
                 {"id": "set", "path": "DESIGN.md", "content": "Preserve the skyline."})
    guide = step("guide", "skill", {**args, "path": path}, {
        "id": "set", "path": path, "image_paths": ["print/sky.png"], "content": "Outline only.",
    })
    batch = [{"role": "assistant", "tool_calls": brief[0]["tool_calls"] + guide[0]["tool_calls"]},
             brief[1], guide[1]]
    cost = messages_tokens(batch)
    assert _design_reads([batch], 1, "set", cost, 1024) == {0}
    assert not _design_reads([batch], 1, "set", cost - 1, 1024)
    assert _design_reads([batch, guide], 2, "set", cost, 1024) == {1}
    partial = {**json.loads(guide[1]["content"]), "offset": 0, "has_more": True}
    batch[-1] = {**guide[1], "content": json.dumps(partial)}
    assert not _design_reads([batch], 1, "set", cost * 2, 1024)


def test_parallel_design_reads_bind_replies_by_id_without_reordering():
    def read(uid, path, text):
        return step(uid, "skill", {"action": "read", "id": "lino", "path": path},
                    {"id": "lino", "path": path, "content": text})

    contract, style = read("style", "design-contract.md", "Keep the price next to tools included.")
    handoff, door = read("door", "implementation-handoff.md", "Enter at gate C.")
    turn = {"role": "assistant", "tool_calls": contract["tool_calls"] + handoff["tool_calls"]}
    batch = [turn, door, style]
    cost = messages_tokens(batch)
    assert _design_reads([batch], 1, "lino", cost, 1024) == {0}
    assert batch == [turn, door, style]
    assert not _design_reads([batch], 1, "lino", cost - 1, 1024)
    for bad in (door, {**style, "tool_call_id": "other"}, {**style, "content": door["content"]}):
        assert not _design_reads([[turn, door, bad]], 1, "lino", cost * 2, 1024)


def test_design_entry_and_default_palette_survive_later_style_pages():
    args = {"action": "read", "id": "field-sheet"}
    entry = step("brief", "skill", args, {
        "id": args["id"], "instructions": "Keep navigation legible.",
        "design_review": {"path": "DESIGN.md", "tokens": "tokens.css", "text": "One accent."},
    })

    def css(uid, offset, content):
        return step(uid, "skill", {**args, "path": "tokens.css", "offset": offset}, {
            "id": args["id"], "path": "tokens.css", "offset": offset,
            "content": content, "file_revision": "edition-2", "has_more": not offset,
        })

    defaults = css("default", 0, ":root { --ink: #202440; }")
    tail = css("alternate", len(json.loads(defaults[1]["content"])["content"]), ".alt { --ink: red; }")
    groups = [entry, defaults, tail]
    for count in (1, 2, 3):
        room = sum(messages_tokens(g) for g in groups[:count])
        assert _design_reads(groups, 3, args["id"], room, 1024) == set(range(count))
    # A lookup of a changed stylesheet still retires both old pages.
    lookup = step("find", "skill", {**args, "path": "tokens.css", "find_text": "--ink"}, {
        "id": args["id"], "path": "tokens.css", "file_revision": "edition-3", "match_offsets": [8],
    })
    assert _design_reads(groups + [lookup], 4, args["id"], room, 1024) == {0}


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


def test_full_skill_reread_supersedes_older_tail_page():
    active = "screen-print"
    policy = resolve_policy(env={})
    for path, field in (({"path": "DESIGN.md"}, "content"), ({}, "instructions")):
        args = {"action": "read", "id": active, **path}
        identity = {"id": active, **path}
        old = step("tail", "skill", {**args, "offset": 80}, {
            **identity, "offset": 80, "content": "Print a border.",
            "total_chars": 95, "next_offset": None, "has_more": False,
        })
        latest = step("whole", "skill", args, {**identity, field: "Leave the margin blank."})
        paged = step("short", "skill", {**args, "offset": 0}, {
            **identity, "offset": 0, "content": "No border.", "total_chars": 10,
            "next_offset": None, "has_more": False,
        })
        for read in (latest, paged):
            room = messages_tokens(old + read)
            assert _design_reads([old, read], 2, active, room, policy["image_tokens"]) == {1}
            assert _design_reads([old, read], 1, active, room, policy["image_tokens"]) == set()


def test_short_skill_instructions_never_become_user_text_after_save():
    active = "screen-print"
    name = "Screen Print"
    previous_rule = "Apply a scarlet border."
    previous_description = "The violet edition."
    current_rule = "Leave the margin blank."
    save_args = {"action": "save", "id": active}
    receipt = {"saved": name, "id": active}
    save_old = step("save-v1", "skill", {**save_args, "instructions": previous_rule},
                    {**receipt, "description": previous_description})
    save_new = step("save-v2", "skill", {**save_args, "instructions": current_rule, "description": ""},
                    {**receipt, "description": ""})
    read_args = {"action": "read", "id": active}
    old = step("v1", "skill", read_args, {"id": active, "instructions": previous_rule})
    latest = step("v2", "skill", read_args, {"id": active, "instructions": current_rule})
    goal = {"role": "user", "content": "Prepare the print."}
    policy = resolve_policy(user={"verbatim_steps": 1}, env={})
    messages = [goal] + save_old + old + save_new + latest
    indices = []
    for i in range(2):
        messages += step(f"work{i}", "get_canvas", {}, {"detail": "ink " * 5000})
        messages += step(f"end{i}", "view_canvas", {}, {"width": 640})
        messages, changed = compress(messages, window=4000, policy=policy,
                                     summary_indices=indices, active_skill=active)
        assert changed and messages[0] == goal
        assert old[0] not in messages and old[1] not in messages
        index = messages.index(latest[0])
        assert messages[index:index + 2] == latest
        assert len(indices) == 1 and messages[indices[0]]["role"] == "user"
        summary = messages[indices[0]]["content"].lower()
        assert "skill" in summary and "save" in summary and active in summary
        assert "scarlet" not in summary and "violet" not in summary and "margin" not in summary


def test_design_direction_answers_survive_summary_rollover():
    from ComfyArt.bot.agent_loop import _ASK_ANSWER_LINE
    from ComfyArt.bot.run_budget import text_tokens

    directions = [
        ("palette", "夜间市集海报用哪组主色？", "靛蓝底搭配暖橙灯光", "深绿底搭配乳白灯光", ""),
        ("layout", "摊位和节目时间怎么排？", "用双栏分别列出摊位和节目", "沿街道插画标注摊位和节目",
         "把最后一班接驳车的时间单独放在底栏。"),
        ("type", "主标题用哪种字形？", "用圆体保留手写招牌的亲切感", "用窄黑体强调街头感", ""),
    ]
    questions, answers, expected = [], {}, {}
    for key, prompt, label, alternative, other in directions:
        questions.append({
            "id": key, "prompt": prompt, "allow_other": True,
            "options": [{"id": "first", "label": label}, {"id": "second", "label": alternative}],
        })
        answers[key] = {"selected": ["first"], "other_text": other}
        expected[key] = {
            "question_id": key, "selected": [{"id": "first", "label": label}],
            "other_text": other, "prompt": prompt,
        }
    ask = step("directions", "ask_user", {"questions": questions}, {"status": "answered", "answers": answers})
    brief = step("brief", "skill", {"action": "read", "id": "market"},
                 {"id": "market", "instructions": "Keep the lanterns."})
    goal = [{"role": "user", "content": "Prepare a poster."}]
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 50}, env={})
    core_size = sum(text_tokens(_ASK_ANSWER_LINE + json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
                    for row in expected.values())
    indices = []
    messages = goal + brief + ask
    for i in range(2):
        canvas = step(f"inspect{i}", "get_canvas", {}, {"note": "street " * 120})
        # The last snapshot leaves too little for the card. Shortening
        # it once makes enough room for all three answers and the brief.
        limit = messages_tokens(goal + canvas) + core_size - 30
        messages, changed = compress(messages + canvas, window=2 * limit, policy=policy,
                                     summary_indices=indices, active_skill="market")
        assert changed and messages_tokens(messages) <= limit
        assert messages[2:4] == brief and messages[-2] == canvas[0]
        content = messages[indices[0]]["content"]
        rows = [json.loads(line.removeprefix(_ASK_ANSWER_LINE))
                for line in content.splitlines() if line.startswith(_ASK_ANSWER_LINE)]
        assert len(rows) == len(expected)
        assert {row["question_id"]: row for row in rows} == expected


def test_latest_ask_answer_stays_whole_when_only_the_exchange_fits():
    goal = [{"role": "user", "content": "整理展览导览折页。"}]
    old = step("canvas", "get_canvas", {}, {"width": 840})
    notes = "保留手绘地图原有的铅笔笔触与图例，入口处标出无障碍路线，背页留出观众写笔记的空白。" * 8
    ask = step("layout", "ask_user", {
        "questions": [{"id": "cover", "prompt": "封面保留哪张地图？", "allow_other": True,
                       "options": [{"id": "original", "label": "保留手绘原图"}, {"id": "new", "label": "重新绘制"}]}],
    }, {"status": "answered", "answers": {"cover": {"selected": ["original"], "other_text": notes}}})
    limit = messages_tokens(goal + ask)
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 50}, env={})
    result, changed = compress(goal + old + ask, window=2 * limit, policy=policy)
    assert changed and messages_tokens(result) <= limit
    assert result[-2:] == ask


def test_latest_oversized_question_folds_as_a_complete_answer():
    from ComfyArt.bot.agent_loop import _ASK_ANSWER_LINE

    goal = [{"role": "user", "content": "Use the confirmed festival details."}]
    options = [{"id": "old", "label": "West Gate", "description": "Old template. " * 120},
               {"id": "new", "label": "East Gate"}]
    note = "Use the last admission time, not closing time. " * 3 + "LAST ENTRY 21:30"
    ask = step("gate", "ask_user", {"questions": [
        {"id": "entry", "prompt": "Which entrance?", "options": options, "allow_other": True},
    ]}, {"status": "answered", "answers": {"entry": {"selected": ["new"], "other_text": note}}})
    policy = resolve_policy(user={"compress_percent": 50}, env={})
    indices = []
    result, changed = compress(goal + ask, window=600, policy=policy, summary_indices=indices)
    assert changed and messages_tokens(result) <= 300
    assert indices == [1] and result[:1] == goal and len(result) == 2
    summary = result[1]["content"]
    assert "West Gate" not in summary
    rows = [line for line in summary.splitlines() if line.startswith(_ASK_ANSWER_LINE)]
    assert len(rows) == 1
    answer = json.loads(rows[0].removeprefix(_ASK_ANSWER_LINE))
    assert answer["selected"] == [options[1]] and answer["other_text"] == note


def test_compact_card_keeps_the_selected_edit_through_a_second_fold():
    from ComfyArt.bot.agent_loop import _ASK_ANSWER_LINE, _summarize

    options = [{"id": key, "label": key.title()} for key in ("clay", "ink", "moss")]
    edit = "票价改为 78 元，保留海浪。"
    reasons = {"clay": "边框太粗" * 60, "ink": edit, "moss": "对比度太低" * 50}
    card = step("review", "ask_user", {"questions": [
        {"id": "cover", "options": options, "collect_option_reasons": True, "allow_other": True},
    ]}, {"status": "answered", "answers": {
        "cover": {"selected": ["ink"], "other_text": "A5", "option_reasons": reasons},
    }})
    summary = _summarize([card], cap=165)
    for _ in range(2):
        answer = json.loads(summary.splitlines()[0].removeprefix(_ASK_ANSWER_LINE))
        assert answer["selected"] == [options[1]] and answer["other_text"] == "A5"
        assert answer.get("option_reasons_partial") is True
        assert answer["option_reasons"] == [{**options[1], "selected": True, "reason": edit}]
        summary = _summarize([], previous=({"content": "Earlier steps\n" + summary},), cap=165)


def test_earlier_route_edit_survives_feedback_on_a_rejected_style():
    from ComfyArt.bot.agent_loop import _ASK_ANSWER_LINE, _summarize

    def card(key, reasons, label="Reeds"):
        options = [{"id": "A", "label": label}, {"id": "B", "label": "Ribbon"}]
        return step(key, "ask_user", {"questions": [
            {"id": key, "options": options, "collect_option_reasons": True},
        ]}, {"status": "answered", "answers": {key: {"selected": ["A"], "option_reasons": reasons}}})

    edit = "Meet at Gate 6. Gate 8 is closed."
    style = card("style", {"B": "The ribbon distracts from the egret."})
    for label, cap in [("Reeds", 90), ("Ink reeds " * 16, 135)]:
        summary = _summarize([card("route", {"A": edit}, label), style], cap=cap)
        for _ in range(2):
            route, look = [json.loads(line.removeprefix(_ASK_ANSWER_LINE))
                           for line in summary.splitlines() if line.startswith(_ASK_ANSWER_LINE)]
            assert route["selected"] == [{"id": "A", "label": label}]
            assert route["option_reasons"][0]["reason"] == edit
            assert look["question_id"] == "style" and "option_reasons" not in look
            summary = _summarize([], previous=({"content": "Earlier steps\n" + summary},), cap=cap)


def test_selected_correction_outlives_a_long_label_with_superseded_copy():
    from ComfyArt.bot.agent_loop import _ASK_ANSWER_LINE, _summarize

    label = "丝网印刷工坊票面，原价 $48，地点 Pier 8。沿用靛蓝叠印和象牙白纸张，主标题下放日期，票面右下角保留编号和撕线。"
    edit = "Use $36 at Pier 3. Do not print the earlier price or venue."
    options = [{"id": "a", "label": label}, {"id": "b", "label": "Grid"}]
    card = step("print", "ask_user", {"questions": [
        {"id": "pass", "options": options, "collect_option_reasons": True},
    ]}, {"status": "answered", "answers": {
        "pass": {"selected": ["a"], "other_text": "A6", "option_reasons": {"a": edit, "b": "Busy"}},
    }})
    assert label in _summarize([card], cap=300)
    summary = _summarize([card], cap=104)
    for _ in range(2):
        answer = json.loads(summary.splitlines()[0].removeprefix(_ASK_ANSWER_LINE))
        assert answer["selected"] == [{"id": "a"}] and answer["labels_omitted"]
        assert answer["other_text"] == "A6" and "$48" not in summary
        assert answer["option_reasons"][0] == {"id": "a", "selected": True, "reason": edit}
        summary = _summarize([], previous=({"content": "Earlier steps\n" + summary},), cap=104)


def test_spare_room_restores_brief_only_with_complete_review_notes():
    from ComfyArt.bot.agent_loop import _ASK_ANSWER_LINE

    goal = [{"role": "user", "content": "Prepare a print pass."}]
    brief = step("brief", "skill", {"action": "read", "id": "press"},
                 {"id": "press", "instructions": "Keep registration marks. " * 34})
    latest = step("inspect", "view_canvas", {"ids": ["proof"]}, {"note": "proof " * 240})
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 50}, env={})
    limit = messages_tokens(goal + brief + latest) + 110
    assert limit // 4 < messages_tokens(brief) <= limit // 2
    for edit, fits in [("Use Pier 3.", True), ("Keep the ticket stub. " * 16, False)]:
        ask = step("pass", "ask_user", {"questions": [
            {"id": "pass", "collect_option_reasons": True, "options": [
                {"id": "a", "label": "Stub"}, {"id": "b", "label": "Stamp " * 36}]},
        ]}, {"status": "answered", "answers": {"pass": {"selected": ["a"], "option_reasons": {"a": edit}}}})
        result, changed = compress(goal + brief + ask + latest, window=limit * 2, policy=policy,
                                   active_skill="press")
        assert changed and messages_tokens(result) <= limit
        assert (brief[0] in result) == fits and (brief[1] in result) == fits
        line = next(l for l in result[1]["content"].split("\n") if l.startswith(_ASK_ANSWER_LINE))
        assert json.loads(line.removeprefix(_ASK_ANSWER_LINE))["option_reasons"][0]["reason"] == edit


def test_oversized_option_label_keeps_id_and_user_copy():
    from ComfyArt.bot.agent_loop import _summarize, _ASK_ANSWER_LINE

    card = step("venue", "ask_user", {"prompt": "Where?", "options": [
        {"id": "east", "label": "Long description " * 120},
    ]}, {"status": "answered", "selected": ["east"], "other_text": "Use Entrance 3"})
    line = _summarize([card], cap=110).splitlines()[0]
    answer = json.loads(line.removeprefix(_ASK_ANSWER_LINE))
    assert answer["selected"] == [{"id": "east"}] and answer["labels_omitted"]
    assert answer["other_text"] == "Use Entrance 3"


def test_compact_card_keeps_confirmed_copy():
    from ComfyArt.bot.agent_loop import _ASK_ANSWER_LINE, _summarize

    note = "净含量 450 mL，切勿套用旧版 500 mL"
    card = step("confirm", "ask_user", {"questions": [
        {"id": "size", "prompt": "容量？", "options": [
            {"id": "refill", "label": "补充装，保留原版的文字层级和版式。" * 4}, {"id": "old", "label": "旧版"}]},
        {"id": "ink", "prompt": "墨色？", "options": [{"id": "a", "label": "靛蓝"}, {"id": "b", "label": "朱红"}]},
    ]}, {"status": "answered", "answers": {
        "size": {"selected": ["refill"], "other_text": note}, "ink": {"selected": ["a"]},
    }})
    # A long label may be either the newest or the oldest selection.
    payload = json.loads(card[1]["content"])
    for keys in (["size", "ink"], ["ink", "size"]):
        payload["answers"] = {key: payload["answers"][key] for key in keys}
        card[1]["content"] = json.dumps(payload)
        summary = _summarize([card], cap=138)
        rows = [json.loads(line.removeprefix(_ASK_ANSWER_LINE))
                for line in summary.splitlines() if line.startswith(_ASK_ANSWER_LINE)]
        assert [r["question_id"] for r in rows] == keys
        size, ink = (rows[keys.index(k)] for k in ("size", "ink"))
        assert size["labels_omitted"] and size["selected"] == [{"id": "refill"}] and size["other_text"] == note
        assert ink["selected"] == [{"id": "a", "label": "靛蓝"}]


def test_replaced_skill_image_invalidates_dimensions_and_guide_even_if_text_is_unchanged():
    from ComfyArt.bot.local_llm import _cache_skill_read

    root = {"id": "atlas", "instructions": "Read the guide.", "files": ["guide.md", "tokens.css"]}
    cache = {}
    for key, fields in [
        ("alias", {**root, "images": ["wide.png"]}),
        ("size", {"kind": "image", "path": "cover.png", "source_width": 720}),
        ("guide", {"path": "guide.md", "content": "![sample](cover.png)", "image_paths": ["cover.png"]}),
        ("tokens", {"path": "tokens.css", "content": "--accent: red"}),
    ]:
        _cache_skill_read(cache, key, json.dumps({"id": "atlas", **fields}))
    _cache_skill_read(cache, "id", json.dumps({**root, "images": ["wide.png"]}))
    assert set(cache) == {"alias", "size", "guide", "tokens", "id"}
    _cache_skill_read(cache, "id", json.dumps({**root, "images": ["tall.png"]}))
    assert set(cache) == {"tokens", "id"}


def test_fold_does_not_resurrect_an_earlier_image_guide_or_partial_dimensions():
    from ComfyArt.bot.agent_loop import _summary_parts

    args = {"action": "read", "id": "press"}
    root = {"id": "press", "content": "See guide.", "file_revision": "a" * 64, "offset": 0}
    first = step("first", "skill", args, {**root, "image_revision": "b" * 64})
    guide = step("guide", "skill", {**args, "path": "guide.md"}, {
        "id": "press", "path": "guide.md", "content": "See cover.", "image_paths": ["cover.png"],
    })
    second = step("second", "skill", args, {**root, "image_revision": "c" * 64})
    # Returning to the original artwork does not validate the old guide.
    assert _design_reads([first, guide, second, first], 4, "press", 5000, 1024) == {3}
    assert _design_reads([first, guide, first], 3, "press", 5000, 1024) == {1, 2}
    assert _design_reads([first, guide, second], 2, "press", 5000, 1024) == set()
    image = step("photo", "skill", {**args, "path": "cover.png"}, {
        "kind": "image", "path": "cover.png", "id": "press", "source_width": 1152,
    })
    assert "source_width" not in str(_summary_parts([image], ()))


def test_paged_skill_image_revision_retires_old_previews_and_root_aliases():
    from ComfyArt.bot.local_llm import _cache_skill_read

    root = {"id": "atlas", "content": "page", "file_revision": "a" * 64, "offset": 0}
    cache = {}
    for key, fields in [
        ("alias", {**root, "image_revision": "b" * 64}),
        ("size", {"kind": "image", "path": "cover.png", "source_width": 720}),
        ("guide", {"path": "guide.md", "content": "![sample](cover.png)"}),
        ("next", {**root, "offset": 4, "image_revision": "b" * 64}),
    ]:
        _cache_skill_read(cache, key, json.dumps({"id": "atlas", **fields}))
    assert set(cache) == {"alias", "size", "guide", "next"}
    _cache_skill_read(cache, "id", json.dumps({**root, "image_revision": "c" * 64}))
    assert set(cache) == {"id"}


def test_short_skill_revision_evicts_stale_alias_and_keeps_matching_page():
    import hashlib
    from ComfyArt.bot.local_llm import _cache_skill_read

    cache = {}
    root = {"id": "tea", "name": "Tea", "files": ["tokens.css"]}
    for key, text in [("name", "靠左排版"), ("id", "靠右排版")]:
        _cache_skill_read(cache, key, json.dumps({**root, "instructions": text}))
    assert set(cache) == {"id"}

    page = {**root, "offset": 0, "content": "靠右", "has_more": True,
            "file_revision": hashlib.sha256("靠右排版".encode()).hexdigest()}
    _cache_skill_read(cache, "page", json.dumps(page))
    assert set(cache) == {"id", "page"}


def test_removed_bundle_files_retire_when_the_root_text_is_unchanged():
    from ComfyArt.bot.local_llm import _cache_skill_read

    root = {"id": "tea", "name": "Tea", "instructions": "Prepare a label."}
    old = {**root, "files": ["DESIGN.md", "tokens.css", "implementation-handoff.md"],
           "design_review": {"path": "DESIGN.md", "text": "Pack 120 g"}}
    new = {**root, "files": ["implementation-handoff.md"]}
    cache, groups = {}, []

    def read(uid, data, **selector):
        args = {"action": "read", **selector}
        if data.get("path"):
            args["path"] = data["path"]
        groups.append(step(uid, "skill", args, data))
        _cache_skill_read(cache, uid, json.dumps(data))

    read("alias", old, name="Tea")
    for path in old["files"]:
        read(path, {"id": "tea", "path": path, "content": "Pack 120 g"}, id="tea")
    read("partial", {**new, "resources_note": "See the directory."}, id="tea")
    assert "tokens.css" in cache
    read("latest", new, id="tea")
    assert "alias" not in cache and "DESIGN.md" not in cache and "tokens.css" not in cache
    assert "implementation-handoff.md" in cache
    assert _design_reads(groups, len(groups), "tea", 4000, 800) == {3, 5}
    # Restoring a filename does not restore its old contents.
    read("restored", {**root, "files": old["files"]}, name="Tea")
    assert _design_reads(groups, len(groups), "tea", 4000, 800) == {3, 6}


def test_changed_design_invalidates_cached_and_folded_pages():
    from ComfyArt.bot.local_llm import _cache_skill_read

    cache, groups = {}, []
    for uid, offset, version, text in [("tail", 6, "a", "¥150"), ("new", 0, "b", "Winter")]:
        args = {"action": "read", "path": "DESIGN.md", "offset": offset, "name": "Poster"}
        data = {"id": "poster", "name": "Poster", "path": args["path"], "offset": offset,
                "content": text, "total_chars": 10, "file_revision": version * 64}
        groups.append(step(uid, "skill", args, data))
        _cache_skill_read(cache, uid, json.dumps(data))
    assert set(cache) == {"new"}
    assert _design_reads(groups, 2, "poster", 4000, 800) == {1}


def test_inline_brief_and_file_read_cannot_replay_different_editions():
    from ComfyArt.bot.local_llm import _cache_skill_read

    root = {"id": "tea", "design_review": {"path": "DESIGN.md", "text": "Pack 120 g"}}
    file = {"id": "tea", "path": "DESIGN.md", "content": "Pack 180 g"}
    for first, last, same in [(root, file, False), (file, root, False),
                              (root, {**file, "content": "Pack 120 g"}, True)]:
        cache, groups = {}, []
        for uid, data in [("a", first), ("b", last)]:
            args = {"action": "read", "id": "tea"}
            if "path" in data:
                args["path"] = data["path"]
            groups.append(step(uid, "skill", args, data))
            _cache_skill_read(cache, uid, json.dumps(data))
        assert set(cache) == ({"a", "b"} if same else {"b"})
        assert _design_reads(groups, 2, "tea", 4000, 800) == ({0, 1} if same else {1})


def test_design_index_and_search_invalidate_stale_pages_without_replacing_content():
    from ComfyArt.bot.local_llm import _cache_skill_read

    args = {"action": "read", "id": "film"}
    file = {**args, "path": "DESIGN.md"}
    page = step("page", "skill", file, {"id": "film", "path": "DESIGN.md", "file_revision": "a",
                                       "content": "19:30", "offset": 0, "has_more": True})
    for version in ("a", "b"):
        index = step("index", "skill", args, {"id": "film", "instructions": "Poster",
                     "design_review": {"path": "DESIGN.md", "sections": [], "file_revision": version}})
        lookup = step("find", "skill", {**file, "find_text": "screening"},
                      {"id": "film", "path": "DESIGN.md", "match_offsets": [5], "file_revision": version})
        for newest in (index, lookup):
            cache = {}
            for group in (page, newest):
                reply = group[1]
                _cache_skill_read(cache, reply["tool_call_id"], reply["content"])
            kept = _design_reads([page, newest], 2, "film", 4000, 800)
            assert ("page" in cache) == (0 in kept) == (version == "a")
            assert (1 in kept) == (newest is index)


def test_bundle_search_rechecks_prices_without_replaying_locations():
    import hashlib
    from ComfyArt.bot.local_llm import _cache_skill_read

    args = {"action": "read", "id": "shop", "path": "menu.csv"}
    text = "A3,32"
    read = step("page", "skill", args, {**args, "content": text})
    for edition in (text, "A3,38"):
        lookup = step("find", "skill", {**args, "find_text": "A3"}, {
            **args, "match_offsets": [0], "line_offsets": [0],
            "file_revision": hashlib.sha256(edition.encode()).hexdigest(),
        })
        cache = {}
        for _, reply in (read, lookup):
            _cache_skill_read(cache, reply["tool_call_id"], reply["content"])
        assert set(cache) == ({"page"} if edition == text else set())
        keep = _design_reads([read, lookup], 2, "shop", 4000, 800)
        assert keep == ({0} if edition == text else set())


def test_parallel_brief_and_menu_survive_together_only_with_complete_prices():
    args = {"action": "read", "id": "market"}
    brief = step("layout", "skill", {**args, "path": "DESIGN.md"},
                 {"id": "market", "path": "DESIGN.md", "content": "Align prices right."})
    text = "name,price\n🍋,4.75"
    data = {"id": "market", "path": "menu.csv", "content": text, "offset": 0,
            "total_chars": len(text) + 1, "has_more": False, "next_offset": None}
    menu = step("prices", "skill", {**args, "path": "menu.csv"}, data)
    batch = [{"role": "assistant", "tool_calls": brief[0]["tool_calls"] + menu[0]["tool_calls"]},
             brief[1], menu[1]]
    room = messages_tokens(batch)
    assert _design_reads([batch], 1, "market", room, 1024) == {0}
    assert not _design_reads([batch], 1, "market", room - 1, 1024)
    assert _design_reads([batch, menu], 2, "market", room * 2, 1024) == {1}
    for change in ({"content": text[:-1]}, {"has_more": True}, {"id": "market-2"}):
        reply = {**menu[1], "content": json.dumps({**data, **change})}
        assert not _design_reads([[*batch[:-1], reply]], 1, "market", room * 2, 1024)

    # The price crosses a page boundary. Its first digit must never stand alone.
    cents = ".75"
    offset = data["total_chars"] - len(cents)
    first = {**data, "content": text.removesuffix(cents), "has_more": True, "next_offset": offset}
    batch[-1] = {**menu[1], "content": json.dumps(first)}
    tail = step("cents", "skill", {**args, "path": "menu.csv", "offset": offset},
                {**data, "offset": offset, "content": cents})
    room = messages_tokens(batch + tail)
    assert _design_reads([batch, tail], 2, "market", room, 1024) == {0, 1}
    assert not _design_reads([batch, tail], 2, "market", room - 1, 1024)
    assert _design_reads([batch, tail], 1, "market", messages_tokens(batch), 1024) == {0}
    assert not _design_reads([batch], 1, "market", room, 1024)


def test_bundled_rows_stay_in_complete_tool_exchanges_or_require_rereading():
    source = ["item,amount\n🍵,1", "2.50\nFig,Market"]
    split = len(source[0].encode("utf-16-le")) // 2
    pages = []
    for i, offset in enumerate((0, split)):
        args = {"action": "read", "id": "leaf", "path": "data/prices.csv", "offset": offset}
        pages.append(step(f"read{i}", "skill", args, {
            **args, "content": source[i], "total_chars": split + len(source[1]),
            "has_more": not i, "next_offset": split if not i else None,
        }))
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    goal = [{"role": "user", "content": "Set the type."}]
    tail = step("work", "get_canvas", {}, {"detail": "type " * 5000}) + step("last", "view_canvas", {}, {})
    for reads, expected in ((pages[0], []), (pages[0] + pages[1], pages[0] + pages[1])):
        result, changed = compress(goal + reads + tail, window=4800, policy=policy, active_skill="leaf")
        assert changed and [m for m in result if m in reads] == expected
        summary = str([m for m in result if m["role"] == "user"])
        assert "item,amount" not in summary
        if not expected:
            assert "Re-read the source" in summary
    room = sum(messages_tokens(pair) for pair in pages)
    assert not _design_reads(pages, 2, "leaf", room - 1, policy["image_tokens"])
    assert _design_reads(pages + [pages[1]], 3, "leaf", room, policy["image_tokens"]) == {0, 2}
    search = step("find", "skill", {"action": "read", "id": "leaf", "path": args["path"], "find_text": "Fig"},
                  {"id": "leaf", "path": args["path"], "match_offsets": [split + 5], "line_offsets": [split + 5]})
    assert _design_reads(pages + [search], 3, "leaf", room, policy["image_tokens"]) == {0, 1}


def test_oversized_latest_checklist_never_becomes_a_partial_instruction():
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 50}, env={})
    goal = [{"role": "user", "content": "Verify both editions before delivery."}]
    args = {"action": "read", "id": "exhibit", "path": "design-contract.md", "offset": 240}
    body = "REMOVE THE CAPTION on proofs. " + "Check registration. " * 125 + "Keep it on the final."
    read = step("rules", "skill", args, {"id": "exhibit", "path": args["path"], "offset": 240, "content": body})
    first, changed = compress(goal + read, window=880, policy=policy, active_skill="exhibit")
    assert changed and messages_tokens(first) <= 440
    assert first[-2] == read[0] and first[-1]["tool_call_id"] == "rules"
    assert "REMOVE THE CAPTION" not in first[-1]["content"]
    assert "limit" in json.loads(first[-1]["content"])["omitted"]
    assert json.loads(read[-1]["content"])["content"] == body

    work = step("view", "get_canvas", {}, {"note": "proof " * 1800})
    last = step("end", "view_canvas", {}, {"width": 320})
    second, changed = compress(first + work + last, window=2400, policy=policy, active_skill="exhibit")
    assert changed and "REMOVE THE CAPTION" not in str(second)
    assert "Re-read" in str(second)


def test_parallel_design_and_programme_survive_checkpoint_as_one_tool_turn():
    from ComfyArt.bot.agent_loop import _restore_summary_indices

    active = "low-tide"
    pairs = [step(path, "skill", {"action": "read", "id": active, "path": path},
                  {"id": active, "path": path, "content": rule})
             for path, rule in [("DESIGN.md", "Keep the trim clear."),
                                ("design-contract.md", "Preserve every activity time."),
                                ("tokens.css", ":root { --accent: #ff583b }"),
                                ("editions/E7/show.csv", "time,activity\n13:40,Relief print"),
                                ("editions/E7/event.json", '{"location":"Pier 08"}')]]
    batch = [{"role": "assistant", "tool_calls": [pair[0]["tool_calls"][0] for pair in pairs]},
             *(pair[1] for pair in pairs)]
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    goal = "Set the E7 door poster."
    messages = [{"role": "user", "content": goal}] + batch
    indices = []
    for i in range(2):
        messages += step(f"work{i}", "get_canvas", {}, {"note": "proof " * 3000})
        messages += step(f"view{i}", "view_canvas", {}, {"width": 360})
        messages, changed = compress(messages, window=3000, policy=policy,
                                     summary_indices=indices, active_skill=active)
        assert changed and messages_tokens(messages) <= 1800
        assert messages[indices[0] + 1:][:len(batch)] == batch
        summary = messages[indices[0]]["content"]
        assert not any(value in summary for value in ("activity time", "--accent", "13:40", "Pier 08"))
        if i == 0:
            state = json.loads(json.dumps({"messages_compact": messages, "run_summary_indices": indices}))
            messages = state["messages_compact"]
            indices = _restore_summary_indices(state, messages, goal)

    # Neither a later revision nor a tighter budget may replay half a tool turn.
    def retained(groups, room=1800):
        return _design_reads(groups, len(groups), active, room, policy["image_tokens"])

    assert retained([batch], messages_tokens(batch) - 1) == set()
    assert retained([batch, pairs[1]]) == {1}
    assert not retained([batch[:-1]])
    assert not retained([[*batch[:-1], batch[1]]])


def test_fold_one_older_canvas_listing_only_when_it_recovers_the_brief():
    active = "seed-label"
    brief = step("rules", "skill", {"action": "read", "id": active},
                 {"id": active, "instructions": "Leave room for the seal. " * 12})
    listing = step("list", "get_canvas", {"offset": 0}, {"shapes": "layout " * 300})
    edit = step("edit", "update_shapes", {"updates": []}, {"updated": []})
    latest = step("more", "get_canvas", {"offset": 50}, {"shapes": "labels " * 300})
    policy = resolve_policy(user={"verbatim_steps": 3, "compress_percent": 50}, env={})
    window = 2 * (messages_tokens(listing + edit + latest) + 10)

    def fold(first):
        return compress(brief + first + edit + latest, window=window, policy=policy, active_skill=active)[0]

    result = fold(listing)
    assert messages_tokens(result) <= window // 2
    assert result[-6:] == brief + edit + latest
    targeted = step("hit", "get_canvas", {"ids": ["shape:a"]}, {"shapes": "layout " * 300})
    assert brief[1] not in fold(targeted)


def test_latest_canvas_listing_can_page_around_active_design_without_skipping_layers():
    from ComfyArt.bot.local_llm import system_prompt_for_turn

    active = "edition"
    rule = step("layout", "skill", {"action": "read", "id": active, "path": "DESIGN.md"},
                {"id": active, "path": "DESIGN.md", "content": "Keep line weights consistent. " * 8})
    shapes = [{"id": f"shape:{i}", "name": "夜行 " * 9} for i in range(51)]
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    head = [{"role": "system", "content": system_prompt_for_turn("Check all labels.", "en")},
            {"role": "user", "content": "Check all labels."}]
    # The system prompt is never folded and grows with the tool guide.
    # Keep a fixed allowance for the design read and a partial canvas page.
    window = (messages_tokens(head) + 600) * 100 // policy["compress_percent"]
    messages = head + rule
    indices = []
    offset = 0
    while offset < len(shapes):
        listing = step(str(offset), "get_canvas", {"offset": offset},
                       {"page": "page:a", "shapes": shapes[offset:], "next_offset": len(shapes)})
        messages, changed = compress(messages + listing, window=window, policy=policy,
                                     summary_indices=indices, active_skill=active)
        assert messages[:len(head)] == head
        assert messages_tokens(messages) <= window * policy["compress_percent"] // 100
        assert rule[1] in messages and messages[-2] == listing[0]
        if not offset:
            assert changed and json.loads(messages[-1]["content"])["truncated"]
        page = json.loads(messages[-1]["content"])
        assert offset < page["next_offset"] <= len(shapes)
        assert page["shapes"] == shapes[offset:page["next_offset"]]
        offset = page["next_offset"]


def test_latest_brief_page_by_alias_keeps_the_resolved_installation():
    args = {"action": "read", "path": "DESIGN.md", "offset": 40}
    page = {"id": "press-2", "name": "Press Notes", "path": "DESIGN.md", "offset": 40}
    old = step("old", "skill", {**args, "id": "press-2"}, {**page, "content": "Coated stock"})
    alias = {**args, "id": " ", "name": " PRESS NOTES "}
    new = step("new", "skill", alias, {**page, "content": "Uncoated stock"})
    other = step("other", "skill", {**args, "id": "press"}, {**page, "id": "press", "content": "Foil"})
    assert _design_reads([old, new, other], 3, "press-2", 4000, 800) == {1}


def test_read_progress_does_not_fall_back_to_name_for_a_conflicting_id():
    from ComfyArt.bot.run_budget import ProgressTracker, StepObservation

    args = {"action": "read", "id": "another-pack", "name": "Press Notes"}
    page = {"id": "press-2", "name": "Press Notes", "instructions": "Uncoated stock"}
    call = StepObservation("skill", "skill\x00" + json.dumps(args), json.dumps(page))
    assert not ProgressTracker()._skill_read_advances(call)


def test_folded_csv_check_preserves_the_query_without_promoting_cell_text():
    query = {"ids": [f"shape:tariff-{i:016d}" for i in range(8)],
             "expected_csv": {"id": "linen", "path": "data/rates.csv", "has_header": True},
             "row_direction": "vertical", "match_row_order": True}
    check = step("rates", "get_canvas", query, {
        "rows_match": False, "row_differences": [{"source": [{"text": "old-price"}]}],
        "csv_sha256": "a" * 64,
    })
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    messages = [{"role": "user", "content": "Check the price columns."}] + check
    indices = []
    for i in range(2):
        messages += step(f"work{i}", "get_canvas", {}, {"detail": "draft " * 4000})
        messages += step(f"last{i}", "view_canvas", {}, {"width": 480})
        messages, changed = compress(messages, window=4200, policy=policy, summary_indices=indices,
                                     active_skill="linen")
        assert changed and messages_tokens(messages) <= 2520
        reminder = messages[messages.index(check[0]) + 1]
        assert reminder["role"] == "tool" and reminder["tool_call_id"] == "rates"
        data = json.loads(reminder["content"])
        assert data["csv_sha256"] == "a" * 64 and "Recheck" in data["omitted"]
        assert "old-price" not in str(messages) and "rows_match" not in data
    assert "old-price" in check[1]["content"]
    messages += step("save", "skill", {"action": "save", "id": "linen"}, {"saved": True})
    messages += step("work", "get_canvas", {}, {"detail": "draft " * 4000})
    messages += step("end", "view_canvas", {}, {})
    result, _ = compress(messages, window=4200, policy=policy, summary_indices=indices, active_skill="linen")
    assert "rates.csv" not in str(result) and "old-price" not in str(result)


def test_parallel_price_checks_keep_both_queries_but_no_stale_cells():
    ref = {"id": "grove", "path": "prices.csv", "has_header": True}

    def check(uid):
        return step(uid, "get_canvas", {"ids": [uid + "-name", uid + "-price"], "expected_csv": ref},
                    {"csv_sha256": "a" * 64, "rows_match": False, "row_differences": ["old-price"]})

    wide, desktop = check("wide")
    slim, phone = check("slim")
    batch = [{"role": "assistant", "tool_calls": wide["tool_calls"] + slim["tool_calls"]}, phone, desktop]
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})

    def fold(group):
        messages = [{"role": "user", "content": "Verify both menus."}, *check("prior"), *group]
        messages += step("work", "get_canvas", {}, {"detail": "draft " * 4000})
        messages += step("last", "view_canvas", {}, {"width": 320})
        return compress(messages, window=6000, policy=policy, active_skill="grove")[0]

    result = fold(batch)
    i = result.index(batch[0])
    replies = result[i + 1:i + 3]
    assert [r["tool_call_id"] for r in replies] == ["slim", "wide"]
    for reply in replies:
        data = json.loads(reply["content"])
        assert set(data) == {"csv_sha256", "omitted"} and "Recheck" in data["omitted"]
    assert "old-price" not in str(result)
    changed = {**phone, "content": json.dumps({"csv_sha256": "b" * 64})}
    for bad in (desktop, changed):
        assert "prices.csv" not in str(fold([batch[0], bad, desktop]))


def test_large_recent_row_result_omits_partial_values_in_a_parallel_step():
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    view = step("view", "view_canvas", {}, {"width": 320})
    rows = step("rows", "get_canvas", {"ids": ["a", "b"], "text_rows": True},
                {"text_rows": [[{"text": "private-cell " * 320}]]})
    view[0]["tool_calls"] += rows[0]["tool_calls"]
    result, changed = compress(view + [rows[1]], window=800, policy=policy)
    assert changed and result[:2] == view
    assert "private-cell" not in str(result)
    assert "Recheck" in json.loads(result[-1]["content"])["omitted"]


def test_copy_checks_do_not_turn_past_export_values_into_user_instructions():
    from ComfyArt.bot.agent_loop import _shorten_result, _summary_parts

    board = {"id": "shape:poster", "width": 960, "height": 1200}
    first, text = step("date", "export_artboard", {**board, "required_text": ["12 APR"]},
                       {"status": "done", "format": "png", "url": "old-preview", "log": "x" * 600})
    check = {"ids": ["shape:name", "shape:price"], "expected_rows": [["Early ticket", "USD 59"]]}
    rows, price = step("price", "export_artboard", {**board, "required_rows": check},
                       {"error": "Previous price was USD 79", "log": "y" * 600})
    remove, old = step("remove", "export_artboard", {**board, "absent_text": ["early rate"]},
                       {"error": "obsolete caption", "log": "z" * 600})
    batch = {"role": "assistant", "tool_calls": first["tool_calls"] + rows["tool_calls"] + remove["tool_calls"]}
    history = [batch, old, price, text]
    short = [_shorten_result(m, history[:i]) for i, m in enumerate(history[1:], 1)]
    assert [m["tool_call_id"] for m in short] == ["remove", "price", "date"]
    for message in short:
        assert set(json.loads(message["content"])) == {"omitted"}
    edit = step("edit", "ask_user", {"questions": [{"id": "copy", "prompt": "New date and fee?"}]},
                {"status": "answered", "answers": {"copy": {"selected": [], "other_text": "19 MAY / USD 42"}}})
    for replies in ([old, price, text], short):
        answers, lines = _summary_parts([[batch, *replies], edit], ())
        assert len(answers) == 1 and '19 MAY / USD 42' in answers[0]
        assert str(lines).count("export_artboard") == 3
        assert all(value not in str(lines) for value in (
            "12 APR", "Early ticket", "USD 79", "early rate", "obsolete caption", "old-preview", "done"))
    assert "USD 79" in price["content"] and "12 APR" in str(first)


def test_parallel_export_compression_keeps_only_the_matching_review_crop():
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})

    def export(uid, x):
        args = {"id": "shape:" + uid, "width": 960, "height": 1280, "required_upload": "loose:0",
                "keep_visible": {"left": .2, "top": .1, "right": .7, "bottom": .9}}
        return step(uid, "export_artboard", args, {
            **args, "status": "done", "format": "png", "url": "private" * 100,
            "detail_checked": True, "required_detail_overlap": True,
            "detail_crop": {"x": x, "y": 112, "width": 125, "height": 200},
        })

    batch, first = export("one", 71)
    second, last = export("two", 462)
    batch["tool_calls"] += second["tool_calls"]
    result, changed = compress([batch, last, first], window=510, policy=policy)
    assert changed and messages_tokens(result) <= 306
    assert "private" in first["content"] and "private" not in str(result)
    assert [m["tool_call_id"] for m in result[1:]] == ["two", "one"]
    for message, x in zip(result[1:], (462, 71)):
        note = json.loads(message["content"])
        assert set(note) == {"omitted", "detail_crop", "required_detail_overlap"}
        assert note["detail_crop"]["x"] == x


def test_compressed_search_marks_a_frame_without_promoting_old_copy_or_bounds():
    from ComfyArt.bot.agent_loop import _shorten_result, _summary_parts

    frames = ["shape:a", "shape:b"]
    args = {"ids": frames, "find_text": "private-query", "preview_width": 320}
    hits = [{"frame": frame, "ids": [sid], "font_px": {sid: 16},
             "nearest_edge": {"id": sid, "side": "right", "gap_px": gap}}
            for frame, sid, gap in zip(frames, ["shape:x", "shape:y"], [18, -3])]
    result = {"page": "page:one", "preview_width": 320, "text_hits": hits, "extra": "private-copy"}
    call, reply = step("text", "get_canvas", args, result)
    short = _shorten_result(reply, [call])
    note = json.loads(short["content"])
    assert note["recheck_frame"] == 2 and note["side"] == "right" and "omitted" in note
    assert "private" not in str(note) and "shape:" not in str(note)
    required = step("required", "get_canvas", {"required_text": ["private-label"]}, {"text": "private-value"})
    _, lines = _summary_parts([[call, reply], [call, short], required], ())
    assert "Text search omitted" in str(lines) and "private" not in str(lines) and "right" not in str(lines)
    for bad in ({"cancelled": True}, {"text_hits": hits[::-1]}, {"preview_width": 300}):
        reduced = _shorten_result({**reply, "content": json.dumps({**result, **bad})}, [call])
        assert set(json.loads(reduced["content"])) == {"omitted"}


def test_visible_text_recheck_separates_small_type_from_tight_edges():
    from ComfyArt.bot.agent_loop import _shorten_result

    frames = ["shape:a", "shape:b"]
    query = dict(ids=frames, preview_width=176, exclude_hidden=True)
    result = dict(page="page:p", preview_width=176, exclude_hidden=True)

    def reminder(args, data):
        call, reply = step("read", "get_canvas", {**query, **args}, {**result, **data})
        note = json.loads(_shorten_result(reply, [call])["content"])
        assert "shape:" not in str(note) and "private" not in str(note) and "4.84" not in str(note)
        return note

    lookup = {"find_text": "private"}
    hits = [{"frame": f, "ids": [sid], "font_px": {sid: size}}
            for f, sid, size in zip(frames, ["shape:x", "shape:y"], [12, 4.84])]
    hits[0]["nearest_edge"] = {"id": "shape:x", "gap_px": 1, "side": "left"}
    note = reminder(lookup, {"text_hits": hits})
    assert note["recheck_frame"] == 1 and note["side"] == "left" and note["smallest_font_frame"] == 2
    for flag in (False, 1, None):
        assert set(reminder(lookup, dict(text_hits=hits, exclude_hidden=flag))) == {"omitted"}

    exact = {"required_text": ["private", "date"]}
    rows = [dict(frame=f, exact=[0, 1], partial=[1, 0], font_px=[None, n]) for f, n in zip(frames, [9, 7])]
    data = {**exact, "text_coverage": rows}
    note = reminder(exact, data)
    assert note["substring_only_terms"] == [1]
    assert note["smallest_exact_frame"] == 2 and note["term"] == 2 and "side" not in note
    assert set(reminder(exact, {**data, "required_text": ["date", "private"]})) == {"omitted"}
    assert set(reminder({**exact, "exclude_hidden": False}, {**data, "exclude_hidden": False})) == {"omitted"}


def test_shortened_copy_review_checks_the_selection_not_each_frame():
    from ComfyArt.bot.agent_loop import _shorten_result

    a, b = frames = ["shape:a", "shape:b"]
    args = dict(ids=frames, required_text=["private", "doors", "entry", "date"], exclude_hidden=True)
    rows = [dict(frame=a, exact=[0, 0, 1, 0], partial=[0, 1, 0, 1]),
            dict(frame=b, exact=[0, 0, 0, 1], partial=[0, 0, 0, 0])]
    data = dict(page="page:p", required_text=args["required_text"], exclude_hidden=True, text_coverage=rows)
    for extra in ({}, {"truncated": True}, {"text_coverage": rows[::-1]}):
        call, reply = step("read", "get_canvas", args, {**data, **extra})
        note = json.loads(_shorten_result(reply, [call])["content"])
        assert "private" not in str(note) and "shape:" not in str(note)
        if extra:
            assert set(note) == {"omitted"}
        else:
            assert "1-based" in note.pop("omitted")
            assert note == {"no_visible_layer_match_terms": [1], "substring_only_terms": [2]}


def test_only_the_latest_complete_page_batch_can_prompt_a_review():
    from ComfyArt.bot.agent_loop import _page_followup

    page, reply = step("site", "place_html", {"html": "private"}, {
        "id": "shape:private", "currency_review": {"row_count": 1, "rows": [{"row": 4, "reason": "private"}]}})
    clean, ok = step("clean", "place_html", {}, {"id": "shape:other"})
    batch = {**page, "tool_calls": page["tool_calls"] + clean["tool_calls"]}
    hint = _page_followup([batch, ok, reply], "en")
    assert "flagged rows" in hint and "private" not in hint
    assert _page_followup([page, reply], "en") == hint
    for history in ([batch, reply], [batch, reply, reply], [page, reply, clean, ok],
                    [page, reply, {"role": "user", "content": "private"}]):
        assert not _page_followup(history, "en")


def test_page_followup_uses_only_confirmed_placements_among_parallel_reads():
    from ComfyArt.bot.agent_loop import _page_followup

    page, placed = step("p", "place_html", {}, {"id": "shape:site", "time_review": {"row_count": 1, "rows": [2]}})
    for name in ("skill", "get_canvas", "view_canvas"):
        args = {"action": "read"} if name == "skill" else {}
        read, preview = step("r", name, args, {"id": "shape:private", "actions_unverified": "private"})
        batch = {**page, "tool_calls": page["tool_calls"] + read["tool_calls"]}
        hint = _page_followup([batch, placed, preview], "en")
        assert "flagged rows" in hint and "Parallel reads" in hint and "controls" not in hint and "private" not in hint
        assert _page_followup([batch, preview, placed], "en") == hint
        assert not _page_followup([batch, placed, {**preview, "tool_call_id": "other"}], "en")
        for status in ({"ok": False}, {"cancelled": True}):
            failed = {**placed, "content": json.dumps({**json.loads(placed["content"]), **status})}
            assert not _page_followup([batch, failed, preview], "en")
    for name in ("skill", "update_shapes"):
        write, done = step("w", name, {"action": "install"}, {})
        batch = {**page, "tool_calls": page["tool_calls"] + write["tool_calls"]}
        assert not _page_followup([batch, placed, done], "en")


def test_live_page_review_with_interleaved_canvas_pixels():
    from ComfyArt.bot.agent_loop import _page_followup, _page_preview_followup

    page, placed = step("p", "place_html", {}, {"id": "shape:site", "actions_unverified": True,
                                               "disclosure_review": True})
    read, preview = step("r", "view_canvas", {}, {"id": "shape:other", "copy_unverified": True})
    for first in (True, False):
        calls = (read, page) if first else (page, read)
        batch = {**page, "tool_calls": [item["tool_calls"][0] for item in calls]}
        pixels = {"role": "user", "content": [
            {"type": "text", "text": f"Images returned by view_canvas (call {1 if first else 2} of 2):"},
            {"type": "image_url", "image_url": {"url": "private"}}]}
        live = [batch, preview, pixels, placed] if first else [batch, placed, preview, pixels]
        hint = _page_preview_followup(live, "en")
        assert "hidden" in hint and "controls" in hint and "Parallel reads" in hint
        assert "private" not in hint and "unverified copy" not in hint
        assert not _page_followup(live, "en")  # Never infer attachment provenance on resume.
        assert not _page_preview_followup([*live, pixels], "en")
        assert not _page_preview_followup([batch, placed, pixels, preview], "en")
        assert not _page_preview_followup([batch, placed, placed, pixels], "en")


def test_table_reading_targets_survive_compression_without_copy():
    from ComfyArt.bot.agent_loop import _page_followup, _page_receipt

    review = {"adjacent": {"row": "header", "columns": [1, 2]},
              "token": {"row": 2, "column": 1}, "digit_pairs": [{"row": 1, "columns": [2, 3]}]}
    data = {"id": "shape:route", "checked_tables": ["private-table"], "table_header_checked": True,
            "rows_per_table": 2, "table_review": {**review, "token": {**review["token"], "text": "private-label"}},
            "extra": "private " * 4000}
    page = step("guide", "place_html", {"html": "private " * 4000}, data)
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    reduced, changed = compress([{"role": "user", "content": "Schedule"}] + page, window=3000, policy=policy)
    receipt = json.loads(reduced[-1]["content"])
    assert changed and "private" not in str(reduced) and receipt["table_review"] == review
    assert _page_receipt(receipt) == receipt and "clipping" in _page_followup(reduced, "en")
    assert "table_review" not in _page_receipt({**data, "tables_unverified": True})
    assert _page_receipt({**data, "table_header_checked": False, "rows_per_table": 1})["table_review"] == {
        "digit_pairs": review["digit_pairs"]}
    result = turn_result_from_blocks([{"type": "tool_result", "name": "place_html", "text": json.dumps(data)}])
    assert result["shapes"][0]["placement_review"] == "adjacent header/C1-C2 token R2/C1 digit_pairs R1/C2-C3"


def test_large_web_page_keeps_its_receipt_without_promoting_html():
    from ComfyArt.bot.agent_loop import _page_receipt, _summary_parts

    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 60}, env={})
    table = {"id": "shape:guide-2", "checked_tables": ["wide-private", "small-private"],
             "table_hidden_cells": [{"table_id": "small-private", "row": 3, "column": 2},
                                    {"table_id": "wide-private", "row": True, "column": 1},
                                    {"table_id": "wide-private", "row": "header", "column": 1}]}
    prices = {"row_count": 1, "rows": [{"row": 7, "reason": "untrusted-price"}]}
    page = step("site", "place_html", {"html": "<p>draft-copy</p>" * 3000},
                {**table, "copy_unverified": "inspect-draft", "currency_review": prices})
    other = step("parallel", "view_canvas", {}, {"width": 620})
    batch = {**page[0], "tool_calls": page[0]["tool_calls"] + other[0]["tool_calls"]}
    history = [{"role": "user", "content": "Publish a visitor guide"}] + [batch, other[1], page[1]]
    indices = []
    compact, changed = compress(history, window=3000, policy=policy, summary_indices=indices)
    assert changed and messages_tokens(compact) <= 1800
    assert "draft-copy" in str(history) and "draft-copy" not in str(compact)
    assert compact[-2:] == history[-2:] and compact[1]["tool_calls"][1] == batch["tool_calls"][1]

    oversized = step("long", "place_html", {"html": "story " * 5000},
                     {"id": "shape:long", "detail": "draft-copy " * 5000, "tables_unverified": True,
                      "copy_style_review": {"row_count": 1, "rows": [5], "html": "draft-copy"},
                      "currency_review": prices, "time_review": {"row_count": 2, "rows": [2, 4]},
                      "quantity_review": {"row_count": 1, "rows": [True]}})
    reduced, _ = compress(history[:1] + oversized, window=3000, policy=policy)
    receipt = json.loads(reduced[-1]["content"])
    assert receipt["id"] == "shape:long" and receipt["tables_unverified"] and "detail" not in receipt
    assert receipt["copy_style_review"] == {"row_count": 1, "rows": [5]}
    assert receipt["currency_review"] == {"row_count": 1, "rows": [7]}
    assert receipt["time_review"] == {"row_count": 2, "rows": [2, 4]}
    assert "quantity_review" not in receipt and "draft-copy" not in str(receipt) and "untrusted-price" not in str(receipt)
    assert _page_receipt(reduced[-1]["content"]) == receipt
    orphan = {**page[1], "tool_call_id": "unmatched", "content": "draft-copy"}
    assert "draft-copy" not in str(_summary_parts([[batch, other[1], orphan]], ()))

    for source in (history, compact):
        indices = []
        recent = step("scan", "get_canvas", {}, {"note": "scan " * 4000}) + other
        folded, _ = compress(source + recent, window=3000, policy=policy, summary_indices=indices)
        summary = folded[indices[0]]["content"]
        assert "shape:guide-2" in summary and "copy_unverified" in summary and "currency_review" not in summary
        assert "draft-copy" not in summary and "inspect-draft" not in summary
        assert "T2/R3/C2" in summary and "T1/header/C1" in summary and "-private" not in summary

    result = turn_result_from_blocks([{"type": "tool_result", "name": "place_html", "text": json.dumps(table)}])
    assert result["shapes"][0]["placement_review"] == "recheck_hidden_cells T2/R3/C2,T1/header/C1"


def test_bundle_sheet_survives_only_with_its_pixels_and_ordered_sources():
    refs = [{"id": k, "path": "marks/sign.png"} for k in ("moon", "dawn")]
    args = {"contact_sheet": True, "skill_images": refs}
    sheet = step("sources", "view_canvas", args, {"tiles": [{"skill_image": r} for r in refs]})
    sheet.append({"role": "user", "content": [
        {"type": "text", "text": "Images returned by view_canvas:"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,YWJj"}},
    ]})
    policy = {"verbatim_steps": 1, "compress_percent": 60}
    tail = step("work", "get_canvas", {}, {"note": "layers " * 18000}) + step("next", "focus", {}, {})

    def fit(extra=(), last=(), **options):
        result, changed = compress([*sheet, *extra, *tail, *last], window=16000, active_skill="moon",
                                   policy=resolve_policy(user={**policy, **options}, env={}))
        assert changed
        assert all("marks/sign.png" not in str(m) for m in result if m["role"] == "user")
        return result

    result = fit()
    assert result[result.index(sheet[0]):][:3] == sheet
    # A final single-image inspection supersedes the earlier candidate board.
    ref = {"id": "moon", "path": "marks/final.png"}
    final = step("final", "view_canvas", {"skill_image": ref, "max_px": 320}, {
        "skill_image": ref, "source_width": 640, "source_height": 360, "width": 320, "height": 180,
    })
    final.append({**sheet[2], "content": [sheet[2]["content"][0],
                  {"type": "image_url", "image_url": {"url": "data:image/png;base64,ZGVm"}}]})
    result = fit(final)
    assert result[result.index(final[0]):][:3] == final and sheet[2] not in result
    for output in (fit(final[:2]), fit([final[0], sheet[1], final[2]]), fit(final, keep_screenshots=0)):
        assert final[2] not in output and sheet[2] not in output and "marks/final.png" not in str(output)

    # Replacing the bundle without changing the image path must also
    # retire the actual returned pixels, even in the recent window.
    read = {"id": "moon", "action": "read"}
    first = step("old", "skill", read, {"id": "moon", "instructions": "Use it.", "image_revision": "a" * 64})
    update = step("new", "skill", read, {"id": "moon", "instructions": "Use it.", "image_revision": "b" * 64})
    for output in (fit(first + final + update), fit(first, final + update, verbatim_steps=2)):
        assert final[2] not in output and sheet[2] not in output and update[1] in output

    # A second installation can change independently while moon stays active.
    def other(uid, key, version):
        return step(uid, "skill", {"action": "read", "id": key},
                    {"id": key, "instructions": "Use it.", "image_revision": version * 64})

    dawn = other("before", "dawn", "a")
    changed = other("after", "dawn", "b")
    for output in (fit(dawn + sheet + changed), fit(dawn, sheet + changed, verbatim_steps=2)):
        assert sheet[2] not in output
    assert sheet[2] in fit(dawn + changed + sheet)
    assert sheet[2] in fit(dawn + sheet + other("again", "dawn", "a"))
    assert sheet[2] in fit(other("x", "sun", "a") + sheet + other("y", "sun", "b"))

    # A folded detail should not consume a screenshot slot after compaction.
    area = {"x": 0, "y": 0, "width": 48, "height": 32}

    def detail(source, width=640):
        pair = step("crop", "view_canvas", {"skill_image": source, "crop": area}, {
            "skill_image": source, "crop": area, "width": 48, "height": 32,
            "source_width": width, "source_height": 360,
        })
        return [*pair, {**sheet[2], "content": [sheet[2]["content"][0],
                       {"type": "image_url", "image_url": {"url": "data:image/png;base64,Y3JvcA=="}}]}]

    crop = detail(ref)
    for candidate, extra in ((sheet, detail(refs[0])), (final, final + crop)):
        result = fit(extra, keep_screenshots=1)
        assert result[result.index(candidate[0]):][:3] == candidate and crop[2] not in result
    # A stale crop of another installation must not retire a valid whole source.
    assert final[2] in fit(dawn + final + detail(refs[1]) + changed)
    recent = fit(final, last=crop, keep_screenshots=1)
    assert crop[2] in recent and final[2] not in recent
    for extra in (final + detail(ref, width=720), final + detail(refs[0]), final + crop + final[:2],
                  final + crop + step("saved", "skill", {"action": "save"}, {})):
        result = fit(extra, keep_screenshots=1)
        assert final[2] not in result and sheet[2] not in result

    wrong = step("wrong", "view_canvas", args, {"tiles": [{"skill_image": r} for r in reversed(refs)]})
    orphan = [wrong[0], {**wrong[1], "tool_call_id": "orphan"}, sheet[2]]
    for output in (fit(keep_screenshots=0), fit([*wrong, sheet[2]]), fit(orphan),
                   fit(step("save", "skill", {"action": "save"}, {"saved": True}))):
        assert "marks/sign.png" not in str(output) and sheet[2] not in output


def test_download_baseline_stays_whole_and_out_of_the_user_summary():
    from ComfyArt.bot.agent_loop import _shorten_result, _summarize

    sid = "shape:" + "x" * 72
    args = {"ids": [sid], "page": "Private page title", "html_download": True}
    info = {"id": sid, "bytes": 4367, "sha256": "ab" * 32}
    pair = step("read", "get_canvas", args, {"page": "page:one", "html_download": info})
    policy = resolve_policy(user={"verbatim_steps": 1, "compress_percent": 50}, env={})
    history, indices = [{"role": "user", "content": "Check delivery"}, *pair], []
    for i in range(2):
        pad = step(f"pad{i}", "focus", {}, {"text": "layer " * 9000})
        tail = step(f"end{i}", "focus", {}, {})
        history, changed = compress(history + pad + tail, window=8000, policy=policy, summary_indices=indices)
        assert changed and messages_tokens(history) <= 4000 and args["page"] not in str(history)
        result, = [json.loads(m["content"]) for m in history if m.get("tool_call_id") == "read"]
        assert result["historical"] and result["html_download"] == info and result["page"] == "page:one"
    assert info["sha256"] not in _summarize([pair])
    assert "omitted" in json.loads(_shorten_result(pair[1], pair[:1])["content"])


def test_download_followup_compares_same_layer_without_claiming_a_reopen():
    from ComfyArt.bot.agent_loop import _download_baseline, _download_followup

    sid = "shape:night"
    args = {"html_download": True, "ids": [sid]}
    info = {"id": sid, "bytes": 2400, "sha256": "ab" * 32}
    data = {"page": "page:guide", "html_download": info}
    before = step("before", "get_canvas", args, data)
    _, baseline = _download_baseline([before])
    after = step("after", "get_canvas", args, data)
    changed = step("edit", "get_canvas", args, {**data, "html_download": {**info, "sha256": "ba" * 32}})
    assert "cannot confirm" in _download_followup(baseline + after, "en")
    hint = _download_followup(before + changed, "en")
    assert "differ" in hint and sid not in hint and info["sha256"] not in hint
    assert "不同" in _download_followup(baseline + changed, "zh")
    failed = step("error", "get_canvas", args, {"error": "unavailable"})
    other = step("other", "get_canvas", args, {**data, "page": "page:other"})
    for history in (after, after + baseline, before + before, before + other, before + failed + after,
                    before + [{"role": "user", "content": "Next task"}] + after):
        assert not _download_followup(history, "en")
