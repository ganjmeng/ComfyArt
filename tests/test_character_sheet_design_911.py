"""#1054 (#911 #5 character-sheet-design) offline unit tests ($0):
1. Entry & naming alignment (plazaComposerDefault: true; en "Character Sheet Design"; zh "角色设定表"; legacy aliases).
2. Plaza default path uses agent_plan + no_template_default + no_placeholder_quote + always_confirm (no 1024x1024 / template lock).
3. General production character-sheet instructions (no hardcoded questions/options/counts/pixels/wordlists/uploaded file).
4. Offline apply_generate + build_quote (text-to-image master sheet 16:9 and ref-anchored follow-up extension).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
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

SKILLS_TS = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
ZH_JSON = json.loads((ROOT / "src" / "locales" / "zh.json").read_text(encoding="utf-8"))
EN_JSON = json.loads((ROOT / "src" / "locales" / "en.json").read_text(encoding="utf-8"))
SID = "character-sheet-design"


def _skill_block(sid: str) -> str:
    marker = f"{{ id: '{sid}'"
    start = SKILLS_TS.index(marker)
    end = SKILLS_TS.index("inputs:", start) + 80
    return SKILLS_TS[start:end]


def test_entry_naming_and_instructions():
    assert ZH_JSON["skills.characterSheet"] == "角色设定表"
    assert EN_JSON["skills.characterSheet"] == "Character Sheet Design"
    for alias in (SID, "角色设定表", "Character Sheet Design", "Character Sheet", "真人角色设定与参考板"):
        assert resolve(alias) == SID

    block = _skill_block(SID)
    assert "plazaComposerDefault: true" in block
    assert "uploaded file" not in SKILLS_TS.lower()
    assert "1024×1024" not in block
    assert "ask_user" in block
    assert "quote_plan" in block
    assert "generate_image" in block
    assert "pure-white" in block


def test_plaza_default_contract_and_agent_visible_output():
    row = OUTPUTS[SID]
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ratio_pixels"] == AGENT_PLAN_RATIO_PIXELS
    assert accepted_image_counts(SID) is None

    # Plaza default (no preset): hides placeholder pixels & collection presets
    vis = agent_visible_output(row, "")
    assert vis is not None
    for k in ("width", "height", "ratio", "images", "presets"):
        assert k not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)

    # Plaza default hint uses generic _agent_plan_hint (no hardcoded template/1024)
    hint = run_hint("Character Sheet Design")
    assert "skill='character-sheet-design'" in hint
    assert "count=1" in hint
    assert "16:9" in hint and "1:1" in hint
    assert "1024" not in hint
    assert "turnaround" not in hint.lower()


def test_apply_generate_ratios_refs_and_no_placeholder_quote():
    # Master sheet: 16:9, no refs
    m = apply_generate(
        {"skill": SID, "prompt": "semi-realistic technical character sheet", "ratio": "16:9"},
        SID,
    )
    assert (m["width"], m["height"], m["ratio"], m["count"]) == (2048, 1152, "16:9", 1)
    assert m["size_lock"] is True

    # Follow-up variant sheet: anchored to master sheet ref
    ext = apply_generate(
        {"skill": SID, "prompt": "expression and pose extension sheet", "ratio": "16:9", "refs": ["shape:master1"]},
        SID,
    )
    assert (ext["width"], ext["height"], ext["ratio"], ext["count"]) == (2048, 1152, "16:9", 1)
    assert ext["refs"] == ["shape:master1"]
    assert ext["size_lock"] is True

    # Missing ratio must not materialize placeholder 2048x2048 or size_lock
    bare = apply_generate({"skill": SID, "prompt": "character sheet"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare


async def test_offline_quote_plan():
    async def _pricer(_model: str, _params: dict):
        return 0.09

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/text-to-image", 0.09)]

    q = await pq.build_quote(
        [{"tool": "generate_image", "arguments": {"prompt": "technical character sheet", "count": 1, "skill": SID, "ratio": "16:9"}}],
        "zh",
        threshold=0.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert q is not None and q.ask is True
    assert len(q.lines) == 1
    assert q.total == 0.09
