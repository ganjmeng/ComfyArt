"""#1101 / #911 #27 studio-model: plaza direct composer, agent_plan output
contract, and two-step zero-hardcoding studio try-on alignment.

Options on Lovart's official "E-commerce Premium Studio On-Body Shot Designer"
card are generated live from the uploaded garment, so they must not be copied
into src/skills.ts. This file may name those words only to forbid them in the
skill entry; they may appear in a validation chat's user message.

No WaveSpeed call. $0 static. Angela 07:27 pins studio-model to GPT Image 2.6
Sunburst (text-to-image with no reference, edit when a reference is given).
The ai-model Rule 5 lock is a fixed presence check, not a diff against origin/main.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parents[1]
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
AUTO_MODELS = ROOT / "api/auto_models.json"

# Locked to origin/main 33d28eab5 (same bytes as PR #912's lock), except skills.ai-model.
# #935: literal hashes of the base bytes; no git object is opened.
PORTRAIT_SHOTS_708_CONST_SHA256 = "97edb7c18215e4a283b86633908872f3b3c4146d9bb748d71c0d3510798cfc8b"
# #1101: tail includes plazaComposerDefault: true; cover/examples/featured/video/presets/inputs unchanged.
STUDIO_MODEL_TAIL_SHA256 = "71eda41e9d8d275963fa9a1ecf670f36cbf4d4a411e25acf503247a3e1568cfc"
AUTO_MODELS_SHA256 = "30d65b166118787ca918d090c7cd510e4baa7cf931dc58e414cb1564f231a944"  # shared lock; #1064 dropped cover-design-director pin

STUDIO_EXAMPLES = "examples: ex643('studio-model', [1, 2], '9ca3c35db7868e9fe73fb98bf85058c8fa2e048e')"
STUDIO_VIDEO = "video: pinned('805/reuse/studio-model', '44a5caa051ad8c4bd51152afba8ef853e9c77fd8', 'cover.mp4')"
STUDIO_COVER = "cover: cover643('studio-model')"

SID = "studio-model"

# Structural zh prompts / options that must NOT be hardcoded in the skill entry.
GENDER_A = "女模特"
GENDER_B = "男模特"
ETHNICITY_LABELS = ("亚洲人", "白人", "黑人")
SELLING_POINTS_PROMPT = "详情页这张图，你最想让买家第一眼看到什么？"
ETHNICITY_PROMPT = "模特族裔："
STUDIO_DIRECTION_PROMPT = "选一个棚拍方向继续生成："
RECOMMENDED_SUFFIX = "（推荐）"
OTHER_PLACEHOLDER = "以上都不符合，我自己补充...（自填）"
DIRECTION_OTHER_PLACEHOLDER = "以上都不符合，我自己描述方向…"

# This garment's live card / output words. Forbidden in the studio-model skill entry.
GARMENT_FORBIDDEN = (
    "royal blue",
    "皇家蓝",
    "drop shoulder",
    "落肩",
    "rib collar",
    "罗纹领",
    "米色",
    "beige",
)
# "print" / "印花" may appear as general fidelity language; do not bake this
# garment's surface design into options. Still forbid sample-output framing.

# Do not hardcode Lovart's observed framing / angle from the sample output.
HARDCODED_FRAMING = (
    "thigh-up",
    "thigh",
    "slight body turn",
    "off-camera gaze",
    "gaze off-camera",
    "看向画外",
    "身体略侧",
    "微侧",
    "七分身",
    "大腿",
)

HARDCODED_CARD = (
    "page_count 3",
    "page_count 4",
    "1 of 3",
    "1 of 4",
    "header is 1 of 3",
    GENDER_A,
    GENDER_B,
    SELLING_POINTS_PROMPT,
    ETHNICITY_PROMPT,
    STUDIO_DIRECTION_PROMPT,
    OTHER_PLACEHOLDER,
    DIRECTION_OTHER_PLACEHOLDER,
    *ETHNICITY_LABELS,
)


def _unescape_ts_string(s: str) -> str:
    return (
        s.replace("\\\\", "\0")
        .replace("\\n", "\n")
        .replace("\\'", "'")
        .replace("\\t", "\t")
        .replace("\0", "\\")
    )


def _studio_model_instructions(src: str = SKILLS) -> str:
    m = re.search(
        r"\{ id: 'studio-model', name: t\('skills.studioModel'\), instructions: '((?:\\.|[^'\\])*)'",
        src,
    )
    assert m, "studio-model instructions string did not parse"
    return _unescape_ts_string(m.group(1))


def _skill_entry(src: str, sid: str) -> str:
    m = re.search(
        rf"{{ id: '{re.escape(sid)}', name: t\('[^']+'\), instructions: [\s\S]*?inputs: [^\n]+}},",
        src,
    )
    assert m, f"skill entry missing: {sid}"
    return m.group(0)


def _studio_block(src: str = SKILLS) -> str:
    start = src.index("id: 'studio-model'")
    end = src.index("id: 'youtube-channel-banner'", start)
    return src[start:end]


def _portrait_shots_708_const(src: str) -> str:
    m = re.search(
        r"const PORTRAIT_SHOTS_708 = ((?:'(?:\\.|[^'\\])*'(?:\s*\+\s*)?)+)",
        src,
    )
    assert m, "PORTRAIT_SHOTS_708 constant missing"
    return m.group(1)


def _forbidden_hits(entry: str) -> list[str]:
    hits: list[str] = []
    lower = entry.lower()
    for needle in GARMENT_FORBIDDEN:
        if needle.lower() in lower:
            hits.append(needle)
    return hits


def _framing_hits(entry: str) -> list[str]:
    hits: list[str] = []
    lower = entry.lower()
    for needle in HARDCODED_FRAMING:
        if needle.lower() in lower:
            hits.append(needle)
    return hits


def _studio_has_no_708(src: str) -> None:
    entry = _skill_entry(src, "studio-model")
    instr = _studio_model_instructions(src)
    assert "+ PORTRAIT_SHOTS_708 +" not in entry
    assert "PORTRAIT_SHOTS_708" not in entry
    assert "Shot rules (#708)" not in entry
    assert "Shot rules (#708)" not in instr
    assert "at most ONE frontal 0° eye-level shot per batch" not in instr
    assert "Default 4 stills of the same model" not in instr
    assert "Rembrandt" not in instr
    assert "beauty dish" not in instr
    assert "just above the knee" not in instr


def _708_const_matches_pinned(src: str) -> None:
    """Shared #708 block stays byte-identical; clothing-swap no longer appends it (#911)."""
    assert hashlib.sha256(_portrait_shots_708_const(src).encode()).hexdigest() == PORTRAIT_SHOTS_708_CONST_SHA256


def _clothing_swap_has_no_708(src: str) -> None:
    entry = _skill_entry(src, "clothing-swap")
    assert "+ PORTRAIT_SHOTS_708 +" not in entry
    assert "PORTRAIT_SHOTS_708" not in entry
    assert "Shot rules (#708)" not in entry
    assert "6) Angles:" not in entry


def test_plaza_composer_default_and_locales():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.studioModel"] == "电商高端工作室模特着装摄影"
    assert en["skills.studioModel"] == "Studio Model Apparel Photography"

    block = _studio_block()
    assert "plazaComposerDefault: true" in block
    assert STUDIO_COVER in block
    assert STUDIO_EXAMPLES in block
    assert STUDIO_VIDEO in block
    assert "featured: []" in block
    assert "inputs: NEARMISS_INPUTS" in block
    assert "P('full'" in block and "P('half'" in block and "P('detail'" in block


def test_agent_plan_contract_frontend_backend_sync_and_ratios():
    row = OUTPUTS[SID]
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (1536, 2048, "3:4", 1)
    assert "studio-model" in row["names"]
    assert "电商高端工作室模特着装摄影" in row["names"]
    assert "Studio Model Apparel Photography" in row["names"]
    assert "3:4" in USER_RATIOS[SID] and "16:9" in USER_RATIOS[SID] and "1:1" in USER_RATIOS[SID]
    assert USER_RATIOS[SID]["3:4"] == (1536, 2048)
    assert AGENT_PLAN_RATIO_PIXELS["3:4"] == (1536, 2048)

    out = agent_visible_output(row)
    assert out is not None and out.get("agent_plan") is True
    assert "ratio" not in out

    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", SKILLS).group(0)
    assert "'studio-model'" in block
    assert "width: 1536" in block and "height: 2048" in block
    assert "ratio: '3:4'" in block and "images: 1" in block
    # Frontend row stays in sync on the shared agent_plan fields.
    m = re.search(r"'studio-model': \{([^}]+)\}", block)
    assert m, "frontend SKILL_OUTPUT['studio-model'] missing"
    fe = m.group(1)
    assert "agent_plan: true" in fe
    assert "no_placeholder_quote: true" in fe
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in fe
    assert "refs:" in fe


def test_run_hint_is_agent_plan_without_placeholder_pollution():
    hint = run_hint(SID, user_text="用这件衣服做电商详情页的棚拍上身图，不要加任何文字。")
    assert "ratio=" not in hint
    assert "width=1536" not in hint and "height=2048" not in hint
    assert "Default to 3:4" in hint

    hint_34 = run_hint(SID, user_text="用这件衣服做电商详情页的棚拍上身图，3:4竖版。不要加任何文字。")
    assert "ratio=3:4" in hint_34


def test_two_step_zero_hardcoding_instruction_and_studio_lighting():
    instr = _studio_model_instructions()
    # Two sequential 0-cost cards, never combined.
    assert "Turn 1" in instr and "Turn 2" in instr
    assert instr.index("Turn 1") < instr.index("Turn 2") < instr.index("quote_plan")
    assert "ask_user" in instr
    assert "allow_other" in instr
    assert "zero-preselection" in instr
    assert "never pre-select" in instr or "never pre-select any option" in instr
    assert "never fabricate" in instr or "never invent" in instr
    assert "never re-ask" in instr
    assert "selling points" in instr
    assert "uploaded garment" in instr
    assert "background tone/material" in instr or "background tone" in instr
    assert "pose/composition" in instr or "pose" in instr
    assert "quote_plan" in instr
    assert "1 studio on-body still" in instr or "generate 1" in instr
    assert "default 3:4" in instr
    assert "AGENT_PLAN_RATIO_PIXELS" in instr
    assert "refs" in instr and "ref_modes" in instr and "content" in instr
    assert "shape id" in instr
    assert "directional studio lighting" in instr
    assert "warm, textured studio background" in instr or "warm, textured" in instr
    assert "washed-out" in instr or "flat, washed-out" in instr
    assert "color" in instr and "silhouette" in instr and "surface design" in instr
    assert "headroom" in instr and "seam placement" in instr
    assert "printed artwork" in instr and "soft fill" in instr
    assert "Wait for Start" in instr
    assert "no text" in instr
    assert "plain text" in instr
    assert "follow-up ask_user" in instr or "extra follow-up" in instr

    for needle in HARDCODED_CARD:
        assert needle not in instr, needle
    for needle in ("recommended: true", '"recommended"', "defaults: [", "page_count"):
        assert needle not in instr, needle
    assert "1536" not in instr and "2048" not in instr
    # Old heavy-hardcoding / anti-lighting lines must not remain.
    assert "Do not invent a lens, lighting setup" not in instr
    assert "even soft studio lighting" not in instr
    assert "Do not write" not in instr
    assert "call ask_user twice" not in instr
    assert "id \"gender\"" not in instr
    assert "id \"selling_points\"" not in instr
    assert "id \"ethnicity\"" not in instr
    assert "id \"studio_direction\"" not in instr


def test_apply_generate_declared_default_and_direct_tool_ratio():
    bare = apply_generate({"prompt": "on-body still"}, "studio-model")
    assert bare["skill"] == "studio-model"
    assert bare["prompt"] == "on-body still"
    assert (bare["width"], bare["height"], bare["ratio"], bare["count"], bare["size_lock"]) == (
        1536, 2048, "3:4", 1, True)

    filled = apply_generate({"prompt": "on-body still", "ratio": "3:4"}, "studio-model")
    assert filled["skill"] == "studio-model"
    assert (filled["width"], filled["height"], filled["ratio"], filled["count"]) == (1536, 2048, "3:4", 1)
    assert filled["size_lock"] is True

    wide = apply_generate({"prompt": "on-body still", "ratio": "16:9"}, "studio-model")
    assert (wide["width"], wide["height"], wide["ratio"]) == (2048, 1152, "16:9")

    # ai-model is still unlisted: fill skill= without inventing a size.
    other = apply_generate({"prompt": "x"}, "ai-model")
    assert other == {"prompt": "x", "skill": "ai-model"}
    # clothing-swap still declares a 3:4 canvas.
    swap = apply_generate({"prompt": "x"}, "clothing-swap")
    assert swap["skill"] == "clothing-swap"
    assert (swap["width"], swap["height"], swap["ratio"], swap["count"]) == (1536, 2048, "3:4", 1)
    assert swap["size_lock"] is True

    # Unrelated sessions stay untouched.
    cat = apply_generate({"prompt": "cat", "ratio": "1:1"})
    assert cat == {"prompt": "cat", "ratio": "1:1"}


@pytest.mark.parametrize("brief,model_format,expected", [
    ("这件服装用自然光挂拍，竖版。", {"ratio": "16:9"}, ("3:4", 1536, 2048)),
    ("用这件衣服拍户外上身，保持原样。", {}, ("3:4", 1536, 2048)),
    ("请用 1:1 拍这件衣服。", {"ratio": "16:9"}, ("1:1", 1024, 1024)),
    ("请用 4:5 拍这件衣服。", {"ratio": "16:9"}, ("4:5", 1638, 2048)),
    ("实际成品请用 1536×2048 像素。", {"ratio": "16:9"}, (None, 1536, 2048)),
])
def test_declared_chat_geometry_matches_quote_and_repeat_relay(brief, model_format, expected):
    from ComfyArt.api.mcp_tools.canvas import quote_route

    supplied = {"skill": SID, "prompt": "apparel photo", "refs": ["shape:garment"], "count": 3, **model_format}
    ready = apply_generate(supplied, SID, user_text=brief)
    routed_model, price_input = quote_route("generate_image", ready)
    assert routed_model.endswith("sunburst/edit")
    for args in (ready, price_input, apply_generate(ready)):
        assert (args.get("ratio"), args["width"], args["height"]) == expected
        assert args["count"] == 1


def test_declared_default_preserves_explicit_direct_pixels_and_ratio_marker():
    pixels = apply_generate({"skill": SID, "width": 1536, "height": 2048})
    assert (pixels.get("ratio"), pixels["width"], pixels["height"]) == (None, 1536, 2048)

    approved = apply_generate({"skill": SID, "ratio": "16:9", "_user_ratio": "4:5"})
    assert (approved["ratio"], approved["width"], approved["height"]) == ("4:5", 1638, 2048)


def test_declared_default_preserves_model_format_in_an_approved_batch():
    turn_text = "这件服装用自然光挂拍，竖版。"
    out = apply_generate({"skill": SID, "ratio": "16:9"}, SID, user_text=turn_text, confirmed_images=3)
    assert (out["ratio"], out["width"], out["height"]) == ("16:9", 2048, 1152)
    assert apply_generate(out) == out


def test_studio_model_routes_sunburst_edit_or_t2i_3x4():
    """Rewritten lock (Angela 07:27): studio-model is pinned to Sunburst.

    No reference -> text-to-image; a reference or base -> edit. The pin has no
    resolution/ratio, so an explicit 3:4 1536×2048 canvas is kept by _pin_args
    (_PIN_KEEPS_SIZE). The submitted Sunburst payload is still resolution 2k
    + aspect_ratio 3:4, not exact pixels (native 2k 3:4 is 1664×2224).
    studio-model stays out of EXACT_SKILLS, so the exact-size path is not used.
    Ratio-only calls fill edit_resolution 2k and do not invent pixels.
    """
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.api.skill_size import EXACT_SKILLS

    skills = json.loads(AUTO_MODELS.read_text(encoding="utf-8")).get("skills") or {}
    assert skills["studio-model"] == EXPECTED_STUDIO_MODEL_PIN
    assert "studio-model" not in EXACT_SKILLS

    size = {"ratio": "3:4", "width": 1536, "height": 2048, "count": 1}
    no_ref = {"prompt": "on-body studio still", "skill": "studio-model", **size}
    c = canvas._auto_choice("generate_image", dict(no_ref))
    assert c["model"] == SUNBURST_T2I
    assert c["category"] == "skill"
    assert "edit_model" not in c
    pinned = canvas._pin_args(dict(no_ref), c)
    assert pinned["model"] == SUNBURST_T2I
    assert (pinned["width"], pinned["height"], pinned["ratio"]) == (1536, 2048, "3:4")

    with_ref = {**no_ref, "refs": ["shape:studio-model-garment"]}
    c = canvas._auto_choice("generate_image", dict(with_ref))
    assert c["model"] == c["edit_model"] == SUNBURST_EDIT
    assert c["category"] == "skill"
    pinned = canvas._pin_args(dict(with_ref), c)
    assert pinned["edit_model"] == SUNBURST_EDIT
    assert pinned.get("model") != SUNBURST_T2I
    assert (pinned["width"], pinned["height"], pinned["ratio"]) == (1536, 2048, "3:4")

    with_base = {"prompt": "on-body studio still", "skill": "studio-model", "base": "shape:base", **size}
    c = canvas._auto_choice("generate_image", dict(with_base))
    assert c["model"] == c["edit_model"] == SUNBURST_EDIT
    pinned = canvas._pin_args(dict(with_base), c)
    assert (pinned["width"], pinned["height"], pinned["ratio"]) == (1536, 2048, "3:4")


def test_direction_card_is_normalized_in_ask_user_validate_spec():
    """Code enforces only the direction-card skeleton; live option text is left alone."""
    from ComfyArt.api import bot_asks

    live_opts = [
        {"id": "a", "label": "浅灰无缝背景 + 正面站姿半身"},
        {"id": "b", "label": "纯白无缝背景 + 正面全身站姿"},
        {"id": "c", "label": "米白背景 + 侧身微转半身"},
    ]

    # Legacy prompt+options (the $0 miss: id became "_", no placeholder).
    legacy = bot_asks.validate_spec({
        "prompt": STUDIO_DIRECTION_PROMPT,
        "options": live_opts,
        "page_count": 3,
        "allow_skip": False,
    })
    q = legacy["questions"][0]
    assert q["id"] == "studio_direction"
    assert q["prompt"] == STUDIO_DIRECTION_PROMPT
    assert q["placeholder"] == DIRECTION_OTHER_PLACEHOLDER
    assert q["allow_other"] is True
    assert legacy["allow_skip"] is True
    assert legacy["page_count"] == 1
    # Option contents stay the model's live labels — no （推荐） appended in code.
    assert [o["label"] for o in q["options"]] == [o["label"] for o in live_opts]
    assert RECOMMENDED_SUFFIX not in q["options"][0]["label"]


def test_studio_model_entry_forbids_garment_specific_words_and_hardcoded_framing():
    """皇家蓝 / 落肩 / 罗纹领 / beige etc. must not live in the skill."""
    entry = _skill_entry(SKILLS, "studio-model")
    assert _forbidden_hits(entry) == []
    assert _framing_hits(entry) == []
    instr = _studio_model_instructions()
    assert _forbidden_hits(instr) == []
    assert _framing_hits(instr) == []
    # No forbidden vendor / model words in this skill entry.
    for needle in ("GPT Image", "Sunburst", "WaveSpeed", "lovart", "Midjourney", "Flux"):
        assert needle.lower() not in entry.lower(), needle


def test_qa_no_708_on_studio_model():
    _studio_has_no_708(SKILLS)


def test_qa_708_constant_byte_identical_and_clothing_swap_detached():
    _708_const_matches_pinned(SKILLS)
    _clothing_swap_has_no_708(SKILLS)


def test_pins_and_auto_models_unchanged():
    entry = _skill_entry(SKILLS, "studio-model")
    assert STUDIO_EXAMPLES in entry
    assert STUDIO_VIDEO in entry
    assert STUDIO_COVER in entry
    assert "plazaComposerDefault: true" in entry
    # Everything from category: onward (cover, examples, featured, video, presets,
    # plazaComposerDefault, inputs) is pinned. Only the instructions string may
    # change besides the plaza flag. The hashes are literal (#935); no git object.
    ours_tail = entry[entry.find("category:"):]
    assert hashlib.sha256(ours_tail.encode()).hexdigest() == STUDIO_MODEL_TAIL_SHA256
    assert hashlib.sha256(AUTO_MODELS.read_bytes()).hexdigest() == AUTO_MODELS_SHA256
    ours_auto = json.loads(AUTO_MODELS.read_text(encoding="utf-8"))
    assert ours_auto["skills"]["studio-model"] == EXPECTED_STUDIO_MODEL_PIN
    assert ours_auto["skills"]["studio-model"]["model"] == SUNBURST_T2I
    assert ours_auto["skills"]["studio-model"]["edit_model"] == SUNBURST_EDIT
    assert ours_auto["skills"]["clothing-swap"] == EXPECTED_CLOTHING_SWAP_PIN
    assert ours_auto["skills"]["clothing-swap"]["model"] == SUNBURST_EDIT
    assert ours_auto["skills"]["product-to-packaging"] == EXPECTED_PRODUCT_TO_PACKAGING_PIN
    assert ours_auto["skills"]["product-to-packaging"]["model"] == SUNBURST_T2I
    assert ours_auto["skills"]["product-to-packaging"]["edit_model"] == SUNBURST_EDIT
    assert "cover-design-director" not in ours_auto["skills"]  # #1064: unpinned to auto model selection
    assert ours_auto["skills"]["youtube-channel-banner"] == EXPECTED_YOUTUBE_CHANNEL_BANNER_PIN
    assert ours_auto["skills"]["youtube-channel-banner"]["model"] == SUNBURST_T2I
    assert ours_auto["skills"]["youtube-channel-banner"]["edit_model"] == SUNBURST_EDIT
    assert ours_auto["skills"]["portrait-studio"] == EXPECTED_PORTRAIT_STUDIO_PIN
    assert ours_auto["skills"]["portrait-studio"]["model"] == SUNBURST_EDIT
    assert ours_auto["skills"]["portrait-studio"]["resolution"] == "2k"
    assert ours_auto["skills"]["portrait-studio"]["ratio"] == "3:4"
    assert "edit_model" not in ours_auto["skills"]["portrait-studio"]


def test_ai_model_rule5_names_registered_sunburst():
    """#915 Rule 5 must name the registered Sunburst model; the pre-#915 wording must not remain."""
    ours = _skill_entry(SKILLS, "ai-model")
    old = 'pass skill: "ai-model" and shape ids in refs on every generate_image call.'
    new = (
        'pass skill: "ai-model" and shape ids in refs on every generate_image call '
        "(the skill runs on its registered model, GPT Image 2.6 Sunburst)."
    )
    assert new in ours
    assert old not in ours
    assert "5) Refs:" in ours
    assert "GPT Image 2.6 Sunburst" in ours


def test_mutation_red_then_green():
    """A leaked garment-specific word or a re-attached 708 block must fail the locks."""
    # Red: re-attach 708 to studio-model.
    mutated_708 = SKILLS.replace(
        "id: 'studio-model'",
        "id: 'studio-model' + PORTRAIT_SHOTS_708 +",
        1,
    )
    red = False
    try:
        _studio_has_no_708(mutated_708)
    except AssertionError:
        red = True
    assert red, "re-adding 708 to studio-model should fail the detach lock"

    mutated_swap = SKILLS.replace(
        "id: 'clothing-swap'",
        "id: 'clothing-swap' + PORTRAIT_SHOTS_708 +",
        1,
    )
    red = False
    try:
        _clothing_swap_has_no_708(mutated_swap)
    except AssertionError:
        red = True
    assert red, "re-adding 708 to clothing-swap should fail the detach lock"

    mutated_word = SKILLS.replace(
        "visible garment selling points",
        "visible garment selling points 皇家蓝",
        1,
    )
    hits = _forbidden_hits(_skill_entry(mutated_word, "studio-model"))
    assert "皇家蓝" in hits

    # Green: the on-disk tree is unchanged and still passes.
    _studio_has_no_708(SKILLS)
    _708_const_matches_pinned(SKILLS)
    _clothing_swap_has_no_708(SKILLS)
    assert _forbidden_hits(_skill_entry(SKILLS, "studio-model")) == []
    assert SKILLS == (ROOT / "src/skills.ts").read_text(encoding="utf-8")


def test_first_card_reuses_912_same_page_scroll_renderer():
    """Multi-question same-page cards still use #912's scrollCard path (shared UI)."""
    chat = (ROOT / "src/ui/ChatMessage.tsx").read_text(encoding="utf-8")
    css = (ROOT / "src/styles/shell.css").read_text(encoding="utf-8")
    assert "const scrollCard = questions.length > 1 && new Set(questions.map((q) => q.page ?? 1)).size === 1" in chat
    assert "const shown = scrollCard ? questions : onPage" in chat
    assert "onScrollNext" in chat
    assert "data-scroll-card={scrollCard || undefined}" in chat
    body = css.split(".ca-chat__dock .ca-q__body {")[1].split("}")[0]
    assert "max-height: none" in body  # #912 scroll hook kept; #940 second cut adds in-card scrollbar rules
    # Instructions must not hardcode the old page_count 3 / 1 of 3 header.
    instr = _studio_model_instructions()
    assert "page_count" not in instr
    assert "1 of 3" not in instr
    assert "one scrollable card" not in instr


SUNBURST_T2I = "openai/gpt-image-2.6-sunburst/text-to-image"
SUNBURST_EDIT = "openai/gpt-image-2.6-sunburst/edit"

EXPECTED_STUDIO_MODEL_PIN = {
    "feature": "text_to_image",
    "model": SUNBURST_T2I,
    "edit_model": SUNBURST_EDIT,
    "zh": "studio-model 技能固定用 GPT Image 2.6 Sunburst（无参考文生，有参考编辑）",
    "en": "the studio-model skill is pinned to GPT Image 2.6 Sunburst (text-to-image with no reference, edit when a reference is given)",
}

EXPECTED_CLOTHING_SWAP_PIN = {
    "feature": "image_edit",
    "model": SUNBURST_EDIT,
    "zh": "clothing-swap 技能固定用 GPT Image 2.6 Sunburst 编辑",
    "en": "the clothing-swap skill is pinned to GPT Image 2.6 Sunburst edit",
}

EXPECTED_PRODUCT_TO_PACKAGING_PIN = {
    "feature": "text_to_image",
    "model": SUNBURST_T2I,
    "edit_model": SUNBURST_EDIT,
    "zh": "product-to-packaging 技能固定用 GPT Image 2.6 Sunburst（无参考文生，有参考编辑）",
    "en": "the product-to-packaging skill is pinned to GPT Image 2.6 Sunburst (text-to-image with no reference, edit when a reference is given)",
}

EXPECTED_YOUTUBE_CHANNEL_BANNER_PIN = {
    "feature": "text_to_image",
    "model": SUNBURST_T2I,
    "edit_model": SUNBURST_EDIT,
    "zh": "youtube-channel-banner 技能固定用 GPT Image 2.6 Sunburst（无参考文生，有参考编辑）",
    "en": "the youtube-channel-banner skill is pinned to GPT Image 2.6 Sunburst (text-to-image with no reference, edit when a reference is given)",
}

EXPECTED_PORTRAIT_STUDIO_PIN = {
    "feature": "image_edit",
    "model": SUNBURST_EDIT,
    "resolution": "2k",
    "ratio": "3:4",
    "zh": "portrait-studio 技能固定用 GPT Image 2.6 Sunburst 编辑（2K，3:4）",
    "en": "the portrait-studio skill is pinned to GPT Image 2.6 Sunburst edit at 2K 3:4",
}
