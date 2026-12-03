"""#1066 mobile-app-visual-design contract tests (Refs #911, #986)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parents[1]
SID = "mobile-app-visual-design"


def _skill_entry() -> str:
    text = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(rf"\{{\s*id:\s*'{SID}'.*?inputs:\s*\w+\s*\}},", text, re.S)
    assert m, f"{SID} entry not found in src/skills.ts"
    return m.group(0)


def test_mobile_app_titles_aligned_across_locales_and_skills_748():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    s748 = json.loads((ROOT / "src/data/skills-748.json").read_text(encoding="utf-8"))
    assert zh["skills.mobileAppVisualDesign"] == "移动应用视觉设计"
    assert en["skills.mobileAppVisualDesign"] == "Mobile APP Visual Design"
    assert s748["skills"][SID]["title"]["zh"] == zh["skills.mobileAppVisualDesign"]
    assert s748["skills"][SID]["title"]["en"] == en["skills.mobileAppVisualDesign"]
    assert en["skills.desc.mobile-app-visual-design"] == "Visual systems for iOS, Android, and more"


def test_mobile_app_plaza_composer_default_and_staged_instructions():
    entry = _skill_entry()
    assert "plazaComposerDefault: true" in entry
    assert entry.index("plazaComposerDefault: true") < entry.index("inputs:")
    assert "uploaded file" not in entry.lower()
    assert "ask_user" in entry
    assert "quote_plan" in entry
    assert "5-state" in entry
    assert "ref_modes content" in entry


def test_mobile_app_agent_plan_backend_and_no_model_pin():
    assert SID not in TYPE_OUTPUTS_982
    row = OUTPUTS[SID]
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["ratio_pixels"] is AGENT_PLAN_RATIO_PIXELS
    assert row["ratio_pixels"]["16:9"] == (2048, 1152)
    assert row["ratio_pixels"]["9:21"] == (880, 2048)
    assert SID in USER_RATIOS

    # Zero per-skill model pin in api/auto_models.json
    auto_models = (ROOT / "api/auto_models.json").read_text(encoding="utf-8")
    assert SID not in auto_models


def test_mobile_app_run_hint_and_apply_generate_ratios():
    hint = run_hint(SID, "设计一款面向年轻白领的极简记账与订阅管理 App")
    assert "agent" in hint.lower() or "ratio" in hint.lower()
    assert "home screen" not in hint.lower()
    assert "detail screen" not in hint.lower()

    g16 = apply_generate({"prompt": "direction board", "ratio": "16:9"}, SID)
    assert (g16["width"], g16["height"], g16["ratio"]) == (2048, 1152, "16:9")

    g921 = apply_generate({"prompt": "phone mockup", "ratio": "9:21"}, SID)
    assert (g921["width"], g921["height"], g921["ratio"]) == (880, 2048, "9:21")
