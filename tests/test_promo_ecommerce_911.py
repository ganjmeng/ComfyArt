"""#1086 (#911 #19): promo-ecommerce — Lovart-aligned dynamic agent_plan + 2K core promo KV."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.bot import skill_output as so

ROOT = Path(__file__).resolve().parents[1]
SKILLS_TS = ROOT / "src/skills.ts"
AUTO_MODELS = ROOT / "api/auto_models.json"


def _promo_entry() -> str:
    src = SKILLS_TS.read_text(encoding="utf-8")
    start = src.index("{ id: 'promo-ecommerce',")
    end = src.index("\n  { id: ", start + 1)
    return src[start:end]


def test_promo_ecommerce_output_contract_is_agent_plan_2k():
    assert "promo-ecommerce" not in so.TYPE_OUTPUTS_982
    row = so.OUTPUTS["promo-ecommerce"]
    assert row["width"] == 2048 and row["height"] == 2048
    assert row["ratio"] == "1:1"
    assert row["images"] == 1
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["ratio_pixels"] == so.AGENT_PLAN_RATIO_PIXELS
    assert "promo-ecommerce" in row["names"]
    assert "Ecommerce Promotional Branding" in row["names"]


def test_promo_ecommerce_run_hint_and_apply_generate():
    hint = so.run_hint("promo-ecommerce", user_text="帮我做一张1:1电商大促主视觉")
    assert "promo-ecommerce" in hint
    assert "no template selected" in hint and "ratio" in hint
    out = so.apply_generate({"skill": "promo-ecommerce", "prompt": "promo kv", "count": 1, "ratio": "3:4"})
    assert (out["width"], out["height"], out["ratio"]) == (1536, 2048, "3:4")
    out_sq = so.apply_generate({"skill": "promo-ecommerce", "prompt": "promo kv", "count": 1, "ratio": "1:1"})
    assert (out_sq["width"], out_sq["height"], out_sq["ratio"]) == (2048, 2048, "1:1")


def test_promo_ecommerce_ts_contract_and_presets_preserved():
    entry = _promo_entry()
    assert "plazaComposerDefault: true" in entry
    assert "P('kv'" in entry and "P('badge'" in entry
    low = entry.lower()
    assert "ask_user" in low
    assert "preselect false" in low or "zero pre-selection" in low
    assert "quote_plan" in low
    assert "refs" in low and "ref_modes" in low
    assert "optional" in low  # real product photos are optional
    assert "white" in low and "listing" in low
    assert "promo" in low and "kv" in low
    assert "require productimage" not in low


def test_promo_ecommerce_no_hardcoded_fixtures_or_competitors():
    entry = _promo_entry()
    low = entry.lower()
    for forbidden in ("lovart", "solvéa", "solvea", "618", "柑橘雪松", "nano-banana", "qwen-image", "flux"):
        assert forbidden not in low, f"forbidden string {forbidden!r} in promo-ecommerce"


def test_promo_ecommerce_locales_present():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.desc.promo-ecommerce"]
    assert en["skills.desc.promo-ecommerce"]
    assert AUTO_MODELS.exists()
