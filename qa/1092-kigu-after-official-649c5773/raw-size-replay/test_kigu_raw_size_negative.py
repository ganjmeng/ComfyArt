"""Replay the paid KIGU undersized supplier PNG through Chromium and the native After flow."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

from PIL import Image
import pytest

import test_after_once as prior
import test_before_after_replay as supplier_fixture
from test_after_once import app_url, local_agent, ws_forward  # noqa: F401

RAW_SHA256 = "985c135e6feb90389dd21dd439919cb37d8ed398afe4182671d6887c6fe38752"
REQUIRED = [2048, 2048]
ACTUAL = [1920, 1920]


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    archive = Path(os.environ["KIGU_PAID_AFTER_ARCHIVE"])
    paid = json.loads((archive / "evidence.json").read_text())
    raw = (archive / "supplier-original.png").read_bytes()
    assert paid["verified"] and paid["mode"] == "live-once" and paid["stage"] == 1
    assert paid["requested_pixels"] == REQUIRED and paid["delivered_pixels"] == ACTUAL
    assert paid["physical_dimensions_match"] is False and paid["stage_two_quotes"] == 0
    assert paid["supplier_submits"] == paid["canvas_images"] == 1
    assert paid["source_count"] == paid["supplier_uploads"] == 0
    assert sha256(raw).hexdigest() == paid["supplier_fixture"]["sha256"] == paid["canvas_sha256"] == RAW_SHA256
    assert raw == (archive / "canvas-original.png").read_bytes()
    with Image.open(BytesIO(raw)) as original:
        assert original.format == "PNG" and list(original.size) == ACTUAL
        original.verify()
    other_assets = supplier_fixture.colored_fixture

    def serve_actual(index, size):
        if index == 0:
            assert list(size) == REQUIRED
            return raw
        return other_assets(index, size)

    monkeypatch.setattr(supplier_fixture, "colored_fixture", serve_actual)
    async for state in prior.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        yield state


async def test_kigu_after_keeps_paid_1920_size_negative(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    output = Path(os.environ["KIGU_AFTER_OUT"])
    archive = Path(os.environ["KIGU_PAID_AFTER_ARCHIVE"])
    assert os.environ["KIGU_AFTER_MODE"] == "simulate-release" and os.environ["GATE"] == "1"
    assert not ({"KIGU_AUTH_FILE", "SONA_AUTH_FILE", "DEEPSEEK_API_KEY", "HTTPS_PROXY"} & os.environ.keys())
    await prior.test_kigu_after_once(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
    paid = json.loads((archive / "evidence.json").read_text())
    replay = json.loads((output / "evidence.json").read_text())
    for key in ("pins", "scenario_sha256", "stage", "role", "brief_sha256", "prompt_sha256", "model", "tier", "intake_answers"):
        assert replay[key] == paid[key]
    assert replay["verified"] and replay["billing_is_local_simulation"]
    assert replay["browser_jobs"] == ["accepted_generation_request"] and not replay["browser_rejected"]
    assert replay["requested_pixels"] == REQUIRED  # Prior Chromium gate checks actual browser request width/height.
    assert replay["delivered_pixels"] == replay["supplier_and_canvas_pixels"] == ACTUAL
    assert replay["supplier_fixture"]["sha256"] == replay["canvas_sha256"] == RAW_SHA256
    assert replay["physical_dimensions_match"] is False
    assert replay["native_starts"] == replay["supplier_submits"] == replay["canvas_images"] == 1
    assert replay["source_count"] == replay["supplier_uploads"] == replay["stage_two_quotes"] == 0
    assert replay["external_requests"] == replay["actual_external_cost_usd"] == 0
    for name in ("supplier-original.png", "canvas-original.png"):
        assert (output / name).read_bytes() == (archive / name).read_bytes()
    (output / "size-negative-evidence.json").write_text(json.dumps({
        "mode": "credential_free_native_loopback_replay", "pins": replay["pins"], "scenario_sha256": replay["scenario_sha256"],
        "stage": 1, "role": replay["role"], "intake_answers": replay["intake_answers"],
        "requested_pixels_at_browser": REQUIRED, "supplier_and_canvas_pixels": ACTUAL,
        "after_artifact_byte_for_byte_sha256": RAW_SHA256, "matches_paid_original_and_canvas_byte_for_byte": True,
        "physical_dimensions_match": False, "physical_size_acceptance": "hold",
        "stage_two_quotes": 0, "loopback_jobs": 1, "supplier_uploads": 0,
        "external_requests": 0, "real_spend_usd": "0",
    }, ensure_ascii=False, indent=2) + "\n")
