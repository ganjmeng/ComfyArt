"""Manual GenPanel quote, then an upstream price rise while the first quote is fresh."""

import json
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import urlsplit

from aiohttp import web
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import wavespeed
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url


MODEL = "openai/gpt-image-2.6-flare/text-to-image"
PROMPT = "A blue bowl on white paper. Offline manual quote transport fixture."


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    catalog = {item["model_id"]: item for item in host.MODELS}
    catalog[MODEL] = host.FIXTURE[MODEL]
    monkeypatch.setattr(host, "MODELS", list(catalog.values()))
    handle = web.Application._handle
    prices, uploads = [], []
    state = None

    async def observe(server, request):
        if request.method == "POST" and request.path == "/api/v3/model/price":
            body = await request.json()
            prices.append({"model": body["model_id"], "input": body.get("input"),
                           "amount_usd": state["price"].get(body["model_id"])})
        elif request.method == "POST" and request.path == "/api/v3/media/upload/binary":
            uploads.append(True)
        return await handle(server, request)

    monkeypatch.setattr(web.Application, "_handle", observe)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"][MODEL] = 0.75
        state.update(price_observations=prices, observed_uploads=uploads)
        yield state


@pytest.mark.parametrize("scenario, updated_price", [("rise-cancel", 1.20), ("stable", 0.75), ("lower", 0.65)])
async def test_manual_canvas_requote_with_fresh_cache(app_url, mock_ws, scenario, updated_price):
    out = Path(os.environ["MANUAL_QUOTE_OUT"]) / scenario
    out.mkdir()
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins[2] == "2596fc79cf66284b568688ebbb6df51a72150cae"
    runs = []
    cancellation = False
    elapsed = None

    def report():
        return {"pins": pins, "scope": "manual canvas generation · no references · fresh quote cache", "scenario": scenario,
                "model": MODEL, "seconds_between_75_card_and_first_approval_response": elapsed,
                "quote_cache_ttl_seconds": wavespeed.QUOTE_TTL, "manual_cache_manipulation": False,
                "browser_run_responses": runs, "provider_prices": mock_ws["price_observations"],
                "provider_posts": mock_ws["submits"], "provider_upload_count": len(mock_ws["observed_uploads"]),
                "replacement_quote_cancelled": cancellation, "actual_provider_requests": 0, "actual_spend_usd": "0"}

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                            service_workers="block")
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light');localStorage.setItem('comfyart.e2e','1')")
        dialog = page.get_by_test_id("confirm-dialog")
        try:
            await page.goto(app_url + "?project=manual-fresh-requote&new=1")
            await page.locator(".tl-canvas").wait_for()
            await page.locator(".ca-dock .ca-split .ca-bar__btn").first.click()
            prompt = page.locator(".ca-gen__prompt")
            await expect(prompt).to_be_visible()
            await prompt.fill(PROMPT)
            model_selector = page.locator(".ca-gen__foot [data-pill=model]")
            await model_selector.click()
            menu = page.get_by_test_id("model-menu")
            auto = menu.get_by_role("switch")
            if await auto.get_attribute("aria-checked") == "true":
                await auto.click()
            row = menu.locator(f'button[title="{MODEL}"]')
            await row.scroll_into_view_if_needed()
            await row.click()
            await expect(model_selector).to_have_attribute("data-model", MODEL)

            async def click_observe(action):
                async with page.expect_response(lambda response: response.request.method == "POST" and
                                                urlsplit(response.url).path.endswith("/wavespeed/run")) as pending:
                    await action.click()
                response = await pending.value
                body = await response.json()
                err = body.get("error") if isinstance(body, dict) else None
                inputs = response.request.post_data_json
                runs.append({"status": response.status, "approved_usd": inputs.get("confirmed_quote_usd"),
                             "quoted_usd": err.get("confirm_usd") if isinstance(err, dict) else None,
                             "requested_model": inputs.get("inputs", {}).get("model")})

            await click_observe(page.locator(".ca-gen__send"))
            assert runs == [{"status": 409, "approved_usd": None, "quoted_usd": 0.75, "requested_model": MODEL}], runs
            await expect(dialog).to_contain_text("75 积分")
            assert not mock_ws["submits"] and not mock_ws["observed_uploads"]
            if scenario == "rise-cancel":
                await page.screenshot(path=out / "01-original-75.jpg", quality=87, animations="disabled")
            since_card = time.monotonic()
            prices_before = len(mock_ws["price_observations"])
            assert all(call["amount_usd"] == 0.75 for call in mock_ws["price_observations"] if call["model"] == MODEL)
            mock_ws["price"][MODEL] = updated_price

            await click_observe(dialog.get_by_test_id("confirm-ok"))
            elapsed = round(time.monotonic() - since_card, 3)
            assert elapsed < wavespeed.QUOTE_TTL
            exact_prices = mock_ws["price_observations"][prices_before:]
            images = page.locator('.tl-shape[data-shape-type="image"] img')
            if scenario == "rise-cancel":
                assert runs[-1] == {"status": 409, "approved_usd": 0.75, "quoted_usd": 1.20,
                                    "requested_model": MODEL}, runs
                assert any(call["model"] == MODEL and call["amount_usd"] == updated_price and
                           call["input"].get("prompt") == PROMPT for call in exact_prices), exact_prices
                await expect(dialog).to_contain_text("120 积分")
                await expect(dialog).to_contain_text(host.ZH["jobs.confirmPriceChanged"])
                assert not mock_ws["submits"] and not mock_ws["observed_uploads"]
                await page.screenshot(path=out / "02-refreshed-120.jpg", quality=87, animations="disabled")
                await dialog.get_by_test_id("confirm-cancel").click()
                await expect(dialog).to_be_hidden()
                await expect(images).to_have_count(0)
                assert not mock_ws["submits"]
                cancellation = True
                await page.screenshot(path=out / "03-cancelled.jpg", quality=87, animations="disabled")
            else:
                assert runs[-1] == {"status": 200, "approved_usd": 0.75, "quoted_usd": None,
                                    "requested_model": MODEL}, runs
                await expect(dialog).to_be_hidden()
                await expect(images).to_have_count(1, timeout=15000)
                ((submitted_model, payload),) = mock_ws["submits"]
                assert submitted_model == MODEL
                assert [row for row in exact_prices if row["input"].get("prompt") == PROMPT] == [
                    {"model": MODEL, "amount_usd": updated_price, "input": payload}]
            assert len(runs) == 2 and not mock_ws["observed_uploads"]
            (out / "receipt.json").write_text(json.dumps(report(), ensure_ascii=False, indent=2) + "\n")
        except Exception:
            await page.screenshot(path=out / "diagnostic.jpg", quality=85, animations="disabled")
            (out / "diagnostic.json").write_text(json.dumps(report(), ensure_ascii=False, indent=2) + "\n")
            raise
        finally:
            await browser.close()
