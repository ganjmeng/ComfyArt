"""#1127 (#911 #38 logo-animation) offline unit tests ($0):
1. Four-place naming and locale subtitles stay locked; plaza composer default sits before inputs.
2. Legacy intro/loop presets are gone; inputs are REF_CARD_INPUTS_687. Cover, featured, and hover video pins stay.
3. Generic agent_plan + no_template_default + no_placeholder_quote + always_confirm + ask_allow_other
   + AGENT_PLAN_RATIO_PIXELS + media="video". Out of TYPE_OUTPUTS_982 and PROVISIONAL_982.
4. Three-stage static-keyframe-first instructions: Turn 1 and Turn 2 are $0 ask_user cards;
   Turn 3 quotes one 16:9 keyframe and stops; video only after a later confirmed video quote_plan.
5. ask_allow_other strips preselection and recommended marks and injects allow_other on every question.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    PROVISIONAL_982,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    VIDEO_SKILLS,
    accepted_image_counts,
    agent_visible_output,
    apply_generate,
    resolve,
    run_hint,
    strip_ask_preselect,
)

ROOT = Path(__file__).resolve().parent.parent
SKILLS_TS = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
ZH = json.loads((ROOT / "src" / "locales" / "zh.json").read_text(encoding="utf-8"))
EN = json.loads((ROOT / "src" / "locales" / "en.json").read_text(encoding="utf-8"))
SID = "logo-animation"
FEATURED_SHA256 = "23ea2786eae73a9d295f43bbf9edf5b1d46774da4d8e6516d60b916ceda9e2e2"


def _skill_block() -> str:
    m = re.search(
        r"\{\s*id:\s*'logo-animation',.*?inputs:\s*REF_CARD_INPUTS_687\s*\},",
        SKILLS_TS,
        re.S,
    )
    assert m, "logo-animation block not found in src/skills.ts"
    return m.group(0)


def _instructions(block: str) -> str:
    m = re.search(r"instructions:\s*'((?:\\'|[^'])*)'", block)
    assert m, "instructions not found"
    return m.group(1).replace("\\'", "'").replace("\\n", "\n")


def test_four_place_naming_subtitles_and_asset_locks():
    assert ZH["skills.logoAnimation"] == "LOGO动画视频"
    assert EN["skills.logoAnimation"] == "Logo Animation Video"
    assert ZH["skills.desc.logo-animation"] == "Logo→短品牌动画（入场/循环）"
    assert EN["skills.desc.logo-animation"] == "Logo → short brand animation (intro/loop)"
    assert ZH["skills.cat.logo-animation"] == "品牌"
    assert EN["skills.cat.logo-animation"] == "Branding"
    for alias in (SID, "LOGO动画视频", "Logo Animation Video"):
        assert resolve(alias) == SID
    names = OUTPUTS[SID]["names"]
    assert names[0] == SID
    assert "LOGO动画视频" in names and "Logo Animation Video" in names

    block = _skill_block()
    assert "cover: cover643('logo-animation')" in block
    assert "examples: ex643('logo-animation', [1, 2, 3, 4], '12d051fe4c9ce81405b4dd4e81094e21501ae9c4')" in block
    assert "featured: [pinned('805/reuse/logo-animation', 'a9865d28d584068861020b7eda74ddd6e4daab75', 'featured.png')]" in block
    assert "video: pinned('805/reuse/logo-animation', 'b2ec2a5c7aeb294257087216057de4bb4105d944', 'cover.mp4')" in block
    featured = ROOT / "805/reuse/logo-animation/featured.png"
    assert hashlib.sha256(featured.read_bytes()).hexdigest() == FEATURED_SHA256


def test_plaza_composer_default_and_frontend_output_sync():
    block = _skill_block()
    assert "plazaComposerDefault: true" in block
    assert block.index("plazaComposerDefault: true") < block.index("inputs:")
    assert "inputs: REF_CARD_INPUTS_687" in block
    assert "NEARMISS_INPUTS" not in block
    assert "presets:" not in block
    assert "P('" not in block

    m = re.search(r"'logo-animation':\s*\{[^\n]+\}", SKILLS_TS)
    assert m, "SKILL_OUTPUT entry missing in src/skills.ts"
    line = m.group(0)
    assert "agent_plan: true" in line
    assert "no_placeholder_quote: true" in line
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in line
    assert "media: 'video'" in line
    assert "width: 2048, height: 1152, ratio: '16:9', images: 1" in line
    assert "provisional:" not in line
    assert "calls:" not in line


def test_three_stage_static_keyframe_instructions_have_no_hardcoded_copy():
    instr = _instructions(_skill_block())
    low = instr.lower()
    assert "you are a production" in low
    for step in ("1)", "2)", "3)", "4)", "5)"):
        assert step in instr
    assert "turn 1" in low and "0-cost" in low
    assert "no logo image" in low or "no existing logo" in low
    assert "allow_other: true" in low
    assert "logo state" in low
    assert "aspect ratio and scene" in low
    assert "duration plus audio" in low
    assert "never call quote_plan, generate_image, or a video tool before" in low
    assert "turn 2" in low
    assert "brand style direction" in low
    assert "multi-shot storyboard" in low
    for beat in ("shots", "motion beats", "environment", "material", "pacing", "end-frame hold fidelity"):
        assert beat in low, beat
    assert "production spec" in low and "self-check" in low
    assert "wordmark direction and pacing" in low
    assert "static keyframe" in low
    assert "do not call quote_plan, generate_image, or any video tool on this turn" in low
    assert "turn 3" in low
    assert "single-image quote_plan" in low
    assert "16:9" in low
    assert "no extra slogans" in low and "no watermarks" in low
    assert "do not start video in this turn" in low
    assert "subsequent video quote_plan" in low
    assert 'shape_id in refs (ref_modes: ["content"])' in instr
    for forbidden in (
        "lovart", "uploaded file", "gpt image", "gemini", "seedance", "nano banana",
        "wavespeed", "kling", "runway", "midjourney",
    ):
        assert forbidden not in low, forbidden


def test_backend_agent_plan_contract_user_ratios_and_no_model_pin():
    assert SID in OUTPUTS
    assert SID not in TYPE_OUTPUTS_982
    assert SID not in PROVISIONAL_982
    assert SID in VIDEO_SKILLS
    assert SID in USER_RATIOS
    assert "16:9" in USER_RATIOS[SID]
    assert USER_RATIOS[SID]["16:9"] == (2048, 1152)
    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1152, "16:9", 1)
    assert row["media"] == "video"
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["ratio_pixels"] is AGENT_PLAN_RATIO_PIXELS
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ask_allow_other"] is True
    assert "provisional" not in row
    assert accepted_image_counts(SID) is None

    vis = agent_visible_output(row, "")
    assert vis is not None
    for key in ("width", "height", "ratio", "images"):
        assert key not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)
    assert vis["media"] == "video"

    hint = run_hint("LOGO动画视频")
    assert "no template selected" in hint
    assert "quote_plan" in hint
    assert "16:9" in hint
    assert "PROVISIONAL" not in hint
    assert "Logo→短品牌动画" not in hint

    sized = apply_generate(
        {"skill": SID, "prompt": "clean wordmark keyframe", "ratio": "16:9", "refs": ["shape:logo"]},
        SID,
    )
    assert (sized["width"], sized["height"], sized["ratio"], sized["count"]) == (2048, 1152, "16:9", 1)
    assert sized["refs"] == ["shape:logo"]
    assert sized["size_lock"] is True

    keyframe = apply_generate(
        {"skill": SID, "prompt": "one clean 16:9 keyframe, no slogan, no watermark", "ratio": "16:9"},
        SID,
    )
    assert (keyframe["width"], keyframe["height"], keyframe["ratio"], keyframe["count"]) == (2048, 1152, "16:9", 1)

    video = apply_generate(
        {"skill": SID, "prompt": "logo motion from the confirmed keyframe", "ratio": "16:9", "refs": ["shape:keyframe"]},
        SID,
    )
    assert video["refs"] == ["shape:keyframe"]
    assert (video["width"], video["height"], video["ratio"]) == (2048, 1152, "16:9")

    bare = apply_generate({"skill": SID, "prompt": "logo motion"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare

    auto = (ROOT / "api" / "auto_models.json").read_text(encoding="utf-8")
    assert SID not in auto


def test_ask_allow_other_strips_preselect_and_injects_allow_other():
    from ComfyArt.api import bot_asks

    raw = {
        "defaults": ["A"],
        "recommended": True,
        "questions": [
            {
                "id": "logo_state",
                "prompt": "Logo 状态？",
                "allow_other": False,
                "defaults": ["have"],
                "preselect": "have",
                "options": [
                    {"id": "have", "label": "已有标志（推荐）", "recommended": True},
                    {"id": "new", "label": "新设计字标"},
                ],
            },
            {
                "id": "scene",
                "prompt": "画幅与场景？",
                "options": [
                    {"id": "wide", "label": "16:9 品牌场景 (Recommended)", "description": "Recommended: wide stage"},
                    {"id": "square", "label": "方构图"},
                ],
            },
            {
                "id": "pacing",
                "prompt": "时长与声音？",
                "allow_other": False,
                "options": [
                    {"id": "short", "label": "短入场"},
                    {"id": "loop", "label": "循环"},
                ],
            },
        ],
    }
    out = strip_ask_preselect(raw, SID)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob and "defaults" not in blob
    assert "preselect" not in blob and "recommended" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    assert "allow_other" not in out
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])
    assert len(spec["questions"]) == 3
    assert [o["id"] for o in spec["questions"][0]["options"]] == ["have", "new"]


async def test_offline_keyframe_quote_plan_is_one_image():
    async def _pricer(_model: str, _params: dict):
        return 0.09

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/text-to-image", 0.09)]

    quote = await pq.build_quote(
        [{"tool": "generate_image", "arguments": {"prompt": "one clean 16:9 wordmark keyframe", "count": 1, "skill": SID, "ratio": "16:9"}}],
        "zh",
        threshold=0.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert quote is not None and quote.ask is True
    assert len(quote.lines) == 1
    assert quote.total == 0.09
