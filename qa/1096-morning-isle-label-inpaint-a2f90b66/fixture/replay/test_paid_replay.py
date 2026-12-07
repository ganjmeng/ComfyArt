"""Replay an existing paid crop through exact Chromium without provider access."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

from PIL import Image
import pytest

from ComfyArt.api import wavespeed
import test_banner_replay as banner
import test_mask_live as prior
from test_mask_live import app_url  # noqa: F401

SOURCE_SHA = "c51e2ce90d90c065a903c735b5c92f742b8524532fdc8c63720dc242fe815781"
MASK_SHA = "d778a288800d195a30d23b49e41119618cf09f4572707ec51190a75e1a8c733e"
PAID_CROP_SHA = "bc465a221435ae4f23490157d73ab96f96adbc2ea655b659f6d149518b717edd"
PAID_PASTE_SHA = "df0070925f0af39fd4eb1c3ed3403fa271ea40a76a0b3f81ec54b3d972f5179b"
PAID_BOX = {"x": 163, "y": 0, "w": 1368, "h": 2352}
PAID_PIXELS = (2160, 3840)


def digest(data):
    return sha256(data).hexdigest()


def get_paid():
    paid_dir = Path(os.environ["LABEL_PAID"])
    receipt = json.loads((paid_dir / "live-inpaint-receipt.json").read_text())
    raw = (paid_dir / "supplier-crop-result.png").read_bytes()
    assert digest(raw) == receipt["provider_crop"]["sha256"] == PAID_CROP_SHA
    with Image.open(BytesIO(raw)) as checked:
        assert checked.format == "PNG" and checked.size == PAID_PIXELS == tuple(receipt["provider_crop"]["pixels"])
        checked.verify()
    assert receipt["verified"] and receipt["mode"] == "live" and receipt["source_sha256"] == SOURCE_SHA
    assert receipt["mask"]["sha256"] == MASK_SHA == digest((paid_dir / "browser-mask.png").read_bytes())
    assert receipt["request_crop"] == PAID_BOX == json.loads((paid_dir / "paste-box.json").read_text())
    assert receipt["canvas_paste_sha256"] == PAID_PASTE_SHA == digest((paid_dir / "canvas-paste-final.png").read_bytes())
    return raw


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    raw = get_paid()
    generate = banner.output_image

    def replay_paid(size, index):
        if index == 0:
            assert size == PAID_PIXELS
            return raw
        return generate(size, index)

    monkeypatch.setattr(banner, "BOARD_PIXELS", PAID_PIXELS)
    monkeypatch.setattr(banner, "output_image", replay_paid)
    async for state in prior.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        yield state


async def test_literal_paid_native_replay(app_url, mock_ws, monkeypatch):
    out = Path(os.environ["LABEL_OUT"])
    assert os.environ["LABEL_MODE"] == "simulate" and "SONA_AUTH_FILE" not in os.environ
    radius = int(os.environ["LABEL_INWARD_RADIUS"])
    if radius:
        from inward_feather import with_feather
        monkeypatch.setattr(wavespeed, "paste_result", with_feather(radius, wavespeed.paste_result))
    await prior.test_one_native_inpaint(app_url, mock_ws, monkeypatch)
    receipt = json.loads((out / "live-inpaint-receipt.json").read_text())
    audit = json.loads((out / "pixel-invariants.json").read_text())
    actual = digest((out / "canvas-paste-final.png").read_bytes())
    assert receipt["verified"] and receipt["mode"] == "simulate" and receipt["wallet_delta_usd"] == "0"
    assert receipt["provider_crop"]["sha256"] == PAID_CROP_SHA and receipt["mask"]["sha256"] == MASK_SHA
    assert receipt["request_crop"] == PAID_BOX and audit["pixel_invariants_pass"]
    assert receipt["canvas_paste_sha256"] == actual
    assert (actual == PAID_PASTE_SHA) == (radius == 0)
    (out / "replay-evidence.json").write_text(json.dumps({
        "pins": receipt["pins"], "mode": "credential_free_loopback", "inward_radius_pixels": radius,
        "source_sha256": SOURCE_SHA, "native_browser_mask_sha256": MASK_SHA, "native_paste_box": PAID_BOX,
        "paid_vendor_crop_sha256": PAID_CROP_SHA, "paid_native_canvas_sha256": PAID_PASTE_SHA,
        "replayed_canvas_sha256": actual, "matches_paid_native_canvas_byte_for_byte": actual == PAID_PASTE_SHA,
        "changed_pixels_outside_exact_paid_mask": audit["changed_pixels_outside_mask"],
        "changed_pixels_outside_approved_regions": audit["changed_pixels_outside_approved_regions"],
        "credentialed_requests": 0, "billed_requests": 0, "real_spend_usd": "0"
    }, indent=2) + "\n")
