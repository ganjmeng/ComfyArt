"""Keep an explicit edit model, references and pixel contract through price and dispatch."""

import asyncio
import json
from pathlib import Path

import pytest

from ComfyArt.api import wavespeed
from ComfyArt.api.mcp_tools import canvas
from test_linkedin_size_707 import SENT, _run, relay  # noqa: F401


EDIT = "bytedance/seedream-v4.5/edit"
FLARE_EDIT = "openai/gpt-image-2.6-flare/edit"
CATALOG = json.loads((Path(__file__).parent / "fixtures/wavespeed_catalog_subset.json").read_bytes())


@pytest.mark.parametrize("reference", [{"refs": ["shape:after"]}, {"base": "shape:after"}])
def test_exact_named_edit_quote_and_relay_share_model_pixels_and_source(relay, monkeypatch, reference):
    args = {"model": EDIT, "prompt": "Restore the desk", "width": 2048, "height": 2048, **reference}
    model, quote = canvas.quote_route("generate_image", args, catalog=CATALOG)
    schema = wavespeed._schema(CATALOG[EDIT])
    assert schema["properties"]["size"] == {
        "description": "The size of the generated image in pixels (width*height).",
        "minimum": 64, "maximum": 16384, "type": "string", "x-hidden": True,
    }
    assert schema["required"] == ["prompt", "images"]
    assert model == EDIT
    assert asyncio.run(wavespeed.priced_inputs(model, quote)) == {"size": "2048*2048", "images": ["ref-1"]}

    result = _run("generate_image", **args)
    [(action, sent)] = SENT
    assert action == "generate_image"
    assert sent["edit_model"] == model and "model" not in sent
    assert sent["size_candidates"] == [model] and sent["size_lock"] is True
    assert (sent["width"], sent["height"]) == (2048, 2048)
    assert all(sent[key] == value for key, value in reference.items())
    assert result["model_choice"]["model"] == model and result["provider_submit"] == {"size": "2048*2048"}

    async def media(_session, ref):
        assert ref == "shape:after"
        return "https://example.test/after.png"

    monkeypatch.setattr(wavespeed, "_media", media)
    payload = asyncio.run(wavespeed.build_payload(None, schema, {
        "width": sent["width"], "height": sent["height"], "prompt": sent["prompt"], "images": ["shape:after"]
    }, sent["edit_model"]))
    assert payload == {"size": "2048*2048", "prompt": "Restore the desk", "images": ["https://example.test/after.png"]}


def test_one_reference_without_a_model_keeps_the_existing_default(relay):
    args = {"prompt": "Restore the desk", "width": 2048, "height": 2048, "refs": ["shape:after"]}
    model, quote = canvas.quote_route("generate_image", args, catalog=CATALOG)
    assert model == FLARE_EDIT and quote["images"] == ["ref-1"]
    result = _run("generate_image", **args)
    assert result["model_choice"]["model"] == FLARE_EDIT
    assert "edit_model" not in SENT[-1][1] and "model" not in SENT[-1][1]


@pytest.mark.parametrize("args, phrase", [
    ({"model": FLARE_EDIT, "refs": ["shape:after"]}, "cannot output"),
    ({"model": EDIT}, "requires a reference"),
    ({"model": EDIT, "refs": ["shape:after"], "ref_modes": ["canny"]}, "structure-control"),
    ({"model": EDIT, "refs": [f"shape:{i}" for i in range(11)]}, "cannot accept all"),
])
def test_incompatible_named_edit_blocks_quote_and_submit_without_fallback(relay, args, phrase):
    args = {"prompt": "Restore the desk", "width": 2048, "height": 2048, **args}
    model, quote = canvas.quote_route("generate_image", args, catalog=CATALOG)
    assert model == "" and phrase in quote["param_blocked"]["error"]
    result = _run("generate_image", **args)
    assert result["submitted"] is False and phrase in result["error"] and not SENT


def test_missing_catalog_and_exact_named_edit_do_not_price_the_default(relay, monkeypatch):
    monkeypatch.setattr(wavespeed, "cached_models", lambda: {})
    args = {"model": EDIT, "prompt": "Restore the desk", "width": 2048, "height": 2048, "refs": ["shape:after"]}
    model, price = canvas.quote_route("generate_image", args)
    assert model == "" and price["param_blocked"]["submitted"] is False
    refused = asyncio.run(canvas._relay_run("generate_image", args, EDIT, 8))
    assert refused["submitted"] is False and refused["model"] == EDIT
    assert not SENT


def test_reference_edit_without_an_exact_size_has_a_named_edit_mapping(relay):
    args = {"model": EDIT, "prompt": "Restore the desk", "refs": ["shape:after"]}
    model, payload = canvas.quote_route("generate_image", args, catalog=CATALOG)
    assert model == EDIT and payload["images"] == ["ref-1"]
    result = _run("generate_image", **args)
    assert result["model_choice"]["model"] == EDIT
    assert SENT[-1][1]["edit_model"] == EDIT and "model" not in SENT[-1][1]


def test_explicit_exact_edit_does_not_use_the_dense_typography_auto_route(relay):
    args = {"prompt": "Edit this dense typography guideline sheet", "refs": ["shape:after"],
            "width": 2048, "height": 2048}
    auto_model, _ = canvas.quote_route("generate_image", args, catalog=CATALOG)
    assert auto_model == "openai/gpt-image-2/edit"

    named_args = {**args, "model": EDIT}
    model, _ = canvas.quote_route("generate_image", named_args, catalog=CATALOG)
    assert model == EDIT
    assert _run("generate_image", **named_args)["model_choice"]["model"] == model
    assert SENT[-1][1]["edit_model"] == model
