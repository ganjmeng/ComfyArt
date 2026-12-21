"""Agent selection and quotes respect the routed endpoint's reference capacity."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from ComfyArt.api import wavespeed
from ComfyArt.api.mcp_tools import canvas


CATALOG = json.loads((Path(__file__).parent / "fixtures/wavespeed_catalog_subset.json").read_text(encoding="utf-8"))
AUTO_EDIT = "google/nano-banana-2.1/edit"


@pytest.mark.parametrize("cached,base", [(False, False), (True, True)])
def test_auto_edit_accepts_14_images_and_blocks_15(monkeypatch, cached, base):
    monkeypatch.setitem(wavespeed._catalog, "models", CATALOG if cached else {})
    catalog = None if cached else CATALOG
    args = {"prompt": "Make a collage", "refs": [f"shape:ref-{i}" for i in range(14 - int(base))]}
    if base:
        args["base"] = "shape:base"

    choice = canvas.select_model("generate_image", args, catalog=catalog)
    model, inputs = canvas.quote_route("generate_image", args, catalog=catalog)
    assert choice["auto"] is True
    assert choice["edit_model"] == model == AUTO_EDIT
    assert len(inputs["images"]) == 14

    overflow = {**args, "refs": [*args["refs"], "shape:overflow"]}
    choice = canvas.select_model("generate_image", overflow, catalog=catalog)
    model, inputs = canvas.quote_route("generate_image", overflow, catalog=catalog)
    assert choice["category"] == "reference_limit"
    block = choice["block"]
    assert (model, inputs) == ("", {"param_blocked": block})
    assert block["kind"] == "tooManyReferences"
    assert block["submitted"] is block["generation_succeeded"] is False
    assert "14" in block["user_message"] and "15" in block["user_message"]


def test_unbased_structure_guides_are_not_limited_by_the_edit_schema():
    edit = deepcopy(CATALOG[AUTO_EDIT])
    wavespeed._schema(edit)["properties"]["images"]["maxItems"] = 1
    catalog = {**CATALOG, AUTO_EDIT: edit}
    args = {"prompt": "Use these guides", "refs": ["shape:edges", "shape:tiles"], "ref_modes": ["canny", "tile"]}

    choice = canvas.select_model("generate_image", args, catalog=catalog)
    _, inputs = canvas.quote_route("generate_image", args, catalog=catalog)
    assert "block" not in choice
    assert "param_blocked" not in inputs
    # A missing role defaults to content. It must not be mistaken for an all-control job.
    args["ref_modes"] = ["canny"]
    assert canvas.select_model("generate_image", args, catalog=catalog)["block"]["kind"] == "tooManyReferences"


def test_single_input_limit_does_not_override_an_images_list():
    assert wavespeed.reference_capacity({"image": {}}) == 1
    assert wavespeed.reference_capacity({"image": {}, "images": {"maxItems": 4}}) == 4
    assert wavespeed.reference_capacity({"images": {}}) is None


async def test_direct_edit_rejects_overflow_before_processing_media(monkeypatch):
    model = "alibaba/qwen-image-3.0/edit"
    inputs = {
        "feature": "image_edit", "model": model, "prompt": "Combine these images",
        "image": "base.png", "images": ["first.png", "second.png", "third.png"],
        "prep": [None, "recolor", None, None], "confirmed": True,
    }

    async def local_catalog():
        return CATALOG

    def unexpected_media_work(*args, **kwargs):
        pytest.fail("Capacity validation must run before provider access or media processing")

    monkeypatch.setattr(wavespeed, "catalog", local_catalog)
    monkeypatch.setattr(wavespeed, "_check_limits", lambda: None)
    for method in ("_headers", "_prepare", "_media"):
        monkeypatch.setattr(wavespeed, method, unexpected_media_work)

    with pytest.raises(wavespeed.WaveSpeedError) as priced:
        await wavespeed.priced_inputs(model, inputs)
    with pytest.raises(wavespeed.WaveSpeedError) as submitted:
        await wavespeed.submit(inputs)

    for error in (priced.value, submitted.value):
        assert (error.status, error.kind) == (400, "tooManyReferences")
        assert "4" in str(error) and "3" in str(error)
