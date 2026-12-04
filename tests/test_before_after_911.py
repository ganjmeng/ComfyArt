"""#1091 (#911 #21): before-after — Lovart-aligned dynamic 2K agent_plan + serial anchor chain."""
from __future__ import annotations

import json
from pathlib import Path

from ComfyArt.bot import skill_output as so

ROOT = Path(__file__).resolve().parents[1]
SKILLS_TS = ROOT / "src/skills.ts"
AUTO_MODELS = ROOT / "api/auto_models.json"


def _entry() -> str:
    src = SKILLS_TS.read_text(encoding="utf-8")
    start = src.index("{ id: 'before-after',")
    end = src.index("\n  { id: ", start + 1)
    return src[start:end]


def test_before_after_output_contract_is_dynamic_2k_agent_plan():
    assert "before-after" not in so.TYPE_OUTPUTS_982
    row = so.OUTPUTS["before-after"]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1152, "16:9", 1)
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ratio_pixels"] == so.AGENT_PLAN_RATIO_PIXELS
    assert "before-after" in row["names"]
    assert "Before / After Visuals" in row["names"]
    assert "前后对比视觉" in row["names"]
    ts = SKILLS_TS.read_text(encoding="utf-8")
    assert "'before-after': { width: 2048, height: 1152, ratio: '16:9', images: 1, agent_plan: true, no_placeholder_quote: true, ratio_pixels: AGENT_PLAN_RATIO_PIXELS }" in ts


def test_before_after_run_hint_and_apply_generate():
    hint = so.run_hint("before-after", user_text="帮我做一张书桌翻新前后对比图")
    assert "before-after" in hint
    assert "no template selected" in hint
    assert "exactly once" not in hint
    assert "width=1920" not in hint and "1920x1080" not in hint
    # no_placeholder_quote: a ratio-less call does not write the row placeholder
    bare = so.apply_generate({"skill": "before-after", "prompt": "comparison"})
    assert bare["skill"] == "before-after" and bare["count"] == 1
    assert "width" not in bare and "height" not in bare
    out = so.apply_generate({"skill": "before-after", "prompt": "final comparison", "count": 1, "ratio": "16:9"})
    assert (out["width"], out["height"], out["ratio"]) == (2048, 1152, "16:9")
    out_sq = so.apply_generate({"skill": "before-after", "prompt": "anchor plate", "count": 1, "ratio": "1:1"})
    assert (out_sq["width"], out_sq["height"], out_sq["ratio"]) == (2048, 2048, "1:1")


def test_before_after_ts_contract_plaza_and_serial_chain():
    entry = _entry()
    assert "plazaComposerDefault: true" in entry
    assert "inputs: REF_CARD_INPUTS_687" in entry
    assert "presets:" not in entry
    assert "P('beauty'" not in entry and "P('home'" not in entry and "P('fitness'" not in entry
    assert "NEARMISS_INPUTS" not in entry
    low = entry.lower()
    assert "ask_user" in low
    assert "zero preselected" in low or "zero pre-selection" in low
    assert "quote_plan" in low
    assert "refs" in low and "ref_modes" in low
    assert "shape id" in low
    assert "serial" in low or "anchor" in low
    assert "path: one generate_image, then wait_generation, then done" not in low
    assert "count is 1" not in low
    assert "head-and-shoulders" not in low
    assert "surrounding skin tone" not in low
    assert '"before"' not in low or "do not force english capitals" in low
    assert "before after visuals" in low or "before/after" in low


def test_before_after_no_hardcoded_fixtures_or_competitors():
    entry = _entry()
    low = entry.lower()
    for forbidden in (
        "lovart", "gpt image", "sunburst", "seedream", "gemini", "seedance",
        "nano banana", "nano-banana", "uploaded file", "qwen-image", "flux",
    ):
        assert forbidden not in low, f"forbidden string {forbidden!r} in before-after"


def test_before_after_locales_and_auto_models_intact():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.beforeAfter"] == "前后对比视觉"
    assert en["skills.beforeAfter"] == "Before / After Visuals"
    assert AUTO_MODELS.exists()
    # auto_models.json must remain byte-identical for this change
    assert "before-after" not in AUTO_MODELS.read_text(encoding="utf-8")
