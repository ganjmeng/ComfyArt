"""The selected bitmap export scale determines physical pixels in the downloaded file."""

import io
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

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


async def test_dark_board_pptx_preserves_fitted_fill_and_editable_white_text(app_url):
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            pg = await browser.new_page(accept_downloads=True)
            await pg.add_init_script("localStorage.setItem('comfyart.lang','zh')")
            await pg.goto(app_url + "?project=dark-slides&new=1")
            await pg.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await pg.locator(".lm-loader").wait_for(state="hidden")
            await pg.keyboard.press("Escape")
            await pg.evaluate("""() => {
              const e = window.__caEditor
              e.createShape({id:'shape:wide', type:'frame', x:0, y:0, props:{w:800,h:600}})
              e.createShape({id:'shape:dark', type:'frame', x:950, y:0, props:{w:400,h:600},
                meta:{style:{fill:'#142033'}}})
              e.createShape({type:'ca-text', parentId:'shape:dark', x:30, y:60,
                props:{text:'White title',color:'#FFFFFF',size:32}})
            }""")

            async def export(label):
                await pg.evaluate("() => { window.__caEditor.select('shape:wide','shape:dark') }")
                await pg.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
                dialog = pg.locator(".ca-modal").filter(has_text="导出选项")
                await dialog.get_by_role("button", name=label, exact=True).click()
                await dialog.get_by_role("button", name="1x", exact=True).click()
                async with pg.expect_download() as pending:
                    await dialog.get_by_role("button", name="导出", exact=True).click()
                return ZipFile(await (await pending.value).path())

            with await export("PPT（可编辑文本）") as deck:
                size = ET.fromstring(deck.read("ppt/presentation.xml")).find("{*}sldSz")
                slide = ET.fromstring(deck.read("ppt/slides/slide2.xml"))
                background, title = slide.findall(".//{*}spTree/{*}sp")
                assert background.find("{*}spPr/{*}solidFill/{*}srgbClr").get("val") == "142033"
                transform = background.find("{*}spPr/{*}xfrm")
                assert int(transform.find("{*}off").get("x")) == pytest.approx(int(size.get("cx")) / 4, abs=1)
                assert int(transform.find("{*}ext").get("cx")) == pytest.approx(int(size.get("cx")) / 2, abs=1)
                assert title.find(".//{*}t").text == "White title"
                assert title.find(".//{*}rPr/{*}solidFill/{*}srgbClr").get("val") == "FFFFFF"
            with await export("PPT（图片）") as deck:
                images = [n for n in deck.namelist() if n.startswith("ppt/media/") and n.endswith(".png")]
                assert len(images) == 2
                assert any(Image.open(io.BytesIO(deck.read(n))).convert("RGB").getpixel((10, 10)) == (20, 32, 51)
                           for n in images)
        finally:
            await browser.close()


async def test_editable_pptx_embeds_only_visible_frame_image_pixels(app_url):
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            page = await browser.new_page(accept_downloads=True)
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
            await page.goto(app_url + "?project=clipped-editable-slides&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await page.evaluate("""() => {
              const editor = window.__caEditor;
              const frameId = 'shape:clip-slide';
              editor.createShape({id: frameId, type: 'frame', x: 300, y: 200,
                props: {w: 320, h: 180}});
              editor.createShape({type: 'ca-text', parentId: frameId, x: 20, y: 20,
                props: {text: 'Editable title', color: '#224466', size: 24}});

              const canvas = document.createElement('canvas');
              canvas.width = 160;
              canvas.height = 60;
              const ctx = canvas.getContext('2d');
              ctx.fillStyle = '#168052';
              ctx.fillRect(0, 0, 80, 60);
              ctx.fillStyle = '#ed2744';
              ctx.fillRect(80, 0, 80, 60);
              const assetId = 'asset:clip-slide-image';
              editor.createAssets([{id: assetId, typeName: 'asset', type: 'image', meta: {},
                props: {name: 'overflow.png', src: canvas.toDataURL(), w: 160, h: 60,
                  mimeType: 'image/png', isAnimated: false}}]);
              editor.createShape({type: 'image', parentId: frameId, x: 240, y: 80,
                props: {assetId, w: 160, h: 60}});
              editor.select(frameId);
            }""")
            await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="导出选项")
            await dialog.get_by_role("button", name="PPT（可编辑文本）", exact=True).click()
            await dialog.get_by_role("button", name="1x", exact=True).click()
            async with page.expect_download() as pending:
                await dialog.get_by_role("button", name="导出", exact=True).click()
            download = await pending.value

            with ZipFile(await download.path()) as deck:
                media = [name for name in deck.namelist() if name.startswith("ppt/media/") and not name.endswith("/")]
                [image_name] = media
                with Image.open(io.BytesIO(deck.read(image_name))) as exported:
                    colors = {color for _, color in exported.convert("RGB").getcolors(maxcolors=exported.width * exported.height)}
                    assert (22, 128, 82) in colors
                    assert (237, 39, 68) not in colors
                    assert exported.width / exported.height == pytest.approx(80 / 60)

                size = ET.fromstring(deck.read("ppt/presentation.xml")).find("{*}sldSz")
                slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
                [picture] = slide.findall(".//{*}spTree/{*}pic")
                transform = picture.find("{*}spPr/{*}xfrm")
                offset = transform.find("{*}off")
                extent = transform.find("{*}ext")
                slide_width = int(size.get("cx"))
                slide_height = int(size.get("cy"))
                assert int(offset.get("x")) == pytest.approx(slide_width * 240 / 320, abs=2)
                assert int(offset.get("y")) == pytest.approx(slide_height * 80 / 180, abs=2)
                assert int(extent.get("cx")) == pytest.approx(slide_width * 80 / 320, abs=2)
                assert int(extent.get("cy")) == pytest.approx(slide_height * 60 / 180, abs=2)
                [title] = slide.findall(".//{*}spTree/{*}sp/{*}txBody//{*}r")
                assert title.find("{*}t").text == "Editable title"
                assert title.find("{*}rPr/{*}solidFill/{*}srgbClr").get("val") == "224466"
        finally:
            await browser.close()


async def test_outline_and_font_stay_consistent_with_editable_slides(app_url):
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page()
            await page.goto(app_url + "?project=outline-fonts&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.evaluate("""() => {
              const e = window.__caEditor;
              e.createShape({type: 'ca-text', x: 40, y: 10, props: {text: 'Serifs', font: 'Georgia'}});
              e.createShape({type: 'ca-shape', x: 40, y: 140, props: {
                kind: 'ellipse', w: 70, h: 70, fill: '', stroke: '#673411', strokeWidth: 4
              }});
              e.zoomToFit({animation: {duration: 0}});
            }""")
            label = page.locator(".ca-text__box", has_text="Serifs")
            stack = await label.evaluate("el => getComputedStyle(el).fontFamily")
            assert stack.startswith("Georgia,") and stack.endswith(", serif")
            ring = page.locator(".tl-shape svg g[stroke='#673411'] ellipse")
            await ring.first.wait_for(state="attached")
            assert await ring.first.evaluate("""el =>
              [...el.closest('svg').querySelectorAll('g > ellipse')].every(r => getComputedStyle(r).fill === 'none')
            """)
        finally:
            await browser.close()
