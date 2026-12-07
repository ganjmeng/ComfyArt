"""#1103 / #911 #26 product-website: plaza direct composer, agent_plan output
contract, product-anchor-first workflow, and zero-hardcoding / zero forbidden words.

No WaveSpeed call. $0 static. api/auto_models.json must stay unchanged.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    PROVISIONAL_982,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parents[1]
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
AUTO_MODELS = ROOT / "api/auto_models.json"
# Shared lock after #1064 dropped the cover-design-director pin; this card does not touch it.
AUTO_MODELS_SHA256 = "30d65b166118787ca918d090c7cd510e4baa7cf931dc58e414cb1564f231a944"

SID = "product-website"

# #805 assets that must stay byte-identical in the skill entry.
COVER = "cover: cover643('product-website')"
EXAMPLES = "examples: ex643('product-website', [1, 2, 3])"
FEATURED = "featured: [pinned('643/wash/product-website/examples', WASH_643, '02.webp')]"

HARDCODED = (
    "page_count 3",
    "page_count 4",
    "1 of 3",
    "2048×1152",
    "2048x1152",
    "2048*1152",
    "width=2048",
    "height=1152",
    "siteBrief",
    "分区视觉稿一组 3 张",
    "中英混排",
    "上一代 SONA Mini",
    "声屿 SONA",
    "SONA Mini 2",
    "Sound, machined.",
)

FORBIDDEN_VENDOR = (
    "GPT Image",
    "Sunburst",
    "WaveSpeed",
    "lovart",
    "Lovart",
    "Midjourney",
    "Flux",
    "GPT-Image",
    "gpt-image",
)


def _unescape_ts_string(s: str) -> str:
    return (
        s.replace("\\\\", "\0")
        .replace("\\n", "\n")
        .replace("\\'", "'")
        .replace("\\t", "\t")
        .replace("\0", "\\")
    )


def _product_website_instructions(src: str = SKILLS) -> str:
    m = re.search(
        r"\{ id: 'product-website', name: t\('skills.productWebsite'\), instructions: '((?:\\.|[^'\\])*)'",
        src,
    )
    assert m, "product-website instructions string did not parse"
    return _unescape_ts_string(m.group(1))


def _skill_entry(src: str, sid: str) -> str:
    m = re.search(
        rf"{{ id: '{re.escape(sid)}', name: t\('[^']+'\), instructions: [\s\S]*?inputs: [^\n]+}},",
        src,
    )
    assert m, f"skill entry missing: {sid}"
    return m.group(0)


def _product_website_block(src: str = SKILLS) -> str:
    return _skill_entry(src, SID)


def _frontend_skill_output_row(src: str = SKILLS) -> str:
    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", src).group(0)
    m = re.search(r"'product-website': \{([^}]+)\}", block)
    assert m, "frontend SKILL_OUTPUT['product-website'] missing"
    return m.group(1)


def test_plaza_composer_default_locales_and_805_assets():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.productWebsite"] == "产品网站设计师"
    assert en["skills.productWebsite"] == "Product Website Designer"

    block = _product_website_block()
    assert "plazaComposerDefault: true" in block
    assert COVER in block
    assert EXAMPLES in block
    assert FEATURED in block
    assert "inputs: NEARMISS_INPUTS" in block
    assert "P('hero'" in block and "P('specs'" in block
    assert "video:" not in block


def test_agent_plan_contract_frontend_backend_sync_and_ratios():
    row = OUTPUTS[SID]
    assert SID not in TYPE_OUTPUTS_982
    assert SID not in PROVISIONAL_982
    assert "provisional" not in row
    assert "calls" not in row
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1152, "16:9", 1)
    assert "product-website" in row["names"]
    assert "产品网站设计师" in row["names"]
    assert "Product Website Designer" in row["names"]
    assert "16:9" in USER_RATIOS[SID] and "1:1" in USER_RATIOS[SID] and "3:4" in USER_RATIOS[SID]
    assert USER_RATIOS[SID]["16:9"] == (2048, 1152)
    assert AGENT_PLAN_RATIO_PIXELS["16:9"] == (2048, 1152)
    assert "product anchor" in (row.get("refs") or "").lower()

    out = agent_visible_output(row)
    assert out is not None and out.get("agent_plan") is True
    assert "ratio" not in out

    fe = _frontend_skill_output_row()
    assert "width: 2048" in fe and "height: 1152" in fe
    assert "ratio: '16:9'" in fe and "images: 1" in fe
    assert "agent_plan: true" in fe
    assert "no_placeholder_quote: true" in fe
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in fe
    assert "refs:" in fe
    assert "provisional" not in fe
    assert "calls:" not in fe


def test_run_hint_is_agent_plan_without_placeholder_pollution():
    hint = run_hint(SID, user_text="为桌面蓝牙音箱设计产品官网落地页视觉，暂无现成产品图。")
    assert "ratio=" not in hint
    assert "width=2048" not in hint and "height=1152" not in hint
    assert "deliver exactly 3 separate images" not in hint
    assert "no template selected" in hint or "agent" in hint.lower()

    hint_169 = run_hint(SID, user_text="为桌面蓝牙音箱设计产品官网落地页视觉，16:9 横版。")
    assert "ratio=16:9" in hint_169


def test_product_anchor_first_refs_continuation_and_disclaimer():
    instr = _product_website_instructions()
    assert "Turn 1" in instr
    assert "ask_user" in instr
    assert "allow_other" in instr
    assert "zero-preselection" in instr
    assert "never re-ask" in instr.lower()
    assert "deliverable format" in instr
    assert "copy language" in instr
    assert "comparison baseline" in instr or "specification" in instr
    assert "quote_plan" in instr
    assert "product" in instr.lower() and "anchor" in instr
    assert "uploaded a product photo" in instr or "uploaded product photo" in instr
    assert "refs" in instr and "ref_modes" in instr and "content" in instr
    assert "shape id" in instr
    assert "16:9" in instr
    assert "ratio table" in instr or "Output lock" in instr
    assert "never hardcode pixel" in instr or "never hardcode pixel sizes" in instr
    assert "conceptual example" in instr
    assert "plain text" in instr
    assert "no extra ask_user" in instr or "no extra ask_user card" in instr
    # Product anchor comes before section visuals, and section generate_image must carry refs.
    assert instr.index("anchor") < instr.index("Section visuals")
    assert instr.index("quote_plan") < instr.index("generate_image")

    for needle in HARDCODED:
        assert needle not in instr, needle
    for needle in ("recommended: true", '"recommended"', "defaults: [", "page_count"):
        assert needle not in instr, needle


def test_apply_generate_default_16x9_and_named_ratio_with_anchor_refs():
    # Default / named 16:9 section visual
    s1 = apply_generate(
        {"skill": SID, "prompt": "clean product reference anchor", "ratio": "16:9"},
        SID,
    )
    assert (s1["width"], s1["height"], s1["ratio"]) == (2048, 1152, "16:9")

    # Later section visual continues the locked product via refs.
    s2 = apply_generate(
        {
            "skill": SID,
            "prompt": "hero section visual",
            "ratio": "16:9",
            "refs": ["shape:product-anchor"],
        },
        SID,
    )
    assert (s2["width"], s2["height"], s2["ratio"]) == (2048, 1152, "16:9")
    assert s2["refs"] == ["shape:product-anchor"]

    s3 = apply_generate(
        {
            "skill": SID,
            "prompt": "spec comparison section",
            "ratio": "4:3",
            "refs": ["shape:product-anchor"],
        },
        SID,
    )
    assert (s3["width"], s3["height"], s3["ratio"]) == (2048, 1536, "4:3")
    assert s3["refs"] == ["shape:product-anchor"]


def test_zero_forbidden_vendor_words_and_zero_hardcoding_in_entry():
    entry = _product_website_block()
    instr = _product_website_instructions()
    for needle in FORBIDDEN_VENDOR:
        assert needle not in entry, needle
        assert needle not in instr, needle
    for needle in HARDCODED:
        assert needle not in instr, needle


def test_auto_models_json_unchanged():
    digest = hashlib.sha256(AUTO_MODELS.read_bytes()).hexdigest()
    assert digest == AUTO_MODELS_SHA256
    auto = json.loads(AUTO_MODELS.read_text(encoding="utf-8"))
    assert SID not in (auto.get("skills") or {})
