"""Exercise a queued local closing image through the real storyboard handoff."""
import os
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from ComfyArt.api import wavespeed as ws


@pytest.mark.parametrize("action", ["replace", "missing", "empty", "cancel", "unchanged", "unmapped", "remote", "mapped", "seed"])
async def test_storyboard_anchor(action, tmp_path, monkeypatch):
    path = tmp_path / "approved.png"
    original = b"approved"
    if action != "missing":
        path.write_bytes(b"" if action == "empty" else original)
    for name in ("get_input_directory", "get_output_directory", "get_directory_by_type"):
        monkeypatch.setattr(ws.folder_paths, name, lambda *a: str(tmp_path), raising=False)
    model = "qa/video"
    schema = {"properties": {"prompt": {}, "image": {}, "last_image": {}}}
    if action == "unmapped":
        del schema["properties"]["last_image"]
    if action in ("mapped", "seed"):
        schema["properties"]["closing_url"] = schema["properties"].pop("last_image")
        schema["properties"]["seed"] = {"type": "string"}
    catalog = {model: {"api_schema": {"api_schemas": [{"request_schema": schema}]}}}
    monkeypatch.setattr(ws, "catalog", AsyncMock(return_value=catalog))
    if action not in ("mapped", "seed"):
        monkeypatch.setattr(ws, "resolve_model", lambda *_: model)
        monkeypatch.setattr(ws, "resolve_model_choice", lambda *_: (model, None))
    monkeypatch.setattr(ws, "quote", AsyncMock(return_value=(0.0, "quote")))
    monkeypatch.setattr(ws, "_jobs", {})
    monkeypatch.setattr(ws, "_submits", [])
    monkeypatch.setattr(ws, "_uploaded", {})
    monkeypatch.setattr(ws, "_headers", dict)
    monkeypatch.setattr(ws, "_base", lambda: "https://invalid.test")
    monkeypatch.setattr(ws, "_quoted", AsyncMock(return_value=None))
    monkeypatch.setattr(ws, "_record_submit_usage", AsyncMock(return_value=None))
    monkeypatch.setattr(ws.gen_ledger, "record_submit", lambda *a, **kw: None)
    monkeypatch.setattr(ws, "_last_frame", lambda src, dst: Path(dst).write_bytes(b"handoff"))
    posts, uploads = [], []

    @asynccontextmanager
    async def session(**kwargs):
        @asynccontextmanager
        async def post(url, *, json):
            assert url.endswith("/" + model)
            posts.append(json)
            body = {"data": {"id": "long-shared-provider-prefix-" + str(len(posts))}}
            yield SimpleNamespace(status=200, json=AsyncMock(return_value=body))
        yield SimpleNamespace(post=post)

    async def upload(session, filename, data=None, name=None):
        content = ws._read(filename) if data is None else data
        uploads.append(content)
        if action == "cancel" and content == original:
            await ws.wavespeed_cancel(SimpleNamespace(match_info={"task": group}))
        return "https://cdn.test/" + content.decode()

    monkeypatch.setattr(ws.aiohttp, "ClientSession", session)
    monkeypatch.setattr(ws, "_upload", upload)
    last = "/api/view?type=input&filename=approved.png" if action == "replace" else "approved.png [input]"
    request = {"scenes": [{"prompt": "open"}, {"prompt": "close"}], "last_image": last, "confirmed": True}
    if action == "remote":
        request["last_image"] = "https://cdn.test/approved"
    if action in ("mapped", "seed"):
        request.update(custom=True, model=model, feature="image_to_video", fields={"@last": "closing_url"})
    if action == "seed":
        request.update(fields={"@last": "seed"}, seed=91)
    if action in ("missing", "empty", "unmapped", "seed"):
        with pytest.raises(ws.WaveSpeedError, match="last_image") as exc:
            await ws.submit(request)
        assert exc.value.status == 400 and not posts and not uploads
        return
    group = await ws.submit(request)
    assert posts == [{"prompt": "open"}] and not uploads
    first = ws._jobs[group]["group"][0]
    result = ws._history(first, "completed", [], {"ws": {"images": [{"filename": "one.mp4", "subfolder": ""}]}})
    ws._jobs[first].update(done=True, result=result)
    if action == "replace":
        stat = path.stat()
        path.write_bytes(b"switched")
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    history = await ws.poll(group)
    if action in ("replace", "cancel"):
        assert len(posts) == len(ws._submits) == 1, (uploads, posts)
        assert await ws.poll(group) == history
        assert len(posts) == 1
        assert history["ws:" + group]["status"]["messages"][0][0] == (
            "execution_interrupted" if action == "cancel" else "execution_error")
        if action == "replace":
            assert not uploads and "last_image" in str(history)
    else:
        end = "closing_url" if action == "mapped" else "last_image"
        assert posts[1] == {"prompt": "close", "image": "https://cdn.test/handoff", end: "https://cdn.test/approved"}
        assert uploads.count(original) == int(action != "remote")
