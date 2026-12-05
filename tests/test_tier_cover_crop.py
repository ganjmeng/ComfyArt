"""Tier-only models are fitted onto the output lock after download.

The decision is the schema (a resolution tier, and no width, height, or size field)
plus the lock pixels. No model name and no skill id is branched on. The fit is a
proportional Lanczos cover scale and a center crop of at most 1% on each axis.
A wider crop fails. A file smaller than the lock is not upscaled. A schema that
already takes width, height, or size is left on today's path.

Every image here is a synthetic PNG. Nothing calls a paid API.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from ComfyArt.api import wavespeed
from ComfyArt.api.skill_size import CoverCropError, cover_crop_to_lock, schema_is_tier_only
from test_wavespeed import MODELS, ws  # noqa: F401 - pytest fixture (local mock WaveSpeed)

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = json.loads((ROOT / "tests/fixtures/wavespeed_catalog_subset.json").read_text(encoding="utf-8"))
FLARE = "openai/gpt-image-2.6-flare/text-to-image"
QWEN = "wavespeed-ai/qwen-image-2.0/text-to-image"
LOCK = (1536, 2048)


def _png(w: int, h: int, rgb=(12, 34, 56)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), rgb).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def catalog():
    added = [FIXTURE[m] for m in (FLARE, QWEN) if not any(x.get("model_id") == m for x in MODELS)]
    MODELS.extend(added)
    wavespeed._catalog.update({"at": 0.0, "models": {}})
    yield
    for m in added:
        MODELS.remove(m)
    wavespeed._catalog.update({"at": 0.0, "models": {}})


def _saved(out) -> bytes:
    import os

    import folder_paths

    ref = out["outputs"]["ws"]["images"][0]
    return wavespeed._read(os.path.join(folder_paths.get_output_directory(), ref["subfolder"], ref["filename"]))


async def _run(ws, model, body, *, w=LOCK[0], h=LOCK[1], lock=True, custom=False):
    ws["cdn"] = body
    inputs = {"feature": "text_to_image", "model": model, "prompt": "p", "width": w, "height": h, "confirmed": True}
    if lock:
        inputs["size_lock"] = True
    if custom:
        inputs["custom"] = True
    task = await wavespeed.submit(inputs)
    sent, payload = ws["submits"][-1]
    assert sent == model
    hist = await wavespeed.poll(task)
    return task, payload, hist[f"ws:{task}"]


def test_flare_schema_is_tier_only_and_qwen_is_not():
    flare = FIXTURE[FLARE]["api_schema"]["api_schemas"][0]["request_schema"]
    qwen = FIXTURE[QWEN]["api_schema"]["api_schemas"][0]["request_schema"]
    assert schema_is_tier_only(flare) is True
    assert schema_is_tier_only(qwen) is False
    assert "size" in qwen["properties"] and "width" not in flare["properties"] and "height" not in flare["properties"]


def test_1664x2224_scales_to_1536x2053_and_crops_5px():
    data, info = cover_crop_to_lock(_png(1664, 2224), *LOCK)
    assert info["raw"] == {"width": 1664, "height": 2224}
    assert info["scaled"] == {"width": 1536, "height": 2053}
    assert info["final"] == {"width": 1536, "height": 2048}
    assert info["crop_px"] == {"width": 0, "height": 5}
    assert max(info["crop_px"].values()) <= 5
    assert Image.open(io.BytesIO(data)).size == LOCK


def test_crop_over_one_percent_fails():
    from ComfyArt.api.skill_size import RATIO_TOLERANCE, ratio_error

    assert ratio_error(LOCK, (4000, 2048)) > RATIO_TOLERANCE
    with pytest.raises(CoverCropError, match="超过 1%"):
        cover_crop_to_lock(_png(4000, 2048), *LOCK)


def test_smaller_than_the_lock_is_not_upscaled():
    raw = _png(1000, 1400)
    with pytest.raises(CoverCropError, match="没有放大"):
        cover_crop_to_lock(raw, *LOCK)
    assert Image.open(io.BytesIO(raw)).size == (1000, 1400)


def _tier_meta(model_id: str) -> dict:
    props = {
        "prompt": {"type": "string"},
        "aspect_ratio": {"type": "string", "enum": ["1:1", "3:4", "4:3", "16:9"]},
        "resolution": {"type": "string", "enum": ["1k", "2k", "4k"]},
    }
    return {
        "model_id": model_id, "name": model_id, "type": "text-to-image", "base_price": 0.02,
        "description": "synthetic tier-only schema",
        "api_schema": {"api_schemas": [{"request_schema": {"properties": props, "required": ["prompt"]}}]},
    }


async def test_another_model_name_with_the_same_tier_only_schema_is_cropped(ws, catalog):
    """The fit follows the schema and the lock, not the model id."""
    from ComfyArt.api.skill_size import is_sunburst

    other = "acme/other-tier-raster"
    assert "flare" not in other and "sunburst" not in other
    assert is_sunburst(other) is False
    MODELS.append(_tier_meta(other))
    wavespeed._catalog.update({"at": 0.0, "models": {}})
    try:
        body = _png(1664, 2224)
        task, payload, out = await _run(ws, other, body, custom=True)
    finally:
        MODELS[:] = [m for m in MODELS if m.get("model_id") != other]
        wavespeed._catalog.update({"at": 0.0, "models": {}})
    assert payload.get("aspect_ratio") == "3:4" and payload.get("resolution") == "2k"
    assert "size" not in payload and "width" not in payload and "height" not in payload
    assert wavespeed._jobs[task]["model"] == other
    assert wavespeed._jobs[task]["size_mode"] == "ratio"
    assert is_sunburst(other) is False
    assert out["generation_succeeded"] is True
    assert out["provider_output"] == {"width": 1664, "height": 2224}
    assert out["delivered_size"] == {"width": 1536, "height": 2048}
    meta = out["outputs"]["ws"]["images"][0]["metadata"]
    assert (meta["raw_width"], meta["raw_height"]) == (1664, 2224)
    assert (meta["width"], meta["height"]) == LOCK
    saved = Image.open(io.BytesIO(_saved(out)))
    assert saved.size == LOCK


async def test_flare_style_tier_only_3x4_lands_on_the_lock(ws, catalog):
    body = _png(1664, 2224)
    _task, payload, out = await _run(ws, FLARE, body)
    assert payload.get("aspect_ratio") == "3:4" and payload.get("resolution") == "2k"
    assert "size" not in payload and "width" not in payload and "height" not in payload
    assert out["generation_succeeded"] is True
    assert out["provider_output"] == {"width": 1664, "height": 2224}
    assert out["delivered_size"] == {"width": 1536, "height": 2048}
    assert out["requested_size"] == {"width": 1536, "height": 2048}
    _fitted, info = cover_crop_to_lock(body, *LOCK)
    assert info["crop_px"] == {"width": 0, "height": 5}
    meta = out["outputs"]["ws"]["images"][0]["metadata"]
    assert (meta["raw_width"], meta["raw_height"]) == (1664, 2224)
    assert (meta["width"], meta["height"]) == (1536, 2048)
    saved = Image.open(io.BytesIO(_saved(out)))
    assert saved.size == LOCK
    assert saved.getpixel((0, 0))[:3] == (12, 34, 56)
    assert saved.getpixel((saved.width // 2, saved.height // 2))[:3] == (12, 34, 56)


async def test_width_height_model_is_not_cropped(ws, catalog):
    body = _png(1664, 2224)
    task, payload, out = await _run(ws, QWEN, body)
    assert payload.get("size") == "1536*2048"
    assert out["generation_succeeded"] is True
    assert _saved(out) == body
    assert Image.open(io.BytesIO(_saved(out))).size == (1664, 2224)
    assert out["delivered_size"] == {"width": 1664, "height": 2224}
    assert out["size_check"] == {"match": False, "mode": "exact"}
    assert "size_notice" not in out


def test_exact_jpeg_bytes_are_not_reencoded():
    buf = io.BytesIO()
    Image.new("RGB", LOCK, (9, 8, 7)).save(buf, format="JPEG", quality=90)
    raw = buf.getvalue()
    assert raw[:2] == b"\xff\xd8"
    from ComfyArt.api.skill_size import RATIO_MODE, audit_file

    out = audit_file(raw, LOCK, RATIO_MODE, save_format="JPEG")
    assert out["match"] is True
    assert out["fitted"] is raw
    assert out["fitted"] == raw
    assert out["crop_px"] == {"width": 0, "height": 0}
    assert out["delivered"] == {"width": 1536, "height": 2048}
    assert out["notice"] is None


def test_one_pixel_short_of_the_lock_fails_with_a_notice():
    from ComfyArt.api.skill_size import RATIO_MODE, audit_file

    body = _png(1535, 2048)
    out = audit_file(body, LOCK, RATIO_MODE)
    assert out["match"] is False
    assert out["notice"]["kind"] == "size"
    assert "1535×2048" in out["notice"]["zh"] and "1535×2048" in out["notice"]["en"]
    assert "fitted" not in out


async def test_poll_does_not_crop_when_the_ratio_exceeds_one_percent(ws, catalog):
    body = _png(4000, 2048)
    _task, _payload, out = await _run(ws, FLARE, body)
    assert out["generation_succeeded"] is True
    assert out["size_check"]["match"] is False
    assert out["size_notice"]["kind"] == "size"
    assert _saved(out) == body


async def test_poll_does_not_upscale_a_raw_image_smaller_than_the_lock(ws, catalog):
    body = _png(1000, 1400)
    _task, _payload, out = await _run(ws, FLARE, body)
    assert out["generation_succeeded"] is True
    assert out["size_check"]["match"] is False
    assert "没有放大" not in str(out.get("size_notice"))
    assert _saved(out) == body
    assert Image.open(io.BytesIO(_saved(out))).size == (1000, 1400)
