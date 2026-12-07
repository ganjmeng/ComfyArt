"""Credential-free replay of the result that kept the unwanted label ink."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

from PIL import Image
import pytest

import test_banner_replay as banner
import test_mask_live as prior
from test_mask_live import app_url  # noqa: F401

RAW_SHA = "0debc2e65efacc5e18b9d09b35a42ea604a1294525d856b1f9573b35baffbb5b"
PASTE_SHA = "ed0c740529de00ccde4554e6583fd492b5a1d8c0c15d27ec10bdf9aff811c15b"
MASK_SHA = "81ceb5078bff443c6638f3f81931c64f1626fefb0295d86f9819ca04b30b9477"
SOURCE_SHA = "c51e2ce90d90c065a903c735b5c92f742b8524532fdc8c63720dc242fe815781"
BOX = {"x": 280, "y": 1828, "w": 384, "h": 384}


def digest(data):
    return sha256(data).hexdigest()


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    paid = Path(os.environ["PAID_C_EVIDENCE"])
    receipt = json.loads((paid / "live-inpaint-receipt.json").read_text())
    raw = (paid / "supplier-crop-result.png").read_bytes()
    assert digest(raw) == receipt["provider_crop"]["sha256"] == RAW_SHA
    assert receipt["verified"] and receipt["mode"] == "live" and receipt["source_sha256"] == SOURCE_SHA
    assert digest((paid / "canvas-paste-final.png").read_bytes()) == receipt["canvas_paste_sha256"] == PASTE_SHA
    assert digest((paid / "browser-mask.png").read_bytes()) == receipt["mask"]["sha256"] == MASK_SHA
    assert receipt["request_crop"] == BOX == json.loads((paid / "paste-box.json").read_text())
    with Image.open(BytesIO(raw)) as image:
        assert image.format == "PNG" and image.size == (1024, 1024)
        image.verify()
    fallback = banner.output_image

    def output(size, index):
        if index == 0:
            assert size == (1024, 1024)
            return raw
        return fallback(size, index)

    monkeypatch.setattr(banner, "output_image", output)
    async for state in prior.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        yield state


async def test_first_paid_c_reproduces_ink_retention(app_url, mock_ws, monkeypatch):
    out = Path(os.environ["LABEL_OUT"])
    paid = Path(os.environ["PAID_C_EVIDENCE"])
    assert os.environ["LABEL_MODE"] == "simulate" and "SONA_AUTH_FILE" not in os.environ
    await prior.test_one_native_inpaint(app_url, mock_ws, monkeypatch)
    for name in ("supplier-crop-result.png", "canvas-paste-final.png", "browser-mask.png", "paste-box.json"):
        assert (out / name).read_bytes() == (paid / name).read_bytes(), name
    receipt = json.loads((out / "live-inpaint-receipt.json").read_text())
    pixel = json.loads((out / "pixel-invariants.json").read_text())
    assert receipt["mode"] == "simulate" and receipt["wallet_delta_usd"] == "0"
    assert pixel["pixel_invariants_pass"] and pixel["changed_pixels_outside_mask"] == 0
    outcome = {
        "pins": receipt["pins"], "mode": "credential_free_native_replay", "supplier_crop_sha256": RAW_SHA,
        "native_paste_sha256": PASTE_SHA, "native_mask_sha256": MASK_SHA, "native_crop": BOX,
        "matches_paid_artifacts_byte_for_byte": True, "physical_pixel_guard_pass": True,
        "known_visual_regression": "All original unwanted lower label ink remains in the paid image",
        "visual_acceptance": "hold", "provider_calls": 0, "real_spend_usd": "0",
    }
    (out / "negative-replay-evidence.json").write_text(json.dumps(outcome, indent=2) + "\n")
