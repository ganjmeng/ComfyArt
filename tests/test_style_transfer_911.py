"""#1075 (#911 #14 style-transfer) offline unit tests ($0):
1. Entry, four-place naming & subtitle alignment (plazaComposerDefault: true; no forced dual-required-image form; no 3-preset lock).
2. General production three-branch instructions (no-ref 0-cost ask_user; single style-ref + clear new subject direct quote_plan with source-content stripping; dual content+style ref identity lock; structured post-delivery recap; zero hardcoded questions/options/models/banned strings).
3. Plaza default path uses agent_plan + no_template_default + no_placeholder_quote + always_confirm while keeping reference orientation inheritance via FOLLOW_REF_SIZES and explicit user ratio override via USER_RATIOS.
4. Offline apply_generate + build_quote (single-ref 3:4 inheritance, explicit ratio override, dual-ref pass-through, bare placeholder suppression).
"""
from __future__ import annotations

import io
import json
from pathlib import Path

from PIL import Image

from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    FOLLOW_REF_SIZES,
    OUTPUTS,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    accepted_image_counts,
    agent_visible_output,
    apply_generate,
    resolve,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SKILLS_TS = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
ZH_JSON = json.loads((ROOT / "src" / "locales" / "zh.json").read_text(encoding="utf-8"))
EN_JSON = json.loads((ROOT / "src" / "locales" / "en.json").read_text(encoding="utf-8"))
SID = "style-transfer"


def _skill_block(sid: str) -> str:
    marker = f"{{ id: '{sid}'"
    start = SKILLS_TS.index(marker)
    end = SKILLS_TS.index("inputs:", start) + 320
    return SKILLS_TS[start:end]


def _png(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (40, 60, 120)).save(buf, format="PNG")
    return buf.getvalue()


def test_entry_naming_subtitle_and_instructions():
    assert ZH_JSON["skills.styleTransfer"] == "自适应风格迁移导演"
    assert EN_JSON["skills.styleTransfer"] == "Adaptive Style Transfer Director"
    assert EN_JSON["skills.desc.style-transfer"] == "Analyze, transfer, and control reference styles"
    assert ZH_JSON["skills.desc.style-transfer"] == "解析、迁移并可控运用参考图的视觉风格"
    for alias in (SID, "自适应风格迁移导演", "Adaptive Style Transfer Director"):
        assert resolve(alias) == SID

    block = _skill_block(SID)
    assert "plazaComposerDefault: true" in block
    assert block.index("plazaComposerDefault: true") < block.index("inputs:")
    assert "presets: []" in block
    assert "P('" not in block
    # Dual required image lock removed
    assert "'image', true" not in block
    # Guardrails: no banned strings or hardcoded presets/models
    assert "uploaded file" not in SKILLS_TS.lower()
    assert "lovart" not in block.lower()
    for token in ("ask_user", "quote_plan", "generate_image", "identity", "refs"):
        assert token in block


def test_plaza_default_contract_and_agent_visible_output():
    assert SID not in TYPE_OUTPUTS_982
    assert SID in FOLLOW_REF_SIZES
    assert SID in USER_RATIOS
    row = OUTPUTS[SID]
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ratio_pixels"] == AGENT_PLAN_RATIO_PIXELS
    assert accepted_image_counts(SID) is None

    vis = agent_visible_output(row, "")
    assert vis is not None
    for k in ("width", "height", "ratio", "images", "presets"):
        assert k not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)

    hint = run_hint("Adaptive Style Transfer Director")
    assert "skill='style-transfer'" in hint
    assert "count=1" in hint
    assert "16:9" in hint and "3:4" in hint


def test_apply_generate_ref_inheritance_override_and_no_placeholder():
    # Single style reference (864x1152 -> 3:4) inherits orientation/ratio
    ref_3_4 = _png(864, 1152)
    single = apply_generate(
        {"skill": SID, "prompt": "pour-over coffee pot in risograph style", "refs": ["shape:style1"]},
        SID,
        ref_image=ref_3_4,
    )
    assert (single["width"], single["height"], single["ratio"], single["count"]) == (1536, 2048, "3:4", 1)
    assert single["refs"] == ["shape:style1"]
    assert single["size_lock"] is True

    # Explicit user ratio overrides reference ratio
    override = apply_generate(
        {"skill": SID, "prompt": "pour-over coffee pot", "refs": ["shape:style1"]},
        SID,
        user_text="Use 16:9 widescreen",
        ref_image=ref_3_4,
    )
    assert (override["width"], override["height"], override["ratio"]) == (2048, 1152, "16:9")

    # Dual refs (content + style) preserved intact
    dual = apply_generate(
        {"skill": SID, "prompt": "transfer style onto content subject", "refs": ["shape:content1", "shape:style1"], "ratio": "4:3"},
        SID,
    )
    assert (dual["width"], dual["height"], dual["ratio"]) == (2048, 1536, "4:3")
    assert dual["refs"] == ["shape:content1", "shape:style1"]

    # Missing ratio & missing ref must not materialize placeholder 1024x1024 or size_lock
    bare = apply_generate({"skill": SID, "prompt": "style transfer"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare


async def test_offline_quote_plan():
    async def _pricer(_model: str, _params: dict):
        return 0.08

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/image-edit", 0.08)]

    q = await pq.build_quote(
        [{"tool": "generate_image", "arguments": {"prompt": "pour-over coffee pot in risograph style", "count": 1, "skill": SID, "ratio": "3:4", "refs": ["shape:style1"]}}],
        "zh",
        threshold=0.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert q is not None and q.ask is True
    assert len(q.lines) == 1
    assert q.total == 0.08
