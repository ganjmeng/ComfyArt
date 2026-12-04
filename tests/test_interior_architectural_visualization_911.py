"""#1137 (#911 #44 interior-architectural-visualization): plaza direct entry, one-round
zero-preselect ask_user, and a single confirmed 16:9 living-room hero. $0 — no paid API calls."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.api import bot_asks
from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    CALL_PLAN_SKILLS,
    OUTPUTS,
    TYPE_OUTPUTS_982,
    TYPED_USER_RATIOS_994,
    USER_RATIOS,
    VIDEO_SKILLS,
    agent_visible_output,
    apply_generate,
    resolve,
    run_hint,
    strip_ask_preselect,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "interior-architectural-visualization"
SKILLS_TS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
ZH = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
EN = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))


def _entry() -> str:
    m = re.search(rf"\{{ id: '{SID}', name: t\('[^']+'\), instructions: [\s\S]*?inputs: [^\n]+\}},", SKILLS_TS)
    assert m, "interior-architectural-visualization skill entry missing"
    return m.group(0)


def _instructions() -> str:
    m = re.search(r"instructions:\s*'((?:\\'|[^'])*)'", _entry())
    assert m, "instructions missing"
    return m.group(1).replace("\\'", "'").replace("\\n", "\n")


def test_locales_cover_featured_and_hover_pins_stay():
    assert ZH["skills.interiorArchitecturalVisualization"] == "室内与建筑可视化"
    assert EN["skills.interiorArchitecturalVisualization"] == "Interior & Architectural Visualization"
    assert ZH["skills.desc.interior-architectural-visualization"] == "室内与建筑写实渲染"
    assert EN["skills.desc.interior-architectural-visualization"] == "Photoreal interior and architecture renders"
    assert ZH["skills.cat.interior-architectural-visualization"] == "网站"
    assert EN["skills.cat.interior-architectural-visualization"] == "Website"
    e = _entry()
    assert "cover: cover687('interior-architectural-visualization')" in e
    assert "quickStartCover: quickStartCover('interior-architectural-visualization')" in e
    assert "featured: feat687('interior-architectural-visualization', [1, 2])" in e
    assert "video: video687('interior-architectural-visualization')" in e
    for alias in (SID, "室内与建筑可视化", "Interior & Architectural Visualization"):
        assert resolve(alias) == SID


def test_plaza_direct_entry_keeps_optional_reference_card():
    e = _entry()
    assert "plazaComposerDefault: true" in e
    assert e.index("plazaComposerDefault: true") < e.index("inputs:")
    assert "presets:" not in e
    assert "P('" not in e
    assert "inputs: REF_CARD_INPUTS_687" in e
    assert "inputs: NEARMISS_INPUTS" not in e


def test_backend_and_frontend_single_16_9_agent_plan():
    assert SID not in TYPE_OUTPUTS_982
    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1152, "16:9", 1)
    assert row["media"] == "image"
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["ratio_pixels"] is AGENT_PLAN_RATIO_PIXELS
    assert row["ratio_pixels"]["16:9"] == (2048, 1152)
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ask_allow_other"] is True
    assert "calls" not in row and "provisional" not in row
    assert "4:3" not in row["refs"] and "vignette" not in row["refs"]
    assert SID not in CALL_PLAN_SKILLS
    assert SID not in VIDEO_SKILLS
    assert USER_RATIOS[SID] == dict(TYPED_USER_RATIOS_994)
    assert USER_RATIOS[SID]["16:9"] == AGENT_PLAN_RATIO_PIXELS["16:9"]

    m = re.search(rf"'{SID}':\s*\{{([^}}]+)\}}", SKILLS_TS)
    assert m, "SKILL_OUTPUT interior-architectural-visualization missing"
    body = m.group(1)
    for needle in (
        "width: 2048", "height: 1152", "ratio: '16:9'", "images: 1",
        "media: 'image'", "agent_plan: true", "no_placeholder_quote: true",
        "ratio_pixels: AGENT_PLAN_RATIO_PIXELS",
    ):
        assert needle in body, needle
    assert "calls:" not in body and "provisional:" not in body
    assert "detail vignette" not in body and "4:3" not in body

    vis = agent_visible_output(row, "")
    assert vis is not None
    for key in ("width", "height", "ratio", "images"):
        assert key not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)


def test_instructions_are_one_round_zero_preselect_and_one_hero():
    instr = _instructions()
    low = instr.lower()
    assert low.startswith("you are a production interior and architectural visualization designer")
    assert "ask_user" in low
    assert "one round only" in low
    assert "nothing is preselected" in low
    assert "allow_other true on every question" in low
    assert "zero quote and zero generation before that submit" in low
    assert "do not split aspect ratio into a second question round" in low
    assert "camera and lens" in low and "materials and lighting" in low
    assert "aspect ratio" in low and "delivery scope" in low
    assert "do not hardcode a fixed question list" in low
    assert "three-image set" in low
    assert "single 16:9" in low and "count=1" in low
    assert "wait for explicit confirmation" in low
    assert "count 1" in low and "ratio 16:9" in low
    assert "wait_generation" in low and "stop cleanly" in low
    assert "never generate video" in low and "never auto-continue" in low
    assert "close-up" in low and "exterior" in low
    assert "eye-level wide-angle" in low
    assert "floor-to-ceiling windows must include the river and the skyline" in low
    assert "oak is the wood standard" in low
    assert "brass" in low and "warm gold dusk" in low
    assert "never use walnut or dark walnut" in low
    assert "胡桃" not in instr
    assert "no watermarks" in low
    assert "never name a model" in low
    assert "closing line must not name a model, vendor, or path" in low
    assert "delivered file size from the wait result" in low
    assert "ref_modes content" in low
    assert "4:3" not in instr and "detail vignette" not in low
    for banned in (
        "lovart", "uploaded file", "seedream", "nano-banana", "nano banana",
        "flux", "gpt-image", "gpt image", "taktflow", "mora atelier", "2048", "1152", "1024",
        "wavespeed", "qwen",
    ):
        assert banned not in low, banned


def test_apply_generate_quotes_one_16_9_and_skips_placeholder():
    explicit = apply_generate(
        {"skill": SID, "prompt": "North Bank living room hero", "ratio": "16:9", "count": 3},
        SID,
    )
    assert (explicit["width"], explicit["height"], explicit["ratio"], explicit["count"]) == (2048, 1152, "16:9", 1)
    assert explicit["size_lock"] is True
    assert explicit["skill"] == SID
    bare = apply_generate({"skill": SID, "prompt": "hero"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare
    hint = run_hint(SID)
    assert "skill='interior-architectural-visualization'" in hint
    assert "quote_plan" in hint
    assert "deliver exactly 3" not in hint
    assert "PROVISIONAL" not in hint
    assert "2048" not in hint and "1152" not in hint
    assert "detail vignette" not in hint
    assert "4:3" in hint  # ratio table still lists 4:3; it is not a default second image


def test_ask_allow_other_strips_preselect_on_every_question():
    raw = {
        "questions": [
            {
                "id": "camera",
                "prompt": "机位镜头？",
                "allow_other": False,
                "defaults": ["eye"],
                "options": [
                    {"id": "eye", "label": "人眼高度广角（推荐）"},
                    {"id": "low", "label": "低机位"},
                ],
            },
            {
                "id": "scope",
                "prompt": "交付范围？",
                "allow_other": False,
                "options": [
                    {"id": "hero", "label": "只要一张主透视 (Recommended)"},
                    {"id": "set", "label": "三张套图"},
                ],
            },
        ]
    }
    out = strip_ask_preselect(raw, SID)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob and "defaults" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])


async def test_single_hero_quote_always_confirms_under_the_line():
    async def _pricer(_model: str, _params: dict):
        return 0.04

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/edit", 0.04)]

    q = await pq.build_quote(
        [{
            "tool": "generate_image",
            "arguments": {
                "prompt": "16:9 living-room hero, oak brass warm gold dusk, river and skyline in the windows",
                "count": 1,
                "skill": SID,
                "ratio": "16:9",
            },
        }],
        "zh",
        threshold=100.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert q is not None and q.ask is True
    assert len(q.lines) == 1
    assert q.total == 0.04
