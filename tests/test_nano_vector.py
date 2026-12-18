"""Offline checks for explicit Nano Banana 3 vector requests."""
import asyncio
import json
from pathlib import Path

import pytest

from ComfyArt.api import gif_image, svg_image, wavespeed

VECTOR = "google/nano-banana-3/text-to-vector"
CATALOG = json.loads((Path(__file__).parent / "fixtures/wavespeed_catalog_subset.json").read_text())


def test_native_vector_uses_schema_without_format_or_gpt_tiers():
    args = {
        "model": VECTOR, "prompt": "A logo reading GIF", "output_format": "png",
        "refs": ["https://example.com/style.png"],
        "params": {"aspect_ratio": "3:4", "output_format": "svg", "quality": "high", "resolution": "4k"},
    }
    assert not gif_image.requests_gif(args)
    routed = svg_image.route(args)
    assert not gif_image.requests_gif(routed)
    assert routed["model"] == VECTOR and routed["feature"] == "text_to_image"
    assert routed["params"] == {"aspect_ratio": "3:4"}
    assert "output_format" not in routed and "GPT" not in routed["svg_note"]
    assert args["params"]["quality"] == "high"
    schema = CATALOG[VECTOR]["api_schema"]["api_schemas"][0]["request_schema"]
    payload = asyncio.run(wavespeed.build_payload(None, schema, routed, VECTOR))
    assert payload == {"prompt": args["prompt"], "images": args["refs"], "aspect_ratio": "3:4"}


def test_vector_choice_and_quote_do_not_inherit_gpt_surcharge(monkeypatch):
    async def catalog(refresh=False):
        return CATALOG

    async def quote(model, inputs):
        assert model == VECTOR and "output_format" not in inputs
        return 0.123, "estimate"

    monkeypatch.setattr(wavespeed, "catalog", catalog)
    monkeypatch.setattr(wavespeed, "quote", quote)
    monkeypatch.setattr(wavespeed, "confirm_usd", lambda: 1)
    choice = svg_image.choice(VECTOR)
    assert choice["model"] == VECTOR and not choice["auto"]
    assert svg_image.local_usd(VECTOR) is None
    estimate = asyncio.run(wavespeed.estimate({"model": VECTOR, "feature": "text_to_image", "prompt": "logo"}))
    assert estimate["price"] == 0.123
    assert estimate["svg"]["addon_usd"] == 0 and estimate["svg"]["priced_as"] == "vector"
    assert svg_image.route({"prompt": "SVG logo"})["model"] == svg_image.FLARE
    assert svg_image.local_usd(svg_image.FLARE) == 0.07


@pytest.mark.parametrize("extra", [{"feature": "image_edit"}, {"mask": "mask.png"}, {"count": 2}])
def test_vector_rejects_edit_mask_and_multiple_outputs(extra):
    routed = svg_image.route({"model": VECTOR, "prompt": "logo", **extra})
    assert routed["svg_error"]["kind"] == ("svgCount" if "count" in extra else "svgEdit")
