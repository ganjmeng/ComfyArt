"""The selected bitmap export scale determines physical pixels in the downloaded file."""

from pathlib import Path
from xml.etree import ElementTree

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
            if scale == 2:
                # The opaque child must not cover the frame border in editable exports.
                await page.evaluate("""() => {
                  const editor = window.__caEditor;
                  const id = 'shape:export-scale-proof';
                  editor.updateShape({id, type: 'frame',
                    meta: {style: {fill: '#ffff00', stroke: '#13265b', radius: 8}}});
                  editor.updateShape({id: 'shape:export-scale-fill', type: 'ca-shape',
                    x: 0, y: 0, props: {w: 480, h: 270}});
                  editor.select(id);
                }""")
                await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
                await dialog.get_by_role("button", name="SVG", exact=True).click()
                async with page.expect_download() as pending:
                    await dialog.get_by_role("button", name="导出", exact=True).click()
                download = await pending.value
                svg = ElementTree.parse(await download.path()).getroot()
                assert svg[0].get("fill") == "#ffff00" and svg[0].get("stroke") is None
                assert svg[-1].get("fill") == "none" and svg[-1].get("stroke") == "#13265b"
                for key in ("x", "y", "width", "height", "rx", "ry"):
                    assert svg[-1].attrib[key] == svg[0].attrib[key]
        finally:
            await browser.close()
