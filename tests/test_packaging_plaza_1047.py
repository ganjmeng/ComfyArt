"""#1047 packaging-design-director plaza default path.

The skill is a brief plus constraints through the shared tools, like brand
(#1027 / #1019). These tests fail on main 81eae891, where the default path
is still the #979 eco template (1536×2048, 3:4, 1 image) and the display
name is the collection-card title.

They do not pin question stems, option lists, question counts, step counts,
16:9, 3 direction boards, or 11-25 observed stages. Collection templates stay
for the collection entry. No WaveSpeed or LLM call.
"""
from __future__ import annotations

import json
import os
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

from ComfyArt.bot.skill_output import (
    OUTPUTS, accepted_image_counts, apply_generate, is_single, plan_for, run_hint,
)

ROOT = Path(__file__).resolve().parents[1]
SKILL = "packaging-design-director"
needs_node = pytest.mark.skipif(
    not (ROOT / "node_modules" / ".bin" / "rolldown").exists(),
    reason="needs node + node_modules",
)


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=2)
def js_report(lang: str = "en") -> dict:
    out = Path(os.environ.get("TMPDIR", "/tmp")) / f"packaging1047-{lang}-{os.getpid()}.mjs"
    subprocess.run(
        [str(ROOT / "node_modules/.bin/rolldown"), "-c", "tests/js/preset978/rolldown.config.mjs"],
        cwd=ROOT, check=True, capture_output=True,
        env={**os.environ, "OUT": str(out), "ENTRY": "../packaging1047/main.ts", "PRESET_LANG": lang},
    )
    return json.loads(subprocess.run(["node", str(out)], check=True, capture_output=True,
                                    text=True, timeout=60).stdout)


# --- name and subtitle ---------------------------------------------------------------------------

def test_plaza_name_and_subtitle_follow_packaging_design_not_the_collection_card():
    zh, en = _json(ROOT / "src/locales/zh.json"), _json(ROOT / "src/locales/en.json")
    assert zh["skills.packagingDesign"] == "包装设计"
    assert en["skills.packagingDesign"] == "Packaging Design"
    assert zh["skills.desc.packaging-design-director"] == "从概念到生产"
    assert en["skills.desc.packaging-design-director"] == "From concept to production"
    raw = _json(ROOT / "src/data/skills-748.json")["skills"][SKILL]
    assert raw["title"] == {"zh": "包装设计", "en": "Packaging Design"}
    copy = _json(ROOT / "src/data/copy-748.json")[SKILL]["description"]
    assert copy == {"zh": "从概念到生产", "en": "From concept to production"}
    names = OUTPUTS[SKILL]["names"]
    assert "包装设计" in names and "Packaging Design" in names
    # Old collection-card titles remain aliases so an existing chip still resolves.
    assert "品牌包装设计系统" in names and "Brand Packaging Design System" in names


@needs_node
def test_builtin_skill_carries_plaza_name_and_composer_default():
    # The harness i18n stub defaults to en (same as output979). zh/en copy is pinned above.
    got = js_report("en")
    assert got["name"] == "Packaging Design"
    assert got["description"] == "From concept to production"
    assert got["plazaComposerDefault"] is True
    assert got["output"]["agent_plan"] is True
    assert got["output"]["no_placeholder_quote"] is True
    assert got["output"]["ratio_pixels"]["16:9"] == [2048, 1152]


# --- composer / dialog: chip + brief, image not required, no five-template or generic form --------

@needs_node
def test_plaza_try_without_a_template_does_not_open_the_generic_dialog():
    """lovart 02/03: Try this skill → empty project, composer chip + brief. No SkillRunDialog,
    no five templates, no required 包装需求 maxLength 500. Collection template still opens it."""
    got = js_report("en")
    assert got["hasDialogNoPreset"] is False
    assert got["hasDialogNull"] is False
    assert got["hasDialogEmpty"] is False
    assert got["hasDialogEco"] is True
    assert got["defaultInputs"] is None
    # Brand plaza Try still opens its dialog (#1027). Packaging does not copy that.
    assert got["brandHasDialogNoPreset"] is True
    assert got["brandHasDialogGeometric"] is True
    skills = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    assert "PACKAGING_DEFAULT_INPUTS" not in skills
    assert "包装需求" not in skills
    home = (ROOT / "src/home/Home.tsx").read_text(encoding="utf-8")
    assert "if (hasSkillDialog(s, preset)) { setRunning({ id: s.id, preset }); return }" in home
    skills_page = (ROOT / "src/home/Skills.tsx").read_text(encoding="utf-8")
    assert "const tryCard = (s: Skill) => (hasSkillDialog(s) ? setRunning({ id: s.id, preset: null }) : startDirect(s))" in skills_page


@needs_node
def test_collection_templates_and_form_still_exist_for_the_collection_entry():
    got = js_report("en")
    assert got["presetIds"] == ["eco", "gold", "playful", "panels", "shelf"]
    eco = got["ecoInputs"]
    assert [f["key"] for f in eco] == ["product_info", "subject_image", "visual_direction"]
    info, images, direction = eco
    assert info["required"] is True and info["maxLength"] == 200
    assert images["required"] is False and images["maxCount"] == 9
    assert direction["required"] is False
    # #979 collection plans are unchanged.
    presets = OUTPUTS[SKILL]["presets"]
    assert (presets["eco"]["width"], presets["eco"]["height"], presets["eco"]["ratio"],
            presets["eco"]["images"]) == (1536, 2048, "3:4", 1)
    assert presets["gold"]["images"] == 3 and presets["playful"]["images"] == 4
    assert plan_for(SKILL, "eco")["preset"] == "eco"
    assert is_single(SKILL, "eco") is True
    assert is_single(SKILL, "gold") is False


# --- default delivery is agent_plan, not the #979 table ------------------------------------------

def test_default_path_uses_agent_plan_and_does_not_emit_hardcoded_979_counts():
    row = OUTPUTS[SKILL]
    assert row["agent_plan"] is True and row["no_template_default"] is True
    assert accepted_image_counts(SKILL, "") is None
    assert plan_for(SKILL, "")["preset"] == ""
    assert is_single(SKILL) is False
    hint = run_hint(SKILL, "栖木咖啡做包装", preset_id="")
    assert "no template selected" in hint and "quote_plan" in hint
    for banned in ("template=eco", "1536x2048", "2048x1152", "exactly 1", "exactly 3",
                   "stage 1", "skill default template"):
        assert banned not in hint, banned
    for ratio in row["ratio_pixels"]:
        assert ratio in hint
    # A call that names a ratio takes that canvas; it does not fall back to eco 3:4.
    out = apply_generate({"skill": SKILL, "prompt": "front of pack", "ratio": "16:9"}, user_text="做一个包装")
    assert (out["width"], out["height"], out["ratio"], out["count"]) == (2048, 1152, "16:9", 1)
    assert not out.get("preset")
    # User-stated pixels still pin the exact-size model; a ratio-only call does not.
    explicit = apply_generate(
        {"skill": SKILL, "prompt": "front of pack", "ratio": "16:9"},
        user_text="按 2048x1152 像素出包装正面",
    )
    assert explicit["exact_size_pin"] is True
    assert (explicit["width"], explicit["height"]) == (2048, 1152)
    ratio_only = apply_generate(
        {"skill": SKILL, "prompt": "front of pack", "ratio": "16:9"},
        user_text="做一张包装正面",
    )
    assert "exact_size_pin" not in ratio_only
    # Placeholder row 2048×2048 / 1:1 / images 1 must not appear on a default-path quote.
    bare = apply_generate({"skill": SKILL, "prompt": "front of pack"}, user_text="栖木咖啡做包装")
    assert "width" not in bare and "height" not in bare
    assert "ratio" not in bare
    assert not bare.get("preset")
    copied = apply_generate(
        {"skill": SKILL, "prompt": "front of pack", "width": 2048, "height": 2048},
        user_text="栖木咖啡做包装",
    )
    assert "width" not in copied and "height" not in copied
    assert copied.get("ratio") != "1:1"
    other = apply_generate(
        {"skill": SKILL, "prompt": "front of pack", "width": 1536, "height": 2048, "ratio": "3:4"},
        user_text="栖木咖啡做包装",
    )
    assert (other["width"], other["height"], other["ratio"]) == (1536, 2048, "3:4")
    eco = apply_generate({"skill": SKILL, "prompt": "front of pack", "preset": "eco"}, user_text="x")
    assert (eco["width"], eco["height"], eco["ratio"]) == (1536, 2048, "3:4")
    # Brand plaza is unchanged: it still fills from its own row when no ratio is named.
    brand = apply_generate(
        {"skill": "brand-identity-director", "prompt": "mark"},
        user_text="品牌",
    )
    assert "width" in brand and "height" in brand
    assert brand.get("no_placeholder_quote") is not True
    assert not (OUTPUTS["brand-identity-director"].get("no_placeholder_quote"))


# --- agent asks from the brief rather than generating from a template ----------------------------

def test_default_path_instructions_ask_from_the_brief_and_do_not_hardcode_a_template_chain():
    skills = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    start = skills.index("{ id: 'packaging-design-director'")
    end = skills.index("inputs: REF_CARD_INPUTS_687 },", start)
    entry = skills[start:end]
    assert "DEFAULT PATH (no template)" in entry
    assert "TEMPLATE PATH" in entry
    # #1048 product: do not prescribe ask-before-image, option rows, free-text row, or preselect.
    assert "ask_user" in entry
    assert "Before any image, ask_user" not in entry
    assert "keep a free-text row" not in entry
    assert "do not preselect" not in entry
    assert "Write the questions and options for this brief" not in entry
    assert "quote_plan" in entry
    assert "plazaComposerDefault: true" in entry
    assert "PACKAGING_DEFAULT_INPUTS" not in skills
    assert "defaultInputs" not in entry
    for banned in (
        "Apply the selected packaging style focus",
        "eco, foil, playful, panels, shelf",
        "1 of 3",
        "direction boards",
        "16:9",
        "invented font",
        "lock word",
        "思源黑体",
    ):
        assert banned not in entry, banned
    # Shared tools only: no packaging director module, no skill-name branch in shared code.
    assert not (ROOT / "api" / "packaging_design.py").exists()
    assert not (ROOT / "api" / "packaging_director.py").exists()
    for rel in ("api/bot.py", "api/bot_asks.py", "api/bot_turns.py", "api/mcp_tools/bot_tools.py",
                "api/mcp_tools/canvas.py", "bot/agent_loop.py", "bot/plan_quote.py", "bot/skill_output.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert 'sid == "packaging-design-director"' not in text, rel
        assert "packaging_director" not in text, rel
