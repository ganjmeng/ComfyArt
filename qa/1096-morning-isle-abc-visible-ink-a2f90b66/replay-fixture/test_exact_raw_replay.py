"""Replay the literal archived A or B crop through its existing native browser path."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

from PIL import Image
import pytest

import test_banner_replay as banner
import test_mask_live as wrapped
from test_mask_live import app_url  # noqa: F401

SOURCE_SHA = "c51e2ce90d90c065a903c735b5c92f742b8524532fdc8c63720dc242fe815781"


def digest(data):
    return sha256(data).hexdigest()


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    role = os.environ["RAW_REPLAY_ROLE"]
    path = Path(os.environ["RAW_REPLAY_PAID"])
    expected = json.loads(Path(os.environ["RAW_REPLAY_ARTIFACT_PINS"]).read_text())[role]
    receipt = json.loads((path / "live-inpaint-receipt.json").read_text())
    plan = json.loads(Path(os.environ["LABEL_PLAN"]).read_text())
    assert receipt["verified"] and receipt["mode"] == "live"
    assert digest(Path(plan["source_path"]).read_bytes()) == plan["source_sha256"] == receipt["source_sha256"] == SOURCE_SHA
    assert receipt["pins"] == json.loads(Path(os.environ["LABEL_PINS"]).read_text())
    assert receipt["mask"]["region_ids"] == [role]
    assert receipt["request_crop"] == plan["native_crop"] == expected["box"] == json.loads((path / "paste-box.json").read_text())
    assert receipt["mask"]["sha256"] == plan["native_mask_sha256"] == expected["mask_sha256"] == digest((path / "browser-mask.png").read_bytes())
    assert receipt["canvas_paste_sha256"] == expected["paste_sha256"] == digest((path / "canvas-paste-final.png").read_bytes())
    raw = (path / "supplier-crop-result.png").read_bytes()
    assert receipt["provider_crop"]["sha256"] == expected["raw_sha256"] == digest(raw)
    with Image.open(BytesIO(raw)) as original:
        assert original.format == "PNG" and original.size == tuple(receipt["provider_crop"]["pixels"]) == (1024, 1024)
        original.verify()
    fallback = banner.output_image

    def output(size, index):
        if index == 0:
            assert size == (1024, 1024)
            return raw
        return fallback(size, index)

    monkeypatch.setattr(banner, "output_image", output)
    async for state in wrapped.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        yield state


async def test_paid_crop_replays_exact_bytes(app_url, mock_ws, monkeypatch):
    role = os.environ["RAW_REPLAY_ROLE"]
    out = Path(os.environ["LABEL_OUT"])
    paid = Path(os.environ["RAW_REPLAY_PAID"])
    assert os.environ["LABEL_MODE"] == "simulate"
    assert not ({"MORNING_AUTH_FILE", "SONA_AUTH_FILE", "DEEPSEEK_API_KEY", "HTTPS_PROXY"} & os.environ.keys())
    await wrapped.test_one_native_inpaint(app_url, mock_ws, monkeypatch)
    files = ("supplier-crop-result.png", "canvas-paste-final.png", "browser-mask.png", "paste-box.json")
    for name in files:
        assert (out / name).read_bytes() == (paid / name).read_bytes(), name
    receipt = json.loads((out / "live-inpaint-receipt.json").read_text())
    audit = json.loads((out / "pixel-invariants.json").read_text())
    assert receipt["mode"] == "simulate" and receipt["wallet_delta_usd"] == "0"
    assert receipt["supplier_uploads"] == receipt["supplier_submits"] == 1
    assert audit["pixel_invariants_pass"] and audit["changed_pixels_outside_mask"] == 0
    assert audit["changed_pixels_outside_approved_regions"] == 0 and list(audit["changed_pixels_per_label"]) == [role]
    (out / "exact-replay-evidence.json").write_text(json.dumps({
        "role": role, "pins": receipt["pins"], "mode": "credential_free_native_loopback_replay",
        "source_sha256": SOURCE_SHA, "provider_prompt_sha256": receipt["provider_prompt_sha256"],
        "paired_paid_artifact_sha256": {name: digest((out / name).read_bytes()) for name in files},
        "native_crop": receipt["request_crop"], "supplier_crop_pixels": receipt["provider_crop"]["pixels"],
        "source_and_final_pixels": audit["source_and_output_pixels"],
        "matches_paid_artifacts_byte_for_byte": True, "pixel_audit": audit,
        "upstream_provider_calls": 0, "real_spend_usd": "0",
    }, indent=2) + "\n")
