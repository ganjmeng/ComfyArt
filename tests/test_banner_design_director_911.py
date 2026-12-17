"""#1095 / #911: #23 banner-design-director — plaza direct composer, agent_plan two-stage
workflow (alignment card -> direction board -> final banner(s)), 21:9 + board ratios in the
2K table, and zero hardcoded stems / pixels / vendor tokens in the skill brief."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ComfyArt.api import paid_guard, wavespeed
from ComfyArt.api.bot_turns import ACTIVE_TURNS
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.api.bot_send import compose_provider_text
from ComfyArt.bot.local_llm import LocalLlmProvider, _PLAN_REFUSE, _PlanGate
from ComfyArt.bot.providers import TurnHandle
from test_paid_gen_guard import _local, _tc, submits  # noqa: F401
from test_quote_resubmit_1144 import _install, _run

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    agent_plan_named_ratio,
    agent_visible_output,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "banner-design-director"
FORBIDDEN = ("lovart", "gpt image", "sunburst", "seedream", "gemini", "seedance",
             "nano banana", "uploaded file")


def _entry() -> str:
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    start = ts.index(f"id: '{SID}'")
    end = ts.index("id: 'character-sheet-design'", start)
    return ts[start:end]


def _instructions() -> str:
    block = _entry()
    m = re.search(r"instructions: '((?:[^'\\]|\\.)*)'", block)
    assert m
    return m.group(1)


def test_banner_plaza_composer_default_and_locales():
    block = _entry()
    assert "plazaComposerDefault: true" in block
    assert "inputs: REF_CARD_INPUTS_687 }" in block
    assert "presets:" not in block and not re.search(r"\bP\('", block)
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.bannerDesign"] == "横幅设计"
    assert en["skills.bannerDesign"] == "Banner Design"


def test_banner_instructions_two_stage_flow_without_hardcoding():
    instr = _instructions()
    low = instr.lower()
    for token in FORBIDDEN:
        assert token not in low, token
    # No fixed pixel numbers in prose (the ratio table owns them).
    assert not re.search(r"\d{3,4}\s*[x×]\s*\d{3,4}", instr)
    # Turn 1: zero-paid alignment, one card, zero preselect, no re-asking.
    assert "Turn 1" in instr and "0 paid calls" in instr and "ask_user" in instr
    assert "no preselected options" in low and "free-text" in low
    assert "never re-ask" in low
    # Turn 2: one multi-direction board + direction card, then stop.
    assert "Turn 2" in instr and "ONE reference board" in instr and "single image" in low
    assert "crop-safe" in low and "then send one zero-preselect ask_user card" in low
    assert "Do not jump ahead to final art" in instr
    assert "with update_plan for the direction board and final delivery" in instr
    assert "Keep the two stage titles unchanged" in instr
    assert "mark only the current stage active before its quote" in instr
    assert "stage: 1 on both the quote_plan step and the generate_image call" in instr
    # Turn 3: final at confirmed ratio, board + uploaded shape ids in refs (content).
    assert "Turn 3" in instr and "ref_modes content" in instr
    assert "chosen direction board shape id" in instr and "user-uploaded asset shape id" in instr
    assert "activate final delivery in the same checklist" in instr
    assert "stage: 2 on both the quote_plan step and the generate_image call" in instr
    assert "21:9" in instr
    # Closure: plain text only, no extra ask_user card.
    assert "without issuing another ask_user card" in instr
    assert r"\n5)" in instr and r"\n6)" not in instr
    # Old square/static-contract wording is gone.
    assert "not square posts" not in low and "when a file is uploaded" not in low


def test_banner_agent_plan_contract_and_ratio_table():
    assert SID not in TYPE_OUTPUTS_982
    row = OUTPUTS[SID]
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") is AGENT_PLAN_RATIO_PIXELS
    assert row.get("user_ratio_stage") == 2
    assert AGENT_PLAN_RATIO_PIXELS["21:9"] == (2048, 878)
    assert AGENT_PLAN_RATIO_PIXELS["2:3"] == (1366, 2048)
    assert AGENT_PLAN_RATIO_PIXELS["3:2"] == (2048, 1366)
    assert AGENT_PLAN_RATIO_PIXELS["16:9"] == (2048, 1152)
    assert SID not in USER_RATIOS
    assert "1:3" not in AGENT_PLAN_RATIO_PIXELS
    assert agent_plan_named_ratio(SID, "请用1:3") == (None, False, False)
    out = agent_visible_output(row)
    assert out is not None and out.get("agent_plan") is True
    for key in ("width", "height", "ratio", "images", "presets"):
        assert key not in out, key
    assert "21:9" in out["ratio_pixels"]


def test_banner_front_and_back_skill_output_are_synced():
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(r"'banner-design-director': \{([^\n]*)\},\n", ts)
    assert m
    flat = m.group(1)
    assert "agent_plan: true" in flat and "no_placeholder_quote: true" in flat
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in flat
    assert "user_ratio_stage: 2" in flat
    assert "width: 2048, height: 1152, ratio: '16:9', images: 1" in flat
    table = re.search(r"AGENT_PLAN_RATIO_PIXELS: Record<string, \[number, number\]> = \{(.*?)\n\}", ts, re.S).group(1)
    ts_pairs = {k: (int(a), int(b)) for k, a, b in re.findall(r"'(\d+:\d+)': \[(\d+), (\d+)\]", table)}
    assert ts_pairs == dict(AGENT_PLAN_RATIO_PIXELS)
    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1152, "16:9", 1)


def test_banner_run_hint_is_agent_plan_and_follows_user_ratio():
    hint = run_hint(SID, user_text="为咖啡品牌做新品上线横幅")
    assert "no template selected" in hint and "quote_plan" in hint
    assert "width=" not in hint and "2048" not in hint
    scoped = run_hint(SID, user_text="首屏用21:9")
    assert "use ratio=21:9 only for that frame" in scoped
    assert "use ratio=21:9" not in run_hint(SID, user_text="横幅要21:9")


@pytest.mark.parametrize("brief", ["", "终稿成品请用 21:9。", "首屏用21:9"])
def test_banner_board_final_and_adaptation_calls_hit_the_table(brief):
    # Turn 2 direction board: portrait 2:3 sheet laying out several compositions.
    board = apply_generate({"skill": SID, "prompt": "direction board", "ratio": "2:3"}, SID, user_text=brief)
    assert (board["width"], board["height"], board["ratio"]) == (1366, 2048, "2:3")
    # Turn 3 final: wide placement ratio with the board + user asset in refs.
    refs = ["shape:board", "shape:asset"]
    final = apply_generate({"skill": SID, "prompt": "final banner", "ratio": "21:9", "refs": refs}, SID, user_text=brief)
    assert (final["width"], final["height"], final["ratio"]) == (2048, 878, "21:9")
    assert final["refs"] == refs and final["count"] == 1
    # Multi-device adaptations stay on the shared table.
    for ratio in ("16:9", "4:5"):
        adapted = apply_generate({"skill": SID, "prompt": "adapt", "ratio": ratio}, SID)
        assert (adapted["width"], adapted["height"]) == AGENT_PLAN_RATIO_PIXELS[ratio]
    # No ratio chosen yet: the row's placeholder canvas is never written into a quote.
    bare = apply_generate({"skill": SID, "prompt": "x"}, SID)
    assert "width" not in bare and "height" not in bare and "ratio" not in bare


@pytest.mark.parametrize("proposal", [{}, {"ratio": "1:3"}])
def test_missing_board_size_does_not_borrow_final_placement(proposal):
    args = {"skill": SID, "prompt": "visual", **proposal}
    brief = "终稿成品请用21:9"
    board = apply_generate({**args, "stage": 1}, SID, user_text=brief)
    assert board.get("ratio") == proposal.get("ratio")
    assert "width" not in board and "height" not in board and "_user_ratio" not in board
    final = apply_generate({**args, "stage": 2}, SID, user_text=brief)
    assert (final["width"], final["height"], final["ratio"]) == (2048, 878, "21:9")


@pytest.mark.parametrize(
    ("stage", "brief", "expected"),
    [
        (1, "终稿成品请用21:9", "16:9"),
        (2, "终稿成品请用21:9", "21:9"),
        (2, "终稿成品请用21:9。可以用21:9", "21:9"),
        (2, "终稿考虑21:9或4:5", "16:9"),
        (2, "终稿不要用21:9", "16:9"),
        (2, "终稿不要21:9，改成4:5", "4:5"),
        (2, "Final banner: use 4:5, not 21:9", "4:5"),
        (2, "第1张需要21:9", "16:9"),
        (None, "终稿成品请用21:9", "16:9"),
        (True, "终稿成品请用21:9", "16:9"),
        ("2", "终稿成品请用21:9", "16:9"),
        (1, "全部用21:9", "21:9"),
    ],
)
def test_banner_user_ratio_respects_explicit_stage_and_existing_scopes(stage, brief, expected):
    proposed = {"skill": SID, "prompt": "visual", "ratio": "16:9"}
    if stage is not None:
        proposed["stage"] = stage
    normalized = apply_generate(proposed, SID, user_text=brief, confirmed_images=2)
    assert normalized["ratio"] == expected
    assert (normalized["width"], normalized["height"]) == AGENT_PLAN_RATIO_PIXELS[expected]
    assert apply_generate(normalized, SID) == normalized


@pytest.mark.parametrize(
    ("goal", "memory", "expected"),
    [
        ("", "过去项目偏好：全部用21:9。", "16:9"),
        ("请继续做终稿", "过去项目偏好21:9。", "16:9"),
        ("终稿成品请用21:9。", "过去项目偏好4:5。", "21:9"),
    ],
)
def test_banner_user_ratio_uses_current_turn_instead_of_memory(goal, memory, expected):
    provider_text = compose_provider_text(goal, skill_name=SID, memory=memory)
    proposed = {"skill": SID, "prompt": "final visual", "ratio": "16:9", "stage": 2}
    normalized = apply_generate(proposed, SID, user_text=provider_text, goal_text=goal)
    assert normalized["ratio"] == expected
    assert apply_generate(normalized, SID) == normalized


@pytest.mark.parametrize("advance", [True, False], ids=["activate-final", "reuse-board"])
async def test_banner_paid_stages_use_the_shared_active_item(monkeypatch, submits, advance):
    brief = "为晨屿咖啡设计一张海盐柚子冷萃新品上线横幅。终稿成品请用 21:9。"
    titles = ("方向板", "最终横幅")
    confirmations = []
    prices = []

    async def price(_model, inputs):
        prices.append((inputs.get("width"), inputs.get("height"), inputs.get("ratio")))
        return 0.03, "quote", ""

    async def confirm(_provider, spec, turn, _handle, **_kwargs):
        guard = paid_guard.TURNS[turn.chat_id]
        assert guard.cap == guard.user_count == 1
        confirmations.append((guard.plan_item, len(submits), prices[-1]))
        spec["confirmation_id"] = f"start-{len(confirmations)}"
        return "start"

    monkeypatch.setattr(wavespeed, "quote_detail", price)
    monkeypatch.setattr(LocalLlmProvider, "_confirm_plan", confirm)
    calls = []
    for index, (title, ratio) in enumerate(zip(titles, ("2:3", "16:9"))):
        if index == 0 or advance:
            calls.append(("update_plan", {"steps": [
                {"text": name, "status": "done" if offset < index else "active" if offset == index else "pending"}
                for offset, name in enumerate(titles)
            ]}))
        args = {"skill": SID, "prompt": title, "count": 1, "ratio": ratio, "stage": index + 1}
        if index:
            args.update(refs=["gen:1"], ref_modes=["content"])
        calls.extend([
            ("quote_plan", {"steps": [{"text": title, "tool": "generate_image", "arguments": args}]}),
            ("generate_image", args),
            ("wait_generation", {"ids": [f"gen:{index + 1}"]}),
        ])

    error, _events, _ = await _local(monkeypatch, calls, typed=brief, goal_text=brief, placed=submits,
                                     user_text=compose_provider_text(brief, skill_name=SID,
                                                                     memory="过去项目偏好4:5。"))
    actual = [(args["stage"], args["width"], args["height"], args.get("refs", [])) for _, args in submits]
    if advance:
        assert actual == [(1, 1366, 2048, []), (2, 2048, 878, ["gen:1"])]
        assert confirmations == [
            (titles[0], 0, (1366, 2048, "2:3")),
            (titles[1], 1, (2048, 878, "21:9")),
        ]
        assert not error
    else:
        assert actual == [(1, 1366, 2048, [])]
        assert confirmations == [
            (titles[0], 0, (1366, 2048, "2:3")),
            (titles[0], 1, (2048, 878, "21:9")),
        ]
        assert "已生成 1 张" in error


@pytest.mark.parametrize("saved_goal", ["终稿成品请用21:9。", ""], ids=["same-ratio", "missing-goal"])
async def test_banner_resume_preserves_the_approved_ratio_or_refuses(monkeypatch, saved_goal):
    chat = "banner-resumed-final"
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, chat, SID)
    turn.goal_text = "终稿成品请用21:9。"
    run.goal = turn.goal_text
    store = run.store = SqliteRunStore()
    store.create_run(run_id=run.run_id, chat_id=chat, message_id="", mode=run.mode, goal=saved_goal,
                     owner_id=run.owner_id, workspace_id=run.workspace_id, project_id=run.project_id,
                     state=run.state())
    assert store.acquire_lease(run.run_id, run.lease_owner, float(run.policy["lease_s"]))
    proposed = {"skill": SID, "prompt": "final", "stage": 2, "ratio": "16:9",
                "refs": ["shape:board"], "ref_modes": ["content"]}
    steps = [{"tool": "generate_image", "text": "最终横幅", "arguments": proposed}]
    sends = []
    results = []

    async def price(_model, _inputs):
        return 0.03, "quote", ""

    async def confirm(spec, _turn, _handle, **_kwargs):
        spec["confirmation_id"] = "approved-final"
        return "start"

    async def invoke(_session, _endpoint, name, args):
        assert name == "generate_image"
        sends.append(args)
        return '{"id":"job-1","status":"submitted","submitted":true}', []

    async def emit(event):
        if event.t == "tool_result" and event.name == "generate_image":
            results.append(event.text)

    async def dispatch(current_turn, current_run, gate, *calls):
        return await provider._dispatch_tools(
            list(calls), session=None, turn=current_turn, emit=emit, handle=TurnHandle(),
            messages=[], done=[], lang="zh", skill_cache={},
            loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": current_run},
            gate=gate, usage=None, llm_model="m",
        )

    monkeypatch.setattr(wavespeed, "quote_detail", price)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", invoke)
    _install(chat, SID, 1)
    try:
        await dispatch(turn, run, _PlanGate(chat), _tc("quote", "quote_plan", {"steps": steps}))
        assert not sends
        run.checkpoint()
        saved = store.get_run(run.run_id)
        approved = saved["state"]["confirmed_image_rows"][0]
        assert json.loads(approved["key"][2])["ratio"] == "21:9"
        assert json.loads(approved["raw_key"][2])["ratio"] == "16:9"

        continued, restored = _run(provider, chat, SID)
        continued.user_text = ""
        continued.resume_run_id = saved["id"]
        restored.run_id = saved["id"]
        restored.goal = saved["goal"]
        restored.load_persisted_counters(saved["state"])
        restored_gate = _PlanGate(chat, restored.confirmed_plan_scope)
        expected = "21:9" if saved_goal else "16:9"
        prepared = provider._prepared_plan_steps(steps, continued, restored)
        assert prepared[0]["arguments"]["ratio"] == expected
        await dispatch(continued, restored, restored_gate, _tc("submit", "generate_image", proposed))
    finally:
        ACTIVE_TURNS.pop(chat, None)

    if saved_goal:
        assert [(row["ratio"], row["width"], row["height"], row["refs"]) for row in sends] == [
            ("21:9", 2048, 878, ["shape:board"]),
        ]
        assert json.loads(results[0])["submitted"] is True
    else:
        assert sends == []
        assert results == [_PLAN_REFUSE["zh"]]
