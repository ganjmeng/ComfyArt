"""Check the downloaded package with real browser rasterization and no provider calls."""

from io import BytesIO
import re
from shutil import which
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image
import pytest

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401


async def test_pptx_first_slide_preview(app_url):
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(executable_path=which("chromium"))
        except pw.Error as error:
            pytest.skip(f"Chromium unavailable: {error}")
        try:
            page = await browser.new_page(locale="zh-CN")
            await page.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await page.add_init_script("localStorage.setItem('comfyart.e2e','1'); localStorage.setItem('comfyart.lang','zh')")
            await page.goto(app_url + "?project=deck-preview&new=1")
            await page.wait_for_function("!!window.__caEditor")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await _check_deck(page)
            await _mixed_slide(page)
        finally:
            await browser.close()


async def _check_deck(page):
    await page.evaluate("""async () => {
      const cmd = async (tool, args) => {
        const r = await window.__comfyartE2E.command(tool, args)
        if (!r.ok) throw Error(r.error)
        return r.result.id
      }
      const ids = []
      for (const [x, fill, name] of [[0, '#164341', 'First'], [800, '#b64326', 'Last']]) {
        const frame = await cmd('create_frame', { x, y: 0, width: 480, height: 640, name })
        await cmd('add_shape', { frame, x: 0, y: 0, width: 480, height: 640, kind: 'rect', fill })
        await cmd('add_text', { frame, x: 16, y: 16, width: 400, text: name, font_size: 48, line_height: 1.1 })
        ids.unshift(frame)
      }
      window.__caEditor.select(...ids)
    }""")
    for label in ("PPT（图片）", "PPT（可编辑文本）"):
        await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
        dialog = page.locator(".ca-modal").filter(has_text="导出选项")
        await dialog.get_by_text(label, exact=True).click()
        async with page.expect_download() as event:
            await dialog.get_by_role("button", name="导出", exact=True).click()
        with ZipFile(await (await event.value).path()) as deck:
            rels = ET.fromstring(deck.read("_rels/.rels"))
            kind = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"
            target, = [r.get("Target") for r in rels if r.get("Type") == kind]
            assert target == "docProps/thumbnail.png"
            types = ET.fromstring(deck.read("[Content_Types].xml"))
            assert any(t.get("Extension") == "png" and t.get("ContentType") == "image/png" for t in types)
            with Image.open(BytesIO(deck.read(target))) as cover:
                assert cover.size == (240, 320)
                assert cover.convert("RGB").getpixel((120, 160)) == (22, 67, 65)
            if "可编辑" in label:
                for i, title in enumerate(("First", "Last"), 1):
                    slide = ET.fromstring(deck.read(f"ppt/slides/slide{i}.xml"))
                    assert title in [el.text for el in slide.findall(".//{*}t")]
                    leading = slide.find(".//{*}lnSpc/{*}spcPts")
                    assert leading is not None
                    assert abs(int(leading.get("val")) / 100 - 48 * 1.1 * 13.333 * 72 / 480) < 0.01


async def _mixed_slide(page):
    await page.evaluate("""async () => {
      const e = window.__caEditor
      const c = document.createElement('canvas')
      c.width = c.height = 80
      const ctx = c.getContext('2d')
      ctx.fillStyle = '#103482'
      ctx.fillRect(0, 0, 80, 80)
      const src = c.toDataURL()
      const fetch = window.fetch
      window.photoReads = 0
      window.fetch = (...args) => {
        if (args[0] === src) window.photoReads++
        return fetch(...args)
      }
      const frame = 'shape:mix'
      e.createShape({ id: frame, type: 'frame', x: 2400, y: 300, props: {w: 320, h: 180} })
      e.createAssets([{id:'asset:sample', typeName:'asset', type:'image', meta:{},
        props:{name:'Photo', src, mimeType:'image/png', w:80, h:80, isAnimated:false}}])
      const rect = (x, y, width, height, fill) => window.__comfyartE2E.command(
        'add_shape', {frame, kind:'rect', x, y, width, height, fill})
      await rect(0, 0, 320, 180, '#b64326')
      e.createShape({type:'image', parentId:frame, x:180, y:40,
        props:{w:80, h:80, assetId:'asset:sample'}})
      await rect(200, 60, 40, 40, '#f6efda')
      e.select(frame)
    }""")
    await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
    dialog = page.locator(".ca-modal").filter(has_text="导出选项")
    await dialog.get_by_text("PPT（可编辑文本）", exact=True).click()
    async with page.expect_download() as event:
        await dialog.get_by_role("button", name="导出", exact=True).click()
    with ZipFile(await (await event.value).path()) as deck:
        with Image.open(BytesIO(deck.read("docProps/thumbnail.png"))) as im:
            cover = im.convert("RGB")
            assert cover.getpixel((120, 80)) == (182, 67, 38)
            assert cover.getpixel((190, 80)) == (16, 52, 130)
            assert cover.getpixel((220, 80)) == (246, 239, 218)
    assert await page.evaluate("window.photoReads") == 1
