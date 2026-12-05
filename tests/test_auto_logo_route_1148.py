"""#1148: a mark engraved on a product is not a logo task, and a size lock
skips a model whose schema or supported sizes cannot hit the locked ratio
within ±1%. Mocked catalog only — no WaveSpeed, DeepSeek, Replicate, or kie call.
"""
from __future__ import annotations

from ComfyArt.api.auto_models import choose
from ComfyArt.api.wavespeed import load_config

RECRAFT = "recraft-ai/recraft-v3"
FLARE = "openai/gpt-image-2.6-flare/text-to-image"

ON_PRODUCT = (
    "Product still life of a matte black cold-brew bottle on a stone surface, "
    "soft side light, an engraved KuroBrew wordmark on the glass."
)
ON_PRODUCT_ZH = "磨砂黑冷萃瓶静物，柔和侧光，瓶身刻有 KuroBrew 字标。"
LOGO_BRIEF = "Design a logo for a tea brand"


def _schema(ratios: list[str], sizes: list[str] | None = None) -> dict:
    record = {"api_schema": {"api_schemas": [{"request_schema": {"properties": {
        "aspect_ratio": {"enum": list(ratios)},
    }}}]}}
    if sizes is not None:
        record["supported_sizes"] = list(sizes)
    return record


def test_on_product_wordmark_does_not_use_the_logo_row():
    cfg = load_config()
    for prompt in (ON_PRODUCT, ON_PRODUCT_ZH):
        choice = choose("text_to_image", prompt, None, cfg)
        assert choice["category"] != "logo", (prompt, choice)
        assert choice["model"] != RECRAFT, (prompt, choice)
        assert choice["auto"] is True


def test_logo_design_prompt_still_uses_the_logo_row():
    cfg = load_config()
    for prompt in (
        LOGO_BRIEF,
        "a wordmark for a cafe, flat",
        "Minimal logo for a tea brand",
        "字标设计，咖啡店",
        "Design an engraved wordmark for a jeweler",
    ):
        choice = choose("text_to_image", prompt, None, cfg)
        assert choice["category"] == "logo", (prompt, choice)
        assert choice["model"] == RECRAFT, (prompt, choice)


def test_size_lock_skips_a_model_that_cannot_hit_three_by_two():
    """3:2 (2048×1366) is about 11% off Recraft's 4:3 sizes, so Auto falls through.

    The same model stays when its schema or its supported sizes include 3:2.
    """
    cfg = load_config()
    cannot = {
        RECRAFT: _schema(["1:1", "16:9", "9:16", "4:3", "3:4"], ["1024x1024", "1365x1024", "1024x1365"]),
        FLARE: _schema(["1:1", "3:2", "4:3", "16:9"]),
    }
    locked = choose(
        "text_to_image", LOGO_BRIEF, None, cfg,
        size_lock=True, width=2048, height=1366, ratio="3:2", schemas=cannot,
    )
    assert locked["model"] != RECRAFT, locked
    assert locked["model"] == cfg["features"]["text_to_image"]["default"] == FLARE
    assert locked["category"] == "default"
    assert RECRAFT in locked["reason"]["en"] and "3:2" in locked["reason"]["en"]
    assert "1%" in locked["reason"]["en"] and "1%" in locked["reason"]["zh"]

    # 4:3 is in the schema, so the same lock does not skip the logo row.
    four_three = choose(
        "text_to_image", LOGO_BRIEF, None, cfg,
        size_lock=True, width=2048, height=1536, ratio="4:3", schemas=cannot,
    )
    assert four_three["model"] == RECRAFT and four_three["category"] == "logo", four_three

    # Aspect enum is only 4:3, but a supported pixel size is 3:2 within 1%.
    by_size = choose(
        "text_to_image", LOGO_BRIEF, None, cfg,
        size_lock=True, width=2048, height=1366, ratio="3:2",
        schemas={RECRAFT: _schema(["4:3"], ["2048x1366"])},
    )
    assert by_size["model"] == RECRAFT and by_size["category"] == "logo", by_size

    # Schema says 3:2 is accepted. No model-name exception.
    can = {RECRAFT: _schema(["1:1", "3:2", "4:3"])}
    kept = choose(
        "text_to_image", LOGO_BRIEF, None, cfg,
        size_lock=True, width=2048, height=1366, ratio="3:2", schemas=can,
    )
    assert kept["model"] == RECRAFT and kept["category"] == "logo", kept


def test_unlocked_calls_match_the_main_routes():
    """Width, height, ratio, and schema data do nothing until size_lock is set."""
    cfg = load_config()
    schemas = {RECRAFT: _schema(["4:3"], ["1365x1024"])}
    cases = [
        ("Minimal logo for a tea brand", "logo", RECRAFT),
        ("a wordmark for a cafe, flat", "logo", RECRAFT),
        ("flat brand mark of a fox", "logo", RECRAFT),
        ("a cup of coffee on a table", "default", FLARE),
        ('Movie poster with the headline "SUMMER"', "poster_text", FLARE),
        ("Anime girl under cherry blossoms", "anime_art", "midjourney/text-to-image"),
        ("studio product photography of white sneakers", "photoreal", "bytedance/seedream-v5.0-pro"),
    ]
    for prompt, category, model in cases:
        plain = choose("text_to_image", prompt, None, cfg)
        decorated = choose(
            "text_to_image", prompt, None, cfg,
            width=2048, height=1366, ratio="3:2", schemas=schemas,
        )
        assert plain["category"] == category and plain["model"] == model, (prompt, plain)
        assert decorated["category"] == plain["category"] and decorated["model"] == plain["model"]

    # #1058: a photoreal product photo that merely prints a logo stays off the logo row.
    anchor = (
        "Photorealistic commercial studio product photography of a matte mist-blue tumbler "
        "with a subtle AEROBREW logo printed on the lower body, soft studio lighting."
    )
    photo = choose("text_to_image", anchor, None, cfg)
    assert photo["category"] != "logo" and photo["model"] != RECRAFT

    # #1067: a UI board that mentions icons and vector UI stays off the logo row.
    board = "A mobile app UI kit board with icon buttons, tab bar icons and flat vector UI components"
    ui = choose("text_to_image", board, None, cfg)
    assert ui["category"] != "logo" and ui["model"] != RECRAFT
