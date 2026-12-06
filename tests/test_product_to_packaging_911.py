"""#1106 / #911 #30 product-to-packaging: plaza direct composer, agent_plan 3:4
output contract, zero-hardcode Turn 1 ask_user, and anchor-first dual-refs continuation.

Also keeps the existing Sunburst pin lock (Angela 07:27). No WaveSpeed call. $0 static.
#805 featured/examples/presets/inputs and api/auto_models.json are unchanged.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "product-to-packaging"
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
AUTO_MODELS = ROOT / "api/auto_models.json"

SUNBURST_T2I = "openai/gpt-image-2.6-sunburst/text-to-image"
SUNBURST_EDIT = "openai/gpt-image-2.6-sunburst/edit"

EXPECTED_PRODUCT_TO_PACKAGING_PIN = {
    "feature": "text_to_image",
    "model": SUNBURST_T2I,
    "edit_model": SUNBURST_EDIT,
    "zh": "product-to-packaging 技能固定用 GPT Image 2.6 Sunburst（无参考文生，有参考编辑）",
    "en": "the product-to-packaging skill is pinned to GPT Image 2.6 Sunburst (text-to-image with no reference, edit when a reference is given)",
}

FORBIDDEN_MODELS = (
    "GPT Image 2.6 Sunburst",
    "GPT Image",
    "Sunburst",
    "Seedream",
    "Midjourney",
    "Stable Diffusion",
    "DALL·E",
    "DALL-E",
    "Imagen",
)

HARDCODED_CARD = (
    "e304e2fa",
    "page_count 3",
    "header is 1 of 3",
    "结构的构图纸",
    "这款产品具体是什么？品牌名/产品名怎么定（直接决定包装上的文案与必要信息版面）",
    "包装的主色方向选哪个？",
    "这套包装要交付到哪个范围？（可多选）",
    "核心三件：外盒 ＋ 瓶标 ＋ 内托",
    "延伸件：运输箱 ＋ 手提袋 ＋ 封条/感谢卡",
    "变体家族：同系列多支 / 多香型陈列",
    "id \"pk_product\"",
    "id \"pk_color\"",
    "id \"pk_scope\"",
)

FEATURED = (
    "featured: [pinned('643/wash/product-to-packaging/examples', "
    "'6b1cfa37e4eafc72841e70a26909750c2ff44399', '02.webp')]"
)
EXAMPLES = (
    "examples: ex643('product-to-packaging', "
    "[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14], "
    "'6b1cfa37e4eafc72841e70a26909750c2ff44399')"
)


def _instructions() -> str:
    m = re.search(
        r"\{ id: 'product-to-packaging', name: t\('skills.productToPackaging'\), instructions: '((?:\\.|[^'\\])*)'",
        SKILLS,
    )
    assert m, "product-to-packaging instructions string did not parse"
    return (
        m.group(1)
        .replace("\\\\", "\0")
        .replace("\\n", "\n")
        .replace("\\'", "'")
        .replace('\\"', '"')
        .replace("\\t", "\t")
        .replace("\0", "\\")
    )


def _entry() -> str:
    start = SKILLS.index("id: 'product-to-packaging'")
    end = SKILLS.index("id: 'game-art'", start)
    return SKILLS[start:end]


def test_product_to_packaging_routes_sunburst_t2i_or_edit():
    """No ref → text-to-image; a reference or base → edit. Not in _PIN_KEEPS_SIZE."""
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.api.skill_size import EXACT_SKILLS

    skills = json.loads(AUTO_MODELS.read_text(encoding="utf-8")).get("skills") or {}
    assert skills["product-to-packaging"] == EXPECTED_PRODUCT_TO_PACKAGING_PIN
    assert skills["product-to-packaging"]["model"] == SUNBURST_T2I
    assert skills["product-to-packaging"]["edit_model"] == SUNBURST_EDIT
    assert "product-to-packaging" not in EXACT_SKILLS
    assert "product-to-packaging" not in canvas._PIN_KEEPS_SIZE

    no_ref = {"prompt": "packaging system for this product", "skill": "product-to-packaging"}
    c = canvas._auto_choice("generate_image", dict(no_ref))
    assert c["model"] == SUNBURST_T2I
    assert c["category"] == "skill"
    assert "edit_model" not in c
    pinned = canvas._pin_args(dict(no_ref), c)
    assert pinned["model"] == SUNBURST_T2I
    assert pinned.get("auto_model") is True
    assert "edit_model" not in pinned

    with_ref = {**no_ref, "refs": ["shape:product"]}
    c = canvas._auto_choice("generate_image", dict(with_ref))
    assert c["model"] == c["edit_model"] == SUNBURST_EDIT
    assert c["category"] == "skill"
    pinned = canvas._pin_args(dict(with_ref), c)
    assert pinned["edit_model"] == SUNBURST_EDIT
    assert pinned.get("model") != SUNBURST_T2I

    with_base = {"prompt": "packaging system for this product", "skill": "product-to-packaging", "base": "shape:base"}
    c = canvas._auto_choice("generate_image", dict(with_base))
    assert c["model"] == c["edit_model"] == SUNBURST_EDIT
    pinned = canvas._pin_args(dict(with_base), c)
    assert pinned["edit_model"] == SUNBURST_EDIT
    assert pinned.get("model") != SUNBURST_T2I


def test_plaza_composer_default_and_805_assets_kept():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.productToPackaging"] == "产品到包装系统"
    assert en["skills.productToPackaging"] == "Product-to-Packaging System"

    block = _entry()
    assert "plazaComposerDefault: true" in block
    assert EXAMPLES in block
    assert FEATURED in block
    assert "cover: cover643('product-to-packaging')" in block
    assert "inputs: NEARMISS_INPUTS" in block
    assert "P('box'" in block and "P('bottle'" in block and "P('pouch'" in block


def test_output_contract_and_user_ratios():
    row = OUTPUTS[SID]
    assert row["width"] == 1536 and row["height"] == 2048
    assert row["ratio"] == "3:4" and row["images"] == 1
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS
    assert "product-to-packaging" in row["names"]
    assert "产品到包装系统" in row["names"]
    assert "Product-to-Packaging System" in row["names"]
    assert "3:4" in USER_RATIOS[SID] and USER_RATIOS[SID]["3:4"] == (1536, 2048)
    assert "4:3" in USER_RATIOS[SID] and USER_RATIOS[SID]["4:3"] == (2048, 1536)
    assert "1:1" in USER_RATIOS[SID] and "16:9" in USER_RATIOS[SID] and "9:16" in USER_RATIOS[SID]

    vis = agent_visible_output(row)
    assert vis is not None and vis.get("agent_plan") is True
    assert "ratio" not in vis
    assert "width" not in vis and "height" not in vis


def test_frontend_skill_output_syncs_with_backend():
    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", SKILLS).group(0)
    assert "'product-to-packaging'" in block
    start = block.index("'product-to-packaging':")
    rest = block[start + len("'product-to-packaging':"):]
    i = rest.index("{")
    depth = 0
    end = None
    for j, ch in enumerate(rest[i:], i):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = j + 1
                break
    obj = rest[i:end]
    row = OUTPUTS[SID]
    assert f"width: {row['width']}" in obj
    assert f"height: {row['height']}" in obj
    assert f"ratio: '{row['ratio']}'" in obj
    assert f"images: {row['images']}" in obj
    assert "agent_plan: true" in obj
    assert "no_template_default: true" in obj
    assert "no_placeholder_quote: true" in obj
    assert "always_confirm: true" in obj
    assert "confirm_ttl_s: 600" in obj
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in obj


def test_auto_models_json_is_unchanged_for_this_card():
    auto = json.loads(AUTO_MODELS.read_text(encoding="utf-8"))
    pin = auto["skills"][SID]
    assert pin == EXPECTED_PRODUCT_TO_PACKAGING_PIN


def test_instructions_have_no_forbidden_model_names_or_hardcoded_card():
    instr = _instructions()
    entry = _entry()
    for needle in FORBIDDEN_MODELS:
        assert needle not in instr, needle
        assert needle not in entry, needle
    for needle in HARDCODED_CARD:
        assert needle not in instr, needle
    assert "1536" not in instr and "2048" not in instr


def test_turn1_zero_cost_ask_user_and_plain_text_close():
    instr = _instructions()
    assert "ask_user" in instr
    assert "allow_other: true" in instr
    assert "zero-preselection" in instr
    assert "Do not re-ask" in instr
    assert "product category" in instr and "brand naming" in instr
    assert "color direction" in instr
    assert "deliverable scope" in instr
    assert "multi-select" in instr
    assert "quote_plan" in instr
    assert "skill ratio table" in instr
    assert 'skill: "product-to-packaging"' in instr
    assert "plain text" in instr
    assert "Do not send another ask_user card" in instr


def test_anchor_first_then_dual_refs_continuation():
    instr = _instructions()
    assert "anchor hero" in instr
    assert "3:4" in instr
    assert "shape id" in instr
    assert 'ref_modes: ["content"]' in instr
    assert "brand wordmark" in instr
    assert "extension view boards" in instr or "extension" in instr
    assert "BOTH" in instr
    # Dual refs: uploaded product photo and the anchor image.
    assert "uploaded product photo" in instr and "anchor image shape id" in instr
    # Anchor quote_plan comes before the extension-boards quote_plan.
    first_quote = instr.index("quote_plan")
    second_quote = instr.index("quote_plan", first_quote + 1)
    anchor_at = instr.index("anchor hero")
    boards_at = instr.index("selected extension view boards")
    assert anchor_at < boards_at
    assert first_quote < second_quote
    assert first_quote < boards_at


def test_bottle_label_design_is_locked_in_the_anchor_prompt():
    rule = next((line for line in _instructions().splitlines() if "Label continuity" in line), "")
    assert "bottle label is in the confirmed scope" in rule
    assert "keep the confirmed wording verbatim and leave unconfirmed translations" in _instructions()
    assert "specify in the anchor prompt" in rule and "visibly attached to the bottle" in rule
    assert "uploaded product photo for bottle geometry" in rule
    assert "accepted anchor for the designed label" in rule
    assert "every extension prompt that shows the bottle, including unboxing" in rule
    assert "same copy, volume, typography, motif, and color" in rule
    assert "same label flat and applied" in rule


def test_bottle_label_plan_respects_bare_and_separate_label_requests():
    rule = next((line for line in _instructions().splitlines() if "Label continuity" in line), "")
    assert "explicitly requests a bare bottle or that the label stay separate" in rule
    assert "respect that on the applicable boards" in rule
    assert "show any requested detached artwork flat" in rule
    assert "If no bottle label is in scope, preserve the photographed label state" in rule


def test_apply_generate_maps_ratio_table_and_skips_placeholder():
    bare = apply_generate({"prompt": "product plus packaging hero"}, SID)
    assert bare["skill"] == SID
    assert "width" not in bare and "height" not in bare
    assert "size_lock" not in bare
    assert bare.get("count") == 1

    g34 = apply_generate({"skill": SID, "prompt": "anchor hero", "ratio": "3:4"}, SID)
    assert (g34["width"], g34["height"], g34["ratio"]) == (1536, 2048, "3:4")
    assert g34["size_lock"] is True

    g43 = apply_generate({"skill": SID, "prompt": "outer box board", "ratio": "4:3"}, SID)
    assert (g43["width"], g43["height"], g43["ratio"]) == (2048, 1536, "4:3")

    ext = apply_generate(
        {
            "skill": SID,
            "prompt": "label wrap and flat layout",
            "ratio": "4:3",
            "refs": ["shape:product", "shape:anchor"],
        },
        SID,
    )
    assert ext["refs"] == ["shape:product", "shape:anchor"]
    assert (ext["width"], ext["height"], ext["ratio"]) == (2048, 1536, "4:3")


def test_run_hint_is_agent_plan_without_placeholder_pixels():
    hint = run_hint(SID, user_text="用这张产品图做一套包装。")
    assert "ratio=" not in hint
    assert "width=1536" not in hint and "height=2048" not in hint
    assert "no template selected" in hint or "quote_plan" in hint

    hint_34 = run_hint(SID, user_text="用这张产品图做一套包装，3:4竖版主视觉。")
    assert "ratio=3:4" in hint_34
