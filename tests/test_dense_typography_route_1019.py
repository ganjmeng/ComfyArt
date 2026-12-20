"""Dense-typography edits with reference images prefer the configured edit model.

The model id lives in api/auto_models.json (image_edit.dense_typography). The
router does not branch on a skill id. A ratio the skill filled is not an exact
pixel request, so the Qwen exact-size pin does not override this route. Pixels
the user themselves named still take that pin. Quote and submit use one pick.
"""
from __future__ import annotations

import asyncio
import uuid

import pytest

from ComfyArt.api.auto_models import (
    dense_typography_choice, load_table, registered_runtime_fallback, short_name, table_runtime_fallback_choice,
)
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID
from ComfyArt.api.mcp_tools.canvas import SPECS, quote_route, select_model
from ComfyArt.api.skill_size import RATIO_MODE
from ComfyArt.api.wavespeed import load_config
from ComfyArt.bot.guide import AGENT_GUIDE, IMAGE_PROMPT_RULES, NATIVE_ARTBOARD_GUIDE
from ComfyArt.bot.plan_quote import build_quote
from ComfyArt.bot.skill_output import OUTPUTS, apply_generate

GPT = "openai/gpt-image-2/edit"
FALLBACK = "google/nano-banana-pro/edit"
QWEN_EDIT = "wavespeed-ai/qwen-image-2.0/edit"
QWEN_T2I = "wavespeed-ai/qwen-image-2.0/text-to-image"
BRAND = "brand-identity-director"
PACKAGING = "product-to-packaging"
SHEET = "a brand guideline sheet with packed labels and dense typography"
USER = "做一张品牌规范卡"


def _row() -> dict:
    return load_table()["image_edit"]["dense_typography"]


def _route(args: dict, user_text: str = "") -> dict:
    prepared = apply_generate(dict(args), str(args.get("skill") or ""), user_text=user_text)
    choice = select_model("generate_image", prepared, user_text=user_text) or {}
    return choice


def test_config_names_the_model_and_its_fallback():
    row = _row()
    assert row["model"] == GPT
    assert row["fallback"] == FALLBACK


@pytest.mark.parametrize("skill", [BRAND, PACKAGING, "not-a-real-skill", ""])
def test_dense_typography_edit_with_refs_routes_to_the_configured_model(skill):
    """The same rule for every skill. The skill argument is not a branch."""
    args = {"prompt": SHEET, "refs": ["shape:logo", "shape:board"], "ratio": "16:9",
            "width": 2048, "height": 1152}
    if skill:
        args["skill"] = skill
    choice = _route(args, USER)
    assert choice.get("category") == "dense_typography"
    assert choice.get("edit_model") == _row()["model"] == GPT
    assert choice.get("model") == GPT
    assert "qwen" not in choice["model"]


def test_without_refs_is_not_forced_onto_this_model():
    choice = _route({"prompt": SHEET, "skill": BRAND, "ratio": "16:9"}, USER)
    assert choice.get("model") != GPT
    assert choice.get("edit_model") != GPT
    assert choice.get("category") != "dense_typography"


def test_without_dense_typography_is_not_forced_onto_this_model():
    plain = _route({"prompt": "a red cup on a wooden table", "refs": ["shape:a"],
                    "skill": BRAND, "ratio": "1:1"}, "画一个杯子")
    assert plain.get("model") != GPT and plain.get("category") != "dense_typography"
    # A pinned skill keeps its pin when the text is not dense typography.
    pinned = skill_pin_edit()
    kept = select_model("generate_image", {
        "prompt": "a kraft box on a white table", "refs": ["shape:a"],
        "skill": PACKAGING, "ratio": "3:4",
    }, user_text="做一张包装图")
    assert kept["model"] == pinned
    assert kept["model"] != GPT


def test_a_negated_guideline_is_not_dense_typography():
    choice = _route({
        "prompt": "a product photo, do not make a guideline sheet",
        "refs": ["shape:a"], "skill": BRAND,
    }, "不要规范卡，只要产品照片")
    assert choice.get("category") != "dense_typography"
    assert choice.get("model") != GPT


@pytest.mark.parametrize("prompt,user_text,expected", [
    ("Same scene, outfit and pose. No additional person, graphics, typography, collage or inset.", "", FALLBACK),
    ("Keep the walls and outfit, without captions, graphics, or typography sheets.", "", FALLBACK),
    ("Edit the portrait without changing the background.", "不加图标、插画或密集排版。", FALLBACK),
    ("No graphics, outlines, or decorative icons, and create a typography sheet.", "", GPT),
    ("不要拼贴或贴图，做一张品牌规范页。", "", GPT),
    ("No borders or illustrations, and make a typography sheet.", "", GPT),
    ("No borders or illustrations, I want a typography sheet.", "", GPT),
    ("Keep the portrait without changing the face and create a typography sheet.", "", GPT),
    ("Without changing the face or pose, make it a typography sheet.", "", GPT),
    ("Do not generate borders, icons or typography.", "", FALLBACK),
    ("不要边框和插画，制作品牌规范页。", "", GPT),
    ("不要边框或插画，做品牌规范页。", "", GPT),
    ("No borders or illustrations, generate a typography sheet.", "", GPT),
    ("Without changing the face or pose, turn this into a typography sheet.", "", GPT),
    ("Without borders or illustrations, present a typography sheet.", "", GPT),
    ("No borders or illustrations — make a typography sheet.", "", GPT),
    ("No borders or illustrations, the typography sheet should use two columns.", "", GPT),
    ("No borders, the typography sheet should not be generated.", "", FALLBACK),
    ("不要边框或插画，生成品牌规范页。", "", GPT),
    ("不要花边或阴影，我想要一张品牌规范页。", "", GPT),
    ("Avoid badges and design guidelines.", "", FALLBACK),
    ("No branding, design guidelines, or icons.", "", FALLBACK),
    ("No borders, brand boards, or design guidelines.", "", FALLBACK),
    ("不要图标、设计规范或插画。", "", FALLBACK),
    ("No overlays, graphics or typography.\nCreate a typography sheet for the headline.", "", GPT),
    ("No graphics, captions, or typography.", "Please design a typography sheet.", GPT),
    ("保持人像，不加图标、边框，但请设计品牌规范页。", "", GPT),
    ("Design a typography sheet without decorative frames or illustrations.", "", GPT),
])
def test_dense_typography_routes_quote_and_generate_by_positive_intent(prompt, user_text, expected):
    args = apply_generate({"prompt": prompt, "refs": ["shape:person"], "ref_modes": ["content"],
                           "skill": "pose-fission", "ratio": "3:4", "count": 1},
                          "pose-fission", user_text=user_text)
    choice = select_model("generate_image", args, user_text=user_text)
    quoted, inputs = quote_route("generate_image", args, user_text=user_text)

    assert quoted == choice["edit_model"] == expected
    assert inputs["images"] == ["ref-1"]
    if expected == FALLBACK:
        assert choice["category"] == "skill"
        assert inputs["resolution"] == "2k"
    else:
        assert choice["category"] == "dense_typography"


def test_typography_deliverable_after_a_format_exclusion():
    args = {"prompt": "No GIFs or animations, just a typography sheet.", "refs": ["shape:person"]}
    assert dense_typography_choice(args)["edit_model"] == GPT

    still = {**args, "output_format": "png"}
    assert select_model("generate_image", still)["edit_model"] == GPT
    assert quote_route("generate_image", still)[0] == GPT


def test_pixels_copied_into_the_prompt_do_not_pin_qwen():
    """2048x1152 in the prompt and on the call is the skill table, not the user."""
    args = {"prompt": "guideline sheet at 2048x1152", "refs": ["shape:a"],
            "skill": BRAND, "ratio": "16:9", "width": 2048, "height": 1152}
    prepared = apply_generate(dict(args), BRAND, user_text=USER)
    assert "exact_size_pin" not in prepared
    assert prepared.get("model") != QWEN_T2I and prepared.get("edit_model") != QWEN_EDIT
    assert prepared.get("size_lock_mode") == RATIO_MODE
    choice = select_model("generate_image", prepared, user_text=USER)
    assert choice["edit_model"] == GPT


def test_explicit_user_pixels_keep_the_exact_size_pin():
    models = OUTPUTS[BRAND]["exact_size_models"]
    prepared = apply_generate(
        {"prompt": SHEET, "refs": ["shape:a"], "skill": BRAND, "ratio": "16:9"},
        BRAND, user_text="规范卡请按 1584x396 像素",
    )
    assert prepared["exact_size_pin"] is True
    assert prepared["edit_model"] == models["edit"] == QWEN_EDIT
    assert (prepared["width"], prepared["height"]) == (1584, 396)
    assert prepared.get("size_lock_mode") != RATIO_MODE
    choice = select_model("generate_image", prepared, user_text="规范卡请按 1584x396 像素")
    assert choice["category"] == "skill_size"
    assert choice["model"] == QWEN_EDIT
    quoted, _inputs = quote_route("generate_image", prepared, user_text="规范卡请按 1584x396 像素")
    assert quoted == QWEN_EDIT
    t2i = apply_generate(
        {"prompt": "a poster", "skill": BRAND, "ratio": "1:1"},
        BRAND, user_text="请输出 1024x1024",
    )
    assert t2i["exact_size_pin"] is True and t2i["model"] == OUTPUTS[BRAND]["exact_size_models"]["t2i"]
    assert select_model("generate_image", t2i, user_text="请输出 1024x1024")["model"] == t2i["model"]


def skill_pin_edit() -> str:
    from ComfyArt.api.auto_models import skill_pin
    return skill_pin(PACKAGING)["edit_model"]


def test_registered_fallback_is_nano_banana_pro_edit():
    choice = _route({"prompt": SHEET, "refs": ["shape:a"], "skill": "poster-workshop"}, USER)
    ids = {m["id"] for m in load_config()["features"]["image_edit"]["models"]}
    assert registered_runtime_fallback("image_edit", choice, ids) == FALLBACK
    failed = table_runtime_fallback_choice("image_edit", choice, GPT, ids)
    assert failed and failed["model"] == FALLBACK and failed.get("edit_model") is None
    # The submit path marks an edit fallback with edit_model. The row is what it reads.
    assert failed["fallback"] == GPT


async def _no_models(_feature):
    return []


async def test_quote_card_matches_the_routed_model_and_price():
    args = {"prompt": SHEET, "refs": ["shape:logo"], "skill": BRAND, "ratio": "16:9",
            "width": 2048, "height": 1152}
    prepared = apply_generate(dict(args), BRAND, user_text=USER)
    routed, inputs = quote_route("generate_image", prepared, user_text=USER)
    submit = select_model("generate_image", prepared, user_text=USER)
    assert routed == GPT
    assert (submit.get("edit_model") or submit.get("model")) == routed
    assert "exact_size_pin" not in prepared

    prices = {GPT: 0.07, QWEN_EDIT: 0.03, QWEN_T2I: 0.03}

    async def pricer(model, _inputs):
        return (prices.get(model, 0.01), "quote", "test")

    quote = await build_quote(
        [{"text": "规范卡", "tool": "generate_image", "model": "", "arguments": prepared}],
        "zh", threshold=0.0, pricer=pricer, models_for=_no_models, router=quote_route)
    assert quote is not None and len(quote.lines) == 1
    line = quote.lines[0]
    assert line.amount == prices[GPT]
    assert line.amount != prices[QWEN_EDIT]
    assert short_name(GPT) in line.text
    assert short_name(QWEN_EDIT) not in line.text
    # The quote inputs are the same call the submit prices (refs counted, ratio kept).
    assert inputs["images"] == ["ref-1"] and inputs.get("ratio") == prepared["ratio"]


def test_submit_uses_the_same_model_the_quote_priced(monkeypatch):
    sent: list[dict] = []

    async def submit(action, args, project, timeout, chat=""):
        sent.append(dict(args))
        return {"ids": ["holder"], "model": args.get("edit_model") or args.get("model")}

    async def no_approval(_label):
        return None

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", no_approval)
    chat = f"dense-{uuid.uuid4().hex}"
    guard = GUARD_CHAT_ID.set(chat)
    bot = BOT_CHAT_ID.set(chat)
    try:
        args = {"prompt": SHEET, "refs": ["shape:logo"], "skill": PACKAGING, "ratio": "3:4"}
        prepared = apply_generate(dict(args), PACKAGING, user_text=USER)
        routed, _inputs = quote_route("generate_image", prepared, user_text=USER)
        asyncio.run(canvas.TOOLS["generate_image"]["handler"](args))
    finally:
        BOT_CHAT_ID.reset(bot)
        GUARD_CHAT_ID.reset(guard)
    assert len(sent) == 1
    body = sent[0]
    assert body.get("edit_model") == routed == GPT
    assert body.get("model") != QWEN_T2I
    assert body.get("size_lock_mode") == RATIO_MODE
    assert "exact_size_pin" not in body


def test_image_instructions_do_not_invent_color_dates_or_the_title_language():
    for text in (IMAGE_PROMPT_RULES, AGENT_GUIDE, SPECS["generate_image"]["description"]):
        assert "Do not invent hex or other color values when none were provided." in text
        assert "requested artwork language overrides chat and skill defaults" in text
        assert "标志 / LOGO" in text and "when the brief calls for it" in text
        assert "Do not invent dates or other facts that were not provided." in text
        assert "missing contact details or QR artwork" in text and "requested sample data" in text
        assert "distinct views" in text and "action fully visible" in text
        assert "silhouette or overlap" in text and "confirmed viewpoints" in text
        assert "With no refs or base" in text
        assert "in reference order" in text and "assigned role" in text
        assert "requested colors and materials" in text and "surface texture" in text
        assert "scene continuity" in text and "subject or style alone" in text
        assert "style-only reference" in text and "negative space" in text and "source motifs" in text
        assert "count and placement where visible" in text and "guess hidden details" in text
        assert "keep key details clear of crop edges" in text
        assert "recognize at a glance" in text and "supporting copy" in text
        assert "place each accent" in text
        assert "approved wordmark" in text and "surface carries the accent" in text
        assert "simplification" in text and "shapes or strokes" in text and "stay realistic" in text
        assert "preserves identifying colors unless the user asked to change them" in text
        assert "reserved space by edge and extent, using confirmed proportions" in text
        assert "width fraction times height fraction" in text and "check all four margins" in text
    assert "requested artwork language overrides chat and skill defaults" in NATIVE_ARTBOARD_GUIDE
    # These lines are the shared prompt, not a brand brief or a lock.
    assert "STRUCTURE LOCK" not in IMAGE_PROMPT_RULES
    assert "brand-identity" not in IMAGE_PROMPT_RULES


def _provider_text(brief: str = "Brand brief: 需要 logo 与基础品牌视觉系统。") -> str:
    """The real user_text of a skill turn: compose_provider_text prepends the Output lock."""
    from ComfyArt.api.bot_send import compose_provider_text
    return compose_provider_text(brief, skill_name="Brand Identity")


def test_output_lock_table_pixels_are_not_user_stated_pixels():
    """QA 6957803e: the Output lock lists 1:1 = 2048x2048, and that string is in turn.user_text.
    Those are skill-table sizes. They must not arm the exact-size Qwen pin."""
    from ComfyArt.api.skill_size import explicit_user_pixels
    from ComfyArt.bot.skill_output import run_hint

    lock = run_hint("Brand Identity", "做一个品牌")
    assert "2048" in lock or "x" in lock or "1:1" in lock
    provider = _provider_text()
    assert "Output lock:" in provider
    assert explicit_user_pixels(provider, {}) is None
    assert explicit_user_pixels("规范卡请按 1584x396 像素", {}) == (1584, 396)
    # A user request still wins when it sits beside the injected lock.
    assert explicit_user_pixels(provider + "\n请按 1584x396 出图", {}) == (1584, 396)


def test_guidelines_edit_on_a_skill_turn_is_priced_as_gpt_image_2_edit():
    """Delivery guidelines page: refs + 规范页/guideline, only a ratio (or table pixels),
    provider_text includes the lock table. Quote and submit are gpt-image-2/edit, ratio only,
    and the card does not claim the skill submits exact pixels. 16:9 is not forced."""
    provider = _provider_text()
    # Agent-chosen 3:4 must not be rewritten to a hardcoded 16:9 guidelines canvas.
    args = {"prompt": "品牌规范页 / guideline sheet: logo usage, color, type hierarchy, one page",
            "refs": ["shape:logoA"], "skill": BRAND, "ratio": "3:4", "count": 1}
    prepared = apply_generate(dict(args), BRAND, user_text=provider)
    assert prepared.get("ratio") == "3:4"
    assert "exact_size_pin" not in prepared
    assert prepared.get("size_lock_mode") == RATIO_MODE
    assert prepared.get("model") not in (QWEN_T2I, QWEN_EDIT)
    assert prepared.get("edit_model") not in (QWEN_T2I, QWEN_EDIT)
    choice = select_model("generate_image", prepared, user_text=provider)
    assert choice["category"] == "dense_typography"
    assert choice["model"] == choice.get("edit_model") == GPT
    quoted, _inputs = quote_route("generate_image", prepared, user_text=provider)
    assert quoted == GPT

    async def pricer(model, _inputs):
        return (0.07 if model == GPT else 0.03, "quote", "test")

    quote = asyncio.run(build_quote(
        [{"text": "品牌规范页（16:9）", "tool": "generate_image", "model": "", "arguments": prepared}],
        "en", threshold=0.0, pricer=pricer, models_for=_no_models, router=quote_route))
    assert quote is not None and len(quote.lines) == 1
    line = quote.lines[0]
    assert short_name(GPT) in line.text
    assert short_name(QWEN_EDIT) not in line.text and short_name(QWEN_T2I) not in line.text
    assert "exact pixel" not in line.text.lower()
    assert "精确像素" not in line.text

    # No ratio on the call: the skill default must not become a forced 16:9 guidelines page.
    bare = apply_generate(
        {"prompt": "品牌规范页 guideline sheet", "refs": ["shape:logoA"], "skill": BRAND},
        BRAND, user_text=provider)
    assert bare.get("ratio") != "16:9"


def test_moodboard_and_logo_directions_are_not_dense_typography():
    provider = _provider_text()
    mood = _route({"prompt": "Brand identity moodboard, palette, materials, imagery, 1:1 artboard",
                   "skill": BRAND, "ratio": "1:1", "count": 1}, provider)
    logo = _route({"prompt": "Logo direction A, circular badge on a cream board",
                   "skill": BRAND, "ratio": "1:1", "count": 1}, provider)
    for choice in (mood, logo):
        assert choice.get("category") != "dense_typography"
        assert choice.get("model") != GPT
        assert choice.get("edit_model") != GPT


def test_cups_bags_and_storefronts_use_ordinary_auto_not_qwen_or_dense():
    """Same delivery segment as the guidelines page: refs, but not typography-dense wording.
    Skill-table sizes must not pin Qwen; ordinary Auto routing applies."""
    provider = _provider_text()
    cases = [
        ("咖啡杯应用 coffee cup mockup with the chosen logo on a ceramic cup", "4:5"),
        ("豆袋包装应用 kraft coffee bag with the logo", "4:5"),
        ("门店招牌应用 storefront signage with the logo over the door", "16:9"),
    ]
    for prompt, ratio in cases:
        args = {"prompt": prompt, "refs": ["shape:logoA"], "skill": BRAND, "ratio": ratio, "count": 1}
        prepared = apply_generate(dict(args), BRAND, user_text=provider)
        assert "exact_size_pin" not in prepared, prompt
        assert prepared.get("model") not in (QWEN_T2I, QWEN_EDIT), prompt
        assert prepared.get("edit_model") not in (QWEN_T2I, QWEN_EDIT), prompt
        choice = select_model("generate_image", prepared, user_text=provider) or {}
        assert choice.get("category") != "dense_typography", prompt
        assert choice.get("model") != GPT, prompt
        assert "qwen" not in str(choice.get("model") or "").lower(), prompt
        assert "精确像素" not in str((choice.get("reason") or {})), prompt
        assert "exact pixel" not in str((choice.get("reason") or {})).lower(), prompt
