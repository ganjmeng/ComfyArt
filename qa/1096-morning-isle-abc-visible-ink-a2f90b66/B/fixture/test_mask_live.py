"""Native inpaint launch with deferred release and full raw/paste evidence."""
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import gen_ledger
from ComfyArt.api.providers import ensure_run_store
from conftest import write_settings
from masked_edit_fence import KEEP, MaskedEditFence
import test_banner_replay as replay
from test_mask_quote import app_url, mask_url, mock_ws as quote_mock_ws, snapshot, validate_mask  # noqa: F401
from verify_candidate import load_pin


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    if os.environ["LABEL_MODE"] == "simulate":
        monkeypatch.setattr(replay, "BOARD_PIXELS", (1024, 1024))
    async for state in quote_mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        yield state


async def open_label_selection(page, app_url, source_file, plan):
    await page.goto(app_url)
    preference = await page.request.put(urljoin(app_url, "/comfyart/wavespeed/confirm"), data={"confirm_credits": 0})
    assert preference.ok and await preference.json() == {"confirm_credits": 0}
    async with page.expect_file_chooser() as picking:
        await page.get_by_test_id("home-tool-card-inpaint").click()
    await (await picking.value).set_files(str(source_file))
    mask_canvas = page.locator(".ca-inpaint__mask")
    await mask_canvas.wait_for(timeout=30000)
    await page.wait_for_function("() => window.__caEditor?.getCurrentPageShapes().some(s => s.type === 'image')")
    [source] = await snapshot(page)
    assert source["pixels"] == plan["source_pixels"]
    source_url = urljoin(app_url, source["src"])
    assert urlsplit(source_url).netloc == urlsplit(app_url).netloc
    result = await page.request.get(source_url)
    assert result.ok and sha256(await result.body()).hexdigest() == plan["source_sha256"]
    panel = page.locator(".ca-panel").filter(has=page.locator(".ca-panel__prompt--boxed"))
    await panel.get_by_role("button", name="套索", exact=True).click()
    feather = panel.locator("label").filter(has_text="羽化").locator("input[type=range]")
    await feather.press("Home")
    assert await feather.input_value() == "0"
    [width, height] = plan["source_pixels"]
    bounds = await mask_canvas.bounding_box()
    assert bounds and bounds["width"] > 100 and bounds["height"] > 100
    for region in plan["regions"]:
        screen = [(bounds["x"] + x / width * bounds["width"], bounds["y"] + y / height * bounds["height"])
                  for x, y in region["points"]]
        assert all(0 < x < 1440 and 0 < y < 900 for x, y in screen)
        await page.mouse.move(*screen[0])
        await page.mouse.down()
        for point in screen[1:] + screen[:1]:
            await page.mouse.move(*point)
        await page.mouse.up()
    await panel.locator(".ca-panel__prompt--boxed").fill(plan["prompt"])
    return source, panel


async def test_one_native_inpaint(app_url, mock_ws, monkeypatch):
    out = Path(os.environ["LABEL_OUT"])
    live = os.environ["LABEL_MODE"] == "live"
    if live:
        assert os.environ["LABEL_LIVE_APPROVED"] == "yes"
    write_settings(**{"enable-bot": False})
    pin = load_pin(Path(os.environ["LABEL_PINS"]))
    raw_plan = Path(os.environ["LABEL_PLAN"]).read_bytes()
    plan = json.loads(raw_plan)
    source_file = Path(plan["source_path"])
    source_bytes = source_file.read_bytes()
    assert sha256(source_bytes).hexdigest() == plan["source_sha256"]
    assert sha256(plan["prompt"].encode()).hexdigest() == plan["prompt_sha256"]
    selection = Path(os.environ["LABEL_APPROVED_SELECTION"])
    assert sha256(selection.read_bytes()).hexdigest() == plan["approved_selection_sha256"]
    selected = json.loads(selection.read_text())
    assert selected["polygons"] == {region["id"]: region["points"] for region in plan["regions"]}
    fence = MaskedEditFence(monkeypatch, out, plan, sha256(raw_plan).hexdigest(), pin, source_bytes,
                            Path(os.environ["LABEL_QUOTE"]), live=live,
                            marker=Path(os.environ["LABEL_ATTEMPT"]), cap=Decimal(os.environ["LABEL_MAX_USD"]))
    if not live:
        mock_ws["price"][fence.model] = float(fence.amount)
    opening = await fence.wallet()
    app_probes, masks, route_errors = [], [], []
    token = ""
    source_ref = ""
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")

        async def browser_boundary(route):
            request = route.request
            address = urlsplit(request.url)
            if address.scheme in {"http", "https"} and address.hostname != "127.0.0.1":
                await route.abort()
                return
            if request.method == "POST" and address.path.endswith("/wavespeed/run"):
                try:
                    inputs = request.post_data_json["inputs"]
                    assert len(app_probes) < 2 and inputs["feature"] == "image_edit"
                    assert inputs["paste"] == plan["native_crop"] and inputs["image"] == source_ref
                    assert inputs["prompt"] == plan["prompt"] + KEEP
                    assert not inputs.get("images") and not inputs.get("model") and not inputs.get("custom")
                    if not app_probes:
                        assert not inputs.get("confirmed") and not inputs.get("confirm_token")
                        local = await context.request.get(urljoin(app_url, mask_url(inputs["mask"])))
                        assert local.ok
                        mask_bytes = await local.body()
                        masks.append(validate_mask(mask_bytes, inputs["paste"], plan["source_pixels"], plan["regions"],
                                                   plan["raster_tolerance_px"]))
                        assert masks[0]["sha256"] == fence.mask_hash
                        (out / "browser-mask.png").write_bytes(mask_bytes)
                        (out / "paste-box.json").write_text(json.dumps(inputs["paste"], indent=2) + "\n")
                    else:
                        fence.present_confirmation(inputs, token)
                    app_probes.append(inputs)
                except AssertionError:
                    route_errors.append("inpaint_probe_mismatch")
                    await route.abort()
                    return
            await route.continue_()

        await context.route("**/*", browser_boundary)
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            source, panel = await open_label_selection(page, app_url, source_file, plan)
            source_ref = await page.evaluate("url => { const q = new URL(url, location.href).searchParams; "
                                             "return `${q.get('subfolder') ? q.get('subfolder') + '/' : ''}${q.get('filename')} [${q.get('type')}]` }", source["src"])
            mask_balance = {"mask": [page.get_by_test_id("ws-balance")], "mask_color": "#ffffff"}
            await page.screenshot(path=str(out / "01-native-mask.png"), animations="disabled", **mask_balance)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/wavespeed/run")) as response:
                await panel.get_by_role("button", name="生成", exact=True).click()
            native_quote = await response.value
            assert native_quote.status == 409 and len(app_probes) == len(masks) == 1 and not route_errors
            quote = (await native_quote.json())["error"]
            assert quote["model"] == fence.model and not quote.get("estimate") and not quote.get("unpriced")
            assert Decimal(str(quote["confirm_usd"])) == fence.amount
            token = quote.get("confirm_token") or ""
            dialog = page.get_by_test_id("confirm-dialog")
            await dialog.wait_for(timeout=15000)
            await dialog.screenshot(path=str(out / "02-native-quote.png"), animations="disabled")
            await fence.review(app_probes[0], masks[0]["sha256"], opening)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/wavespeed/run"),
                                            timeout=90_000) as response:
                await dialog.get_by_test_id("confirm-ok").click()
            accepted = await response.value
            assert accepted.status == 200 and fence.task
            assert (await accepted.json())["prompt_id"] == f"ws:pb-{fence.task}"
            await page.wait_for_function("() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').length === 2", timeout=360_000)
            placed = await snapshot(page)
            assert source in placed
            [result] = [item for item in placed if item["shape"] != source["shape"]]
            assert result["pixels"] == source["pixels"] == plan["source_pixels"]
            raw_url = urljoin(app_url, result["src"])
            assert urlsplit(raw_url).netloc == urlsplit(app_url).netloc
            placed_response = await page.request.get(raw_url)
            assert placed_response.ok
            final = await placed_response.body()
            with Image.open(BytesIO(final)) as image:
                assert image.format == "PNG" and list(image.size) == plan["source_pixels"]
            destination = out / "canvas-paste-final.png"
            with destination.open("xb") as file:
                file.write(final)
            verifier = os.environ["LABEL_PIXEL_VERIFIER"]
            check = subprocess.run([sys.executable, verifier, str(selection), str(source_file), str(destination),
                                    str(out / "browser-mask.png"), str(out / "paste-box.json")], capture_output=True, text=True)
            (out / "pixel-invariants.json").write_text(check.stdout)
            assert check.returncode == 0
            pixel_audit = json.loads(check.stdout)
            assert pixel_audit["pixel_invariants_pass"] and list(pixel_audit["changed_pixels_per_label"]) == ["B"]
            assert fence.upload_count == fence.submit_count == 1 and len(fence.prices) == 2 and fence.original
            width, height = fence.original["pixels"]
            assert abs(width / height - 1) <= 0.01
            assert len(app_probes) == 2 and not route_errors
            ledger = gen_ledger.run(fence.task)
            [usage] = [row for row in ensure_run_store().list_usage_events(run_id=f"ws:{fence.task}") if row["kind"] == "paid_call"]
            assert ledger["status"] == "completed" and Decimal(str(ledger["quoted_usd"])) == fence.amount
            assert usage["status"] == "done" and Decimal(str(usage["amount_usd"])) == fence.amount
            delta = opening - await fence.wallet()
            assert abs(delta - (fence.amount if live else Decimal(0))) <= Decimal("0.0001")
            await page.evaluate("() => { const e = window.__caEditor; e.selectNone(); e.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(out / "03-native-paste.png"), animations="disabled", **mask_balance)
            receipt = {"verified": True, "mode": os.environ["LABEL_MODE"], "pins": pin, "task": fence.task,
                       "request_crop": plan["native_crop"], "mask": masks[0], "provider_crop": fence.original,
                       "canvas_paste_sha256": sha256(final).hexdigest(), "source_sha256": plan["source_sha256"],
                       "edit_model": fence.model, "price_input": fence.tier, "supplier_uploads": fence.upload_count,
                       "supplier_submits": fence.submit_count, "wallet_delta_usd": str(delta), "quoted_usd": str(fence.amount),
                       "usage_usd": str(usage["amount_usd"]), "native_quote_http": 409, "native_confirm_http": 200,
                       "provider_prompt_sha256": fence.prompt_sha}
            (out / "live-inpaint-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        finally:
            await browser.close()
