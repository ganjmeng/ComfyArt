"""Local source replacements must reach the generated control image."""
import io
import os

import pytest
from PIL import Image

from ComfyArt.api import wavespeed as ws


@pytest.fixture
def reference(tmp_path, monkeypatch):
    for cache in ("_map_cache", "_seg_cats", "_seg_masks", "_uploaded"):
        monkeypatch.setattr(ws, cache, {})
    path = tmp_path / "panel.bmp"
    monkeypatch.setattr(ws.folder_paths, "get_directory_by_type", lambda _: str(tmp_path))

    def replace(left):
        image = Image.new("RGB", (64, 48))
        image.paste("white", (left, 8, left + 16, 40))
        staged = path.with_suffix(".new")
        image.save(staged, "BMP")
        if path.exists():
            assert path.stat().st_size == staged.stat().st_size
            os.utime(staged, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns))
        staged.replace(path)

    replace(4)
    return path, replace


async def test_replaced_depth_reaches_control_image(reference, monkeypatch):
    path, replace = reference
    calls = []
    uploaded = []

    async def extract(*args):
        calls.append(path.read_bytes())
        return calls[-1]

    async def upload(session, filename, data, name):
        with Image.open(io.BytesIO(data)) as im:
            uploaded.append(im.convert("L").getbbox())
        return "https://example.invalid/control.png"

    monkeypatch.setattr(ws, "_cloud_map", extract)
    monkeypatch.setattr(ws, "_upload", upload)
    ref = {"image": "/api/view?type=input&filename=panel.bmp", "mode": "depth", "res": 64}
    job = {"controls": [ref]}
    await ws.control_preview({**ref, "confirmed": True})
    await ws._prepare(None, "control", job)
    replace(44)
    expected = [ws.refprep.CLOUD_MAP["depth"][0]]
    assert ws.preview_estimate(ref) == ws._map_steps(job) == expected
    await ws._prepare(None, "control", job)
    assert uploaded == [(4, 8, 20, 40), (44, 8, 60, 40)]
    assert len(calls) == 2
    assert ws.preview_estimate(ref) == ws._map_steps(job) == []


async def test_replacement_during_extraction_cannot_publish(reference, monkeypatch):
    path, replace = reference

    async def extract(*args):
        data = path.read_bytes()
        replace(44)
        return data

    monkeypatch.setattr(ws, "_cloud_map", extract)
    ref = {"image": "panel.bmp [input]", "mode": "normal"}
    with pytest.raises(ws.WaveSpeedError) as error:
        await ws._control_map(ref, None)
    assert error.value.status == 409
    assert not ws._map_cache


async def test_segmentation_rechecks_class_and_mask(reference, monkeypatch):
    path, replace = reference
    ref = {"image": "panel.bmp [input]", "mode": "seg"}
    calls = []

    async def caption(request):
        calls.append("caption")
        return "kite"

    async def segment(*args):
        calls.append("mask")
        return path.read_bytes()

    monkeypatch.setattr(ws, "run_text", caption)
    monkeypatch.setattr(ws, "_cloud_map", segment)
    await ws._control_map(ref, None)
    replace(44)
    assert ws.preview_estimate(ref)[0] == "caption"
    result = await ws._control_map({**ref, "res": 128}, None)
    assert result.getbbox() == (44, 8, 60, 40)
    assert calls == ["caption", "mask"] * 2
    assert len(ws._seg_masks) == 1


async def test_upload_rechecks_equal_size_and_mtime(reference, monkeypatch):
    from unittest.mock import MagicMock

    path, replace = reference
    session = MagicMock()
    response = session.post.return_value.__aenter__.return_value
    response.status = 200
    urls = iter(["first", "second"])

    async def reply(_):
        return {"data": {"download_url": next(urls)}}

    monkeypatch.setattr(ws, "_json", reply)
    assert await ws._upload(session, str(path)) == "first"
    assert await ws._upload(session, str(path)) == "first"
    replace(44)
    assert await ws._upload(session, str(path)) == "second"
    assert session.post.call_count == 2
