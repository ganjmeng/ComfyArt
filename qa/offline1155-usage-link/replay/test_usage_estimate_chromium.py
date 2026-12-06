"""Check Usage in real Chromium after one offline managed generation."""

import json
import os
from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from ComfyArt.api import wavespeed
from test_e2e_skill_canvas_707 import app_url
from test_wavespeed import ws  # noqa: F401
from usage_http_flow import exercise_managed_usage
from usage_late_reply import exercise_late_provider_reply


@pytest.fixture
def mock_ws(ws):
    return ws


@pytest.mark.parametrize("scenario", ["settled", "late-reply"])
async def test_usage_after_managed_generation(app_url, bot_client, ws, monkeypatch, scenario):
    evidence = Path(os.environ["USAGE_ARTIFACTS"])
    expected = int(os.environ["USAGE_EXPECTED_ROWS"])
    if scenario == "settled":
        result = await exercise_managed_usage(bot_client, ws, monkeypatch, 0.03)
        labels = ["-$0.03", "-$0.04"][:expected]
    else:
        result = await exercise_late_provider_reply(bot_client, ws, monkeypatch, expected)
        labels = ["扣费情况未知"] if expected == 1 else ["-$0.03", "扣费情况未知"]

    async def mock_balance(_key):
        return 12.34

    monkeypatch.setattr(wavespeed, "fetch_balance", mock_balance)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(viewport={"width": 1280, "height": 800})
            page = await context.new_page()
            await page.add_init_script(
                "localStorage.setItem('comfyart.lang', 'zh');"
                "localStorage.setItem('comfyart.theme', 'light');"
                "localStorage.setItem('comfyart.rail.collapsed', '0');"
            )
            await page.goto(app_url)
            await page.get_by_test_id("home-shell").wait_for()
            await page.get_by_test_id("rail-settings").click()
            async with page.expect_response(lambda res: "/comfyart/usage?" in res.url) as usage:
                await page.get_by_test_id("settings-usage").click()
            response = await usage.value
            assert response.status == 200 and (await response.json())["total"] == expected

            rows = page.get_by_test_id("usage-row")
            await rows.nth(expected - 1).wait_for()
            assert await rows.count() == expected
            costs = await rows.locator(".ca-usage__cost").all_text_contents()
            assert costs == labels
            await page.locator(".ca-usage").screenshot(path=evidence / f"{scenario}.png")
            result["browser_cost_labels"] = costs
        finally:
            await browser.close()
    (evidence / f"{scenario}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
