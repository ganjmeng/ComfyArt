"""One source and one native bottle-label lasso, one read-only price and Cancel."""
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import aiohttp
from aiohttp import web
from PIL import Image, ImageChops, ImageDraw, ImageFilter
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import wavespeed
from conftest import write_settings
from quote_transport import BALANCE, ORIGIN, PRICE, QuoteFence
from test_banner_replay import app_url, mock_ws as banner_mock_ws, snapshot  # noqa: F401
from test_a_class_fullapp_e2e_911 import _wait
from verify_candidate import load_pin

B_POINTS = [[1141, 1096], [1301, 1159], [1197, 1377], [1034, 1321]]
SOURCE_SHA = "c51e2ce90d90c065a903c735b5c92f742b8524532fdc8c63720dc242fe815781"


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    handle = web.Application._handle

    async def synthetic_balance(app, request):
        if request.method == "GET" and request.path == BALANCE:
            return web.json_response({"code": 200, "data": {"balance": 10}})
        return await handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", synthetic_balance)
    async for state in banner_mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        yield state


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(wavespeed._base() + BALANCE) as response:
            assert response.ok
            payload = await response.json()
            return Decimal(str(payload["data"]["balance"]))


def install_fence(monkeypatch, out, pin, plan, plan_hash, official):
    prior_request = aiohttp.ClientSession._request
    blocked, attempts = [], []
    if official:
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)

    async def loops_only(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if address.scheme != "http" or address.hostname != "127.0.0.1":
            blocked.append("foreign_host")
            raise AssertionError("Non-loopback fallback is unavailable")
        kwargs["allow_redirects"] = False
        return await prior_request(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", loops_only)
    expected, model = plan["price_input"], plan["edit_model"]
    assert expected == {"aspect_ratio": "1:1", "resolution": "1k", "images": ["ref-1"]}
    fence = QuoteFence(out, wavespeed._base(), official=official, model=model, ratio=expected["aspect_ratio"], refs=True)
    fence.expected = expected.copy()  # The isolated crop selects 1K rather than the generic 2K fence default.
    fence.install(monkeypatch)
    fenced_request = aiohttp.ClientSession._request
    marker = Path(__file__).with_name(f"official-price-dispatched.{pin['head']}.{plan_hash}")

    async def exact_once(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if method.upper() == "POST" and (address.scheme, address.netloc, address.path) == (
            fence.origin.scheme, fence.origin.netloc, PRICE
        ):
            body = kwargs.get("json")
            if body != {"model_id": model, "input": expected}:
                if not official:
                    fence.record("dry_tier_mismatch", observed=body)
                raise AssertionError("Price contract differs from the locked crop SKU/tier")
            assert not attempts and not address.query and not address.fragment
            if official:
                marker.touch(mode=0o600, exist_ok=False)
            attempts.append("price")
        return await fenced_request(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", exact_once)
    return fence, attempts, blocked


def mask_url(annotated):
    refs, sep, kind = annotated.rpartition(" [")
    assert sep and kind == "input]"
    subfolder, _, filename = refs.rpartition("/")
    return "/api/view?" + urlencode({"filename": filename, "subfolder": subfolder, "type": "input"})


def validate_mask(raw_mask, box, source_size, regions, tolerance):
    size = (box["w"], box["h"])
    with Image.open(BytesIO(raw_mask)) as image:
        assert image.format == "PNG" and image.size == size and image.mode == "RGBA"
        selected = ImageChops.invert(image.getchannel("A"))
    selected_full = Image.new("L", tuple(source_size))
    selected_full.paste(selected, (box["x"], box["y"]))
    ideal = Image.new("L", tuple(source_size))
    for region in regions:
        points = [tuple(point) for point in region["points"]]
        target = Image.new("L", tuple(source_size))
        ImageDraw.Draw(target).polygon(points, fill=255)
        assert ImageChops.multiply(selected_full, target).getbbox(), f"Empty selection in {region['id']}"
        ideal = ImageChops.lighter(ideal, target)
    # Under an actual lasso, physical pointer and internal canvas rounding move edges a few source pixels.
    support = selected_full.point(lambda value: 255 if value else 0)
    assert ImageChops.subtract(support, ideal.filter(ImageFilter.MaxFilter(tolerance * 2 + 1))).getbbox() is None
    return {"sha256": sha256(raw_mask).hexdigest(), "crop": box, "region_ids": [region["id"] for region in regions]}


async def test_one_localized_edit_quote_cancel(app_url, mock_ws, monkeypatch):
    out = Path(os.environ["LABEL_OUT"])
    official = os.environ["LABEL_MODE"] == "official"
    write_settings(**{"enable-bot": False})
    pin = load_pin(Path(os.environ["LABEL_PINS"]))
    plan_path = Path(os.environ["LABEL_PLAN"])
    plan_bytes = plan_path.read_bytes()
    plan = json.loads(plan_bytes)
    plan_hash = sha256(plan_bytes).hexdigest()
    source_file = Path(plan["source_path"])
    expected_sha = plan["source_sha256"]
    raw = source_file.read_bytes()
    assert sha256(raw).hexdigest() == expected_sha == SOURCE_SHA
    with Image.open(BytesIO(raw)) as original:
        assert original.format == "PNG" and list(original.size) == plan["source_pixels"] == [1568, 2352]
    prompt = plan["prompt"]
    assert sha256(prompt.encode()).hexdigest() == plan["prompt_sha256"]
    assert plan["edit_model"] == "openai/gpt-image-2.6-sunburst/edit"
    assert plan["regions"] == [{"id": "B", "points": B_POINTS}] and plan["raster_tolerance_px"] == 3
    selection = Path(__file__).with_name("selection-b.json").read_bytes()
    assert sha256(selection).hexdigest() == plan["approved_selection_sha256"]
    assert json.loads(selection)["polygons"] == {"B": B_POINTS}
    expected_crop = plan["native_crop"]
    expected_mask = plan.get("native_mask_sha256")
    if official:
        assert expected_crop and expected_mask
    if official:
        assert expected_crop is not None and expected_mask, "Official quote requires the observed dry crop and mask"
    fence, price_attempts, server_blocks = install_fence(monkeypatch, out, pin, plan, plan_hash, official)
    opening = await balance()
    app_probes, browser_blocks = [], []
    receipt = {"pins": pin, "verified": False, "supplier_mode": os.environ["LABEL_MODE"], "plan_sha256": plan_hash,
               "input_sha256": expected_sha, "source_pixels": plan["source_pixels"], "prompt_sha256": plan["prompt_sha256"],
               "expected_model": plan["edit_model"], "expected_price_input": plan["price_input"], "kind": "native_inpaint_crop"}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")

        async def guarded_browser(route):
            request = route.request
            address = urlsplit(request.url)
            if address.scheme in {"http", "https"} and address.hostname != "127.0.0.1":
                await route.abort()
                return
            if request.method == "POST" and address.path.endswith("/wavespeed/run"):
                inputs = request.post_data_json["inputs"]
                if app_probes or inputs.get("confirmed") or inputs.get("confirm_token") or inputs.get("feature") != "image_edit":
                    browser_blocks.append("unexpected_submit")
                    await route.abort()
                    return
                crop = inputs.get("paste")
                valid_crop = (isinstance(crop, dict)
                              and 392 <= crop.get("w", 0) <= 408 and 416 <= crop.get("h", 0) <= 432
                              and 961 <= crop.get("x", 0) <= 976 and 1018 <= crop.get("y", 0) <= 1033)
                if expected_crop is not None:
                    valid_crop = valid_crop and crop == expected_crop
                if not valid_crop or not inputs.get("mask") or not inputs.get("image") or inputs.get("images"):
                    browser_blocks.append("missing_local_selection")
                    await route.abort()
                    return
                if expected_mask:
                    local_mask = await context.request.get(urljoin(app_url, mask_url(inputs["mask"])))
                    if not local_mask.ok or sha256(await local_mask.body()).hexdigest() != expected_mask:
                        browser_blocks.append("local_mask_mismatch")
                        await route.abort()
                        return
                app_probes.append(inputs)
            await route.continue_()

        await context.route("**/*", guarded_browser)
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url)
            native_pref = await page.request.put(urljoin(app_url, "/comfyart/wavespeed/confirm"), data={"confirm_credits": 0})
            assert native_pref.ok and await native_pref.json() == {"confirm_credits": 0}
            async with page.expect_file_chooser() as picking:
                await page.get_by_test_id("home-tool-card-inpaint").click()
            await (await picking.value).set_files(str(source_file))
            mask_canvas = page.locator(".ca-inpaint__mask")
            await mask_canvas.wait_for(timeout=30000)
            await page.wait_for_function("() => window.__caEditor?.getCurrentPageShapes().some(s => s.type === 'image')")
            [source] = await snapshot(page)
            assert source["pixels"] == plan["source_pixels"]
            src_url = urljoin(app_url, source["src"])
            assert urlsplit(src_url).netloc == urlsplit(app_url).netloc
            raw_source = await page.request.get(src_url)
            assert raw_source.ok
            assert sha256(await raw_source.body()).hexdigest() == expected_sha
            panel = page.locator(".ca-panel").filter(has=page.locator(".ca-panel__prompt--boxed"))
            await panel.get_by_role("button", name="套索", exact=True).click()
            feather = panel.locator("label").filter(has_text="羽化").locator("input[type=range]")
            await feather.press("Home")
            assert await feather.input_value() == "0"
            [w, h] = plan["source_pixels"]
            bounds = await mask_canvas.bounding_box()
            assert bounds and bounds["width"] > 100 and bounds["height"] > 100
            for region in plan["regions"]:
                screen = [(bounds["x"] + x / w * bounds["width"], bounds["y"] + y / h * bounds["height"])
                          for x, y in region["points"]]
                assert all(0 < x < 1440 and 0 < y < 900 for x, y in screen)
                await page.mouse.move(*screen[0])
                await page.mouse.down()
                for point in screen[1:] + screen[:1]:
                    await page.mouse.move(*point)
                await page.mouse.up()
            await panel.locator(".ca-panel__prompt--boxed").fill(prompt)
            await page.screenshot(path=str(out / "01-native-mask.png"), animations="disabled",
                                  mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/wavespeed/run")) as response:
                await panel.get_by_role("button", name="生成", exact=True).click()
            preflight = await response.value
            [app_input] = app_probes
            assert app_input["prompt"] == prompt + ". Keep everything else in the image unchanged."
            assert not app_input.get("model") and not app_input.get("custom")
            # The app used the same local source file identity in the native request.
            ref = parse_qs(urlsplit(src_url).query)
            file_part = "/".join(part for part in (ref.get("subfolder", [""])[0], ref["filename"][0]) if part)
            assert app_input["image"] == f"{file_part} [{ref['type'][0]}]"
            saved_mask = await page.request.get(urljoin(app_url, mask_url(app_input["mask"])))
            assert saved_mask.ok
            raw_mask = await saved_mask.body()
            (out / "browser-mask.png").write_bytes(raw_mask)
            (out / "paste-box.json").write_text(json.dumps(app_input["paste"], indent=2) + "\n")
            receipt["local_mask"] = validate_mask(raw_mask, app_input["paste"], plan["source_pixels"], plan["regions"],
                                                  plan["raster_tolerance_px"])
            assert preflight.status == 409
            answer = (await preflight.json())["error"]
            [quote] = fence.prices
            assert answer["model"] == plan["edit_model"] and not answer.get("estimate") and not answer.get("unpriced")
            assert Decimal(str(answer["confirm_usd"])) == Decimal(quote["amount_usd"])
            assert quote["parameters"] == plan["price_input"]
            dialog = page.get_by_test_id("confirm-dialog")
            await dialog.wait_for(timeout=15000)
            await dialog.screenshot(path=str(out / "02-native-quote.png"), animations="disabled")
            await dialog.get_by_test_id("confirm-cancel").click()
            await dialog.wait_for(state="hidden", timeout=10000)
            assert await _wait(lambda: len(app_probes) == 1, timeout=5)
            assert not browser_blocks and not server_blocks and not fence.blocked and not mock_ws["submits"] and not mock_ws["uploads"]
            assert (not mock_ws["quotes"]) == official and len(price_attempts) == 1
            assert [source] == await snapshot(page)
            delta = opening - await balance()
            assert delta == 0
            await page.screenshot(path=str(out / "03-native-cancelled.png"), animations="disabled",
                                  mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")
            receipt.update(verified=True, preflight_http=409, disposition="native_inpaint_quote_cancelled",
                           price_usd=quote["amount_usd"], wallet_delta_usd=str(delta.normalize()),
                           supplier_billed_tasks=0, supplier_media_uploads=0, canvas_images=1, confirmed_job_posts=0)
        finally:
            receipt.update(prices=fence.prices, supplier_blocked=fence.blocked, server_blocks=server_blocks,
                           browser_blocks=browser_blocks, unconfirmed_probe_count=len(app_probes), price_attempts=len(price_attempts))
            (out / "evidence.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
            await browser.close()
