"""Video mode conflicts must be visible before pricing or uploading any earlier reference."""
import pytest

from ComfyArt.api import wavespeed
from ComfyArt.bot import plan_quote
from ComfyArt.api.mcp_tools import canvas
from test_wavespeed import _input_file, uncurated, ws  # noqa: F401


def invalid_modes():
    for key, limit in (("reference_images", 9), ("reference_videos", 3), ("reference_audios", 3)):
        yield {key: ["shape:r"] * (limit + 1)}, key
    yield {"reference_images": "shape:id"}, "reference_images"
    for key in ("first_frame", "last_frame", "motion_video", "speech_audio"):
        yield {"reference_videos": ["shape:v"], key: "shape:s"}, key
    for key in ("motion_video", "speech_audio"):
        yield {key: "shape:s"}, "first_frame"
        yield {"first_frame": "shape:i", "last_frame": "shape:f", key: "shape:s"}, "last_frame"
    yield {"first_frame": "shape:i", "motion_video": "shape:m", "speech_audio": "shape:a"}, "speech_audio"


async def test_invalid_video_modes_do_not_reach_relay(monkeypatch):
    monkeypatch.setattr(canvas, "_relay_run", lambda *_: pytest.fail("invalid video reached canvas"))
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", lambda *_: pytest.fail("invalid video reached approval"))
    handler = canvas.TOOLS["generate_video"]["handler"]
    run = getattr(handler, "_paid_inner", handler)
    for args, key in invalid_modes():
        route = canvas.quote_route("generate_video", args)
        assert route and route[1]["param_blocked"]["submitted"] is False
        assert key in route[1]["param_blocked"]["error"]
        assert await run(args) == route[1]["param_blocked"]
        step = {"tool": "generate_video", "arguments": args, "model": ""}
        price = await plan_quote._price_step(step, None, None, router=canvas.quote_route)
        assert price.units == 0 and price.blocked == route[1]["param_blocked"]


async def test_video_references_are_atomic(ws, monkeypatch):
    model = "wavespeed-ai/minimax-h3/reference-to-video"
    schema = wavespeed._schema((await wavespeed.catalog())[model])
    props = schema["properties"]
    key = "reference_audios"
    audio = [_input_file("one.wav"), _input_file("two.wav")]
    base = {"feature": "reference_to_video", "prompt": "mix", "reference_videos": [_input_file("clip.mp4")]}
    for spec, extra in [
        (None, {}), ({"type": "string"}, {}), ({"maxItems": 0}, {}), ({"maxItems": 1}, {}),
        ({}, {"params": {key: []}}), ({}, {key: audio[0]}), ({}, {key: [" "]}),
    ]:
        if spec is None:
            monkeypatch.delitem(props, key)
        else:
            monkeypatch.setitem(props, key, spec)
        request = {**base, key: audio, **extra}
        for call in (wavespeed.estimate, wavespeed.submit):
            with pytest.raises(wavespeed.WaveSpeedError, match=key) as error:
                await call(request)
            assert error.value.status == 400
        with pytest.raises(wavespeed.WaveSpeedError, match=key):
            await wavespeed.submit({**request, "confirmed": True})
        with pytest.raises(wavespeed.WaveSpeedError, match=key):
            await wavespeed.build_payload(None, schema, {**request, "image": _input_file("early.png")})
    with pytest.raises(wavespeed.WaveSpeedError, match=key):
        await wavespeed.build_payload(None, schema, {**base, key: audio, "custom": True, "fields": {"@prompt": key}})
    assert ws["uploads"] == 0 and not ws["quotes"] and not ws["submits"]

    monkeypatch.setitem(props, key, {"maxItems": 2})

    async def identity(session, value, *, references):
        assert value in references
        return value

    monkeypatch.setattr(wavespeed, "_media", identity)
    payload = await wavespeed.build_payload(None, schema, {**base, key: audio, "reference_images": []})
    assert payload[key] == audio and payload["reference_videos"] == base["reference_videos"]


async def test_single_video_schema_preserves_all_references(ws, monkeypatch):
    model = "wavespeed-ai/minimax-h3/reference-to-video"
    schema = wavespeed._schema((await wavespeed.catalog())[model])
    # Simulate a provider which uses images and a scalar video instead of native lists.
    monkeypatch.setitem(schema, "properties", {"prompt": {}, "images": {"maxItems": 2}, "video": {"type": "string"}})
    images = [_input_file("b.png"), _input_file("a.png")]
    clip = _input_file("clip.mp4")
    row = {"feature": "reference_to_video", "prompt": "mix", "reference_images": images, "reference_videos": [clip]}
    step = {"tool": "generate_video", "arguments": row, "model": ""}
    assert plan_quote.feature_of_step("generate_video", row) == "reference_to_video"

    async def price(selected, inputs):
        assert selected == model and inputs == {"images": ["ref", "ref"]}
        return 0.1

    assert (await plan_quote._price_step(step, price, None, router=canvas.quote_route)).show == model
    for extra in ({"reference_videos": [clip, clip]}, {"reference_images": images * 2},
                  {"image": images[0]}, {"video": clip}, {"params": {"video": ""}},
                  {"reference_audios": ["voice.wav [input]"]}):
        if any(k in extra for k in wavespeed.MEDIA_LISTS):
            assert "param_blocked" in canvas.quote_route("generate_video", {**row, **extra})[1]
        with pytest.raises(wavespeed.WaveSpeedError, match="reference_"):
            await wavespeed.submit({**row, **extra})
    assert not ws["uploads"] and not ws["quotes"] and not ws["submits"]

    async def identity(session, value, *, references):
        assert value in references
        return value

    monkeypatch.setattr(wavespeed, "_media", identity)
    await wavespeed.submit({**row, "confirmed": True})
    assert ws["submits"] == [(model, {"images": images, "video": clip, "prompt": "mix"})]
    assert "images" not in row and "video" not in row


async def test_reference_mute_survives_plan_and_provider_schema(monkeypatch):
    model = "test/reference-to-video"
    switch = {"type": "boolean", "default": True}
    props = {"sound": switch, "keep_original_sound": switch, "video": {"type": "string"}}
    schema = {"properties": props}

    async def catalog():
        return {model: {"api_schema": {"api_schemas": [{"request_schema": schema}]}}}

    monkeypatch.setattr(wavespeed, "catalog", catalog)
    monkeypatch.setattr(wavespeed, "model_defaults", lambda _: {"keep_original_sound": True})
    args = {"generate_audio": False, "reference_videos": ["shape:v"]}
    step = {"tool": "generate_video", "model": model, "arguments": args}
    expected = {"sound": False, "keep_original_sound": False}
    job = {"feature": "reference_to_video", "reference_videos": ["https://example.org/source.mp4"],
           "params": {"generate_audio": False}}
    payload = await wavespeed.build_payload(None, schema, job, model)
    assert payload == {**expected, "video": job["reference_videos"][0]}

    async def price(selected, inputs):
        assert selected == model and "shape:v" not in str(inputs)
        assert await wavespeed.priced_inputs(selected, inputs) == expected
        return 0.1

    await plan_quote._price_step(step, price, None)
    assert await wavespeed.priced_inputs(model, job) == expected
    assert not wavespeed._is_default_tier(props, expected)
    assert job["params"] == {"generate_audio": False}


async def test_video_audio_switches_preserve_explicit_choices(monkeypatch):
    async def catalog():
        return {"test": {"api_schema": {"api_schemas": [{"request_schema": schema}]}}}

    monkeypatch.setattr(wavespeed, "catalog", catalog)
    monkeypatch.setattr(wavespeed, "model_defaults", lambda _: {})
    mute = {"generate_audio": False}
    flags = {"sound": {"type": "boolean"}, "keep_original_sound": {}}
    for props, params, expected in [
        (flags, {}, {}),
        (flags, mute, {"sound": False, "keep_original_sound": False}),
        (flags, {**mute, "keep_original_sound": True}, {"sound": False, "keep_original_sound": True}),
        (flags, {"generate_audio": True}, {"sound": True}),
        (flags, {"generate_audio": 0}, {}),
        (flags, {"generate_audio": "false"}, {}),
        ({"sound": {"type": "string"}}, mute, {}),
        ({"generate_audio": {}, "keep_original_sound": {}}, mute, {**mute, "keep_original_sound": False}),
    ]:
        schema = {"properties": props}
        job = {"feature": "image_to_video", "params": params}
        assert await wavespeed.build_payload(None, schema, job) == expected
        assert await wavespeed.priced_inputs("test", job) == expected
    schema = {"properties": flags}
    assert await wavespeed.build_payload(None, schema, {"feature": "music", "params": mute}) == {}
