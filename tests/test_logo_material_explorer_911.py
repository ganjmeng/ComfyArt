"""#1052 (#911 #4 logo-material-explorer) offline unit tests ($0):
1. Entry & naming alignment (plazaComposerDefault: true; zh "标志材质探索器"; alias "徽标材质探索器").
2. Removal of hardcoded 4x1254 lock / fixed 4-material list; switched to agent_plan + no_placeholder_quote + always_confirm.
3. General C4D 2-stage workflow instructions (no hardcoded questions/options/counts/1254px/wordlists/uploaded file).
4. Offline quote_plan & apply_generate with Stage 1 (logo ref, 16:9) and Stage 2 (logo + white-model refs, 1:1).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT.parent) not in sys.path:
    sys.path.insert(0, str(ROOT.parent))

from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    agent_visible_output,
    apply_generate,
    resolve,
    run_hint,
)

SKILLS_TS = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
ZH_JSON = json.loads((ROOT / "src" / "locales" / "zh.json").read_text(encoding="utf-8"))
EN_JSON = json.loads((ROOT / "src" / "locales" / "en.json").read_text(encoding="utf-8"))
SID = "logo-material-explorer"


def _skill_block(sid: str) -> str:
    marker = f"{{ id: '{sid}'"
    start = SKILLS_TS.index(marker)
    end = SKILLS_TS.index("},", start) + 2
    return SKILLS_TS[start:end]


def test_entry_naming_and_no_forbidden_substrings():
    assert ZH_JSON["skills.logoMaterialExplorer"] == "标志材质探索器"
    assert EN_JSON["skills.logoMaterialExplorer"] == "Logo Material Explorer"
    assert resolve("标志材质探索器") == SID
    assert resolve("徽标材质探索器") == SID
    assert resolve("Logo Material Explorer") == SID
    assert resolve(SID) == SID

    block = _skill_block(SID)
    assert "plazaComposerDefault: true" in block
    assert "uploaded file" not in SKILLS_TS.lower()
    assert "1254" not in block
    assert "four default studies" not in block.lower()
    assert "flare/edit" not in block.lower()
    assert "ask_user" in block
    assert "quote_plan" in block
    assert "generate_image" in block
    assert "white-model" in block


def test_output_contract_and_agent_visible_output():
    row = OUTPUTS[SID]
    assert row["agent_plan"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ratio_pixels"] == AGENT_PLAN_RATIO_PIXELS
    assert "materials" not in row
    assert "lock" not in row

    vis = agent_visible_output(row, "")
    assert vis is not None
    for k in ("width", "height", "ratio", "images", "presets"):
        assert k not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)

    hint = run_hint("标志材质探索器")
    assert "skill='logo-material-explorer'" in hint
    assert "count=1" in hint
    assert "1254" not in hint
    assert "exactly 4 separate images" not in hint
    assert "brushed metal" not in hint
    assert "16:9" in hint and "1:1" in hint


def test_apply_generate_ratios_refs_and_no_placeholder_quote():
    # Stage 1: neutral white-model form check (16:9, original logo ref)
    s1 = apply_generate(
        {"skill": SID, "prompt": "neutral matte-white 3D logo form study", "ratio": "16:9", "refs": ["shape:logo1"]},
        SID,
    )
    assert (s1["width"], s1["height"], s1["ratio"], s1["count"]) == (2048, 1152, "16:9", 1)
    assert s1["refs"] == ["shape:logo1"]
    assert s1["size_lock"] is True

    # Stage 2: final material render (1:1, original logo + confirmed white-model refs)
    s2 = apply_generate(
        {
            "skill": SID,
            "prompt": "anodized brushed titanium 3D logo study",
            "ratio": "1:1",
            "refs": ["shape:logo1", "shape:wm1"],
        },
        SID,
    )
    assert (s2["width"], s2["height"], s2["ratio"], s2["count"]) == (2048, 2048, "1:1", 1)
    assert s2["refs"] == ["shape:logo1", "shape:wm1"]
    assert s2["size_lock"] is True

    # Missing ratio must not materialize placeholder 2048x2048 or size_lock
    bare = apply_generate({"skill": SID, "prompt": "logo study", "refs": ["shape:logo1"]}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare


async def test_offline_quote_plan_two_stages():
    async def _pricer(_model: str, _params: dict):
        return 0.11

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/edit", 0.11)]

    s1_quote = await pq.build_quote(
        [{"tool": "generate_image", "arguments": {"prompt": "white model study", "count": 1, "refs": ["shape:logo1"], "skill": SID, "ratio": "16:9"}}],
        "zh",
        threshold=0.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert s1_quote is not None and s1_quote.ask is True
    assert len(s1_quote.lines) == 1
    assert s1_quote.total == 0.11

    s2_quote = await pq.build_quote(
        [{"tool": "generate_image", "arguments": {"prompt": "final material render", "count": 1, "refs": ["shape:logo1", "shape:wm1"], "skill": SID, "ratio": "1:1"}}],
        "zh",
        threshold=0.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert s2_quote is not None and s2_quote.ask is True
    assert len(s2_quote.lines) == 1
    assert s2_quote.total == 0.11
