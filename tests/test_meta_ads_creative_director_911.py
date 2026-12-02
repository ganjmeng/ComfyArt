"""#1056 (#911 #6 meta-ads-creative-director) offline unit tests ($0):
1. Entry & naming alignment (plazaComposerDefault: true; zh "Meta广告创意"; en "Meta Ads Creative"; legacy alias; no old presets).
2. Generic agent_plan + no_placeholder_quote + always_confirm + AGENT_PLAN_RATIO_PIXELS (no fixed 3-call pack / pixel lock).
3. General Meta ecommerce creative director instructions (anchor + refs chain, truth compliance, no hardcoded questions/options/pixels).
4. Offline apply_generate + build_quote across anchor (1:1), moodboard (16:9 + refs), and master hero (4:5 + refs).
"""
from __future__ import annotations

import json
from pathlib import Path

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


def test_placement_card_does_not_decide_every_output_ratio():
    """Placement locks placement creatives only. Stage 1A stays a 1:1 studio anchor.

    The first card / hint must not claim the placement choice decides every output
    ratio. A 4:5 answer must not rewrite a 1:1 anchor call.
    """
    block = _skill_block(SID)
    assert "决定出图比例" not in block
    assert "target placements/aspect ratios" not in block
    assert "placement creatives only" in block
    assert "Stage 1B direction board and later Stage 2 hero or extensions" in block
    assert "must not say or imply that this choice decides the aspect ratio of every output" in block
    assert "including the Stage 1A product anchor" in block
    assert "1:1 studio identity-lock product anchor" in block
    assert "The quote must clearly state 1:1" in block
    assert "do not retarget the anchor to that placement ratio" in block
    assert "at the confirmed placement aspect ratio" in block
    assert "without hardcoding fixed scripts, pixel sizes, or models" in block
    assert "这套广告图主要投放" not in block
    assert "IG/FB" not in block
    assert "正面" not in block

    hint = run_hint("Meta广告创意")
    assert "决定出图比例" not in hint
    assert "placement creatives only" in hint
    assert "must not say or imply that this choice decides the aspect ratio of every output" in hint
    assert "1:1 studio identity-lock product anchor" in hint
    assert "its quote must state 1:1" in hint
    assert "it stays 1:1 after a placement ratio is locked" in hint
    assert "on every image" not in hint
    assert "1024" not in hint

    hint_45 = run_hint("Meta广告创意", user_text="IG/FB Feed 4:5 都市通勤")
    assert "on every image" not in hint_45
    assert "请出" not in hint_45
    assert "1:1" in hint_45
    assert "4:5" in hint_45

    anchor = apply_generate(
        {"skill": SID, "prompt": "studio identity-lock product anchor", "ratio": "1:1"},
        SID,
        user_text="IG/FB Feed 4:5",
    )
    assert (anchor["width"], anchor["height"], anchor["ratio"], anchor["count"]) == (2048, 2048, "1:1", 1)

    board = apply_generate(
        {"skill": SID, "prompt": "locked placement direction board", "ratio": "4:5", "refs": ["shape:anchor1"]},
        SID,
        user_text="IG/FB Feed 4:5",
    )
    assert (board["width"], board["height"], board["ratio"]) == (1638, 2048, "4:5")
    assert board["refs"] == ["shape:anchor1"]

    other = run_hint("Character Sheet Design")
    assert "Stage 1A" not in other
    assert "placement creatives only" not in other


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
