"""Storyboard cancellation and independent scene recovery without provider or media I/O."""
import asyncio
import json
import time
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from ComfyArt.api import wavespeed as ws


@pytest.mark.parametrize("late_submit", [False, True], ids=["running-scene", "late-submit"])
async def test_stop_releases_storyboard_scenes(late_submit, monkeypatch, tmp_path):
    group = "sb-first"
    running = dict(started=time.time(), next_poll=0.0, done=False, quoted=0.75)
    clip = {"filename": "scene.mp4", "subfolder": "", "type": "output"}
    jobs = {"independent": running.copy(), "first": running.copy(),
            group: {"group": ["first"], "clips": [], "pending": [{"prompt": "second"}]}}
    monkeypatch.setattr(ws, "_jobs", jobs)
    monkeypatch.setattr(ws, "gen_ledger", SimpleNamespace(run=lambda task: None))
    monkeypatch.setattr(ws.folder_paths, "get_input_directory", lambda: str(tmp_path))
    monkeypatch.setattr(ws.folder_paths, "get_output_directory", lambda: str(tmp_path))
    monkeypatch.setattr(ws.asyncio, "to_thread", AsyncMock(return_value=None))

    entered, release = asyncio.Event(), asyncio.Event()
    child = "second" if late_submit else "first"
    completed = ws._history("first", "completed", [], {"ws": {"images": [clip]}})
    original = deepcopy(completed)
    recovered = ws._history(child, "completed", [], {"ws": {"images": [clip]}})
    provider_polls = []

    async def submit(inputs, **kwargs):
        assert late_submit and inputs["prompt"] == "second"
        entered.set()
        await release.wait()
        jobs[child] = running.copy()
        return child

    async def fetch(task, job, now):
        provider_polls.append(task)
        assert ws._active() == 2
        assert task == child
        job.update(done=True, result=recovered)
        return recovered

    monkeypatch.setattr(ws, "submit", submit)
    monkeypatch.setattr(ws, "_poll_once", fetch)
    reader = None
    try:
        if late_submit:
            jobs["first"].update(done=True, result=completed)
            reader = asyncio.create_task(ws.poll(group))
            await asyncio.wait_for(entered.wait(), 3)
        response = await ws.wavespeed_cancel(SimpleNamespace(match_info={"task": group}))
        assert response.status == 200
        assert "charged_usd" not in json.loads(response.body)
        stopped = await asyncio.wait_for(ws.poll(group), 3)
        record = stopped["ws:" + group]
        assert record["status"]["completed"] and record["status"]["status_str"] == "error"
        [(event, details)] = record["status"]["messages"]
        assert event == "execution_interrupted" and "ws_charged" not in details
        assert record["outputs"] == {}
    finally:
        release.set()
        if reader is not None:
            handoff = await asyncio.wait_for(reader, 3)

    assert ws._active() == 1 and not provider_polls
    monkeypatch.setattr(ws, "_submits", [])
    monkeypatch.setattr(ws, "limits", lambda: dict(app_concurrent=2, wavespeed_concurrent=2,
                                                  wavespeed_submits_per_minute=5))
    ws._check_limits()  # one unrelated job still running, one slot must be free
    if late_submit:
        assert handoff == stopped and await ws.poll("first") == original
    assert await ws.poll(child) == recovered and provider_polls == [child]
    assert await ws.poll(group) == stopped and ws._active() == 1
