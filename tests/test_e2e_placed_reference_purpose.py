"""A placed project reference sends its latest purpose with its canvas ID."""

import asyncio
from io import BytesIO

from PIL import Image, ImageDraw

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401


async def test_placed_reference_sends_latest_purpose(app_url, mock_ws, fake_provider, monkeypatch):
    from ComfyArt.api import bot

    monkeypatch.setattr(bot, "list_providers", lambda: [fake_provider])
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})

    filename = "diagonal-steps-1698.png"
    image = Image.new("RGB", (216, 152), "#20372d")
    draw = ImageDraw.Draw(image)
    draw.polygon([(28, 120), (82, 120), (180, 31), (126, 31)], fill="#df7458")
    draw.rectangle((145, 96, 179, 120), fill="#e6d0a2")
    with BytesIO() as pixels:
        image.save(pixels, format="PNG")
        upload = {"name": filename, "mimeType": "image/png", "buffer": pixels.getvalue()}

    latest = "Use the diagonal silhouette only. Choose a different palette."

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            await page.add_init_script("localStorage.setItem('comfyart.lang', 'en')")
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.locator(".tl-canvas").wait_for()

            toggle = page.get_by_test_id("project-reference-toggle")
            shelf = page.get_by_test_id("project-references")
            if not await shelf.is_visible():
                await toggle.click()
            await shelf.get_by_test_id("project-reference-file").set_input_files(upload)
            card = shelf.get_by_test_id("project-reference-card").filter(has_text=filename)
            purpose = card.get_by_test_id("project-reference-note")

            async def set_purpose(value):
                await purpose.click()
                field = card.get_by_test_id("project-reference-note-input")
                await field.fill(value)
                await field.press("Enter")
                await pw.expect(purpose).to_have_text(value)

            await set_purpose("Use the coral color only. Keep the layout independent.")
            await card.get_by_test_id("project-reference-menu").click()
            await page.get_by_role("button", name="Place on canvas", exact=True).click()
            placed = page.locator('.tl-shape[data-shape-type="image"]')
            await pw.expect(placed).to_have_count(1)
            shape_id = await placed.get_attribute("data-shape-id")
            assert shape_id

            await set_purpose(latest)
            await toggle.click()
            await pw.expect(shelf).to_be_hidden()

            await pw.expect(placed).to_be_in_viewport()
            box = await placed.bounding_box()
            assert box is not None
            await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            await page.wait_for_function(
                "id => window.__caEditor.getSelectedShapeIds().join() === id",
                arg=shape_id,
            )

            composer = page.locator(".ca-composer__input")
            await composer.fill("Design a geometric cover using the selected reference.")
            await pw.expect(page.locator('button[data-slot="send"]')).to_be_enabled()
            async with page.expect_request("**/bot/chats/*/send") as sent:
                await composer.press("Enter")
            ref, = (await sent.value).post_data_json["refs"]
            for _ in range(100):
                if fake_provider.last_turn:
                    break
                await asyncio.sleep(0.05)
            assert ref["id"] == shape_id
            assert ref.get("notes") == latest
            assert latest in fake_provider.last_turn.user_text
        finally:
            await browser.close()
