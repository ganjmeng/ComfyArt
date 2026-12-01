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
