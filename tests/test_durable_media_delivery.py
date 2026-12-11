"""Ordinary history must recover already-downloaded media without a new provider read."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import folder_paths
from PIL import Image
import pytest

from ComfyArt.api import gen_ledger, provider_admin, wavespeed


URLS = ["https://cdn.fixture.local/first.png", "https://cdn.fixture.local/second.png"]


def png(color):
    out = BytesIO()
    Image.new("RGB", (32, 24), color).save(out, "PNG", compress_level=0)
    return out.getvalue()


class Response:
    headers = {"Content-Type": "image/png"}

    def __init__(self, data, status=200):
        self.data = data
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def read(self):
        return self.data

    async def json(self, **_):
        return self.data


async def history(task):
    request = make_mocked_request("GET", f"/comfyart/wavespeed/history/{task}", match_info={"task": task})
    response = await wavespeed.wavespeed_history(request)
    return response.status, json.loads(response.text)


@pytest.mark.parametrize("provider", ["wavespeed", "replicate"])
@pytest.mark.parametrize("after_restart", ["intact", "ledger_trimmed", "deleted", "different_bytes"])
async def test_completed_local_media_replays_in_order_after_restart(
        monkeypatch, fresh_user_dir, provider, after_restart):
    monkeypatch.setattr(wavespeed, "_jobs", {})
    monkeypatch.setattr(provider_admin, "_replicate_jobs", {})
    monkeypatch.setattr(wavespeed, "_headers", lambda: {})
    monkeypatch.setenv("REPLICATE_API_TOKEN", "offline-fixture")
    task = f"{provider}-fixture-1234"
    gen_ledger.record_submit(task, provider, "fixture-model", "text_to_image", .1035)
    first = png("red")
    historical = os.environ.get("COMFYART_REPLAY_ORIGINAL")
    if historical and after_restart != "different_bytes":
        first = Path(historical).read_bytes()
        assert sha256(first).hexdigest() == "62e60ea6e2aca3e05e13ddd1fae5353271180c75d46b163c8afbc0933319e34c"
    second = png("blue")
    media = dict(zip(URLS, (first, second), strict=True))
    reads = []

    class Session:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        def get(self, url):
            reads.append(url)
            if url in media:
                return Response(media[url])
            assert url.endswith(f"/predictions/{task}/result"), url
            return Response({"data": {"status": "completed", "outputs": URLS}})

    prediction = AsyncMock(return_value={"status": "succeeded", "output": URLS})
    monkeypatch.setattr(provider_admin, "_fetch_prediction", prediction)
    monkeypatch.setattr(wavespeed.aiohttp, "ClientSession", Session)
    before_status, before = await history(task)
    assert before_status == 200
    assert before[f"ws:{task}"]["generation_succeeded"] is True
    refs = before[f"ws:{task}"]["outputs"]["ws"]["images"]
    files = [Path(folder_paths.get_output_directory()) / ref["subfolder"] / ref["filename"] for ref in refs]
    assert [path.read_bytes() for path in files] == [first, second]
    assert gen_ledger.run(task)["status"] == "completed"
    assert reads[-2:] == URLS

    wavespeed._jobs.clear()
    provider_admin._replicate_jobs.clear()
    monkeypatch.delenv("REPLICATE_API_TOKEN", raising=False)
    if after_restart == "ledger_trimmed":
        Path(gen_ledger.path()).unlink()
    elif after_restart == "deleted":
        files[0].unlink()
    elif after_restart == "different_bytes":
        replacement = png("green")
        assert len(replacement) == len(first) and replacement != first
        files[0].write_bytes(replacement)

    def offline(**_):
        pytest.fail("the completed receipt must be handled without opening a supplier session")

    monkeypatch.setattr(wavespeed.aiohttp, "ClientSession", offline)
    after_status, after = await history(task)
    if after_restart in {"intact", "ledger_trimmed"}:
        assert after_status == 200
        assert after == before
        assert [sha256(path.read_bytes()).digest() for path in files] == [
            sha256(first).digest(), sha256(second).digest()
        ]
    else:
        assert after_status == 200
        entry = after[f"ws:{task}"]
        assert entry["status"]["completed"] is True and entry["status"]["status_str"] == "error"
        assert entry["status"]["messages"][0][1]["ws_kind"] == "localDeliveryUnavailable"
        assert entry["generation_succeeded"] is True and entry["outputs"] == {}
        assert gen_ledger.run(task)["status"] == "completed"

    assert prediction.await_count == int(provider == "replicate")


@pytest.mark.parametrize("provider", ["wavespeed", "replicate"])
@pytest.mark.parametrize(
    "first_after_restart", ["expired", "changed_bytes", "changed_url", "reordered", "changed_during_download"]
)
async def test_partial_media_resumes_only_verified_outputs(
        monkeypatch, fresh_user_dir, provider, first_after_restart):
    monkeypatch.setattr(wavespeed, "_jobs", {})
    monkeypatch.setattr(provider_admin, "_replicate_jobs", {})
    monkeypatch.setattr(wavespeed, "_headers", lambda: {})
    monkeypatch.setenv("REPLICATE_API_TOKEN", "offline-fixture")
    task = f"{provider}-partial-7416e"
    gen_ledger.record_submit(task, provider, "fixture-model", "image_edit", .1035)
    first, second = png("red"), png("blue")
    archive = os.environ.get("COMFYART_PARTIAL_MEDIA_ORIGINALS")
    if archive:
        first, second = (Path(path).read_bytes() for path in archive.split(os.pathsep))
        assert [sha256(data).hexdigest() for data in (first, second)] == [
            "dd05a926fde3499950b5f4f46aa7c4c1a233ae9aebb8c28bbb0f94fc9f586393",
            "a8622544fca6d50b52ba6090d21d43baaf8d532187a189fd589b85472e784024",
        ]
    outputs = [f"{URLS[0]}?revision=a", URLS[1]]
    media = {outputs[0]: Response(first), outputs[1]: Response(b"", 503)}
    reads = []
    change_during_read = False

    class Session:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        def get(self, url):
            if url in media:
                if change_during_read and url == URLS[1]:
                    first_path.unlink()
                reads.append(url)
                return media[url]
            assert url.endswith(f"/predictions/{task}/result"), url
            return Response({"data": {"status": "completed", "outputs": outputs}})

    async def replicate_prediction(prediction_id, _token):
        assert prediction_id == task
        return {"status": "succeeded", "output": outputs}

    monkeypatch.setattr(provider_admin, "_fetch_prediction", replicate_prediction)
    monkeypatch.setattr(wavespeed.aiohttp, "ClientSession", Session)
    status, pending = await history(task)
    assert status == 200 and pending[f"ws:{task}"]["status"]["completed"] is False
    assert pending[f"ws:{task}"]["outputs"] == {}
    assert reads == outputs
    assert gen_ledger.run(task)["status"] == "submitted"
    folder = Path(folder_paths.get_output_directory()) / wavespeed.SUBFOLDER
    first_path = folder / f"ws_{task[:12]}_0.png"
    assert first_path.read_bytes() == first
    wavespeed._jobs.clear()
    provider_admin._replicate_jobs.clear()
    reads.clear()
    media[outputs[1]] = Response(second)
    expected = [first, second]
    if first_after_restart == "expired":
        media[outputs[0]] = Response(b"", 403)
        expected_reads = [outputs[1]]
    elif first_after_restart == "changed_bytes":
        replacement = bytes([first[0] ^ 1]) + first[1:]
        assert len(replacement) == len(first)
        first_path.write_bytes(replacement)
        expected_reads = list(outputs)
    elif first_after_restart == "changed_url":
        outputs[0] = f"{URLS[0]}?revision=b"
        media[outputs[0]] = Response(second)
        expected = [second, second]
        expected_reads = list(outputs)
    elif first_after_restart == "reordered":
        outputs.reverse()
        expected = [second, first]
        expected_reads = list(outputs)
    else:
        change_during_read = True
        status, interrupted = await history(task)
        assert status == 200 and interrupted[f"ws:{task}"]["outputs"] == {}
        assert gen_ledger.run(task)["status"] == "submitted"
        assert reads == [outputs[1]]
        change_during_read = False
        wavespeed._jobs.clear()
        provider_admin._replicate_jobs.clear()
        reads.clear()
        expected_reads = [outputs[0]]

    status, completed = await history(task)
    assert status == 200
    entry = completed[f"ws:{task}"]
    assert entry["generation_succeeded"] is True
    refs = entry["outputs"]["ws"]["images"]
    assert [(folder / ref["filename"]).read_bytes() for ref in refs] == expected
    assert reads == expected_reads
    assert gen_ledger.run(task)["status"] == "completed"
    assert gen_ledger.run(task)["outputs"] == 2
    assert not list((folder / ".deliveries").glob("*.partial.json"))
    wavespeed._jobs.clear()
    provider_admin._replicate_jobs.clear()

    def offline(**_):
        pytest.fail("completed media must replay without a supplier session")

    monkeypatch.setattr(wavespeed.aiohttp, "ClientSession", offline)
    assert await history(task) == (200, completed)
