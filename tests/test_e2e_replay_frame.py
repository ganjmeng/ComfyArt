"""Chat Regenerate keeps the original text-only linked reference frame notes."""
import asyncio
from urllib.parse import urlsplit

import pytest

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401


async def test_regenerate_preserves_text_only_linked_frame(app_url, fake_provider, monkeypatch):
    from ComfyArt.api import bot, bot_turns
    from ComfyArt.bot.providers import BotEvent

    prompt = "Design a blue travel poster."
    original = "Keep the top third empty."
    replacement = "Use a full bleed photograph."
    reply = "I have the brief."
    monkeypatch.setattr(bot, "list_providers", lambda: [fake_provider])
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})
    fake_provider.script = [BotEvent(t="delta", text=reply)]

    async def completed_turn(chat_id, previous=None):
        for _ in range(100):
            turn = fake_provider.last_turn
            if turn is not None and turn is not previous and chat_id not in bot_turns.ACTIVE_TURNS:
                return turn
            await asyncio.sleep(0.05)
        pytest.fail("The fake provider turn did not complete")

    def frame_lines(turn):
        return [line for line in turn.user_text.splitlines() if line.startswith("[Linked reference frame ")]

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block")
            origin = urlsplit(app_url).netloc
            await page.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).netloc == origin else route.abort())
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.locator(f'.ca-composer__mode[data-agent="{fake_provider.id}"]').wait_for()

            frame_toggle = page.locator(".ca-composer__foot .ca-refbtn")
            await frame_toggle.click()
            await pw.expect(frame_toggle).to_have_attribute("data-on", "true")
            await page.evaluate("""note => {
                const editor = window.__caEditor;
                const frame = editor.getCurrentPageShapes().find(shape => shape.type === 'frame' && shape.meta.refFrame);
                editor.createShape({ id: 'shape:replay-note', type: 'ca-text', parentId: frame.id,
                    x: 24, y: 24, props: { w: 860, h: 52, text: note, size: 36 } });
                editor.selectNone();
            }""", original)
            draft = page.locator(".ca-composer__input")
            await draft.fill(prompt)
            async with page.expect_response("**/bot/chats/*/send") as sent:
                await draft.press("Enter")
            response = await sent.value
            assert response.ok
            assert not response.request.post_data_json["refs"]
            chat_id = (await response.json())["user_message"]["chat_id"]
            first = await completed_turn(chat_id)
            assert any(original in line for line in frame_lines(first))

            await page.evaluate("""text => { window.__caEditor.updateShape({
                id: 'shape:replay-note', type: 'ca-text', props: { text }
            }); }""", replacement)
            await pw.expect(frame_toggle).to_have_attribute("data-on", "true")
            # The stub host WebSocket does not forward turn completion. Load the saved reply through History.
            await page.get_by_title("Chat History", exact=True).click()
            await page.locator(".ca-history__item").click()
            answer = page.locator(".ca-chat__bot", has_text=reply)
            await answer.hover()
            async with page.expect_response("**/bot/chats/*/send") as regenerated:
                await answer.get_by_title("Regenerate", exact=True).click()
            response = await regenerated.value
            assert response.ok
            saved = (await response.json())["user_message"]["blocks"][0]["frame_brief"]
            assert original in saved and replacement not in saved and "shape:" not in saved

            replay = await completed_turn(chat_id, first)
            assert prompt in replay.user_text
            line, = frame_lines(replay)
            assert original in line and replacement not in line
            assert replacement in replay.user_text  # the separate live canvas snapshot is still fresh
        finally:
            await browser.close()
