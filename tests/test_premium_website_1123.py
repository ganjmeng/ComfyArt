"""#1123 premium-website contract tests (Refs #911).

Plaza Try opens a blank canvas with the skill chip. The output row is an
agent_plan (no hardcoded 2×16:9 pack). Turn 1 is one zero-preselection
ask_user. With no product photo, the first visual is a 3:2 brand/product
anchor from ratio_pixels; a single direction then delivers about 4 mixed
portrait and landscape frames. $0 offline. No paid API calls.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    run_hint,
    strip_ask_preselect,
)

ROOT = Path(__file__).resolve().parents[1]
SID = "premium-website"
# Shared ratio table as of #1067. #1123 must not add a key.
FROZEN_RATIO_PIXELS = {
    "1:1": (2048, 2048), "16:9": (2048, 1152), "9:16": (1152, 2048),
    "3:4": (1536, 2048), "4:3": (2048, 1536), "4:5": (1638, 2048), "9:21": (880, 2048),
    "2:3": (1366, 2048), "3:2": (2048, 1366),
}
FROZEN_RATIO_PIXELS_TS = """export const AGENT_PLAN_RATIO_PIXELS: Record<string, [number, number]> = {
  '1:1': [2048, 2048], '16:9': [2048, 1152], '9:16': [1152, 2048],
  '3:4': [1536, 2048], '4:3': [2048, 1536], '4:5': [1638, 2048], '9:21': [880, 2048],
  '2:3': [1366, 2048], '3:2': [2048, 1366],
}"""


def _skill_entry() -> str:
    text = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(rf"\{{\s*id:\s*'{SID}'.*?inputs:\s*\w+\s*\}},", text, re.S)
    assert m, f"{SID} entry not found in src/skills.ts"
    return m.group(0)


def _output_block() -> str:
    text = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(rf"'{SID}': \{{.*?\n  \}},", text, re.S)
    assert m, f"{SID} SKILL_OUTPUT block not found"
    return m.group(0)


def _instructions(entry: str) -> str:
    m = re.search(r"instructions: '((?:\\.|[^'\\])*)'", entry)
    assert m, "instructions string did not parse"
    return m.group(1).replace("\\n", "\n").replace("\\t", "\t").replace("\\'", "'")


def test_premium_website_titles_cover_examples_and_plaza_entry():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.premiumWebsite"] == "高端网站艺术总监"
    assert en["skills.premiumWebsite"] == "Premium Website Art Director"
    assert zh["skills.desc.premium-website"] == "高端品牌站点艺术方向+首屏"
    assert en["skills.desc.premium-website"] == "Premium brand site art direction + first screen"

    entry = _skill_entry()
    assert "plazaComposerDefault: true" in entry
    assert entry.index("plazaComposerDefault: true") < entry.index("inputs:")
    assert "inputs: NEARMISS_INPUTS" in entry
    assert "cover: cover643('premium-website')" in entry
    assert "examples: ex643('premium-website', [1, 2, 3, 4, 5, 6, 7], '4ccecac30c1cdf3e79826de5614edc5514e150a4')" in entry
    assert "featured: [pinned('643/wash/premium-website/examples', '4ccecac30c1cdf3e79826de5614edc5514e150a4', '07.webp')]" in entry
    assert entry.count("P('") == 2
    assert "uploaded file" not in entry.lower()


def test_premium_website_turn1_gate_and_planned_frames():
    instr = _instructions(_skill_entry())
    assert "You are a production premium website art director" in instr
    assert "Before the card, in plain text" in instr
    assert "brand/product anchor at ratio 3:2 picked from ratio_pixels" in instr
    assert "The first frame is a 3:2 brand product group still: all of the user's main products together in one shot, no page layout. It is the content reference for every later frame." in instr
    assert "deliver about four more product still-life frames (single-product hero shots, detail close-ups, and an in-use scene), mixing portrait and landscape ratios picked from ratio_pixels. These are photographic stills, not web page mockups: no navigation bars, buttons, or layout chrome." in instr
    assert "not a 1:1 anchor and not a 2048x2048 placeholder" in instr
    assert "Reference images are welcome at any time" in instr
    assert "Turn 1 intake gate (zero paid calls)" in instr
    assert "do not call quote_plan or generate_image yet" in instr
    assert "Call ask_user exactly once" in instr
    assert "page scope, visual direction strategy, and copy language" in instr
    assert "Do not bake fixed question text or fixed option labels" in instr
    assert "allow_other: true on every question" in instr
    assert "Nothing is preselected" in instr
    assert "Do not invent prices, specs, or campaign lines" in instr
    assert 'ref_modes: ["content"]' in instr
    assert "quote_plan" in instr
    assert "ratio_pixels" in instr
    assert "3:2" in instr and "ratio_pixels" in instr
    assert "direction board or hero for explicit approval" in instr
    assert "outcome constraints, not a fixed tool-call sequence" in instr
    assert "Never promise an HTML builder jump" in instr
    assert "Switch to Agent Plus" in instr
    assert "short plain-text wrap-up" in instr
    assert "Do not send a second ask_user card" in instr
    assert "unapproved extra paid run" in instr
    # The frozen KuroBrew answers and any baked option menu stay out of the prompt.
    for baked in ("单页长滚动", "KuroBrew", "options: [", 'id: "scope"'):
        assert baked not in instr, baked
    assert "（推荐）" in instr  # named only as a mark the card must not use


def test_premium_website_anchor_and_frames_are_generic_constraints():
    """Lovart outcome, stated as generic constraints. No example product or pixel recipe."""
    instr = _instructions(_skill_entry())
    low = instr.lower()
    assert "brand/product anchor at ratio 3:2 picked from ratio_pixels" in instr
    assert "The first frame is a 3:2 brand product group still: all of the user's main products together in one shot, no page layout. It is the content reference for every later frame." in instr
    assert "deliver about four more product still-life frames (single-product hero shots, detail close-ups, and an in-use scene), mixing portrait and landscape ratios picked from ratio_pixels. These are photographic stills, not web page mockups: no navigation bars, buttons, or layout chrome." in instr
    assert "mixing portrait and landscape ratios" in low
    assert "not a 1:1 anchor" in low
    assert "2048x1366" not in instr and "2048×1366" not in instr
    assert "as many main products as the user has" in instr
    assert "no separate anchor is needed" in instr
    for banned in ("kurobrew", "dual product", "kettle", "grinder", "temperature macro"):
        assert banned not in low, banned
    assert "truth anchor" not in low
    assert "stage 1" not in low
    assert "exactly one" not in low
    assert not re.search(r"exactly one\b.{0,80}anchor", low)
    assert not re.search(r"\b(five|5 images|5 stills|5 frames|exactly \d+)\b", low)
    block = _output_block()
    assert "Stage 1" not in block and "truth anchor" not in block.lower()
    assert OUTPUTS[SID]["refs"] == (
        "the brand/product anchor frame (the first product group still), or the user product photo when attached, on later frames"
    )
    assert "the brand/product anchor frame (the first product group still), or the user product photo when attached, on later frames" in block
    assert "site visual" not in block.lower()
    # Row defaults stay 2048×2048 1:1, but no_placeholder_quote keeps them out of a bare plan.
    assert (OUTPUTS[SID]["width"], OUTPUTS[SID]["height"], OUTPUTS[SID]["ratio"], OUTPUTS[SID]["images"]) == (
        2048, 2048, "1:1", 1,
    )
    bare = apply_generate({"skill": SID, "prompt": "first site frame"}, SID)
    assert "width" not in bare and "height" not in bare and "ratio" not in bare and "size_lock" not in bare


def test_premium_website_agent_plan_contract_both_sides():
    assert SID not in TYPE_OUTPUTS_982
    row = OUTPUTS[SID]
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ask_allow_other"] is True
    assert row["ratio_pixels"] is AGENT_PLAN_RATIO_PIXELS
    assert row["images"] == 1
    assert "calls" not in row
    assert "provisional" not in row
    assert (row["width"], row["height"], row["ratio"]) == (2048, 2048, "1:1")
    assert row["names"] == (SID, "高端网站艺术总监", "Premium Website Art Director")
    assert AGENT_PLAN_RATIO_PIXELS == FROZEN_RATIO_PIXELS
    assert SID in USER_RATIOS
    assert USER_RATIOS[SID]["16:9"] == (2048, 1152)
    assert USER_RATIOS[SID]["3:2"] == (2048, 1366)
    assert USER_RATIOS[SID]["4:5"] == (1638, 2048)

    block = _output_block()
    for flag in (
        "agent_plan: true",
        "no_template_default: true",
        "no_placeholder_quote: true",
        "always_confirm: true",
        "confirm_ttl_s: 600",
        "ratio_pixels: AGENT_PLAN_RATIO_PIXELS",
        "images: 1",
    ):
        assert flag in block, flag
    assert "calls:" not in block
    assert "1152" not in block
    assert "provisional:" not in block
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    assert FROZEN_RATIO_PIXELS_TS in ts

    visible = agent_visible_output(row)
    assert visible is not None and visible.get("agent_plan") is True
    assert "width" not in visible and "ratio" not in visible
    assert set(visible["ratio_pixels"]) == set(FROZEN_RATIO_PIXELS)

    auto = json.loads((ROOT / "api/auto_models.json").read_text(encoding="utf-8"))
    assert SID not in (auto.get("skills") or {})


def test_premium_website_ratios_and_zero_preselect_card():
    hint = run_hint(SID, "为 KuroBrew 做一版高端官网视觉，没有产品实拍")
    assert "deliver exactly 2" not in hint
    assert "first-screen system" not in hint
    assert "no template selected" in hint
    assert "16:9" in hint and "3:2" in hint and "4:5" in hint

    bare = apply_generate({"skill": SID, "prompt": "anchor"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare

    for ratio, pixels in (("16:9", (2048, 1152)), ("3:2", (2048, 1366)), ("4:5", (1638, 2048))):
        got = apply_generate({"skill": SID, "prompt": "frame", "ratio": ratio, "count": 2}, SID)
        assert (got["width"], got["height"], got["ratio"], got["count"]) == (*pixels, ratio, 1)

    cleaned = strip_ask_preselect({
        "questions": [{
            "id": "scope",
            "prompt": "页面范围",
            "defaults": ["A"],
            "recommended": True,
            "options": [{"id": "A", "label": "单页（推荐）", "recommended": True}],
            "allow_other": False,
        }],
    }, SID)
    q = cleaned["questions"][0]
    assert "defaults" not in q and "recommended" not in q
    assert q["allow_other"] is True
    assert q["options"][0]["label"] == "单页"
    assert "recommended" not in q["options"][0]


def test_premium_website_quotes_only_existing_anchor_dependencies():
    instr = _instructions(_skill_entry())
    assert "quote only one brand/product anchor" in instr
    assert "wait for it to be placed and get its actual canvas shape ID before quoting any later frames" in instr
    assert "Use that actual shape ID on both the later quote_plan and generate_image calls." in instr
    assert "Use the attached product photo directly when available." in instr


def test_premium_website_1124_fix_generic_rules_present_and_example_free():
    """#1124 live FAIL follow-up: template rules, generic, no example words."""
    instr = _instructions(_skill_entry())
    low = instr.lower()
    # anchor picture: product-only; backdrop/surface/light come from the brief (no hardcoded dark look)
    assert (
        "Products only, shown at eye level (side by side when there are several) and filling most of the frame height, "
        "on a textured surface with a soft reflection; take the backdrop tone, surface material and light mood from the brief's stated look; "
        "no pedestal, no extra props or plants unless the user asks for them."
    ) in instr
    assert "Every later frame also keeps the anchor's backdrop tone, surface, and light" in instr
    assert "near-black" not in instr
    assert "dark textured" not in instr.lower()
    # The approved image prompt and the submission both describe the same visible product mark.
    assert "put its exact quoted wordmark visibly on at least one main product in the anchor" in instr
    assert "unless the user requests unbranded products" in instr
    assert "Carry that requirement in the prompt for both quote_plan and generate_image." in instr
    assert "Limit text exclusions to page copy, layout chrome and watermarks." in instr
    # first card: topic order and option structure, still written live
    assert "page scope, visual direction strategy, and copy language, in that order, one question each" in instr
    assert "page scope runs from the smallest to the largest site" in instr
    assert "visual direction offers either two or three directions first or one direction delivered directly" in instr
    assert "copy language offers the brief's own language as the lead, a bilingual choice, and the other likely language" in instr
    assert "Do not bake fixed question text or fixed option labels" in instr
    assert "Nothing is preselected" in instr and "Do not set defaults or a recommended tag" in instr
    # No example words, counts, pixels, or model names introduced by the fix.
    for banned in ("kurobrew", "kettle", "grinder", "coffee", "cork", "coaster", "cup", "92.5", "pid control",
                   "recraft", "flare", "sunburst", "wavespeed", "gpt-image", "2016", "1344", "1600", "2000"):
        assert banned not in low, banned
    for banned_cn in ("单页长滚动", "壶", "磨豆机", "咖啡"):
        assert banned_cn not in instr, banned_cn
    # Pins and routing untouched: premium-website still has no per-skill auto routing entry.
    auto = json.loads((ROOT / "api/auto_models.json").read_text(encoding="utf-8"))
    assert SID not in (auto.get("skills") or {})
