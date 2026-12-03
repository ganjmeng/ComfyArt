"""#1073 (#911 #13): Marketing Campaign Generator — 4-place name parity, plaza composer default,
three-stage no-preselect workflow, and generic agent_plan output contract. $0 offline."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.bot import skill_output as so

ROOT = Path(__file__).resolve().parents[1]
SID = "marketing-campaign-generator"


def _skill_block() -> str:
    src = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(
        r"\{\s*id:\s*'marketing-campaign-generator',.*?inputs:\s*REF_CARD_INPUTS_687\s*\},",
        src,
        re.S,
    )
    assert m, "marketing-campaign-generator block not found in src/skills.ts"
    return m.group(0)


def test_four_place_name_and_desc_parity():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    s748 = json.loads((ROOT / "src/data/skills-748.json").read_text(encoding="utf-8"))
    assert zh["skills.marketingCampaignGenerator"] == "营销活动生成器"
    assert en["skills.marketingCampaignGenerator"] == "Marketing Campaign Generator"
    assert en["skills.desc.marketing-campaign-generator"] == "Create platform-native campaigns. Go beyond Instagram."
    assert s748["skills"][SID]["title"]["zh"] == "营销活动生成器"
    assert s748["skills"][SID]["title"]["en"] == "Marketing Campaign Generator"
    names = so.OUTPUTS[SID]["names"]
    assert "营销活动生成器" in names and "Marketing Campaign Generator" in names


def test_plaza_composer_default_and_frontend_output_sync():
    blk = _skill_block()
    assert "plazaComposerDefault: true" in blk
    assert blk.index("plazaComposerDefault: true") < blk.index("inputs: REF_CARD_INPUTS_687")

    src = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(r"'marketing-campaign-generator':\s*\{[^\n]+\}", src)
    assert m, "SKILL_OUTPUT entry missing in src/skills.ts"
    line = m.group(0)
    assert "agent_plan: true" in line
    assert "no_placeholder_quote: true" in line
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in line
    assert "provisional:" not in line
    assert "calls:" not in line


def test_instructions_three_stage_no_preselect_and_clean():
    blk = _skill_block()
    low = blk.lower()
    for step in ("1)", "2)", "3)", "4)", "5)"):
        assert step in blk, f"missing numbered step {step}"
    assert "ask_user" in blk
    assert "no pre-selected default" in low
    assert "product truth anchor" in low
    assert "direction boards" in low
    assert "quote_plan" in blk
    for forbidden in ("uploaded file", "lovart", "gpt image", "sunburst", "gemini", "seedance", "nano banana"):
        assert forbidden not in low, f"forbidden token found: {forbidden}"


def test_backend_agent_plan_contract_and_no_model_pin():
    assert SID in so.OUTPUTS
    assert SID not in so.TYPE_OUTPUTS_982
    assert SID not in so.PROVISIONAL_982
    assert SID not in so.CALL_PLAN_SKILLS
    spec = so.OUTPUTS[SID]
    assert spec["agent_plan"] is True
    assert spec["no_template_default"] is True
    assert spec["no_placeholder_quote"] is True
    assert spec["always_confirm"] is True
    assert spec["ratio_pixels"] is so.AGENT_PLAN_RATIO_PIXELS

    hint = so.run_hint(SID, "[Skill: 营销活动生成器]")
    assert "agent_plan" in hint or "ask_user" in hint or "quote_plan" in hint

    bare = so.apply_generate({"prompt": "test"}, SID)
    assert "width" not in bare and "height" not in bare

    explicit = so.apply_generate({"prompt": "test", "ratio": "16:9"}, SID)
    assert explicit["width"] == 2048 and explicit["height"] == 1152

    auto_models = (ROOT / "api/auto_models.json").read_text(encoding="utf-8")
    assert SID not in auto_models
def test_turn1_ask_card_enforces_allow_other_and_no_preselect():
    """#1074 QA P0: every question on marketing-campaign-generator ask_user cards gets allow_other=True."""
    import json
    from ComfyArt.api import bot_asks

    assert so.OUTPUTS[SID]["ask_allow_other"] is True
    raw = {
        "questions": [
            {
                "id": "platform",
                "prompt": "主发平台是什么？",
                "allow_other": False,
                "defaults": ["xhs"],
                "options": [
                    {"id": "xhs", "label": "小红书为主（推荐）"},
                    {"id": "douyin", "label": "抖音为主"},
                ],
            },
            {
                "id": "anchor",
                "prompt": "是否有产品实拍图？",
                "allow_other": False,
                "options": [
                    {"id": "gen", "label": "先立产品锚点"},
                    {"id": "upload", "label": "上传实拍图"},
                ],
            },
            {
                "id": "subject",
                "prompt": "主体表现方式？",
                "options": [
                    {"id": "single", "label": "单一主角 (Recommended)"},
                    {"id": "scene", "label": "多场景"},
                ],
            },
        ]
    }
    out = so.strip_ask_preselect(raw, SID)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob and "defaults" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])
