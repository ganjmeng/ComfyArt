"""A saved brief must not silently change its brand when the library changes."""
import asyncio
from urllib.parse import unquote, urlsplit

import pytest

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401


async def test_regenerate_checks_original_kit_after_reload(app_url, fake_provider, monkeypatch):
    from ComfyArt.api import bot, bot_turns, chat_store
    from ComfyArt.bot.providers import BotEvent

    monkeypatch.setattr(bot, "list_providers", lambda: [fake_provider])
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})
    reply = "Brand notes received."
    fake_provider.script = [BotEvent(t="delta", text=reply)]
    original = dict(id="ink", kind="brand", name="Ink", colors=["#13416f"],
                    description="Use the primary ink", fonts=["Serif"], images=[], isDefault=True)
    library = [original]
    sent = []

    async def route_request(route):
        url = urlsplit(route.request.url)
        if url.netloc != urlsplit(app_url).netloc:
            return await route.abort()
        if unquote(url.path) == "/api/comfyart/userdata/comfyart/library.json":
            return await route.fulfill(json=library)
        if url.path.endswith("/send"):
            sent.append(route.request.post_data_json["kits"])
        await route.continue_()

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block")
            page.set_default_timeout(10000)
            await page.route("**/*", route_request)
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.locator(f'.ca-composer__mode[data-agent="{fake_provider.id}"]').wait_for()
            draft = page.locator(".ca-composer__input")
            await draft.fill("Design a poster for the print studio.")
            async with page.expect_response("**/bot/chats/*/send") as first:
                await draft.press("Enter")
            response = await first.value
            assert response.ok
            user = (await response.json())["user_message"]
            assert len(sent) == 1 and "#13416f" in sent[0][0]["description"]
            for _ in range(100):
                if fake_provider.last_turn and user["chat_id"] not in bot_turns.ACTIVE_TURNS:
                    break
                await asyncio.sleep(0.05)
            else:
                pytest.fail("Initial turn did not complete")

            async def replay(items):
                library[:] = items
                await page.reload()
                await page.locator(".ca-composer__input").wait_for()
                await page.get_by_title("Chat History", exact=True).click()
                await page.locator(".ca-history__item").first.click()
                answer = page.locator(".ca-chat__bot", has_text=reply).last
                await answer.hover()
                await answer.get_by_title("Regenerate", exact=True).click()

            warning = page.get_by_text("The original reference is unavailable", exact=False)
            await replay([{**original, "colors": ["#dd8811"]}])
            await warning.wait_for(timeout=7000)
            assert len(sent) == 1
            await replay([{**original, "id": "replacement"}])
            await warning.wait_for(timeout=7000)
            assert len(sent) == 1
            blocks = user["blocks"]
            legacy = [{k: v for k, v in block.items() if k != "kit_revision"} for block in blocks]
            assert legacy != blocks
            chat_store.update_message(user["chat_id"], user["id"], blocks=legacy)
            await replay([original])
            await warning.wait_for(timeout=7000)
            assert len(sent) == 1
            chat_store.update_message(user["chat_id"], user["id"], blocks=blocks)
            async with page.expect_response("**/bot/chats/*/send") as again:
                await replay([{**original, "id": "other", "colors": ["#dd8811"]}, {**original, "isDefault": False}])
            assert (await again.value).ok
            assert sent == [sent[0], sent[0]]
        finally:
            await browser.close()
