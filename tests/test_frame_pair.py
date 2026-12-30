"""A loop from a placed still must send the same local revision in both slots."""
import os
from contextlib import asynccontextmanager
from email.parser import BytesParser
from email.policy import default
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from ComfyArt.api import wavespeed as ws


def _png(colour):
    buf = BytesIO()
    Image.new("RGB", (8, 8), colour).save(buf, "PNG", compress_level=0)
    return buf.getvalue()


async def _uploaded_file(data):
    class Sink(BytesIO):
        async def write(self, chunk):
            super().write(chunk)

    message = data()
    sink = Sink()
    await message.write(sink)
    raw = ("Content-Type: " + message.content_type + "\r\n\r\n").encode() + sink.getvalue()
    part, = BytesParser(policy=default).parsebytes(raw).iter_parts()
    return part.get_payload(decode=True)


@pytest.mark.parametrize("case", ["replace", "custom", "stale", "different", "remote", "unsupported", "empty", "revision"])
async def test_frame_pair(tmp_path, monkeypatch, case):
    first, second = _png("red"), _png("blue")
    assert len(first) == len(second)
    path = tmp_path / "frame.png"
    path.write_bytes(first)
    monkeypatch.setattr(ws.folder_paths, "get_directory_by_type", lambda kind: str(tmp_path), raising=False)
    stat = path.stat()
    cache = {(str(path), stat.st_mtime_ns, stat.st_size): "https://cdn.test/old"} if case == "stale" else {}
    monkeypatch.setattr(ws, "_uploaded", cache)
    uploads = []

    @asynccontextmanager
    async def post(url, *, data):
        uploads.append(await _uploaded_file(data))
        if len(uploads) == 1 and case in ("replace", "custom"):
            # A different-size revision guarantees a metadata cache miss.
            update = tmp_path / "new.png"
            update.write_bytes(second + b"\0")
            update.replace(path)
        reply = {"data": {"download_url": f"https://cdn.test/{len(uploads)}"}}
        yield SimpleNamespace(status=200, json=AsyncMock(return_value=reply))

    start, end = "image", "last_image"
    args = {"image": "frame.png [input]", "last_image": "/api/view?type=input&filename=frame.png"}
    if case == "custom":
        start, end = "opening", "closing"
        args.update(custom=True, fields={"@image": start, "@last": end})
    if case == "different":
        (tmp_path / "other.png").write_bytes(second)
        args["last_image"] = "other.png [input]"
    if case == "empty":
        path.write_bytes(b"")
    if case == "remote":
        args["image"] = args["last_image"] = "https://cdn.test/remote"
    schema = {"properties": {start: {}, end: {}}}
    session = SimpleNamespace(post=post)
    if case == "unsupported":
        del schema["properties"][end]
        with pytest.raises(ws.WaveSpeedError, match="last_image"):
            await ws.build_payload(session, schema, args)
        assert not uploads
        return
    if case == "empty":
        with pytest.raises(ws.WaveSpeedError) as exc:
            await ws.build_payload(session, schema, args)
        assert exc.value.status == 400 and not uploads
        return
    original = args.copy()
    result = await ws.build_payload(session, schema, args)
    assert args == original
    if case == "remote":
        assert not uploads and result == args
    elif case == "different":
        assert uploads == [first, second]
        assert result == {start: "https://cdn.test/1", end: "https://cdn.test/2"}
    else:
        assert result == {start: "https://cdn.test/1", end: "https://cdn.test/1"}
        assert uploads == [first]
    if case == "revision":
        assert await ws.build_payload(session, schema, args) == result
        path.write_bytes(second)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert path.stat().st_mtime_ns == stat.st_mtime_ns
        update = await ws.build_payload(session, schema, args)
        assert update == {start: "https://cdn.test/2", end: "https://cdn.test/2"}
        assert uploads == [first, second]


@pytest.mark.parametrize("field", ["reference_images", "images", "reference_videos"])
async def test_same_metadata_replacement_in_ordered_uploads(tmp_path, monkeypatch, field):
    monkeypatch.setattr(ws.folder_paths, "get_directory_by_type", lambda _: str(tmp_path), raising=False)
    monkeypatch.setattr(ws, "_uploaded", {})
    uploads = []

    @asynccontextmanager
    async def post(url, *, data):
        uploads.append(await _uploaded_file(data))
        reply = {"data": {"download_url": f"https://cdn.test/{len(uploads)}"}}
        yield SimpleNamespace(status=200, json=AsyncMock(return_value=reply))

    logical = "reference_images" if field == "images" else field
    schema = {"properties": {field: {"type": "array"}}}
    inputs = {"feature": "reference_to_video", logical: ["a.png [input]", "b.png [input]"]}
    first, second, revised = map(_png, ("black", "red", "blue"))
    (tmp_path / "a.png").write_bytes(first)
    path = tmp_path / "b.png"
    path.write_bytes(second)
    original = path.stat()

    async def send():
        return (await ws.build_payload(SimpleNamespace(post=post), schema, inputs))[field]

    urls = await send()
    path.write_bytes(revised)
    os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert path.stat().st_size == original.st_size and path.stat().st_mtime_ns == original.st_mtime_ns
    result = await send()
    assert result == [urls[0], "https://cdn.test/3"]
    assert await send() == result and uploads == [first, second, revised]
