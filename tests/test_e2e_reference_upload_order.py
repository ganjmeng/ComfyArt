"""Keep selection order across separate file picks and wait for every active template input."""
import asyncio
from pathlib import Path
from urllib.parse import urljoin

import pytest

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_e2e_project_reference_order_1196 import _image

pw = pytest.importorskip("playwright.async_api")
pytestmark = pytest.mark.skipif(not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file(),
                                reason="needs built dist/")


@pytest.fixture
async def delayed_upload(app_url, fake_provider, monkeypatch):
    from ComfyArt.api import bot

    monkeypatch.setattr(bot, "list_providers", lambda: [fake_provider])
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})
    started, release = asyncio.Event(), asyncio.Event()

    async def hold(route):
        started.set()
        await release.wait()
        await route.continue_()

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block")
        try:
            await page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(urljoin(app_url, "/")) else r.abort())
            await page.route(urljoin(app_url, "/api/upload/image"), hold, times=1)
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            yield page, started, release
        finally:
            release.set()
            await page.unroute_all(behavior="wait")
            await browser.close()


async def test_marketplace_waits_for_parallel_image_uploads(app_url, delayed_upload):
    page, started, release = delayed_upload
    await page.goto(app_url)
    await page.get_by_test_id("rail-skills").click()
    skill = "motion-poster-generator"
    card = page.locator(f'[data-testid="skills-wall-card"][data-skill="{skill}"]')
    await card.hover()
    await card.get_by_role("button", name="Templates", exact=True).click()
    await page.locator('[data-testid="skill-run-preset"][data-preset="t2"]').click()
    await page.locator("#skill-run-start_frame").set_input_files(_image("first.png", "#824b33"))
    await asyncio.wait_for(started.wait(), 10)
    await page.locator("#skill-run-source_image").set_input_files(_image("final.png", "#547e86"))
    await page.locator('[data-key="source_image"] .ca-gen__ref img').wait_for()
    go = page.get_by_test_id("skill-run-go")
    assert await go.is_disabled()
    release.set()
    await pw.expect(go).to_be_enabled()
    await go.click()
    chips = page.locator('[data-testid="composer-capsule"][data-loose]')
    await pw.expect(chips).to_have_count(2)
    for chip, name in zip(await chips.all(), ("final.png", "first.png"), strict=True):
        await pw.expect(chip).to_have_attribute("title", f"skill-{skill}-{name}")


@pytest.mark.parametrize("home", [False, True], ids=["chat", "home"])
async def test_composer_waits_for_queued_reference_uploads(app_url, delayed_upload, home):
    page, started, release = delayed_upload
    await page.goto(app_url if home else f"{app_url}?project=queued-reference-uploads&new=1")
    box = page.locator(".ca-landing__box" if home else ".ca-composer")
    picker = box.locator('input[type="file"][multiple]').first
    send = box.locator('button[data-slot="send"]')
    composer = box.locator("textarea")
    prompt = "Use image 1 for colour, image 2 for shape."
    await composer.fill(prompt)
    await pw.expect(send).to_be_enabled(timeout=12000)
    await picker.set_input_files(_image("first.png", "#824b33"))
    await asyncio.wait_for(started.wait(), 10)
    await picker.set_input_files(_image("second.png", "#547e86"))
    await pw.expect(send).to_be_disabled()
    await composer.press("Enter")
    await pw.expect(composer).to_have_value(prompt)
    release.set()
    chips = box.locator(".ca-landing__ref img" if home else "[data-loose] img")
    await pw.expect(chips).to_have_count(2)
    await pw.expect(send).to_be_enabled()
    for chip, name in zip(await chips.all(), ("first.png", "second.png"), strict=True):
        assert name in await chip.get_attribute("src")
    await pw.expect(composer).to_have_value(prompt)
