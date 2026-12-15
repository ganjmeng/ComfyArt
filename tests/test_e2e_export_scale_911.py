"""Regression coverage for top-bar PNG export dimensions and pixels."""

import re
from pathlib import Path

import pytest
from PIL import Image, PngImagePlugin

from test_e2e_comment_edit import app_url, mock_ws, pw  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")


async def _download_png(page, scale):
    await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
    dialog = page.locator(".ca-modal").filter(has_text="导出选项")
    await dialog.get_by_role("button", name=f"{scale}x", exact=True).click()
    await dialog.get_by_role("checkbox", name="包含画布背景").uncheck()
    async with page.expect_download() as pending:
        await dialog.get_by_role("button", name="导出", exact=True).click()
    return await (await pending.value).path()


@pytest.fixture
async def export_page(app_url):
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            context = await browser.new_context(accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1[:/])"), lambda route: route.abort())
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
            await page.goto(app_url + "?project=export-png&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            yield page
        finally:
            await browser.close()


@pytest.mark.parametrize(("scale", "pixels"), [(1, (480, 270)), (2, (960, 540))])
async def test_png_artboard_export_has_selected_physical_scale(export_page, scale, pixels):
    page = export_page

    await page.evaluate("""() => {
      const editor = window.__caEditor;
      const id = 'shape:export-scale-proof';
      editor.createShape({id, type: 'frame', x: 300, y: 200,
        props: {w: 480, h: 270, name: 'Export scale'}});
      editor.createShape({id: 'shape:export-scale-fill', type: 'ca-shape', parentId: id,
        x: 20, y: 20, props: {kind: 'rect', w: 40, h: 40, fill: '#aa3018', stroke: ''}});
      editor.select(id);
    }""")
    with Image.open(await _download_png(page, scale)) as exported:
        assert exported.format == "PNG"
        assert exported.size == pixels
        assert exported.convert("RGB").getpixel((30 * scale, 30 * scale)) == (170, 48, 24)


async def test_original_size_png_export_preserves_imported_rgba(export_page, tmp_path):
    page = export_page
    source = tmp_path / "source.png"
    original = Image.new("RGBA", (12, 8), (21, 91, 157, 37))
    original.paste((238, 19, 67, 255), (0, 0, 4, 8))
    original.paste((9, 177, 61, 255), (8, 0, 12, 8))
    original.putpixel((5, 4), (200, 53, 17, 0))
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Author", "Source-only metadata")
    original.save(source, pnginfo=metadata)

    await page.locator(".ca-dock input[type=file][accept*=image]").set_input_files(str(source))
    await page.wait_for_function("""() => {
      const editor = window.__caEditor;
      return editor.getCurrentPageShapes().some(shape =>
        shape.type === 'image' && editor.getAsset(shape.props.assetId)?.props.src.includes('/view?'));
    }""")
    await page.keyboard.press("Escape")
    shape_id = await page.evaluate("""() => {
      const editor = window.__caEditor;
      const shape = editor.getCurrentPageShapes().find(shape => shape.type === 'image');
      editor.select(shape.id);
      return shape.id;
    }""")

    with Image.open(await _download_png(page, 1)) as exported:
        assert exported.format == "PNG"
        assert exported.size == original.size
        assert exported.convert("RGBA").tobytes() == original.tobytes()
        assert "Author" not in exported.text

    await page.evaluate("""id => {
      window.__caEditor.updateShape({id, type: 'image', props: {flipX: true}});
      window.__caEditor.select(id);
    }""", shape_id)
    with Image.open(await _download_png(page, 1)) as exported:
        assert exported.size == original.size
        flipped = exported.convert("RGBA")
        assert flipped.getpixel((1, 4)) == original.getpixel((10, 4))
        assert flipped.getpixel((10, 4)) == original.getpixel((1, 4))
