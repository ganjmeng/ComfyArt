"""Keep media independent when provider IDs share a timestamp or namespace."""
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from ComfyArt.api import wavespeed as ws


@asynccontextmanager
async def _response(url):
    async def read():
        return url.encode()

    yield SimpleNamespace(read=read, status=200, headers={})


@pytest.mark.parametrize("svg", [False, True])
async def test_shared_id_prefix_keeps_distinct_downloads(tmp_path, monkeypatch, svg):
    monkeypatch.setattr(ws.folder_paths, "get_output_directory", lambda: str(tmp_path))
    session = SimpleNamespace(get=_response)
    if svg:
        def admit(data):
            return SimpleNamespace(status="accepted", download=data, preview_png=b"preview-" + data, message="")

        monkeypatch.setattr(ws.svg_image, "isolated_admit", admit)
    ext = ".svg" if svg else ".png"
    ids = ["01952d0a-b17a-7000-8000-00000000000" + suffix for suffix in "12"]
    monkeypatch.setattr(ws, "_jobs", {key: {"svg": svg} for key in ids})
    results = []
    for task, index, content in [(ids[0], 0, "one"), (ids[1], 0, "two"), (ids[0], 1, "three")]:
        ref = await ws._download(session, task, index, content + ext)
        results.append((ref, (content + ext).encode()))
    assert await ws._download(session, ids[0], 0, "one" + ext) == results[0][0]
    for ref, expected in results:
        path = Path(ws._ref_path(ref))
        assert path.read_bytes() == expected
        if svg:
            assert path.with_name(ref["svg_preview"]).read_bytes() == b"preview-" + expected


async def test_storyboard_handoff_and_export_have_independent_paths(tmp_path, monkeypatch):
    # Leave both groups active so we can detect a write through a stale reference.
    monkeypatch.setattr(ws, "_jobs", {})
    monkeypatch.setattr(ws.folder_paths, "get_input_directory", lambda: str(tmp_path))
    monkeypatch.setattr(ws.folder_paths, "get_output_directory", lambda: str(tmp_path))
    (tmp_path / ws.SUBFOLDER).mkdir(parents=True, exist_ok=True)
    handoffs = {}

    async def submit(inputs, **kwargs):
        handoffs[inputs["prompt"]] = inputs["image"]
        return "next-" + inputs["prompt"]

    async def write_marker(fn, source, destination, **kwargs):
        assert fn in (ws._concat, ws._last_frame)
        first = source[0] if fn == ws._concat else source
        Path(destination).write_text(Path(first).name)

    monkeypatch.setattr(ws, "submit", submit)
    monkeypatch.setattr(ws.asyncio, "to_thread", write_marker)
    groups = {}
    for label in ("north", "south"):
        first = "same-prefix-" + label
        group = groups[label] = "sb-" + first
        for task in (first, "next-" + label):
            ref = {"filename": label, "subfolder": ""}
            ws._jobs[task] = {"result": ws._history(task, "completed", [], {"ws": {"images": [ref]}})}
        job = ws._jobs[group] = {"group": [first], "pending": [{"prompt": label}], "clips": []}
        await ws._poll_group(group, job)
    results = {}
    for label, group in groups.items():
        entry = (await ws._poll_group(group, ws._jobs[group]))["ws:" + group]
        assert entry["status"]["status_str"] == "completed", entry
        results[label] = entry["outputs"]["ws"]["images"][0]
    for label in groups:
        name = handoffs[label].removesuffix(" [input]")
        assert (tmp_path / name).read_text() == label
        assert Path(ws._ref_path(results[label])).read_text() == label


def test_stable_media_key_avoids_legacy_prefixes():
    assert ws._media_key("task1") == "task1"
    for task in ("0123456789ab", "sb-0123456789ab", "path/with:punctuation", "α" * 200):
        key = ws._media_key(task)
        assert key == ws._media_key(task)
        assert len(key) > 15 and key.isascii() and key.replace("-", "").isalnum()
