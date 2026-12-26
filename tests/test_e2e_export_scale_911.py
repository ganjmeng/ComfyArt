"""The selected bitmap export scale determines physical pixels in the downloaded file."""

from pathlib import Path

import pytest
from PIL import Image

from test_e2e_comment_edit import app_url, mock_ws, pw  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")


@pytest.mark.parametrize(("scale", "pixels"), [(1, (480, 270)), (2, (960, 540))])
async def test_png_artboard_export_has_selected_physical_scale(app_url, scale, pixels):
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            context = await browser.new_context(accept_downloads=True)
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
            await page.goto(app_url + f"?project=export-scale-{scale}&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await page.evaluate("""() => {
              const editor = window.__caEditor;
              const id = 'shape:export-scale-proof';
              editor.createShape({id, type: 'frame', x: 300, y: 200,
                props: {w: 480, h: 270, name: 'Export scale'}});
              editor.createShape({id: 'shape:export-scale-fill', type: 'ca-shape', parentId: id,
                x: 20, y: 20, props: {kind: 'rect', w: 40, h: 40, fill: '#aa3018', stroke: ''}});
              editor.select(id);
            }""")
            await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="导出选项")
            await dialog.get_by_role("button", name=f"{scale}x", exact=True).click()
            async with page.expect_download() as pending:
                await dialog.get_by_role("button", name="导出", exact=True).click()
            download = await pending.value
            with Image.open(await download.path()) as exported:
                assert exported.format == "PNG"
                assert exported.size == pixels
                assert exported.convert("RGB").getpixel((30 * scale, 30 * scale)) == (170, 48, 24)
        finally:
            await browser.close()


async def test_uploaded_kit_font_embeds_only_when_used_after_cold_open(app_url):
    import asyncio
    import base64

    font = next((ROOT / "dist/assets").glob("IBMPlexMono-Medium-*.woff2")).read_bytes()
    encoded = base64.b64encode(font).decode()
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            page = await browser.new_page()
            await page.goto(app_url + "?view=assets")
            await page.get_by_test_id("assets-empty-new").click()
            async with page.expect_response(lambda r: "library.json" in r.url and "Grid Test" in (r.request.post_data or "")):
                await page.locator('.ca-kit input[accept*=".ttf"]').set_input_files(
                    {"name": "Grid Test.woff2", "mimeType": "font/woff2", "buffer": font})
            await page.close()
            page = await browser.new_page()
            await page.goto(app_url + "?project=font-export&new=1")
            await page.wait_for_function("""() => !!window.__caEditor && [...document.fonts].some(
                f => f.family.includes('Grid Test') && f.status === 'loaded')""")
            await page.locator(".lm-loader").wait_for(state="hidden")
            result = await page.evaluate("""async encoded => {
                const e = window.__caEditor
                const ids = ['shape:first', 'shape:second', 'shape:other']
                ids.forEach((id, i) => e.createShape({id, type: 'ca-text', x: 100 + i * 150, y: 100,
                    props: {text: '16', font: i === 2 ? 'monospace' : 'Grid Test', size: 40}}))
                const copies = async ids => (await e.getSvgString(ids)).svg.split(encoded).length - 1
                return [await copies(ids.slice(0, 2)), await copies(ids.slice(2))]
            }""", encoded)
            assert result == [1, 0]
            props = "() => window.__caEditor.getShape('shape:first').props"
            saved = await page.evaluate(props)
            assert saved["w"] > 1
            for _ in range(45):
                result = await page.request.get(app_url + "../api/comfyart/projects/font-export")
                if (await result.json())["document"]["store"].get("shape:first", {}).get("props") == saved:
                    break
                await asyncio.sleep(.15)
            else:
                raise AssertionError("missing saved label")
            await page.close()

            # A late face must not replace saved dimensions with fallback metrics.
            page = await browser.new_page()
            release = asyncio.Event()

            async def hold_font(route):
                await release.wait()
                await route.continue_()

            await page.route("**/view?**", hold_font)
            await page.goto(app_url + "?project=font-export", wait_until="domcontentloaded")
            await page.locator(".ca-text__box").first.wait_for()
            await page.wait_for_function("""() => [...document.fonts].some(
                f => f.family.includes('Grid Test') && f.status === 'loading')""")
            pending = await page.evaluate(props)
            release.set()
            await page.evaluate("() => document.fonts.ready")
            assert await page.evaluate(props) == saved
            assert pending == saved
        finally:
            await browser.close()
