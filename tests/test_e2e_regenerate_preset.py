"""Chat Regenerate restores the saved template in the browser's send payload."""
from pathlib import Path
from urllib.parse import urljoin

import pytest

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

pw = pytest.importorskip("playwright.async_api")
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")


async def test_regenerate_sends_saved_preset(app_url, fake_provider, monkeypatch):
    from ComfyArt.api import bot, chat_store

    monkeypatch.setattr(bot, "list_providers", lambda: [fake_provider])
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})
    project = "regenerate-preset"
    title = "Saved editorial chat"
    brief = "Character information: Singer in a blue coat."
    reply = "The character sheet is ready."
    skill_id = "character-sheet-design"
    preset_id = "editorial"
    chats_url = urljoin(app_url, "/api/comfyart/bot/chats")

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            page.set_default_timeout(11000)
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            created = await page.request.post(chats_url, data={
                "project": project, "title": title, "provider": fake_provider.id,
            })
            assert created.ok
            chat_id = (await created.json())["chat"]["id"]
            user_message = chat_store.create_message(chat_id=chat_id, role="user", blocks=[
                {"type": "text", "text": brief},
                {"type": "skill", "name": "Character Sheet Design", "skill_id": skill_id, "preset_id": preset_id},
            ])
            chat_store.create_message(chat_id=chat_id, role="assistant", parent_id=user_message["id"],
                                      blocks=[{"type": "text", "text": reply}])

            send_url = f"{chats_url}/{chat_id}/send"

            async def intercept_send(route):
                await route.fulfill(status=503, json={"error": "Send intercepted by test"})

            await page.route(send_url, intercept_send)
            await page.goto(f"{app_url}?project={project}&new=1")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await page.get_by_title("Chat History", exact=True).click()
            await page.locator(".ca-history__item").get_by_text(title, exact=True).click()
            answer = page.locator(".ca-chat__bot", has_text=reply)
            await answer.hover()

            async with page.expect_response(send_url) as intercepted:
                await answer.get_by_title("Regenerate", exact=True).click()
            request = (await intercepted.value).request
            assert request.method == "POST"
            payload = request.post_data_json
            assert payload["text"] == brief
            assert payload["skill_id"] == skill_id
            assert payload["preset"]["id"] == preset_id
            prompt = payload["preset"]["prompt"]
            assert "editorial fashion sheet" in prompt and "Singer in a blue coat." in prompt
            assert "{{" not in prompt
        finally:
            await browser.close()
