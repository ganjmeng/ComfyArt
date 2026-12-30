"""Overlapping history requests for a single storyboard. No network or media codecs."""
import asyncio
from types import SimpleNamespace

import pytest

from ComfyArt.api import wavespeed as ws


@pytest.mark.parametrize("action", ["overlap", "disconnect", "stop", "reject", "unexpected"])
async def test_scene_handoff_is_owned_by_the_group(action, monkeypatch, tmp_path):
    group = "sb-first"
    job = {"group": ["first"], "clips": [], "pending": [{"prompt": "second"}]}
    monkeypatch.setattr(ws, "_jobs", {group: job})
    for name in ("first", "second"):
        clip = {"filename": name, "subfolder": ""}
        ws._jobs[name] = {"result": ws._history(name, "completed", [], {"ws": {"images": [clip]}})}
    monkeypatch.setattr(ws.folder_paths, "get_input_directory", lambda: str(tmp_path))
    monkeypatch.setattr(ws.folder_paths, "get_output_directory", lambda: str(tmp_path))
    entered, release = asyncio.Event(), asyncio.Event()
    calls, joins = [], []

    async def submit(inputs, **kwargs):
        calls.append(inputs["prompt"])
        entered.set()
        await release.wait()
        if action == "reject":
            raise ws.WaveSpeedError("rejected", 400)
        if action == "unexpected":
            raise RuntimeError("simulated handoff error")
        return "second"

    async def run(fn, *args, **kwargs):
        if fn is ws._last_frame and action == "stop":
            entered.set()
            await release.wait()
        elif fn is ws._concat:
            joins.append(args[0])

    monkeypatch.setattr(ws, "submit", submit)
    monkeypatch.setattr(ws, "asyncio", SimpleNamespace(create_task=asyncio.create_task, shield=asyncio.shield,
                                                       to_thread=run))
    first = asyncio.create_task(ws.poll(group))
    second = None
    try:
        await asyncio.wait_for(entered.wait(), 3)
        if action == "disconnect":
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
        if action == "stop":
            await ws.wavespeed_cancel(SimpleNamespace(match_info={"task": group}))
        second = asyncio.create_task(ws.poll(group))
        await asyncio.sleep(0)  # let the next reader enter before unblocking the handoff
        release.set()
        readers = [second] if first.cancelled() else [first, second]
        results = await asyncio.wait_for(asyncio.gather(*readers), 3)
    finally:
        release.set()
        pending = [t for t in (first, second, job.get("_advance")) if t and not t.done()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
    assert len(job["clips"]) == 1 and not joins
    assert calls == ([] if action == "stop" else ["second"])
    if action in ("stop", "reject", "unexpected"):
        final = await ws.poll(group)
        assert all(r == final for r in results)
        status = final["ws:" + group]["status"]
        assert status["status_str"] == "error"
        assert status["messages"][0][0] == ("execution_interrupted" if action == "stop" else "execution_error")
        return
    assert all(not r["ws:" + group]["status"]["completed"] for r in results)
    assert job["group"] == ["first", "second"]
    done = await ws.poll(group)
    assert done["ws:" + group]["generation_succeeded"]
    assert await ws.poll(group) == done
    assert joins == [[str(tmp_path / name) for name in ("first", "second")]]
