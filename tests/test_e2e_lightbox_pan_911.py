"""Exercise the canvas image preview with Chromium touch input at two phone widths."""

from io import BytesIO
import os
from pathlib import Path

from PIL import Image
import pytest

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401


async def swipe(session, start, end):
    x, y = start
    await session.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    for step in range(1, 7):
        await session.send("Input.dispatchTouchEvent", {
            "type": "touchMove",
            "touchPoints": [{"x": x + (end[0] - x) * step / 6, "y": y + (end[1] - y) * step / 6}],
        })
    await session.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


@pytest.mark.parametrize("width", [320, 390])
async def test_skill_preview_lightbox_pans_at_touch_zoom(app_url, width):
    proof = os.environ.get("LIGHTBOX_REVIEW_PNG")
    if proof:
        png = Path(proof).read_bytes()
    else:
        buffer = BytesIO()
        Image.new("RGB", (1584, 396), "#192e46").save(buffer, format="PNG")
        png = buffer.getvalue()
    shot_out = os.environ.get("SHOT_OUT")
    async with pw.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            context = await browser.new_context(viewport={"width": width, "height": 760},
                                                is_mobile=True, has_touch=True, device_scale_factor=1)
            page = await context.new_page()
            page.set_default_timeout(8000)
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.goto(app_url + f"?project=lightbox-pan-{width}&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            if await page.locator(".ca-root[data-chat=open]").count():
                await page.locator(".ca-agent :is([title='Collapse chat'],[data-tip='Collapse chat'])").first.tap()
            await page.locator(".ca-dock input[type=file][accept*=image]").set_input_files({
                "name": f"review-{width}.png", "mimeType": "image/png", "buffer": png,
            })
            await page.wait_for_function("""() => window.__caEditor.getCurrentPageShapes().some(s => s.type === 'image')""")
            point = await page.evaluate("""() => {
              const editor = window.__caEditor;
              const image = editor.getCurrentPageShapes().find(s => s.type === 'image');
              editor.createShape({ type: 'image', x: image.x + image.props.w + 70, y: image.y, props: image.props });
              editor.select(image.id);
              editor.zoomToSelection({ animation: { duration: 0 } });
              const center = editor.pageToScreen(editor.getShapePageBounds(image.id).center);
              return {x: center.x, y: center.y};
            }""")
            await page.mouse.click(point["x"], point["y"], button="right")
            await page.get_by_role("menuitem", name="View Larger", exact=True).tap()
            lightbox = page.locator(".ca-lightbox")
            image = lightbox.locator("img")
            await image.evaluate("image => image.decode()")
            session = await context.new_cdp_session(page)
            zoom = pw.expect(lightbox.locator(".ca-lightbox__zoom"))

            for value in (125, 156, 195, 244, 305):
                await lightbox.get_by_title("Zoom In", exact=True).tap()
                await zoom.to_have_text(f"{value}%")
            await image.evaluate("e => Promise.all(e.getAnimations().map(a => a.finished))")
            before = await image.bounding_box()
            assert before["x"] + before["width"] * .76 > width
            if shot_out:
                await page.screenshot(path=Path(shot_out) / f"{width}-centered.png")

            # Drag away from the overlay navigation buttons at the vertical centre.
            y = round(before["y"] + before["height"] * .28)
            for _ in range(3):
                await swipe(session, (width - 12, y), (12, y))
            after = await image.bounding_box()
            assert after["x"] < before["x"] - width / 2
            assert 0 < after["x"] + after["width"] * .76 < width
            assert after["x"] + after["width"] == pytest.approx(width, abs=3)
            assert await image.get_attribute("data-dragging") is None
            if shot_out:
                await page.screenshot(path=Path(shot_out) / f"{width}-right-detail.png")

            for value in (244, 195, 156, 125, 100):
                await lightbox.get_by_title("Zoom Out", exact=True).press("Enter")
                await zoom.to_have_text(f"{value}%")
            await image.evaluate("e => Promise.all(e.getAnimations().map(a => a.finished))")
            fitted = await image.bounding_box()
            assert fitted["x"] + fitted["width"] / 2 == pytest.approx(width / 2, abs=1)

            await lightbox.get_by_title("Zoom In", exact=True).press("Enter")
            await page.keyboard.press("ArrowRight")
            await zoom.to_have_text("100%")
            await pw.expect(lightbox.locator(".ca-lightbox__count")).to_have_text("2 / 2")
            async with page.expect_download() as pending:
                await lightbox.get_by_title("Download", exact=True).press("Enter")
            assert (await (await pending.value).path()).read_bytes() == png
            await page.keyboard.press("Escape")
            await lightbox.wait_for(state="hidden")
        finally:
            await browser.close()
