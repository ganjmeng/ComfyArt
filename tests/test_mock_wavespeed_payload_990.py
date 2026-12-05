"""Shared WaveSpeed mock contracts exercised against the local HTTP fixture."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import aiohttp
import pytest
from PIL import Image

from ComfyArt.api import wavespeed
import test_e2e_comment_edit as comment_edit
from mock_wavespeed_images import assert_provider_canvas
from test_e2e_comment_edit import EDIT, SOURCE, mock_ws  # noqa: F401 (pytest fixture)
from test_wavespeed import T2I


async def _data(response):
    response.raise_for_status()
    return (await response.json())["data"]


async def _result(session, server, task):
    return await _data(await session.get(server.with_path(f"/api/v3/predictions/{task}/result")))


async def _download_size(session, result):
    response = await session.get(result["outputs"][0])
    response.raise_for_status()
    with Image.open(io.BytesIO(await response.read())) as image:
        return image.size


async def test_concurrent_uploads_have_distinct_urls_and_keep_their_bytes(mock_ws):
    upload_url = mock_ws["url"].with_path("/api/v3/media/upload/binary")
    async with aiohttp.ClientSession() as session:
        async def upload(data):
            form = aiohttp.FormData()
            form.add_field("file", data, filename="shared-name.png", content_type="image/png")
            return (await _data(await session.post(upload_url, data=form)))["download_url"]

        source_url, mask_url = await asyncio.gather(upload(SOURCE), upload(comment_edit.MASK))
        assert source_url != mask_url
        for url, data in [(source_url, SOURCE), (mask_url, comment_edit.MASK)]:
            async with session.get(url) as response:
                response.raise_for_status()
                assert response.content_type == "image/png"
                assert await response.read() == data


async def test_request_echo_and_png_follow_each_post_even_when_downloaded_in_reverse(mock_ws):
    """Distinct POSTs prevent a constant image, model, geometry or count from making this pass."""
    server = mock_ws["url"]
    edit_model = "wavespeed-ai/qwen-image-2.0/edit"
    cases = [
        (T2I, {"size": "1824*1024", "count": 1}, (1824, 1024, "57:32", 1)),
        (edit_model, {"size": "1024*1360", "n": 2}, (1024, 1360, "64:85", 2)),
        (T2I, {"size": "960x720", "num_images": 3}, (960, 720, "4:3", 3)),
        (edit_model, {"width": 576, "height": 1024}, (576, 1024, "9:16", None)),
    ]
    pending = []
    async with aiohttp.ClientSession() as session:
        for model, payload, (width, height, ratio, count) in cases:
            submit = await _data(await session.post(server.with_path(f"/api/v3/{model}"), json=payload))
            expected = {"model": model, "width": width, "height": height, "ratio": ratio, "count": count}
            assert submit["requested"] == expected
            pending.append((submit["id"], expected, (width, height)))
        for task, expected, size in reversed(pending):
            result = await _result(session, server, task)
            assert result["requested"] == expected
            assert await _download_size(session, result) == size


async def test_fixed_result_override_cannot_change_the_payload_echo(mock_ws, monkeypatch):
    """A fixed success image cannot hide a wrong request in either direction."""
    buf = io.BytesIO()
    Image.new("RGB", (960, 960)).save(buf, "PNG")
    monkeypatch.setattr(comment_edit, "RESULT", buf.getvalue())

    server = mock_ws["url"]
    async with aiohttp.ClientSession() as session:
        for edge in (960, 512):
            submit = await _data(await session.post(
                server.with_path(f"/api/v3/{T2I}"), json={"size": f"{edge}*{edge}"}))
            result = await _result(session, server, submit["id"])
            assert await _download_size(session, result) == (960, 960)
            assert result["requested"] == {"model": T2I, "width": edge, "height": edge, "ratio": "1:1", "count": None}
            model, actual_body = mock_ws["submits"][-1]
            assert model == T2I
            if edge == 960:
                assert_provider_canvas(actual_body, 960, 960)
            else:
                with pytest.raises(AssertionError):
                    assert_provider_canvas(actual_body, 960, 960)


@pytest.mark.parametrize("payload", [
    {"aspect_ratio": "3:4", "resolution": "1k"},
    {"aspect_ratio": "3:4"},
    {"aspect_ratio": "4:3", "resolution": "2k"},
    {"width": 768, "height": 1024},
])
def test_provider_canvas_rejects_wrong_dimensions_or_missing_tier(payload):
    assert_provider_canvas({"aspect_ratio": "3:4", "resolution": "2k"}, 1536, 2048)
    assert_provider_canvas({"width": 1536, "height": 2048}, 1536, 2048)
    with pytest.raises(AssertionError):
        assert_provider_canvas(payload, 1536, 2048)


async def test_real_adapter_prices_submits_and_downloads_text_and_reference_images(mock_ws):
    """The quote and provider POST are checked independently of the PNG that reaches disk."""
    import folder_paths

    inputs_dir = Path(folder_paths.get_input_directory())
    inputs_dir.mkdir(parents=True, exist_ok=True)
    (inputs_dir / "source.png").write_bytes(SOURCE)
    cases = [
        (T2I, {"feature": "text_to_image", "width": 1824, "height": 1024},
         {"size": "1824*1024"}, (1824, 1024, "57:32"), (1824, 1024)),
        (EDIT, {"feature": "image_edit", "image": "source.png [input]", "width": 1536, "height": 2048},
         {"aspect_ratio": "3:4", "resolution": "2k"}, (None, None, "3:4"), (1536, 2048)),
        (T2I, {"feature": "text_to_image", "width": 960, "height": 720},
         {"size": "960*720"}, (960, 720, "4:3"), (960, 720)),
        (EDIT, {"feature": "image_edit", "image": "source.png [input]", "width": 1024, "height": 768},
         {"aspect_ratio": "4:3", "resolution": "1k"}, (None, None, "4:3"), (1024, 768)),
    ]
    async with aiohttp.ClientSession() as session:
        for model, inputs, wire_geometry, requested, output_pixels in cases:
            params = {**inputs, "model": model, "prompt": f"Geometry fixture {inputs['width']}", "confirmed": True}
            start = len(mock_ws["quotes"])
            await wavespeed.quote(model, params)
            task = await wavespeed.submit(params)
            posted_model, payload = mock_ws["submits"][-1]
            assert posted_model == model
            assert {key: payload[key] for key in wire_geometry} == wire_geometry
            (priced,) = mock_ws["quotes"][start:]
            assert priced["model_id"] == model
            assert {key: priced["input"][key] for key in wire_geometry} == wire_geometry
            if "image" in inputs:
                assert len(payload["images"]) == 1
            result = await _result(session, mock_ws["url"], task)
            w, h, ratio = requested
            assert result["requested"] == {"model": model, "width": w, "height": h, "ratio": ratio, "count": None}
            polled = (await wavespeed.poll(task))[f"ws:{task}"]
            assert polled["generation_succeeded"]
            (ref,) = polled["outputs"]["ws"]["images"]
            output = Path(folder_paths.get_output_directory()) / ref["subfolder"] / ref["filename"]
            with Image.open(output) as image:
                assert image.size == output_pixels
