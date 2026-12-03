"""#1068 rednote-cover-maker contract tests (Refs #911, #986)."""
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
SID = "rednote-cover-maker"


def _skill_entry() -> str:
    text = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(rf"\{{\s*id:\s*'{SID}'.*?inputs:\s*\w+\s*\}},", text, re.S)
    assert m, f"{SID} entry not found in src/skills.ts"
    return m.group(0)


def test_rednote_titles_aligned_across_locales_and_skills_748():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    s748 = json.loads((ROOT / "src/data/skills-748.json").read_text(encoding="utf-8"))
    assert zh["skills.socialMediaSet"] == "小红书封面制作器"
    assert en["skills.socialMediaSet"] == "RedNote Cover Maker"
    assert s748["skills"][SID]["title"]["zh"] == zh["skills.socialMediaSet"]
    assert s748["skills"][SID]["title"]["en"] == en["skills.socialMediaSet"]
    assert en["skills.desc.rednote-cover-maker"] == "Built for clicks, saves, and follows"
    copy = json.loads((ROOT / "src/data/copy-748.json").read_text(encoding="utf-8"))
    assert copy[SID]["description"]["en"] == "Built for clicks, saves, and follows"


def test_rednote_instructions_forbid_inventing_unprovided_amounts():
    entry = _skill_entry()
    m = re.search(r"instructions: '((?:\\.|[^'\\])*)'", entry)
    assert m, "rednote-cover-maker instructions string did not parse"
    instr = m.group(1).replace("\\n", "\n")
    assert "Never invent specific prices, costs, or numbers the user did not provide" in instr
    assert "成本不到5块" in instr


def test_rednote_plaza_composer_default_and_two_turn_gates():
    entry = _skill_entry()
    assert "plazaComposerDefault: true" in entry
    assert entry.index("plazaComposerDefault: true") < entry.index("inputs:")
    assert "uploaded file" not in entry.lower()
    assert "ask_user" in entry
    assert "quote_plan" in entry
    assert "ref_modes content" in entry


def test_rednote_agent_plan_backend_and_no_model_pin():
    assert SID not in TYPE_OUTPUTS_982
    row = OUTPUTS[SID]
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["ratio_pixels"] is AGENT_PLAN_RATIO_PIXELS
    assert row["ratio_pixels"]["3:4"] == (1536, 2048)
    assert SID in USER_RATIOS
    assert SID not in (ROOT / "api/auto_models.json").read_text(encoding="utf-8")


def test_rednote_run_hint_and_apply_generate_3_4():
    hint = run_hint(SID, "帮我设计小红书咸奶油冰拿铁高点击封面图")
    assert "agent" in hint.lower() or "ratio" in hint.lower()
    assert "feed 1:1" not in hint.lower()
    assert "story 9:16" not in hint.lower()

    g34 = apply_generate({"prompt": "iced latte cover", "ratio": "3:4"}, SID)
    assert (g34["width"], g34["height"], g34["ratio"]) == (1536, 2048, "3:4")
