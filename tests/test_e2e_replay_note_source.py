"""Chat Regenerate preserves each saved image's purpose and note source."""
import asyncio
from pathlib import Path
from urllib.parse import urljoin

import pytest
from PIL import Image

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

pw = pytest.importorskip("playwright.async_api")
pytestmark = pytest.mark.skipif(not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file(), reason="needs built dist/")


async def test_regenerate_preserves_reference_note_source(app_url, fresh_user_dir, fake_provider, monkeypatch):
    from ComfyArt.api import bot, chat_store, bot_turns

    monkeypatch.setattr(bot, "list_providers", lambda: [fake_provider])
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})
    project, title = "replay-note-source", "Saved orb references"
    reply, notes = "The design is ready.", "Use the orb as a lighting reference."
    folder = fresh_user_dir / "input"
    folder.mkdir(exist_ok=True)
    Image.new("RGB", (80, 80), "#e6ca88").save(folder / "orb.png")
    src = "/api/view?filename=orb.png&type=input"
    chats_url = urljoin(app_url, "/api/comfyart/bot/chats")
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            created = await page.request.post(chats_url, data={
                "project": project, "title": title, "provider": fake_provider.id,
            })
            assert created.ok
            chat_id = (await created.json())["chat"]["id"]
            image = {"type": "image", "url": src, "notes": notes}
            user = chat_store.create_message(chat_id=chat_id, role="user", blocks=[
                {"type": "text", "text": "Refine the design."},
                {**image, "shape": "shape:removed-orb", "name": "Canvas orb", "note_source": "analysis"},
                {**image, "shape": "loose:0", "name": "Uploaded orb"},
            ])
            chat_store.create_message(chat_id=chat_id, role="assistant", parent_id=user["id"],
                                      blocks=[{"type": "text", "text": reply}])
            send_url = f"{chats_url}/{chat_id}/send"
            await page.goto(f"{app_url}?project={project}&new=1")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await page.get_by_title("Chat History", exact=True).click()
            await page.locator(".ca-history__item").get_by_text(title, exact=True).click()
            answer = page.locator(".ca-chat__bot", has_text=reply)
            await answer.hover()
            async with page.expect_response(send_url) as intercepted:
                await answer.get_by_title("Regenerate", exact=True).click()
            response = await intercepted.value
            assert response.ok
            refs = response.request.post_data_json["refs"]
            assert refs == [
                {"id": "loose:1", "src": src, "kind": "image", "name": "Canvas orb", "notes": notes, "note_source": "analysis"},
                {"id": "loose:0", "src": src, "kind": "image", "name": "Uploaded orb", "notes": notes},
            ]
            for _ in range(100):
                if fake_provider.last_turn:
                    break
                await asyncio.sleep(0.05)
            saved = [m for m in chat_store.list_messages(chat_id) if m["role"] == "user"][-1]
            assert saved["id"] != user["id"]
            lines = bot_turns.format_ref_lines(bot_turns.refs_from_blocks(saved["blocks"]))
            assert "Style analysis" in lines[0] and "User's intended use" in lines[1]
            assert all(line in fake_provider.last_turn.user_text for line in lines)
        finally:
            await browser.close()
