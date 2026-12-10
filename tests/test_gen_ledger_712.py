"""#712: no silent failures. The task id is saved at submit, a lost poll resumes with it, and a run that may be billed
with no image lands in the `failures` list with its cost and generation_succeeded=false. Mock WaveSpeed only, $0."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path

import folder_paths
from PIL import Image
import pytest
from aiohttp import ClientSession, ServerDisconnectedError

from ComfyArt.api import gen_ledger, wavespeed
from test_durable_media_delivery import Response, history
from test_skill_sunburst_size_tolerance_911 import SB_T2I, sunburst_catalog  # noqa: F401
from test_wavespeed import T2I, ws  # noqa: F401  (mocked WaveSpeed API)

MODEL = "wavespeed-ai/minimax-h3/text-to-video"
BODY = {"feature": "text_to_video", "model": MODEL, "prompt": "x", "duration": 5, "confirmed": True}


def _info(hist: dict, task: str) -> dict:
    return hist[f"ws:{task}"]["status"]["messages"][0][1]


async def test_id_saved_before_polling(ws):  # noqa: F811
    ws["status"] = "processing"
    task = await wavespeed.submit(dict(BODY))
    row = gen_ledger.run(task)
    assert row["status"] == "submitted" and row["model"] == MODEL and ws["polls"] == 0


async def test_completed_without_output_is_failed_with_cost(ws):  # noqa: F811
    ws["no_outputs"] = True
    ws["prices"][MODEL] = 0.32
    task = await wavespeed.submit(dict(BODY))
    hist = await wavespeed.poll(task)
    info = _info(hist, task)
    assert info["ws_kind"] == "noOutput" and info["ws_charged"] == pytest.approx(0.32)
    assert info["ws_task_id"] == task  # #712: the UI shows it
    assert hist[f"ws:{task}"]["generation_succeeded"] is False
    fail = [f for f in gen_ledger.failures() if f["task_id"] == task]
    assert len(fail) == 1 and fail[0]["cost_usd"] == pytest.approx(0.32) and fail[0]["generation_succeeded"] is False


async def test_no_task_id_is_failed_with_cost(ws):  # noqa: F811
    ws["no_id"] = True
    ws["prices"][MODEL] = 0.32
    with pytest.raises(wavespeed.WaveSpeedError) as e:
        await wavespeed.submit(dict(BODY))
    assert e.value.kind == "noTaskId" and e.value.charged == pytest.approx(0.32)
    fail = gen_ledger.failures()[-1]
    assert fail["task_id"] is None and fail["kind"] == "noTaskId" and fail["cost_usd"] == pytest.approx(0.32)
    assert fail["possibly_billed"] is True


async def test_disconnected_submit_is_booked_with_unknown_billing(ws, monkeypatch):  # noqa: F811
    post = ClientSession.post

    def disconnect_after_submit(session, url, **kwargs):
        if str(url).endswith(f"/api/v3/{MODEL}"):
            raise ServerDisconnectedError()
        return post(session, url, **kwargs)

    monkeypatch.setattr(ClientSession, "post", disconnect_after_submit)
    with pytest.raises(wavespeed.WaveSpeedError, match="may have been charged") as error:
        await wavespeed.submit(dict(BODY))
    assert error.value.kind == "noTaskId"
    assert [row["possibly_billed"] for row in gen_ledger.failures()] == [True]


async def test_poll_timeout_recovered_with_saved_id(ws, monkeypatch):  # noqa: F811
    task = await wavespeed.submit(dict(BODY))  # mock finishes at once
    monkeypatch.setattr(wavespeed, "IMAGE_JOB_TIMEOUT", 0.0)
    monkeypatch.setattr(wavespeed, "JOB_TIMEOUT", 0.0)
    hist = await wavespeed.poll(task)
    assert hist[f"ws:{task}"]["generation_succeeded"] is True
    assert len(ws["submits"]) == 1 and gen_ledger.run(task)["status"] == "completed"
    assert not [f for f in gen_ledger.failures() if f["task_id"] == task]


async def test_poll_resumes_after_restart_from_ledger(ws):  # noqa: F811
    task = await wavespeed.submit(dict(BODY))
    wavespeed._jobs.pop(task)  # server restarted; only the saved id is left
    hist = await wavespeed.poll(task)
    assert hist[f"ws:{task}"]["generation_succeeded"] is True and len(ws["submits"]) == 1


def _provider_image(name, digest, size, mode="RGB"):
    archived = os.environ.get(name)
    if archived:
        data = Path(archived).read_bytes()
        assert sha256(data).hexdigest() == digest
        return data
    output = BytesIO()
    color = (26, 43, 79, 180) if mode == "RGBA" else (26, 43, 79)
    Image.new(mode, size, color).save(output, "PNG")
    return output.getvalue()


def _splash_mismatch():
    return _provider_image(
        "COMFYART_RESTARTED_SIZE_MISMATCH",
        "3dc02f56a6c80794ae3fc4732f70fc873b5860692313c0e61b72c0256aac89b2",
        (1088, 1920), "RGBA",
    )


def _downloaded(entry):
    [ref] = entry["outputs"]["ws"]["images"]
    return _local_media(ref)


def _local_media(ref):
    return (Path(folder_paths.get_output_directory()) / ref["subfolder"] / ref["filename"]).read_bytes()


async def _restart_before_first_poll(ws, body, **options):
    ws["cdn"] = body
    task = await wavespeed.submit({
        "feature": "text_to_image", "model": T2I, "prompt": "deliver with the agreed media contract",
        "confirmed": True, **options,
    })
    ledger = gen_ledger.run(task)
    assert ledger["status"] == "submitted" and ws["polls"] == 0 and len(ws["submits"]) == 1
    wavespeed._jobs.clear()
    return task, ledger


@pytest.mark.parametrize(
    ("request_width", "request_height", "same_size"),
    [(1080, 1920, False), (1080, 1920, True), (1152, 2048, False)],
    ids=["1088-wide-mismatch", "1080-wide-match", "smaller-than-requested"],
)
async def test_restart_keeps_exact_delivery_size_and_original_bytes(ws, request_width, request_height, same_size):
    actual_width = 1080 if same_size else 1088
    body = _provider_image(
        "COMFYART_RESTARTED_SIZE_MATCH",
        "29cb1cc156e7be93535fe4dfd1fcb1f803e248dffe92f933714dc3d7a96901b9",
        (1080, 1920),
    ) if same_size else _splash_mismatch()
    task, ledger = await _restart_before_first_poll(
        ws, body, width=request_width, height=request_height, size_lock=True, size_lock_mode="ratio",
    )
    status, result = await history(task)
    assert status == 200
    entry = result[f"ws:{task}"]
    assert entry["requested_size"] == {"width": request_width, "height": request_height}
    assert entry["provider_output"] == entry["delivered_size"] == {"width": actual_width, "height": 1920}
    assert entry["size_check"] == {"match": same_size, "mode": "exact"}
    assert entry["generation_succeeded"] is True and _downloaded(entry) == body
    assert entry["outputs"]["ws"]["images"][0]["metadata"] == {"width": actual_width, "height": 1920}
    if request_height > 1920:
        assert "1088×1920" in entry["size_notice"]["zh"]
        assert "1088×1920" in entry["size_notice"]["en"]
    else:
        assert "size_notice" not in entry
    assert ledger["delivery"] == {"size_lock": True, "expect_pixels": [request_width, request_height]}
    assert "prompt" not in ledger and "delivery" not in ws["submits"][0][1]
    wavespeed._jobs.clear()
    assert await history(task) == (200, result)
    assert ws["polls"] == 1 and len(ws["submits"]) == 1


async def test_restart_keeps_tier_ratio_delivery(ws, sunburst_catalog):
    body = _provider_image(
        "COMFYART_RESTARTED_RATIO_ORIGINAL",
        "58a2dc667d766d594252c288817ee59a819cc434309ea4fb86b64e92a25a70fa",
        (1664, 2224),
    )
    task, ledger = await _restart_before_first_poll(
        ws, body, model=SB_T2I, width=1536, height=2048, size_lock=True, size_lock_mode="ratio",
    )
    status, result = await history(task)
    assert status == 200
    entry = result[f"ws:{task}"]
    assert entry["size_check"] == {"match": True, "mode": "ratio", "ratio_error_pct": pytest.approx(0.2398, abs=1e-3)}
    assert entry["provider_output"] == entry["delivered_size"] == {"width": 1664, "height": 2224}
    assert "size_notice" not in entry and _downloaded(entry) == body
    assert ledger["delivery"]["size_mode"] == "ratio"
    assert "size" not in ws["submits"][0][1] and len(ws["submits"]) == 1


async def test_restart_keeps_opaque_delivery_and_noise_failure(ws):
    body = _splash_mismatch()
    task, ledger = await _restart_before_first_poll(ws, body, width=1080, height=1920, opaque_output=True)
    status, result = await history(task)
    assert status == 200
    with Image.open(BytesIO(_downloaded(result[f"ws:{task}"]))) as delivered:
        assert delivered.mode == "RGB"
        assert delivered.size == (1088, 1920)
    assert ledger["delivery"] == {"opaque_output": True}

    noise = Path(__file__).with_name("fixtures") / "brand_noise" / "pos-4a41cc5a-spec.png"
    ws["cdn"] = noise.read_bytes()
    task = await wavespeed.submit({"feature": "text_to_image", "model": T2I, "prompt": "brand sheet",
                                  "confirmed": True, "opaque_output": True})
    wavespeed._jobs.clear()
    status, result = await history(task)
    assert status == 200
    rejected = result[f"ws:{task}"]
    assert rejected["status"]["status_str"] == "error" and rejected["outputs"] == {}
    assert rejected["charged"] is True and rejected["refunded"] is False
    assert _info(result, task)["ws_kind"] == "noOutput"
    assert gen_ledger.run(task)["status"] == "failed" and len(ws["submits"]) == 2


async def test_restart_requires_svg_when_provider_returns_png(ws, sunburst_catalog):
    task, ledger = await _restart_before_first_poll(ws, _splash_mismatch(), model=SB_T2I, output_format="svg")
    status, reply = await history(task)
    assert status == 400
    assert reply["error"]["kind"].startswith("svg")
    assert ledger["delivery"] == {"svg": True}
    assert ws["submits"][0][1]["output_format"] == "svg" and len(ws["submits"]) == 1


async def test_restart_keeps_already_downloaded_opaque_output(ws, monkeypatch):
    from ComfyArt.api.image_delivery import flatten_opaque

    first = _splash_mismatch()
    second = _provider_image(
        "COMFYART_RESTARTED_SIZE_MATCH",
        "29cb1cc156e7be93535fe4dfd1fcb1f803e248dffe92f933714dc3d7a96901b9",
        (1080, 1920), "RGBA",
    )
    first_url, second_url = [f"{wavespeed._base()}/cdn/out.png?slot={number}" for number in (1, 2)]
    ws["outputs"] = [first_url, second_url]
    reads = []
    resumed = False
    http_get = ClientSession.get

    def get(session, url, **kwargs):
        if url == first_url:
            reads.append(url)
            return Response(b"", 403) if resumed else Response(first)
        if url == second_url:
            reads.append(url)
            return Response(second) if resumed else Response(b"", 503)
        return http_get(session, url, **kwargs)

    monkeypatch.setattr(ClientSession, "get", get)
    task = await wavespeed.submit({"feature": "text_to_image", "model": T2I, "prompt": "two opaque images",
                                  "confirmed": True, "opaque_output": True})
    status, pending = await history(task)
    assert status == 200 and pending[f"ws:{task}"]["outputs"] == {}
    assert reads == [first_url, second_url]
    wavespeed._jobs.clear()
    resumed = True
    status, result = await history(task)
    assert status == 200
    returned = result[f"ws:{task}"]["outputs"]["ws"]["images"]
    assert [_local_media(ref) for ref in returned] == [flatten_opaque(first), flatten_opaque(second)]
    assert reads == [first_url, second_url, second_url] and len(ws["submits"]) == 1


async def test_run_raw_no_output_recorded(ws):  # noqa: F811
    ws["no_outputs"] = True
    with pytest.raises(wavespeed.WaveSpeedError) as e:
        await wavespeed.run_raw({"feature": "text_to_image", "prompt": "x", "confirmed": True})
    assert e.value.kind == "noOutput"
    assert gen_ledger.failures()[-1]["kind"] == "noOutput"


def test_ui_shows_reason_and_amount():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "src"
    ts = (root / "wsErrors.ts").read_text()
    assert "'noOutput', 'noTaskId'" in ts
    import json
    for lang in ("en", "zh"):
        loc = json.loads((root / "locales" / f"{lang}.json").read_text())
        for k in ("noOutput", "noTaskId"):
            assert "{0}" in loc[f"wsErr.{k}"] and "${0}" not in loc[f"wsErr.{k}"] and f"wsErr.{k}NoAmount" in loc


def test_unregistered_model_raises():
    from ComfyArt.api import auto_models
    with pytest.raises(auto_models.UnregisteredModel):
        auto_models.registered({"model": "nope/x"}, {"a"}, "text_to_image/x")


def test_explicit_fallback_switches_with_log_line(caplog):
    from ComfyArt.api import auto_models
    with caplog.at_level("WARNING"):
        assert auto_models.registered({"model": "nope/x", "fallback": ["nope/y", "a"]}, {"a"}, "text_to_image/x") == ("a", "nope/x")
    assert "registered fallback a" in caplog.text and "nope/x" in caplog.text
