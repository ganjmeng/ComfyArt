"""#1148: a mark engraved on a product is not a logo task, and a size lock
skips a model whose schema or supported sizes cannot hit the locked ratio
within ±1%. Mocked catalog only — no WaveSpeed, DeepSeek, Replicate, or kie call.
"""
from __future__ import annotations

import asyncio
import uuid

import pytest

from ComfyArt.api import paid_guard, wavespeed
from ComfyArt.api.auto_models import choose, note
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import GUARD_CHAT_ID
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


def test_product_still_life_photo_stays_off_the_logo_row_before_size_lock():
    schemas = {
        RECRAFT: _schema(["1:1", "4:3"]),
        FLARE: _schema(["1:1", "3:2", "4:3"]),
    }
    prompts = (
        "Luxury product still-life photograph for a premium specialty coffee equipment brand. "
        'The exact wordmark "KuroBrew" is engraved in small clean sans-serif letters on the kettle body.',
        'The wordmark "Northlight" is embossed in widely spaced serif characters on the ceramic lamp base.',
    )
    for prompt in prompts:
        for canvas_args in ({}, {"size_lock": True, "width": 2048, "height": 1366, "ratio": "3:2"}):
            model, quote = canvas.quote_route("generate_image", {"prompt": prompt, **canvas_args}, catalog=schemas)
            choice = quote["_model_choice"]
            assert model == FLARE and choice["category"] == "default", choice
            assert RECRAFT not in choice["reason"]["en"], choice


@pytest.mark.parametrize(("prompt", "model", "category"), [
    ("An embossed wordmark\non the ceramic lamp base.", FLARE, "default"),
    ('The wordmark "N" is engraved\non the kettle body.', FLARE, "default"),
    ('A wordmark "N" is engraved in small clean sans-serif letters on a white background with soft shadows.',
     RECRAFT, "logo"),
    ('A wordmark "N" is engraved in small clean sans-serif letters on a paper bag with soft shadows.',
     FLARE, "default"),
], ids=["wrapped-noun", "wrapped-application", "background-with-shadows", "paper-bag-with-shadows"])
def test_wordmark_host_uses_the_noun_and_preserves_soft_wraps(prompt, model, category):
    choice = choose("text_to_image", prompt, None, load_config())
    assert (choice["model"], choice["category"]) == (model, category), choice


@pytest.mark.parametrize(("mark", "host", "model", "category"), [
    pytest.param("wordmark", "a plain white background with soft shadows", RECRAFT, "logo", id="modified-background"),
    pytest.param("wordmark", "a matte black backdrop with soft shadows", RECRAFT, "logo", id="modified-backdrop"),
    pytest.param("wordmark", "a black background tile with soft shadows", FLARE, "default", id="background-tile"),
    pytest.param("standalone wordmark", "a white background beneath a spotlight", RECRAFT, "logo", id="background-light"),
    pytest.param("standalone wordmark", "a white background bordered by a fine black line", RECRAFT, "logo", id="background-border"),
    pytest.param("wordmark", "a black background tile beneath a spotlight", FLARE, "default", id="lit-background-tile"),
])
def test_applied_wordmark_distinguishes_a_design_ground_from_a_physical_host(mark, host, model, category):
    schemas = {RECRAFT: _schema(["1:1"]), FLARE: _schema(["1:1"])}
    args = {"prompt": f'A {mark} "N" is engraved in small clean sans-serif letters on {host}.'}
    choice = canvas.select_model("generate_image", args, catalog=schemas)
    routed_model, quote = canvas.quote_route("generate_image", args, catalog=schemas)
    assert (choice["model"], choice["category"]) == (model, category), choice
    assert (routed_model, quote["_model_choice"]["category"]) == (model, category), quote


def test_logo_design_prompt_still_uses_the_logo_row():
    cfg = load_config()
    for prompt in (
        LOGO_BRIEF,
        "a wordmark for a cafe, flat",
        "Minimal logo for a tea brand",
        "字标设计，咖啡店",
        "Design an engraved wordmark for a jeweler",
        'Design a standalone wordmark "KuroBrew" in small clean sans-serif letters on a plain white background.',
        'A wordmark "KuroBrew" is engraved in small clean sans-serif letters on a white background.',
        'A wordmark "KuroBrew" is engraved in small clean sans-serif letters. On the kettle body is a dial.',
        'A wordmark "KuroBrew" is engraved in small clean sans-serif letters; on the kettle body is a dial.',
        'A wordmark "KuroBrew" is engraved in small clean sans-serif letters and show a dial on the kettle body.',
        'A wordmark "KuroBrew" is engraved in small clean sans-serif letters\nOn the kettle body is a dial.',
        "Design a\nwordmark on a kettle body.",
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
    assert RECRAFT in locked["reason"]["zh"]
    display_note = note(locked)
    assert RECRAFT not in display_note and FLARE not in display_note, display_note
    assert display_note.count("Recraft V3") == 2, display_note
    assert display_note.count("GPT Image 2.6 Flare") == 2, display_note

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


def test_quoted_wordmark_printed_on_an_object_is_not_a_logo():
    """A quoted name between the mark and printed/engraved must not hide the on-object relation."""
    cfg = load_config()
    choice = choose("text_to_image", 'A wordmark "KuroBrew" printed on the kettle body', None, cfg)
    assert choice["category"] != "logo", choice
    assert choice["model"] != RECRAFT, choice
    assert "size_lock" not in choice


def test_design_a_quoted_wordmark_still_uses_the_logo_row():
    cfg = load_config()
    choice = choose("text_to_image", 'design a wordmark "KuroBrew"', None, cfg)
    assert choice["category"] == "logo", choice
    assert choice["model"] == RECRAFT, choice


def _empty_catalog():
    saved = dict(wavespeed._catalog)
    wavespeed._catalog.clear()
    wavespeed._catalog.update({"at": 0.0, "models": {}})
    return saved


def _restore_catalog(saved: dict) -> None:
    wavespeed._catalog.clear()
    wavespeed._catalog.update(saved)


def _run_generate(monkeypatch, prompt: str, **extra):
    async def submit(action, args, project, timeout, chat=""):
        return {"ids": ["shape:g1"]}

    async def no_approval(label):
        return None

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", no_approval)
    chat = paid_guard.noturn_key(f"logo-1148-{uuid.uuid4().hex}")
    token = GUARD_CHAT_ID.set(chat)
    try:
        return asyncio.run(canvas.TOOLS["generate_image"]["handler"]({
            "prompt": prompt, "size_lock": True, "width": 2048, "height": 1366, "ratio": "3:2", **extra,
        }))
    finally:
        GUARD_CHAT_ID.reset(token)
        paid_guard.TURNS.pop(chat, None)


def test_size_lock_loads_catalog_when_the_cache_is_empty(monkeypatch):
    """A cold cache still skips a row once the mocked catalog() returns schemas."""
    saved = _empty_catalog()
    called = {"n": 0}
    cannot = {
        RECRAFT: _schema(["1:1", "16:9", "9:16", "4:3", "3:4"], ["1024x1024", "1365x1024"]),
        FLARE: _schema(["1:1", "3:2", "4:3", "16:9"]),
    }

    async def fake_catalog(refresh=False):
        assert wavespeed.cached_models() == {}
        called["n"] += 1
        # Real catalog() stores what it loaded; resolve_model_choice then sees it.
        wavespeed._catalog["models"] = cannot
        wavespeed._catalog["at"] = 1.0
        return cannot

    monkeypatch.setattr(wavespeed, "catalog", fake_catalog)
    try:
        out = _run_generate(monkeypatch, LOGO_BRIEF)
    finally:
        _restore_catalog(saved)
    assert called["n"] == 1
    assert out.get("status") != "failed", out
    choice = out["model_choice"]
    assert choice["model"] != RECRAFT, choice
    assert choice["model"] == FLARE
    assert "1%" in choice["reason"]["en"]


def test_size_lock_keeps_the_pick_when_the_catalog_raises(monkeypatch):
    """A failed catalog load does not block generation and says the ratio was not checked."""
    saved = _empty_catalog()

    async def broken_catalog(refresh=False):
        raise RuntimeError("catalog down")

    monkeypatch.setattr(wavespeed, "catalog", broken_catalog)
    try:
        out = _run_generate(monkeypatch, LOGO_BRIEF)
    finally:
        _restore_catalog(saved)
    assert isinstance(out, dict)
    assert out.get("status") != "failed", out
    assert out.get("ids") == ["shape:g1"]
    choice = out["model_choice"]
    assert choice["model"] == RECRAFT and choice["category"] == "logo", choice
    assert "catalog unavailable, ratio not verified" in choice["reason"]["en"]
    assert "catalog unavailable, ratio not verified" in choice.get("note", "")
