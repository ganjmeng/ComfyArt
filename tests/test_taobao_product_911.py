"""#1089 (#911 #20): taobao-product — Lovart-aligned dynamic 2K agent_plan + two-stage anchor & direction card."""
from __future__ import annotations

import json
from pathlib import Path

from ComfyArt.bot import skill_output as so

ROOT = Path(__file__).resolve().parents[1]
SKILLS_TS = ROOT / "src/skills.ts"
AUTO_MODELS = ROOT / "api/auto_models.json"


def _taobao_entry() -> str:
    src = SKILLS_TS.read_text(encoding="utf-8")
    start = src.index("{ id: 'taobao-product',")
    end = src.index("\n  { id: ", start + 1)
    return src[start:end]


def test_taobao_product_output_contract_is_dynamic_2k_agent_plan():
    assert "taobao-product" not in so.TYPE_OUTPUTS_982
    row = so.OUTPUTS["taobao-product"]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 2048, "1:1", 1)
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ratio_pixels"] == so.AGENT_PLAN_RATIO_PIXELS
    assert "taobao-product" in row["names"]
    assert "Taobao Product Visuals" in row["names"]


def test_taobao_product_run_hint_has_no_hardcoded_4_image_lock():
    hint = so.run_hint("taobao-product", user_text="帮我做一张1:1淘宝首图主视觉")
    assert "no template selected" in hint
    assert "taobao-product" in hint
    assert "exactly 4 separate 1:1 images" not in hint
    out = so.apply_generate({"skill": "taobao-product", "prompt": "studio anchor", "count": 1, "ratio": "1:1"})
    assert (out["width"], out["height"], out["ratio"]) == (2048, 2048, "1:1")
    out_v = so.apply_generate({"skill": "taobao-product", "prompt": "detail banner", "count": 1, "ratio": "3:4"})
    assert (out_v["width"], out_v["height"], out_v["ratio"]) == (1536, 2048, "3:4")


def test_taobao_product_ts_contract_and_presets_preserved():
    entry = _taobao_entry()
    assert "plazaComposerDefault: true" in entry
    assert "P('main'" in entry and "P('scene'" in entry and "P('detail'" in entry
    low = entry.lower()
    assert "ask_user" in low
    assert "preselect false" in low or "zero pre-selection" in low
    assert "quote_plan" in low
    assert "anchor" in low
    assert "refs" in low and "ref_modes" in low
    assert "direction" in low
    assert "deliver 4 separate 1:1 images" not in low


def test_taobao_product_no_hardcoded_fixtures_or_competitors():
    entry = _taobao_entry()
    low = entry.lower()
    for forbidden in ("lovart", "雾栖", "wuqi", "云朵", "小夜灯", "sunburst", "nano-banana", "qwen-image", "flux"):
        assert forbidden not in low, f"forbidden string {forbidden!r} in taobao-product"


def test_taobao_product_locales_and_auto_models_intact():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.taobaoProduct"] == "淘宝商品视觉"
    assert en["skills.taobaoProduct"] == "Taobao Product Visuals"
    assert AUTO_MODELS.exists()
