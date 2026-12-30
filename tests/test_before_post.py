"""Cancel after the next scene starts preparing but before a provider can accept it."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from ComfyArt.api import wavespeed as ws


@pytest.mark.parametrize("stop", [True, False])
async def test_storyboard_submission_boundary(stop, monkeypatch, tmp_path):
    group = "sb-first"
    clip = {"filename": "one.mp4", "subfolder": ""}
    job = {"group": ["first"], "clips": [], "pending": [
        {"feature": "image_to_video", "prompt": "two", "confirmed": True}]}
    first = ws._history("first", "completed", [], {"ws": {"images": [clip]}})
    monkeypatch.setattr(ws, "_jobs", {group: job, "first": {"done": True, "result": first}})
    monkeypatch.setattr(ws.folder_paths, "get_input_directory", lambda: str(tmp_path))
    monkeypatch.setattr(ws.folder_paths, "get_output_directory", lambda: str(tmp_path))
    monkeypatch.setattr(ws.asyncio, "to_thread", AsyncMock(return_value=None))
    monkeypatch.setattr(ws, "_submits", [])
    monkeypatch.setattr(ws, "_headers", dict)
    monkeypatch.setattr(ws, "_base", lambda: "https://invalid.test")
    monkeypatch.setattr(ws, "resolve_model_choice", lambda *_: ("fake-video", None))
    monkeypatch.setattr(ws, "catalog", AsyncMock(return_value={}))
    monkeypatch.setattr(ws, "_prepare", AsyncMock(return_value={}))
    post = Mock(side_effect=ws.WaveSpeedError("provider boundary", 400))
    session = SimpleNamespace(post=post)
    monkeypatch.setattr(ws.aiohttp, "ClientSession", lambda **_: nullcontext(session))

    async def prepare(*args):
        if stop:
            await ws.wavespeed_cancel(SimpleNamespace(match_info={"task": group}))
        return {"prompt": "two"}

    monkeypatch.setattr(ws, "build_payload", prepare)
    result = await ws.poll(group)
    assert post.call_count == len(ws._submits) == int(not stop)
    event = result["ws:" + group]["status"]["messages"][0][0]
    assert event == ("execution_interrupted" if stop else "execution_error")
    assert await ws.poll(group) == result
    assert post.call_count == int(not stop)
