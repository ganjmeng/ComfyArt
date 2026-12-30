"""#95: every curated model (models + more) gets a valid request from build_payload on a typical input.
Mock only: schemas come from the catalog fixture, media are URLs (no upload), nothing is sent."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from ComfyArt.api import wavespeed

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "wavespeed_catalog_subset.json").read_text())
CURATED = wavespeed.load_curated()
IMG = "https://example.com/ref-{}.png"

# one typical request per feature family; extra keys are ignored by models that do not take them
BASE = {"prompt": "a red fox in the snow, cinematic light", "seed": 7}
VIDEO = {"duration": 5, "resolution": "720p", "ratio": "16:9"}
TYPICAL = {
    "text_to_image": {"width": 1024, "height": 1536},
    # six refs: more than most edit models accept, so the cap is exercised too
    "image_edit": {"images": [IMG.format(i) for i in range(6)], "width": 1024, "height": 1024},
    "text_to_video": VIDEO,
    "image_to_video": {**VIDEO, "image": IMG.format(0)},
}
GENERIC = {"image": IMG.format(0), "video": "https://example.com/in.mp4", "audio": "https://example.com/in.mp3",
           "text": "hello there", "duration": 5, "width": 1024, "height": 1024}

CASES = [(f, m) for f, c in CURATED.items() for m in c["models"] + c.get("more", [])]


def _schema(mid):
    return FIXTURE[mid]["api_schema"]["api_schemas"][0]["request_schema"]


def _valid(key, value, spec):
    if spec.get("enum"):
        return value in spec["enum"]
    if spec.get("type") in ("integer", "number"):
        lo, hi = spec.get("minimum"), spec.get("maximum")
        return isinstance(value, (int, float)) and (lo is None or value >= lo) and (hi is None or value <= hi)
    if spec.get("type") == "array":
        return isinstance(value, list) and (spec.get("maxItems") is None or len(value) <= spec["maxItems"])
    if spec.get("type") == "string":
        return isinstance(value, str)
    return True


@pytest.mark.parametrize("feature,mid", CASES)
def test_payload_valid_against_schema(feature, mid):
    schema = _schema(mid)
    props = schema.get("properties") or {}
    inputs = {**BASE, **(TYPICAL.get(feature) or GENERIC)}
    try:
        payload = asyncio.run(wavespeed.build_payload(None, schema, inputs))
    except wavespeed.WaveSpeedError as e:
        # only acceptable for families outside the typical inputs (e.g. a mask-only tool): never for image/video
        assert feature not in TYPICAL, f"{mid}: {e}"
        pytest.skip(f"{feature} needs inputs beyond the generic set: {e}")
    for k in schema.get("required") or []:
        assert k in payload, f"{mid}: required {k} missing"
    for k, v in payload.items():
        assert k in props, f"{mid}: {k} not in schema"
        assert _valid(k, v, props[k]), f"{mid}: {k}={v!r} invalid for {props[k]}"


@pytest.mark.parametrize("mid", CURATED["image_edit"]["models"] + CURATED["image_edit"].get("more", []))
def test_extra_refs_are_dropped_not_errored(mid):
    schema = _schema(mid)
    payload = asyncio.run(wavespeed.build_payload(None, schema, {**BASE, "images": [IMG.format(i) for i in range(20)]}))
    cap = (schema["properties"].get("images") or {}).get("maxItems")
    sent = payload.get("images") or [payload.get("image")]
    assert sent[0] == IMG.format(0)
    if cap:
        assert sent == [IMG.format(i) for i in range(cap)]

@pytest.mark.parametrize("mid", CURATED["reference_to_video"]["models"])
def test_video_reference_fields_preserve_order(mid):
    schema = _schema(mid)
    props = schema["properties"]
    images = [IMG.format(2), IMG.format(1)]
    video = "https://example.com/source.mp4"
    inputs = {**BASE, "feature": "reference_to_video", "reference_images": images}
    if "reference_videos" in props or "video" in props:
        inputs["reference_videos"] = [video]
    payload = asyncio.run(wavespeed.build_payload(None, schema, inputs, mid))
    assert payload.get("reference_images", payload.get("images")) == images
    if "reference_videos" in props:
        assert payload["reference_videos"] == [video]
    elif "video" in props:
        assert payload["video"] == video
    assert inputs["reference_images"] == images


@pytest.mark.parametrize("extra, error", [
    ({"reference_videos": ["https://example.com/1.mp4", "https://example.com/2.mp4"]}, "reference_videos accepts"),
    ({"reference_audios": ["https://example.com/sound.wav"]}, "does not support reference_audios"),
    ({"reference_images": [IMG.format(1), IMG.format(2)]}, "reference_images accepts"),
    ({"params": {"video": "replacement.mp4"}}, "reference_videos conflicts"),
])
def test_video_reference_rejected_before_upload(monkeypatch, extra, error):
    schema = {"properties": {"video": {"type": "string"}, "images": {"maxItems": 1}}}
    inputs = {"feature": "reference_to_video", "reference_videos": ["https://example.com/source.mp4"],
              "reference_images": [IMG.format(1)], **extra}
    monkeypatch.setattr(wavespeed, "_media", lambda *_: pytest.fail("unexpected upload"))
    with pytest.raises(wavespeed.WaveSpeedError, match=error):
        asyncio.run(wavespeed.build_payload(None, schema, inputs))


@pytest.mark.parametrize("mid", [CURATED["reference_to_video"]["models"][0], "wavespeed-ai/minimax-h3/reference-to-video"])
def test_video_reference_missing_clip_before_style_upload(mid, monkeypatch, fresh_user_dir):
    folder = fresh_user_dir / "input"
    folder.mkdir(exist_ok=True)
    for name in ("b.png", "a.png"):
        (folder / name).write_bytes(b"style")
    inputs = {"feature": "reference_to_video", "reference_images": ["b.png [input]", "a.png [input]"],
              "reference_videos": ["missing.mp4 [input]"]}
    uploads = []

    async def record(session, path, *, expected):
        assert expected
        uploads.append(Path(path).name)
        return f"https://example.com/{uploads[-1]}"

    monkeypatch.setattr(wavespeed, "_upload", record)
    with pytest.raises(wavespeed.WaveSpeedError, match=r"reference_videos\[0\]") as exc:
        asyncio.run(wavespeed.build_payload(None, _schema(mid), inputs, mid))
    assert exc.value.status == 400 and not uploads
    with pytest.raises(wavespeed.WaveSpeedError, match=r"reference_videos\[0\]"):
        asyncio.run(wavespeed.build_payload(None, _schema(mid), {
            **inputs, "reference_videos": ["/api/view?filename=missing.mp4&type=input"],
        }, mid))
    assert not uploads
    (folder / "missing.mp4").write_bytes(b"restored")
    payload = asyncio.run(wavespeed.build_payload(None, _schema(mid), inputs, mid))
    assert payload.get("images", payload.get("reference_images")) == ["https://example.com/b.png", "https://example.com/a.png"]
    assert sorted(uploads) == ["a.png", "b.png", "missing.mp4"]


async def test_video_reference_recheck_after_quote(monkeypatch, fresh_user_dir):
    folder = fresh_user_dir / "input"
    folder.mkdir(exist_ok=True)
    style, clip = folder / "style.png", folder / "source.mp4"
    style.write_bytes(b"style")
    clip.write_bytes(b"clip")
    inputs = {**BASE, "feature": "reference_to_video", "reference_images": ["style.png [input]"],
              "reference_videos": ["source.mp4 [input]"]}

    async def catalog():
        return FIXTURE

    async def quote(model, job):
        assert (await wavespeed.priced_inputs(model, job))["images"] == ["ref-1"]
        clip.unlink()
        return 0.01, "quote"

    monkeypatch.setattr(wavespeed, "catalog", catalog)
    monkeypatch.setattr(wavespeed, "quote", quote)
    monkeypatch.setattr(wavespeed, "needs_confirm", lambda _: False)
    monkeypatch.setattr(wavespeed, "_headers", lambda: {})
    monkeypatch.setattr(wavespeed, "_upload", lambda *_: pytest.fail("unexpected upload"))
    monkeypatch.setattr(wavespeed.aiohttp.ClientSession, "post", lambda *a, **k: pytest.fail("unexpected submit"))
    with pytest.raises(wavespeed.WaveSpeedError, match=r"reference_videos\[0\]"):
        await wavespeed.submit(inputs)
    assert not clip.exists()


@pytest.mark.parametrize("alias", [False, True])
@pytest.mark.parametrize("when", ["quote", "upload"])
async def test_reference_replaced_during_submit(monkeypatch, fresh_user_dir, alias, when):
    import os
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    folder = fresh_user_dir / "input"
    folder.mkdir(exist_ok=True)
    (folder / "style.png").write_bytes(b"style")
    clip = folder / "source.mp4"
    clip.write_bytes(b"first")
    model = wavespeed.resolve_model("reference_to_video", None)
    props = {"images": {}, "video": {}} if alias else {"reference_images": {}, "reference_videos": {}}
    monkeypatch.setitem(_schema(model), "properties", props)
    monkeypatch.setattr(wavespeed, "catalog", AsyncMock(return_value=FIXTURE))
    monkeypatch.setattr(wavespeed, "_headers", lambda: {})
    monkeypatch.setattr(wavespeed, "needs_confirm", lambda _: False)
    monkeypatch.setattr(wavespeed, "_uploaded", {})
    sent = []

    def replace():
        st = clip.stat()
        revised = folder / "replacement.mp4"
        revised.write_bytes(b"other")
        os.utime(revised, ns=(st.st_atime_ns, st.st_mtime_ns))
        revised.replace(clip)

    async def quote(*args):
        if when == "quote":
            replace()
        return 0.01, "quote"

    @asynccontextmanager
    async def post(session, url, *, data):
        assert url.endswith("/media/upload/binary")
        sent.append(url)
        assert when == "upload" and len(sent) == 1
        replace()
        yield SimpleNamespace(status=200, json=AsyncMock(return_value={"data": {"download_url": IMG.format(1)}}))

    monkeypatch.setattr(wavespeed, "quote", quote)
    monkeypatch.setattr(wavespeed.aiohttp.ClientSession, "post", post)
    inputs = {**BASE, "feature": "reference_to_video", "reference_images": ["style.png [input]"],
              "reference_videos": ["source.mp4 [input]"]}
    with pytest.raises(wavespeed.WaveSpeedError, match=r"reference_videos\[0\] changed"):
        await wavespeed.submit(inputs)
    assert len(sent) == int(when == "upload")
