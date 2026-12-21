"""Analysis must not replace a designer's instructions, even if the request is slow."""
import asyncio
from urllib.parse import urljoin

import pytest

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401
from test_e2e_project_reference_canvas_1196 import _controls


@pytest.mark.parametrize("manual", [True, False], ids=["authored", "automatic"])
async def test_purpose_survives_analysis_and_reopen(app_url, mock_ws, fake_provider, monkeypatch, manual):
    from ComfyArt.api import bot

    monkeypatch.setattr(bot, "list_providers", lambda: [fake_provider])
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})
    url = f"{app_url}?project=analysis-purpose"
    purpose = "Palette only. Keep my layout."
    observation = "Centered shape on a navy field."
    release = asyncio.Event()

    async def analyze(route):
        await release.wait()
        await route.fulfill(json={"text": f"<think>internal</think>{observation}"})

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.route("**/comfyart/llm/complete", analyze)
            await page.route("**/bot/chats/*/send", lambda route: route.fulfill(json={"ok": True}))
            shelf = page.get_by_test_id("project-references")
            card = shelf.get_by_test_id("project-reference-card")
            note = card.get_by_test_id("project-reference-note")

            async def open_project(target):
                await page.goto(target)
                await page.locator(".tl-canvas").wait_for()
                if not await shelf.is_visible():
                    await page.get_by_test_id("project-reference-toggle").click()

            async def edit(value):
                await note.click()
                field = card.get_by_test_id("project-reference-note-input")
                await field.fill(value)
                await field.press("Enter")

            await open_project(url + "&new=1")
            await shelf.get_by_test_id("project-reference-file").set_input_files(_controls()[0])
            if manual:
                await edit("Palette only.")
            await card.get_by_test_id("project-reference-menu").click()
            async with page.expect_request("**/comfyart/llm/complete"):
                await page.get_by_role("button", name="Style Analysis", exact=True).click()
            if manual:
                await edit(purpose)
            release.set()
            await pw.expect(card).to_contain_text(observation)
            saved_url = urljoin(app_url, "/api/comfyart/projects/analysis-purpose")
            for _ in range(60):
                saved = await page.request.get(saved_url)
                if saved.ok and observation in await saved.text():
                    break
                await asyncio.sleep(0.1)
            else:
                raise AssertionError("Analysis was not saved")

            await open_project(url)
            await card.get_by_test_id("project-reference-attach").click()
            composer = page.locator(".ca-composer__input")
            await composer.fill("Make a cover")
            async with page.expect_request("**/bot/chats/*/send") as sent:
                await composer.press("Enter")
            ref, = (await sent.value).post_data_json["refs"]
            if not manual:
                assert ref["note_source"] == "analysis"
                assert observation in ref["notes"]
                return
            assert "note_source" not in ref
            assert ref["notes"] == purpose
            await pw.expect(note).to_have_text(purpose)
            await card.locator("summary").click()
            await pw.expect(card.locator("details div")).to_have_text(observation)
        finally:
            release.set()
            await browser.close()
