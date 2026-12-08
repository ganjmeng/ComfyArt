"""Reference attachments keep equal-size source images individually reachable on the canvas."""

from urllib.parse import urljoin

import pytest

from test_e2e_comment_edit import RESULT, SOURCE, app_url, mock_ws, pw, pytestmark


@pytest.mark.parametrize("entry", ["composer", "reference_panel"])
async def test_equal_size_references_occupy_distinct_canvas_spots(app_url, entry):
    files = [
        {"name": name, "mimeType": "image/png", "buffer": data}
        for name, data in [("first.png", SOURCE), ("second.png", RESULT)]
    ]
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            await page.add_init_script("localStorage.setItem('comfyart.lang', 'en')")
            await page.goto(app_url + "?project=ref-placement&new=1")
            await page.locator(".ca-composer__mode").wait_for()
            await page.keyboard.press("Escape")
            if entry == "composer":
                await page.locator('.ca-composer__foot input[type="file"]').set_input_files(files)
            else:
                await page.get_by_title("Reference", exact=True).click()
                panel = page.locator(".ca-side").filter(has=page.locator(".ca-ref__add"))
                await panel.locator('input[type="file"]').set_input_files(files)
                cards = panel.locator(".ca-ref")
                for file in files:
                    card = cards.filter(has_text=file["name"])
                    await card.get_by_role("button", name="Add to Chat").click()

            chips = page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip")
            await chips.nth(1).wait_for()
            assert await chips.count() == 2
            images = await page.evaluate("""() => {
              const editor = window.__caEditor;
              return editor.getCurrentPageShapes().filter(shape => shape.type === 'image').map(shape => {
                const bounds = editor.getShapePageBounds(shape.id);
                const asset = editor.getAsset(shape.props.assetId);
                const hit = editor.getShapeAtPoint(bounds.center, { hitInside: true });
                return { id: shape.id, asset: asset.id, src: asset.props.src, hit: hit?.id,
                         left: bounds.minX, right: bounds.maxX };
              });
            }""")
            first, second = images
            assert first["asset"] != second["asset"]
            assert first["right"] < second["left"]
            assert [i["hit"] for i in images] == [i["id"] for i in images]
            for image, file in zip(images, files, strict=True):
                response = await page.request.get(urljoin(page.url, image["src"]))
                assert response.ok and await response.body() == file["buffer"]
        finally:
            await browser.close()
