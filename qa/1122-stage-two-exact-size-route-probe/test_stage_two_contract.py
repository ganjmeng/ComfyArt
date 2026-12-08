"""Offline #32 stage-two quote design, using the product routing entry points."""
import json
import os
from pathlib import Path

import pytest

from ComfyArt.api import wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.skill_size import provider_submit
from ComfyArt.bot.skill_output import apply_generate

FIXTURE = Path(__file__).with_name("stage-two-cases.json")
QWEN_EDIT = "wavespeed-ai/qwen-image-2.0/edit"


@pytest.mark.parametrize("index", [0, 1])
def test_edit_routes_match_the_measured_candidate_contract(index):
    case = json.loads(FIXTURE.read_text())["outputs"][index]
    historical_models = json.loads(Path("tests/fixtures/wavespeed_catalog_subset.json").read_text())
    # A mock shape id represents the accepted, real RGBA bytes in the later native replay.
    args = {
        "skill": "game-art", "ratio": case["ratio"], "stage": 2, "count": 1,
        "width": case["target_pixels"][0], "height": case["target_pixels"][1],
        "prompt": case["background_prompt"], "refs": ["shape:verified-alpha"],
        "ref_modes": ["content"], "output_format": "png",
    }
    shaped = apply_generate(args, current_skill="game-art", user_text=case["continuation_brief"])
    width, height = case["current_router_pixels"]
    assert (shaped["width"], shaped["height"]) == (width, height)
    assert shaped["count"] == 1 and shaped["refs"] == ["shape:verified-alpha"]
    route = canvas.quote_route("generate_image", shaped, catalog=historical_models)
    assert route and route[0] == QWEN_EDIT
    send_fields = provider_submit(wavespeed._schema(historical_models[QWEN_EDIT]), width, height, QWEN_EDIT)
    assert send_fields == {"size": f"{width}*{height}"}
    assert route[1]["images"] == ["ref-1"] and not route[1].get("refs")
    assert not route[1].get("param_blocked")


@pytest.mark.parametrize("index", [0, 1])
def test_dimension_only_arguments_preserve_both_exact_quote_targets(index):
    case = json.loads(FIXTURE.read_text())["outputs"][index]
    models = json.loads(Path("tests/fixtures/wavespeed_catalog_subset.json").read_text())
    width, height = case["target_pixels"]
    # Canvas ratio follows the requested pixels. The 9:16 default is not a substitute
    # for a size already fixed by the original brief and this one-asset continuation.
    continuation = case["continuation_brief"].replace("9:16", "").replace("16:9", "")
    args = apply_generate({
        "skill": "game-art", "stage": 2, "count": 1, "width": width, "height": height,
        "prompt": case["background_prompt"], "refs": ["shape:verified-alpha"],
        "ref_modes": ["content"], "output_format": "png",
    }, current_skill="game-art", user_text=continuation)
    assert (args["width"], args["height"]) == (width, height)
    assert args["size_lock"] and args["refs"] == ["shape:verified-alpha"] and args["count"] == 1

    result = canvas.quote_route("generate_image", args, catalog=models)
    assert result and result[0] == QWEN_EDIT
    fields = provider_submit(wavespeed._schema(models[QWEN_EDIT]), width, height, QWEN_EDIT)
    assert {**fields, "images": result[1]["images"]} == case["provider_requirements_before_payment"]
    assert not result[1].get("param_blocked")
