"""Regression tests for #1070 (#911 #12): flash-cut-video alignment with lovart.ai."""

import json
import re
from pathlib import Path

from ComfyArt.bot.skill_output import (
    OUTPUTS,
    TYPE_OUTPUTS_982,
    VIDEO_SKILLS,
    accepted_image_counts,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "flash-cut-video"


def _skill_entry() -> str:
    text = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
    m = re.search(r"\{\s*id:\s*'flash-cut-video'.*?inputs:[^\n]+\},", text, re.S)
    assert m, "flash-cut-video entry not found in src/skills.ts"
    return m.group(0)


def test_flash_cut_plaza_default_and_four_place_title_parity():
    entry = _skill_entry()
    assert "plazaComposerDefault: true," in entry
    assert entry.index("plazaComposerDefault: true,") < entry.index("inputs:")

    zh = json.loads((ROOT / "src" / "locales" / "zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src" / "locales" / "en.json").read_text(encoding="utf-8"))
    assert zh["skills.flashCutVideo"] == "截图闪剪视频"
    assert en["skills.flashCutVideo"] == "Screenshot → Flash-Cut Video"

    names = OUTPUTS[SID]["names"]
    assert "截图闪剪视频" in names
    assert "Screenshot → Flash-Cut Video" in names


def test_flash_cut_instructions_cover_step0_stage1_pick_stage2_and_no_hardcoding():
    entry = _skill_entry()
    m = re.search(r"instructions:\s*'((?:\\'|[^'])*)'", entry)
    assert m, "instructions not found"
    instr = m.group(1).replace("\\'", "'").replace("\\n", "\n")
    low = instr.lower()

    # STEP 0 strict 16:9 single-frame 0-cost gate
    assert "step 0" in low and "16:9" in low
    assert "without calling quote_plan" in low
    assert "never silently crop" in low

    # Stage 1 4 experimental stills + mandatory user pick gate (no default) + Stage 2 confirmation
    assert "stage 1" in low and "4 separate 16:9" in low
    assert "ask_user" in low and "no pre-selected default" in low
    assert "stage 2" in low and "quote_plan" in low
    assert "not an app/ui mockup" in low

    # Forbidden strings and zero hardcoded model names / fixed style lists
    for forbidden in (
        "uploaded file",
        "lovart",
        "gpt image",
        "gemini",
        "seedance",
        "nano banana",
        "receipt/xerox",
        "solarized",
        "lidar",
    ):
        assert forbidden not in low, f"forbidden string found: {forbidden}"


def test_flash_cut_backend_agent_plan_contract_and_zero_model_pin():
    assert SID not in TYPE_OUTPUTS_982
    assert SID in VIDEO_SKILLS
    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1152, "16:9", 1)
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["media"] == "video"
    assert accepted_image_counts(SID) is None

    # Explicit 16:9 maps to 2048x1152; bare call carries no placeholder pixels.
    sized = apply_generate({"skill": SID, "prompt": "experimental still", "ratio": "16:9", "refs": ["shape:frame"]}, SID)
    assert (sized["width"], sized["height"], sized["ratio"]) == (2048, 1152, "16:9")
    assert sized["refs"] == ["shape:frame"]
    bare = apply_generate({"skill": SID, "prompt": "experimental still", "refs": ["shape:frame"]}, SID)
    assert "width" not in bare and "height" not in bare

    # Generic agent_plan hint (not legacy single-video hint).
    hint = run_hint("Screenshot → Flash-Cut Video")
    assert "no template selected" in hint
    assert "quote_plan" in hint
    assert "16:9" in hint

    # Zero per-skill model pin in api/auto_models.json.
    auto_models = (ROOT / "api" / "auto_models.json").read_text(encoding="utf-8")
    assert SID not in auto_models

    # Frontend SKILL_OUTPUT['flash-cut-video'] stays synced with backend agent_plan contract.
    skills_ts = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
    m_out = re.search(r"'flash-cut-video':\s*\{[^\n]+\}", skills_ts)
    assert m_out, "SKILL_OUTPUT['flash-cut-video'] not found"
    row_ts = m_out.group(0)
    assert "agent_plan: true" in row_ts
    assert "no_placeholder_quote: true" in row_ts
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in row_ts
