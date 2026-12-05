"""Animation tool quote and relay agree with the WaveSpeed request captured over local HTTP."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ComfyArt.api import wavespeed
from ComfyArt.api.mcp_tools import canvas
import test_wavespeed as provider_fixture
from test_wavespeed import ws  # noqa: F401

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "wavespeed_catalog_subset.json").read_text())

WAN = "alibaba/wan-3.0/image-to-video"
DEFAULT = "wavespeed-ai/minimax-h3/image-to-video"
REQUEST = {"id": "shape:first", "prompt": "Drift the light", "duration": 4,
           "ratio": "3:4", "generate_audio": False, "last_frame": "shape:last"}


@pytest.fixture
async def provider(ws, monkeypatch):
    models = [meta for meta in provider_fixture.MODELS if meta["model_id"] not in {DEFAULT, WAN}]
    monkeypatch.setattr(provider_fixture, "MODELS", [*models, FIXTURE[DEFAULT], FIXTURE[WAN]])
    ws["prices"][WAN] = 0.18
    await wavespeed.catalog()
    return ws


async def test_animation_quote_and_submit_preserve_approved_options(provider, monkeypatch):
    chosen, quoted = canvas.quote_route("animate_image", REQUEST)
    assert chosen == WAN
    assert (await wavespeed.quote(chosen, quoted)) == (0.18, "quote")
    actual_price, = provider["quotes"]
    assert actual_price == {"model_id": WAN, "input": {
        "duration": 4, "aspect_ratio": "3:4", "generate_audio": False,
        "image": "image", "last_image": "last_image",
    }}

    first = provider_fixture._input_file("first.png", provider_fixture._png(8, 6))
    last = provider_fixture._input_file("last.png", provider_fixture._png(7, 9))
    approval = {"model": WAN, "max_usd": 0.18}
    source = {"shape_id": "shape:first", "asset_id": "asset:first", "kind": "image", "src": first}

    async def allow_ask(_label):
        return None

    async def browser(action, args, _project, _timeout, **_context):
        assert action == "animate_image"
        assert args["_approved_source"] == source and args["id"] == source["shape_id"]
        assert args["last_frame"] == "shape:last"
        assert args["_animation_constraints"] == approval
        task = await wavespeed.submit({
            "feature": "image_to_video", "model": args["model"], "prompt": args["prompt"],
            "image": first, "last_image": last, "ratio": args["ratio"], "duration": args["duration"],
            "params": {"generate_audio": args["generate_audio"]},
            "animation_constraints": args["_animation_constraints"], "confirmed": True,
        })
        return {"ids": [task], "model": WAN}

    monkeypatch.setattr(canvas, "maybe_ask_run_approval", allow_ask)
    monkeypatch.setattr(canvas, "submit_command", browser)
    result = await canvas.TOOLS["animate_image"]["handler"]({
        **REQUEST, "_approved_animation": approval, "_approved_source": source,
    })
    assert result["ids"] == ["task1"]
    assert result["model_choice"] == {"hidden": True} and "model" not in result
    assert provider["quotes"] == [actual_price, actual_price]
    ((model, payload),) = provider["submits"]
    assert model == WAN
    assert {key: payload[key] for key in ("duration", "aspect_ratio", "generate_audio")} == {
        "duration": 4, "aspect_ratio": "3:4", "generate_audio": False,
    }
    assert provider["upload_bodies"][payload["image"]] == provider_fixture._png(8, 6)
    assert provider["upload_bodies"][payload["last_image"]] == provider_fixture._png(7, 9)


@pytest.mark.parametrize("extra", [
    {"ratio": "7:5"},
    {"refs": ["shape:must_keep"]},
    {"model": DEFAULT},
    {"generate_audio": "false"},
])
async def test_unsupported_animation_options_block_quote_and_relay(provider, monkeypatch, extra):
    def unexpected(*_args, **_kwargs):
        pytest.fail("invalid options must stop before Ask and browser relay")

    monkeypatch.setattr(canvas, "maybe_ask_run_approval", unexpected)
    monkeypatch.setattr(canvas, "submit_command", unexpected)
    args = {**REQUEST, **extra}
    model, result = canvas.quote_route("animate_image", args)
    assert not model and result["param_blocked"]["submitted"] is False
    result = await canvas.TOOLS["animate_image"]["handler"](args)
    assert result["submitted"] is False and result["kind"] == "animationOptionUnsupported"
    assert provider["quotes"] == provider["submits"] == []


@pytest.mark.parametrize("variant,kind", [
    ("model", "animationModelChanged"),
    ("options", "animationOptionUnsupported"),
    ("price", "animationPriceChanged"),
])
async def test_animation_provider_blocks_drift_before_upload(provider, variant, kind):
    first = provider_fixture._input_file("poster.png", provider_fixture._png(8, 6))
    args = {"feature": "image_to_video", "model": DEFAULT if variant == "model" else WAN,
            "image": first, "last_image": first, "ratio": "7:5" if variant == "options" else "3:4",
            "duration": 4, "params": {"generate_audio": False},
            "animation_constraints": {"model": WAN, "max_usd": 0.10}, "confirmed": True}
    if variant == "price":
        provider["prices"][WAN] = 0.10
        assert await wavespeed.quote(WAN, args) == (0.10, "quote")
        provider["prices"][WAN] = 0.18
    with pytest.raises(wavespeed.WaveSpeedError) as error:
        await wavespeed.submit(args)
    assert error.value.kind == kind
    assert provider["uploads"] == 0 and provider["submits"] == []


def test_legacy_animation_quote_has_three_second_loop():
    model, inputs = canvas.quote_route("animate_image", {"id": "shape:first", "prompt": "Move"}, catalog={})
    assert model in {row["id"] for row in canvas.load_config()["features"]["image_to_video"]["models"]}
    assert inputs["duration"] == 3 and inputs["image"] == inputs["last_image"] == "shape:first"
    assert "animation_constraints" not in inputs
