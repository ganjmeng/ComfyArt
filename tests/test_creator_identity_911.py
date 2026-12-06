"""#1099 / #911: #25 creator-identity — plaza direct composer, agent_plan two-stage
workflow (alignment card -> 16:9 direction board(s) + selection card -> individual
platform assets with refs), and zero hardcoded stems / pixels / vendor tokens."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from test_paid_gen_guard import _local, submits  # noqa: F401

from ComfyArt.api import mcp, paid_guard, wavespeed
from ComfyArt.api.bot_send import compose_provider_text
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate, _QUOTE_COUNT_USED, _approved_image_row
from ComfyArt.bot.plan_quote import canon_key
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "creator-identity"
FORBIDDEN = ("lovart", "gpt image", "sunburst", "seedream", "gemini", "seedance",
             "nano banana", "uploaded file")


def _entry() -> str:
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    start = ts.index(f"id: '{SID}'")
    end = ts.index("id: 'product-website'", start)
    return ts[start:end]


def _instructions() -> str:
    block = _entry()
    m = re.search(r"instructions: '((?:[^'\\]|\\.)*)'", block)
    assert m
    return m.group(1)


def test_creator_identity_plaza_composer_default_and_locales():
    block = _entry()
    assert "plazaComposerDefault: true" in block
    # #805 cover / examples / featured / video pins and existing presets / inputs stay.
    assert "cover: cover643('creator-identity')" in block
    assert "examples: ex643('creator-identity', [1], '3e2df6b2192a6600f3b32d394f8fd5ab820ca98b')" in block
    assert "featured: [pinned('805/reuse/creator-identity', 'a9865d28d584068861020b7eda74ddd6e4daab75', 'featured.png')]" in block
    assert "video: pinned('805/reuse/creator-identity', 'b2ec2a5c7aeb294257087216057de4bb4105d944', 'cover.mp4')" in block
    assert "inputs: NEARMISS_INPUTS }" in block
    assert "presets:" in block
    assert "P('youtube'" in block and "P('xhs'" in block and "P('podcast'" in block
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.creatorIdentity"] == "创作者视觉识别系统"
    assert en["skills.creatorIdentity"] == "Creator Visual Identity System"


def test_creator_identity_instructions_two_stage_flow_without_hardcoding():
    instr = _instructions()
    low = instr.lower()
    for token in FORBIDDEN:
        assert token not in low, token
    # No fixed pixel numbers in prose (the ratio table owns them).
    assert not re.search(r"\d{3,4}\s*[x×]\s*\d{3,4}", instr)
    # No hardcoded option lists, question stems, or direction counts.
    assert not re.search(r"\b(A\)|B\)|C\)|option [ABC]|three directions|3 directions|两个方向|三个方向)\b", low)
    assert "never invent question stems or option lists" in low
    # Turn 1: zero-paid alignment, one card, zero preselect, allow_other, no re-asking.
    assert "Turn 1" in instr and "0 paid calls" in instr and "ask_user" in instr
    assert "no preselected options" in low and "allow_other" in low
    assert "never re-ask" in low
    # Turn 2: 16:9 direction board(s) + direction card, then stop. No direction count.
    assert "Turn 2" in instr and "16:9" in instr and "direction board" in low
    assert "zero-preselect ask_user" in low
    assert "Do not jump ahead to generate all individual final assets" in instr
    # Turn 3: platform assets at appropriate ratios, board + upload shape ids in refs (content).
    assert "Turn 3" in instr and "ref_modes content" in instr
    assert "chosen direction board shape id returned by wait_generation" in instr
    assert "Activate the direction-board item" in instr
    assert "activate the individual-assets item with update_plan" in instr
    assert "user-uploaded photo or logo shape id" in instr
    assert "1:1" in instr and "3:4" in instr
    # Closure: plain text only, no extra ask_user card.
    assert "without issuing another ask_user card" in instr
    assert r"\n5)" in instr and r"\n6)" not in instr
    # Old fixed 3-call kit wording is gone.
    assert "creatorinfo" not in low
    assert "social templates that share one look" not in low


def test_creator_identity_agent_plan_contract_and_ratio_table():
    assert SID not in TYPE_OUTPUTS_982
    row = OUTPUTS[SID]
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("mixed_frame_ratios") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") is AGENT_PLAN_RATIO_PIXELS
    assert "provisional" not in row and "calls" not in row
    assert AGENT_PLAN_RATIO_PIXELS["16:9"] == (2048, 1152)
    assert AGENT_PLAN_RATIO_PIXELS["1:1"] == (2048, 2048)
    assert AGENT_PLAN_RATIO_PIXELS["3:4"] == (1536, 2048)
    assert {"1:1", "16:9", "3:4"} <= set(USER_RATIOS[SID])
    out = agent_visible_output(row)
    assert out is not None and out.get("agent_plan") is True
    for key in ("width", "height", "ratio", "images", "presets"):
        assert key not in out, key
    assert "16:9" in out["ratio_pixels"] and "1:1" in out["ratio_pixels"]


def test_creator_identity_front_and_back_skill_output_are_synced():
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(r"'creator-identity': \{([^\n]*)\},\n", ts)
    assert m
    flat = m.group(1)
    assert "agent_plan: true" in flat and "no_placeholder_quote: true" in flat
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in flat
    assert "width: 2048, height: 2048, ratio: '1:1', images: 1" in flat
    assert "provisional" not in flat and "calls:" not in flat
    assert "Stage 1 direction board and any user-uploaded photo or logo" in flat
    table = re.search(
        r"AGENT_PLAN_RATIO_PIXELS: Record<string, \[number, number\]> = \{(.*?)\n\}",
        ts, re.S,
    ).group(1)
    ts_pairs = {k: (int(a), int(b)) for k, a, b in re.findall(r"'(\d+:\d+)': \[(\d+), (\d+)\]", table)}
    assert ts_pairs == dict(AGENT_PLAN_RATIO_PIXELS)
    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 2048, "1:1", 1)
    assert row.get("refs") == "Stage 1 direction board and any user-uploaded photo or logo"


def test_creator_identity_run_hint_is_agent_plan_and_follows_user_ratio():
    hint = run_hint(SID, user_text="为野白电台做创作者视觉识别系统")
    assert "no template selected" in hint and "quote_plan" in hint
    assert "width=" not in hint and "2048" not in hint
    assert "exactly 3 separate images" not in hint
    assert "ratio=16:9" in run_hint(SID, user_text="先出一张 16:9 方向板")


def test_creator_identity_board_and_asset_calls_hit_the_table():
    # Turn 2: 16:9 visual identity direction board.
    board = apply_generate({"skill": SID, "prompt": "creator identity direction board", "ratio": "16:9"}, SID)
    assert (board["width"], board["height"], board["ratio"]) == (2048, 1152, "16:9")
    # Turn 3: individual platform assets with the board + any upload in refs.
    refs = ["shape:board", "shape:photo"]
    avatar = apply_generate(
        {"skill": SID, "prompt": "1:1 avatar", "ratio": "1:1", "refs": refs}, SID,
    )
    assert (avatar["width"], avatar["height"], avatar["ratio"]) == (2048, 2048, "1:1")
    assert avatar["refs"] == refs and avatar["count"] == 1
    banner = apply_generate(
        {"skill": SID, "prompt": "16:9 channel banner", "ratio": "16:9", "refs": refs}, SID,
    )
    assert (banner["width"], banner["height"], banner["ratio"]) == (2048, 1152, "16:9")
    cover = apply_generate(
        {"skill": SID, "prompt": "3:4 cover", "ratio": "3:4", "refs": refs}, SID,
    )
    assert (cover["width"], cover["height"], cover["ratio"]) == (1536, 2048, "3:4")
    # No ratio chosen yet: the row's placeholder canvas is never written into a quote.
    bare = apply_generate({"skill": SID, "prompt": "x"}, SID)
    assert "width" not in bare and "height" not in bare and "ratio" not in bare


@pytest.mark.parametrize("confirmed_images", [None, 1, 3])
def test_creator_identity_mixed_brief_keeps_each_frame_ratio(confirmed_images):
    brief = "头像 1:1，横幅 16:9，封面 3:4。"
    options = {"user_text": brief, "confirmed_images": confirmed_images}
    for ratio, width, height in (("16:9", 2048, 1152), ("1:1", 2048, 2048), ("3:4", 1536, 2048)):
        raw = {"skill": SID, "prompt": "asset", "ratio": ratio}
        args = apply_generate(raw, SID, **options)
        assert (args["ratio"], args["width"], args["height"]) == (ratio, width, height)
    assert "ratio" not in apply_generate({"skill": SID, "prompt": "unsized"}, SID, **options)


def test_creator_identity_global_ratio_comes_from_current_goal():
    raw = {"skill": SID, "prompt": "asset", "ratio": "3:4"}
    injected = compose_provider_text("", skill_name=SID, memory="以前的项目全部用 4:5。")
    private = {"user_text": injected, "goal_text": ""}
    assert apply_generate(raw, SID, **private)["ratio"] == "3:4"
    current = "头像 1:1，所有图全部用 16:9。"
    assert apply_generate(raw, SID, user_text=injected, goal_text=current)["ratio"] == "16:9"
    for answer in (" 16:9 ", "画幅：16:9 · 横版"):
        assert apply_generate(raw, SID, user_text=injected, goal_text=answer)["ratio"] == "16:9"
    unscoped = "头像要 1:1。"
    hint = run_hint(SID, user_text=unscoped)
    assert "on every image" not in hint and "ratio=1:1" in hint
    assert apply_generate({"skill": SID, "prompt": "asset"}, SID, user_text=unscoped)["ratio"] == "1:1"


def test_creator_identity_saved_approval_requires_prepared_geometry():
    from types import SimpleNamespace

    tool = "generate_image"
    raw = {"skill": SID, "prompt": "platform asset", "ratio": "3:4",
           "refs": ["shape:selected"], "ref_modes": ["content"]}
    approved = apply_generate(raw, SID, user_text="全部用 16:9。")
    prepared_key = canon_key(tool, approved, plan=True)
    raw_key = canon_key(tool, raw, plan=True)
    gate = _PlanGate(scope={"keys": [prepared_key], "raw_keys": [raw_key]})
    row = {"key": prepared_key, "raw_key": raw_key, "remaining": 1}
    run = SimpleNamespace(confirmed_image_rows=[row])
    renormalized = apply_generate(raw, SID, user_text="")
    assert not gate.blocks(tool, approved, raw)
    assert _approved_image_row(run, approved, raw, "", 1) == row
    assert gate.blocks(tool, renormalized, raw)
    assert _approved_image_row(run, renormalized, raw, "", 1) is None


@pytest.mark.parametrize("case", [
    "one-final", "mixed-all", "same-item", "avatar-ratio", "one-cover", "counted-cover", "scoped-cover",
])
async def test_creator_identity_quotes_and_submits_the_same_staged_frames(monkeypatch, submits, case):
    from ComfyArt.bot import skill_output

    # This fixture checks frame and quote routing with synthetic MCP receipts.
    # The protected chooser requires real accepted-and-placed receipt tests.
    monkeypatch.setattr(skill_output, "generated_choice_stage", lambda _skill, _preset="": None)
    brief = ("帮我为野白电台 YEBAI LAB 做一套创作者视觉识别系统，"
             "覆盖 YouTube、小红书、播客。没有现成标志或头像照片。")
    if case == "mixed-all":
        brief += "头像 1:1，横幅 16:9，封面 3:4。"
    elif case == "avatar-ratio":
        brief += "头像要 1:1。"
    elif case == "one-cover":
        brief += "头像 1:1。再给频道做封面。"
    elif case == "counted-cover":
        brief += "头像 1:1。再给频道做一张封面。"
    elif case == "scoped-cover":
        brief += "请先做三张方向板。方向确定后，终稿只做一张封面。"
    phases = ["创作者方向板", "独立平台物料"]
    prices = []
    quoted = []
    confirmations = []
    selected = []
    wait_ids = []
    placements = {}
    board_ref = ["shape:placed-2"]

    def frame(args):
        return args["ratio"], args["width"], args["height"], args.get("refs", []), args.get("ref_modes", [])

    async def ask_direction(args):
        assert len(submits) == 3
        assert wait_ids == ["gen:1", "gen:2", "gen:3"]
        assert [row[0] for row in confirmations] == [phases[0]]
        choice = args["options"][1]
        assert placements[wait_ids[1]] == board_ref[0]
        selected.append(choice["id"])
        return {"status": "answered", "selected": [choice["id"]]}

    async def wait(args):
        wait_ids.extend(args["ids"])
        for gid in args["ids"]:
            placements[gid] = f"shape:placed-{gid.split(':')[-1]}"
        return {"status": "done", "results": [
            {"id": gid, "status": "done", "shapes": [placements[gid]], "placed": True} for gid in args["ids"]
        ]}

    async def get_canvas(_args):
        return {"shapes": [{"id": sid} for sid in placements.values()]}

    route = LocalLlmProvider._quote_route

    def quote_route(tool, args, position=0):
        if args.get("refs"):
            assert selected == ["darkroom"]
        quoted.append(frame(args))
        return route(tool, args, position)

    async def price(_model, args):
        prices.append((args["ratio"], args["width"], args["height"], len(args.get("images", []))))
        return 0.03, "quote", ""

    async def confirm(_provider, spec, turn, _handle, **_kwargs):
        guard = paid_guard.TURNS[turn.chat_id]
        confirmations.append((guard.plan_item, len(submits), len(spec["lines"])))
        assert not guard.limit_is_total
        assert (guard.cap, guard.user_count) == ((3, 3) if case == "scoped-cover" else (4, 0))
        if case == "counted-cover" and len(confirmations) == 3:
            return "cancel"
        spec["confirmation_id"] = f"start-{len(confirmations)}"
        return "start"

    def activate(phase):
        return "update_plan", {"steps": [
            {"text": title, "status": "done" if index < phase else "active" if index == phase else "pending"}
            for index, title in enumerate(phases)
        ]}

    def quote(rows):
        return "quote_plan", {"steps": [
            {"tool": "generate_image", "text": row["prompt"], "arguments": row} for row in rows
        ]}

    monkeypatch.setitem(mcp.TOOLS, "ask_user", {**mcp.TOOLS["ask_user"], "handler": ask_direction})
    monkeypatch.setitem(mcp.TOOLS, "get_canvas", {**mcp.TOOLS["get_canvas"], "handler": get_canvas})
    monkeypatch.setattr(LocalLlmProvider, "_quote_route", staticmethod(quote_route))
    monkeypatch.setattr(wavespeed, "quote_detail", price)
    monkeypatch.setattr(LocalLlmProvider, "_confirm_plan", confirm)
    boards = [{"skill": SID, "prompt": name, "ratio": "16:9", "count": 1}
              for name in ("Micro-line archive", "Darkroom fieldwork", "Field notes")]
    finals = [{"skill": SID, "prompt": name, "ratio": ratio, "count": 1,
               "refs": board_ref, "ref_modes": ["content"]}
              for name, ratio in (("Avatar", "1:1"), ("Channel banner", "16:9"), ("Cover", "3:4"))]
    if case in {"one-final", "avatar-ratio"}:
        finals = finals[:1]
    elif case in {"one-cover", "counted-cover", "scoped-cover"}:
        finals = finals[-1:]
    options = [{"id": name, "label": row["prompt"]}
               for name, row in zip(("lines", "darkroom", "notes"), boards)]
    steps = [activate(0), quote(boards)]
    for index, row in enumerate(boards):
        steps.extend([("generate_image", row), ("wait_generation", {"ids": [f"gen:{index + 1}"]})])
    steps.append(("ask_user", {"prompt": "Which direction?", "options": options, "allow_other": True}))
    if case != "same-item":
        steps.append(activate(1))
    steps.append(quote(finals))
    for index, row in enumerate(finals):
        steps.extend([("generate_image", row), ("wait_generation", {"ids": [f"gen:{index + 4}"]})])
    if case == "counted-cover":
        steps.extend([("generate_image", finals[0]), quote(finals)])
    error, events, _ = await _local(monkeypatch, steps, typed=brief, goal_text=brief, wait_handler=wait,
                                     user_text=compose_provider_text(brief, skill_name=SID))
    final_sizes = {"1:1": (2048, 2048), "16:9": (2048, 1152), "3:4": (1536, 2048)}
    expected = [("16:9", 2048, 1152, [], [])] * 3 + [
        (row["ratio"], *final_sizes[row["ratio"]], board_ref, ["content"]) for row in finals
    ]
    assert selected == ["darkroom"]
    expected_quotes = expected + ([expected[-1]] if case == "counted-cover" else [])
    assert quoted == expected_quotes
    assert prices == [(*geometry[:3], len(geometry[3])) for geometry in expected_quotes]
    expected_confirmations = [
        (phases[0], 0, 3), (phases[0 if case == "same-item" else 1], 3, len(finals)),
    ]
    if case == "counted-cover":
        expected_confirmations.append((phases[1], 4, 1))
    assert confirmations == expected_confirmations
    if case == "same-item":
        assert [frame(args) for _, args in submits] == expected[:4]
        assert "已生成 4 张仍未完成" in error
    else:
        assert [frame(args) for _, args in submits] == expected
        if case == "counted-cover":
            submitted = [event for event in events if event.t == "tool_result" and event.name == "generate_image"]
            assert len(submitted) == 5 and submitted[-1].text == _QUOTE_COUNT_USED["zh"]
            assert any(event.detail == "cancelled" for event in events
                       if event.t == "tool_result" and event.name == "quote_plan")
        else:
            assert not error
