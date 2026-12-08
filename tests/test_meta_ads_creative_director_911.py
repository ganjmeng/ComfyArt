"""#1056 (#911 #6 meta-ads-creative-director) offline unit tests ($0):
1. Entry & naming alignment (plazaComposerDefault: true; zh "Meta广告创意"; en "Meta Ads Creative"; legacy alias; no old presets).
2. Generic agent_plan + no_placeholder_quote + always_confirm + AGENT_PLAN_RATIO_PIXELS (no fixed 3-call pack / pixel lock).
3. General Meta ecommerce creative director instructions (anchor + refs chain, truth compliance, no hardcoded questions/options/pixels).
4. Offline apply_generate + build_quote across anchor (1:1), moodboard (16:9 + refs), and master hero (4:5 + refs).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    accepted_image_counts,
    agent_visible_output,
    apply_generate,
    resolve,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SKILLS_TS = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
ZH_JSON = json.loads((ROOT / "src" / "locales" / "zh.json").read_text(encoding="utf-8"))
EN_JSON = json.loads((ROOT / "src" / "locales" / "en.json").read_text(encoding="utf-8"))
SID = "meta-ads-creative-director"


def _skill_block(sid: str) -> str:
    marker = f"{{ id: '{sid}'"
    start = SKILLS_TS.index(marker)
    end = SKILLS_TS.index("inputs:", start) + 80
    return SKILLS_TS[start:end]


def test_entry_naming_and_instructions():
    assert ZH_JSON["skills.metaAdsCreative"] == "Meta广告创意"
    assert EN_JSON["skills.metaAdsCreative"] == "Meta Ads Creative"
    for alias in (SID, "Meta广告创意", "Meta Ads Creative", "Meta 投放创意"):
        assert resolve(alias) == SID

    block = _skill_block(SID)
    assert "plazaComposerDefault: true" in block
    assert "presets:" not in block
    assert "uploaded file" not in SKILLS_TS.lower()
    assert "ask_user" in block
    assert "quote_plan" in block
    assert "generate_image" in block
    assert "Never fabricate" in block


def test_agent_plan_contract_and_agent_visible_output():
    row = OUTPUTS[SID]
    assert row["agent_plan"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ratio_pixels"] == AGENT_PLAN_RATIO_PIXELS
    assert "calls" not in row
    assert accepted_image_counts(SID) is None

    vis = agent_visible_output(row, "")
    assert vis is not None
    for k in ("width", "height", "ratio", "images", "calls"):
        assert k not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)

    hint = run_hint("Meta广告创意")
    assert "skill='meta-ads-creative-director'" in hint
    assert "count=1" in hint
    assert "4:5" in hint and "16:9" in hint and "1:1" in hint
    assert "1024" not in hint

    # user_text without an explicit ratio must NOT pollute ratio=... in _agent_plan_hint
    brief = "为我们的原创便携冷萃咖啡杯做一套广告"
    hint_brief = run_hint("Meta广告创意", user_text=brief)
    assert brief not in hint_brief
    assert "The user named ratio" not in hint_brief

    # user_text with a ratio mention also never injects raw prose into ratio=...
    hint_ratio = run_hint("Meta广告创意", user_text="请出 4:5 Feed 主视觉")
    assert "请出" not in hint_ratio
    assert "4:5" in hint_ratio


def test_apply_generate_anchor_moodboard_master_and_no_placeholder():
    # Stage 1a: product reference anchor 1:1
    anchor = apply_generate(
        {"skill": SID, "prompt": "product studio reference anchor", "ratio": "1:1"},
        SID,
    )
    assert (anchor["width"], anchor["height"], anchor["ratio"], anchor["count"]) == (2048, 2048, "1:1", 1)
    assert anchor["size_lock"] is True

    # Stage 1b: 3-direction moodboard 16:9 referencing product anchor
    board = apply_generate(
        {"skill": SID, "prompt": "3-direction Meta ad moodboard", "ratio": "16:9", "refs": ["shape:anchor1"]},
        SID,
    )
    assert (board["width"], board["height"], board["ratio"], board["count"]) == (2048, 1152, "16:9", 1)
    assert board["refs"] == ["shape:anchor1"]

    # Stage 2: 4:5 master hero referencing both product anchor and chosen direction
    hero = apply_generate(
        {"skill": SID, "prompt": "Feed 4:5 master ad visual", "ratio": "4:5", "refs": ["shape:anchor1", "shape:board1"]},
        SID,
    )
    assert (hero["width"], hero["height"], hero["ratio"], hero["count"]) == (1638, 2048, "4:5", 1)
    assert hero["refs"] == ["shape:anchor1", "shape:board1"]

    # Bare call without ratio must not materialize placeholder pixels
    bare = apply_generate({"skill": SID, "prompt": "Meta ad"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare


async def test_offline_quote_plan():
    async def _pricer(_model: str, _params: dict):
        return 0.09

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/edit", 0.09)]

    q = await pq.build_quote(
        [{"tool": "generate_image", "arguments": {"prompt": "Feed 4:5 hero", "count": 1, "skill": SID, "ratio": "4:5", "refs": ["shape:anchor1"]}}],
        "zh",
        threshold=0.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert q is not None and q.ask is True
    assert len(q.lines) == 1
    assert q.total == 0.09


def test_stage1_serial_anchor_and_mandatory_direction_picker_gate():
    """#1058 rework: anchor must precede direction board (serial, never parallel),
    and direction board delivery must stop at ask_user before Stage 2 quote_plan."""
    import re
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(r"id:\s*'meta-ads-creative-director'.*?instructions:\s*'((?:\\.|[^'])*)'", ts, re.S)
    assert m, "missing meta-ads-creative-director instructions"
    low = m.group(1).lower()
    assert "never generate the product anchor and the direction board in the same parallel batch" in low
    assert "wait for generation to finish and obtain its canvas shape id before planning the direction board" in low
    assert "passing the product anchor shape id in refs" in low
    assert "stop after the direction board delivers" in low
    assert "never emit a stage 2 quote_plan in the same turn as the direction board" in low


def test_photorealistic_product_anchor_not_hijacked_by_recraft_logo_route():
    """#1058 P1: photorealistic studio product photo mentioning a subtle brand logo must
    stay on the general photorealistic text_to_image route, while real logo tasks still use recraft-v3."""
    from ComfyArt.api import auto_models
    from ComfyArt.api.wavespeed import load_config

    cfg = load_config()
    anchor_prompt = (
        "Photorealistic commercial studio product photography of a matte mist-blue stainless steel "
        "portable cold-brew coffee tumbler with subtle AEROBREW logo printed on the lower body, "
        "soft studio lighting, neutral backdrop."
    )
    choice = auto_models.choose("text_to_image", anchor_prompt, None, cfg)
    assert choice["model"] != "recraft-ai/recraft-v3", choice
    assert choice["category"] != "logo", choice

    zh_anchor = "棚拍产品实拍图：磨砂雾蓝不锈钢便携冷萃咖啡杯，杯身底部印有极简 AEROBREW 品牌logo，干净浅灰棚拍光影"
    choice_zh = auto_models.choose("text_to_image", zh_anchor, None, cfg)
    assert choice_zh["model"] != "recraft-ai/recraft-v3", choice_zh
    assert choice_zh["category"] != "logo", choice_zh

    real_logo = auto_models.choose("text_to_image", "Minimal logo for a tea brand", None, cfg)
    assert real_logo["model"] == "recraft-ai/recraft-v3", real_logo
    assert real_logo["category"] == "logo", real_logo


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("user_text", "stage", "ratio", "prompt", "refs", "expected"),
    [
        ("4:5 · Feed", 1, "1:1", "Studio product anchor", [], (2048, 2048, "1:1")),
        ("4:5 · Feed", 2, "16:9", "Three direction board", ["shape:anchor"], (2048, 1152, "16:9")),
        ("4:5 · Feed", 2, "4:5", "Three direction board", ["shape:anchor"], (2048, 1152, "16:9")),
        ("1:1 · Feed", 3, "4:5", "Feed ad", ["shape:anchor", "shape:board"], (2048, 2048, "1:1")),
        ("4:5 · Feed", 3, "1:1", "Feed ad", ["shape:anchor", "shape:board"], (1638, 2048, "4:5")),
        ("9:16 · Story", 3, "1:1", "Story ad", ["shape:anchor", "shape:board"], (1152, 2048, "9:16")),
        ("全部图都用 9:16", 1, "1:1", "Studio product anchor", [], (1152, 2048, "9:16")),
        ("全部图都用 9:16", 2, "16:9", "Three direction board", ["shape:anchor"], (1152, 2048, "9:16")),
    ],
    ids=["anchor", "direction-board", "board-reuses-placement", "feed-square", "feed-portrait",
         "story", "global-scope-anchor", "global-scope-board"],
)
async def test_meta_placement_label_keeps_quote_and_submit_ratios_scoped(
    monkeypatch, user_text, stage, ratio, prompt, refs, expected,
):
    from ComfyArt.api import bot_turns, paid_guard, paid_handoff, wavespeed
    from ComfyArt.api.bot_send import compose_provider_text
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    provider_text = compose_provider_text(user_text, skill_name=SID)
    turn = TurnRequest(chat_id="meta-phase-ratio", user_text=provider_text, goal_text=user_text,
                       lang="zh", mcp_endpoint="http://127.0.0.1/mcp", model="fixture")
    handle = TurnHandle()
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, turn.chat_id,
                       bot_turns._TurnState(handle, turn.chat_id, "placement-turn"))
    monkeypatch.setattr(paid_guard, "TURNS", {})
    paid_guard.begin_turn(turn.chat_id, text=user_text, provider_text=provider_text,
                          message_id="placement-turn", lang="zh")
    quoted_steps = []
    submitted = []
    confirmations = []

    async def emit(_event):
        return None

    async def fixture_price(_model, _inputs):
        return 0.10

    async def fixture_models(_feature):
        return [("openai/gpt-image-2.6-flare", 0.10)]

    quote_steps = provider._quote_steps

    async def record_quote(steps, lang, **kwargs):
        assert len(steps) == 1
        quoted_steps.append(steps[0]["arguments"])
        return await quote_steps(steps, lang, **kwargs)

    async def fixture_confirm(spec, _turn, _handle, **_kwargs):
        assert not submitted
        assert spec.get("kind") == "plan_quote"
        confirmations.append(spec)
        spec["confirmation_id"] = f"local-confirmation-{len(confirmations)}"
        return "start"

    async def fixture_catalog():
        return None

    async def fixture_submit(action, args, _project, _timeout, *, chat):
        assert action == "generate_image"
        assert len(confirmations) == 1
        submitted.append(args)
        return {"id": "local-fixture", "status": "submitted", "submitted": True}

    async def fixture_mcp(_session, _endpoint, name, args):
        token = BOT_CHAT_ID.set(turn.chat_id)
        try:
            payload = dict(args)
            handoff = payload.pop(paid_handoff.KEY, None)
            result = await canvas._relay_run(name, payload, "", 20.0, handoff=handoff)
        finally:
            BOT_CHAT_ID.reset(token)
        return json.dumps(result), []

    monkeypatch.setattr(wavespeed, "catalog", fixture_catalog)
    monkeypatch.setattr(canvas, "submit_command", fixture_submit)
    provider._mcp_call_tool = fixture_mcp
    provider._price_one = fixture_price
    provider._models_for = fixture_models
    provider._quote_steps = record_quote
    provider._confirm_plan = fixture_confirm
    run = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
    run.current_skill = SID
    run.pricer = fixture_price
    raw = {"skill": SID, "stage": stage, "ratio": ratio, "prompt": prompt, "count": 1}
    if refs:
        raw.update(refs=refs, ref_modes=["content"] * len(refs))
    steps = [{"tool": "generate_image", "arguments": raw, "text": prompt}]
    await provider._dispatch_tools(
        [
            {"id": f"quote-{stage}", "function": {"name": "quote_plan", "arguments": json.dumps({"steps": steps})}},
            {"id": f"stage-{stage}", "function": {"name": "generate_image", "arguments": json.dumps(raw)}},
        ],
        session=None, turn=turn, emit=emit, handle=handle,
        messages=[], done=[], lang="zh", skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=_PlanGate(turn.chat_id), usage=None, llm_model="fixture",
    )
    assert len(quoted_steps) == len(confirmations) == len(submitted) == 1
    quoted, sent = quoted_steps[0], submitted[0]
    observed = tuple((args["width"], args["height"], args["ratio"]) for args in (quoted, sent))
    assert observed == (expected, expected), f"stage={stage}"
    assert sent.get("refs", []) == quoted.get("refs", []) == refs
    assert sent.get("ref_modes", []) == quoted.get("ref_modes", []) == ["content"] * len(refs)
    assert bool(sent.get(paid_handoff.KEY, {}).get("primary")) is (not refs)


def test_meta_phase_defaults_and_explicit_global_scope():
    placement = "4:5 · Feed"
    hint = run_hint(SID, user_text=placement)
    assert "on every image" not in hint
    assert "ratio 4:5 for placement creatives" in hint
    assert "stage=2 (direction board) defaults to 16:9" in hint
    assert "ratio=9:16 on every image" in run_hint(SID, user_text="全部图都用 9:16")

    def prepared(stage, ratio, user_text):
        args = {"skill": SID, "stage": stage, "prompt": "planned image"}
        if ratio:
            args["ratio"] = ratio
        return apply_generate(args, SID, user_text=user_text)["ratio"]

    assert prepared(1, "4:5", placement) == "1:1"
    assert prepared(2, "", placement) == "16:9"
    assert prepared(2, "3:4", placement) == "3:4"
    assert prepared(2, "4:5", "方向板也需要 4:5\n4:5 · Feed") == "4:5"
    assert prepared(1, "1:1", "全部图都用 9:16") == "9:16"
    assert prepared(2, "16:9", "全部图都用 9:16") == "9:16"


def test_native_placement_label_uses_only_latest_verified_plain_choice(monkeypatch):
    from ComfyArt.api import bot_asks, bot_turns
    from ComfyArt.bot.local_llm import LocalLlmProvider
    from ComfyArt.bot.providers import TurnHandle

    handle = TurnHandle()
    state = bot_turns._TurnState(handle, "meta-choice", "message")
    first = {
        "id": "placement", "prompt": "Which placement?",
        "options": [{"id": "feed", "label": "4:5 · Feed"}, {"id": "story", "label": "Story (9:16)"}],
        "max_selections": 2,
    }

    def block(status, selected, *questions):
        return {
            **bot_asks.validate_spec({"questions": list(questions)}),
            "type": "ask", "status": status, "answers": {
                question["id"]: {"selected": picked} for question, picked in zip(questions, selected)
            },
        }

    base = block("answered", [["feed"]], first)
    state.blocks = [base]
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, "meta-choice", state)

    def selected():
        return LocalLlmProvider._turn_placement_ratio("meta-choice", handle, SID)

    assert selected() == "4:5"
    assert LocalLlmProvider._turn_placement_ratio("meta-choice", TurnHandle(), SID) is None
    assert LocalLlmProvider._turn_placement_ratio("meta-choice", handle, "packaging-design-director") is None

    media_question = {**first, "options": [{**option, "image_url": "/api/view?f=board.png"}
                                          for option in first["options"]]}
    reference_question = {**first, "prompt": "Which reference photo should we use?"}
    state.blocks += [
        block("pending", [["story"]], first),
        block("answered", [["story"]], media_question),
        block("answered", [["story"]], reference_question),
    ]
    assert selected() is None

    newest = block("answered", [["story"]], first)
    state.blocks.append(newest)
    assert selected() == "9:16"
    empty = block("answered", [[]], first)
    state.blocks.append(empty)
    assert selected() is None
    state.blocks.pop()
    free = block("answered", [[]], first)
    free["answers"]["placement"]["other_text"] = "I prefer a different placement"
    state.blocks.append(free)
    assert selected() is None
    state.blocks.pop()
    state.blocks.append(block("answered", [["feed", "story"]], first))
    assert selected() is None
    state.blocks.pop()
    state.blocks.append(block("answered", [["feed"], ["story"]], first, {**first, "id": "second"}))
    assert selected() is None


@pytest.mark.parametrize(("text", "expected"), [
    ("这张最终投放广告图请按 9:16 比例，用于 Story。", "9:16"),
    ("Use 9:16 for the final creative.", "9:16"),
    ("Set the final ad to 9:16.", "9:16"),
    ("全部图都用 9:16。", "9:16"),
    ("9:16 · Story", "9:16"),
    ("首图按 9:16；之后制作最终投放广告图。", None),
    ("参考图的比例是 9:16；之后制作最终投放广告图。", None),
    ("最终成图采用 9:16 或 4:5。", None),
    ("9:16 · Unsure", None),
    ("终稿不要用 9:16。", None),
    ("Do not use 9:16 for the final image.", None),
    ("Don't use 9:16 for the final image.", None),
    ("Can we use 9:16 for the final image?", None),
])
def test_placement_accepts_only_explicit_current_user_aspect(text, expected):
    from ComfyArt.bot.skill_output import explicit_placement_ratio

    assert explicit_placement_ratio(SID, text) == expected


@pytest.mark.parametrize(("stage", "planner_ratio", "body", "expected"), [
    (1, "4:5", "text-only brief", "1:1"),
    (2, "4:5", "text-only brief", "16:9"),
    (2, "3:4", "text-only brief", "3:4"),
    (3, "1:1", "text-only brief", "4:5"),
    (2, "4:5", "方向板也需要 4:5", "4:5"),
    (2, "16:9", "全部图都用 9:16", "9:16"),
    (3, "4:5", "全部图都用 9:16", "9:16"),
])
def test_verified_native_placement_preserves_explicit_stage_ratio(stage, planner_ratio, body, expected):
    args = {"skill": SID, "stage": stage, "ratio": planner_ratio, "prompt": "prepared size"}
    planned = apply_generate(args, SID, user_text=body, placement_ratio="4:5")
    assert planned["ratio"] == expected
    assert apply_generate(planned)["ratio"] == expected
