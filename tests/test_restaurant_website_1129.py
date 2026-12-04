"""#1129 (#911 #40 restaurant-website): plaza direct entry, staged zero-preselect ask_user,
and a single confirmed 16:9 hero anchor. $0 — no paid API calls."""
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
    strip_ask_preselect,
    apply_generate,
    resolve,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "restaurant-website"
SKILLS_TS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
ZH = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
EN = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))


def _entry() -> str:
    m = re.search(rf"\{{ id: '{SID}', name: t\('[^']+'\), instructions: [\s\S]*?inputs: [^\n]+\}},", SKILLS_TS)
    assert m, "restaurant-website skill entry missing"
    return m.group(0)


def _instructions() -> str:
    m = re.search(r"instructions:\s*'((?:\\'|[^'])*)'", _entry())
    assert m, "instructions missing"
    return m.group(1).replace("\\'", "'").replace("\\n", "\n")


def test_locales_cover_featured_and_hover_pins_stay():
    assert ZH["skills.restaurantWebsite"] == "餐厅网站创建器"
    assert EN["skills.restaurantWebsite"] == "Restaurant Website Builder"
    assert ZH["skills.desc.restaurant-website"] == "餐厅落地页：菜单/氛围/预订模块视觉"
    assert EN["skills.desc.restaurant-website"] == "Restaurant landing: menu, mood, reserve modules"
    e = _entry()
    assert "cover: cover643('restaurant-website')" in e
    assert "featured: [pinned('643/wash/restaurant-website/examples', '9ca6d4ee7eb6488bb2c430affa86cfae75613485', '07.webp')]" in e
    assert "video: pinned('805/reuse/restaurant-website', 'b2ec2a5c7aeb294257087216057de4bb4105d944', 'cover.mp4')" in e
    for alias in (SID, "餐厅网站创建器", "Restaurant Website Builder"):
        assert resolve(alias) == SID


def test_plaza_direct_entry_drops_presets_and_uses_reference_card_inputs():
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
    assert SID not in CALL_PLAN_SKILLS
    assert SID not in VIDEO_SKILLS
    assert USER_RATIOS[SID] == dict(TYPED_USER_RATIOS_994)
    assert USER_RATIOS[SID]["16:9"] == AGENT_PLAN_RATIO_PIXELS["16:9"]

    m = re.search(rf"'{SID}':\s*\{{([^}}]+)\}}", SKILLS_TS)
    assert m, "SKILL_OUTPUT restaurant-website missing"
    body = m.group(1)
    for needle in (
        "width: 2048", "height: 1152", "ratio: '16:9'", "images: 1",
        "media: 'image'", "agent_plan: true", "no_placeholder_quote: true",
        "ratio_pixels: AGENT_PLAN_RATIO_PIXELS",
    ):
        assert needle in body, needle
    assert "calls:" not in body and "provisional:" not in body

    vis = agent_visible_output(row, "")
    assert vis is not None
    for key in ("width", "height", "ratio", "images"):
        assert key not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)


def test_instructions_are_staged_zero_preselect_and_one_hero():
    instr = _instructions()
    low = instr.lower()
    assert low.startswith("you are a production restaurant website designer")
    assert "ask_user" in low
    assert "nothing is preselected" in low
    assert "allow_other true on every question" in low
    assert "zero quote and zero generation before that submit" in low
    assert "do not call quote_plan or generate_image" in low
    assert "restaurant concept" in low and "visual mood" in low
    assert "booking or location" in low and "seasonal menu and pricing" in low
    assert "single 16:9" in low and "count=1" in low
    assert "wait for explicit confirmation" in low
    assert "only that one 16:9 hero" in low
    assert "14-image" in low and "never generate video" in low
    assert "cohesive lighting and color temperature" in low
    assert "warm hospitality" in low and "restrained whitespace" in low
    assert "no gibberish" in low
    assert "ref_modes content" in low
    for banned in (
        "lovart", "uploaded file", "seedream", "nano-banana", "nano banana",
        "flux", "gpt-image", "gpt image", "taktflow", "mora atelier", "2048", "1152", "1024",
    ):
        assert banned not in low, banned


def test_apply_generate_quotes_one_16_9_and_skips_placeholder():
    explicit = apply_generate(
        {"skill": SID, "prompt": "SOLA Hearth hero", "ratio": "16:9", "count": 3},
        SID,
    )
    assert (explicit["width"], explicit["height"], explicit["ratio"], explicit["count"]) == (2048, 1152, "16:9", 1)
    assert explicit["size_lock"] is True
    assert explicit["skill"] == SID
    bare = apply_generate({"skill": SID, "prompt": "hero"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare
    hint = run_hint(SID)
    assert "skill='restaurant-website'" in hint
    assert "quote_plan" in hint
    assert "deliver exactly 3" not in hint
    assert "PROVISIONAL" not in hint
    assert "2048" not in hint and "1152" not in hint


def test_ask_allow_other_strips_preselect_on_every_question():
    raw = {
        "questions": [
            {
                "id": "mood",
                "prompt": "视觉氛围？",
                "allow_other": False,
                "defaults": ["amber"],
                "options": [
                    {"id": "amber", "label": "柴火夜色琥珀（推荐）"},
                    {"id": "day", "label": "白日海边"},
                ],
            },
            {
                "id": "scope",
                "prompt": "首屏要覆盖哪些版块？",
                "allow_other": False,
                "options": [
                    {"id": "hero", "label": "只要主视觉 (Recommended)"},
                    {"id": "menu", "label": "菜单也要"},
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
                "prompt": "SOLA Hearth 16:9 restaurant website hero",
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
