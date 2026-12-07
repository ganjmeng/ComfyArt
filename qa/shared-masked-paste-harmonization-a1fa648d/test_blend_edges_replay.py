"""Run the real masked edit controls with the archived A response and locked supplier simulation."""

from hashlib import sha256
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import wavespeed
from conftest import write_settings
import test_banner_replay as banner
import test_mask_live as prior
from test_mask_live import app_url  # noqa: F401


A_RAW = "01b3c109bf52a2203bb6141c2b9bb8769fc2d04d0a85060f50297e2479d92457"
A_MASK = "dc5f047dd2a1cea50658ad5aca4b69c3d0c808be2d1a31501dadf8d17376cf58"
A_NATIVE = "8e0bd88cfe9d340372bac49d4ea2c1351eec93bfe9018a7519c0700a63f51759"
A_BLEND = "011a3ebe276a88d8abbdb1100567c9ee00ec9f08d3fec57873ca27eff8640083"


def artifact_dir():
    return Path(os.environ["LABEL_OUT"])


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    assert os.environ["LABEL_MODE"] == "simulate" and "SONA_AUTH_FILE" not in os.environ
    paid = Path(os.environ["PAID_A_EVIDENCE"])
    receipt = json.loads((paid / "live-inpaint-receipt.json").read_text())
    raw = (paid / "supplier-crop-result.png").read_bytes()
    assert receipt["verified"] and receipt["mode"] == "live"
    assert sha256(raw).hexdigest() == A_RAW == receipt["provider_crop"]["sha256"]
    assert sha256((paid / "browser-mask.png").read_bytes()).hexdigest() == A_MASK == receipt["mask"]["sha256"]
    assert sha256((paid / "canvas-paste-final.png").read_bytes()).hexdigest() == A_NATIVE == receipt["canvas_paste_sha256"]
    fallback = banner.output_image

    def replay_output(size, index):
        if index == 0:
            assert size == (1024, 1024)
            return raw
        return fallback(size, index)

    monkeypatch.setattr(banner, "output_image", replay_output)
    async for state in prior.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        yield state


async def test_native_a_blend_edges_replays_exact_paid_response(app_url, mock_ws, monkeypatch):
    out = artifact_dir()
    enabled = os.environ["BLEND_EDGES"] == "on"
    original_open = prior.open_label_selection

    async def select_mode(page, app_url, source_file, plan):
        source, panel = await original_open(page, app_url, source_file, plan)
        checkbox = panel.get_by_role("checkbox", name="融合边缘", exact=True)
        assert await checkbox.is_visible() and not await checkbox.is_checked()
        if enabled:
            await checkbox.check()
        assert await checkbox.is_checked() == enabled
        return source, panel

    submitted = []
    initial_submit = wavespeed._submit_paste

    async def capture_app_inputs(inputs):
        submitted.append({"exists": "harmonize_paste" in inputs, "value": inputs.get("harmonize_paste")})
        return await initial_submit(inputs)

    completed = []
    initial_poll = wavespeed._poll_wrapped

    async def capture_history(group, job):
        result = await initial_poll(group, job)
        entry = result[f"ws:{group}"]
        if entry["status"].get("status_str") == "completed":
            completed.append(entry.get("paste_harmonization"))
        return result

    monkeypatch.setattr(prior, "open_label_selection", select_mode)
    monkeypatch.setattr(wavespeed, "_submit_paste", capture_app_inputs)
    monkeypatch.setattr(wavespeed, "_poll_wrapped", capture_history)
    await prior.test_one_native_inpaint(app_url, mock_ws, monkeypatch)

    assert submitted == [{"exists": enabled, "value": True if enabled else None}] * 2
    status = {"status": "applied"} if enabled else None
    assert completed and all(value == status for value in completed)
    case = json.loads((out / "live-inpaint-receipt.json").read_text())
    audit = json.loads((out / "pixel-invariants.json").read_text())
    assert case["provider_crop"]["sha256"] == A_RAW and case["mask"]["sha256"] == A_MASK
    assert case["canvas_paste_sha256"] == (A_BLEND if enabled else A_NATIVE)
    assert case["mode"] == "simulate" and case["wallet_delta_usd"] == "0" and audit["changed_pixels_outside_mask"] == 0
    result = {
        "candidate": json.loads(Path(os.environ["BLEND_UI_PIN"]).read_text()),
        "historical_paid_a": case["pins"], "mode": "local Chromium replay with archived supplier bytes",
        "checkbox_default_off": True, "user_enabled": enabled, "app_request_flags": submitted,
        "completion_harmonization": status, "supplier_crop_sha256": A_RAW, "browser_mask_sha256": A_MASK,
        "native_quote_http": case["native_quote_http"], "native_confirm_http": case["native_confirm_http"],
        "local_simulated_uploads": case["supplier_uploads"], "local_simulated_submits": case["supplier_submits"],
        "canvas_paste_sha256": case["canvas_paste_sha256"], "canvas_pixels": audit["source_and_output_pixels"],
        "changed_pixels_outside_mask": 0, "external_supplier_calls": 0, "new_supplier_spend_usd": 0,
    }
    (out / "blend-replay.json").write_text(json.dumps(result, indent=2) + "\n")


async def test_english_control_stays_with_mask_edit(app_url, mock_ws):
    write_settings(**{"enable-bot": False})
    source = json.loads(Path(os.environ["LABEL_PLAN"]).read_text())["source_path"]
    requests = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US", service_workers="block")
        await context.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")

        async def request_boundary(route):
            url = urlsplit(route.request.url)
            if url.scheme in {"http", "https"} and url.hostname != "127.0.0.1":
                await route.abort()
                return
            if route.request.method == "POST" and url.path.endswith("/wavespeed/run"):
                requests.append(url.path)
                await route.abort()
                return
            await route.continue_()

        await context.route("**/*", request_boundary)
        try:
            for name, expected in (("inpaint", True), ("move", False)):
                page = await context.new_page()
                await page.goto(app_url)
                if name == "move":
                    await page.get_by_test_id("home-more-tools").click()
                    card = page.get_by_test_id("home-more-tool-move")
                else:
                    card = page.get_by_test_id("home-tool-card-inpaint")
                async with page.expect_file_chooser() as picking:
                    await card.click()
                await (await picking.value).set_files(source)
                await page.locator(".ca-inpaint__mask").wait_for(timeout=30000)
                toggle = page.get_by_role("checkbox", name="Blend edges", exact=True)
                assert await toggle.is_visible() == expected
                if expected:
                    assert not await toggle.is_checked()
                await page.screenshot(path=str(artifact_dir() / f"english-{name}.png"), animations="disabled")
                await page.close()
            assert not requests
        finally:
            await browser.close()
