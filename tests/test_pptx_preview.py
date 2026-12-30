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
            await _layer_opacity(page)
            await _offscreen_text(page)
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


async def _editable_pptx(page):
    await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
    dialog = page.locator(".ca-modal").filter(has_text="导出选项")
    await dialog.get_by_text("PPT（可编辑文本）", exact=True).click()
    async with page.expect_download() as event:
        await dialog.get_by_role("button", name="导出", exact=True).click()
    return await (await event.value).path()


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
    with ZipFile(await _editable_pptx(page)) as deck:
        with Image.open(BytesIO(deck.read("docProps/thumbnail.png"))) as im:
            cover = im.convert("RGB")
            assert cover.getpixel((120, 80)) == (182, 67, 38)
            assert cover.getpixel((190, 80)) == (16, 52, 130)
            assert cover.getpixel((220, 80)) == (246, 239, 218)
    assert await page.evaluate("window.photoReads") == 1


async def _layer_opacity(page):
    await page.evaluate("""() => {
      const e = window.__caEditor, parentId = 'shape:veil'
      e.createShape({id:parentId, type:'frame', x:3200, y:0, opacity:0.5, props:{w:300, h:160}})
      const c = document.createElement('canvas')
      c.width = c.height = 64
      c.getContext('2d').fillRect(0, 0, 64, 64)
      const assetId = 'asset:veil'
      e.createAssets([{id:assetId, typeName:'asset', type:'image', meta:{},
        props:{name:'Ink', src:c.toDataURL(), mimeType:'image/png', w:64, h:64, isAnimated:false}}])
      for (const flipX of [false, true]) {
        e.createShape({type:'image', parentId, x:flipX ? 110 : 20, y:20, opacity:0.5,
          props:{assetId, flipX, w:64, h:64}})
      }
      e.createShape({type:'ca-shape', parentId, x:200, y:20, opacity:0.5,
        props:{w:64, h:64, fill:'#000000CC', stroke:'#11223366', strokeWidth:2}})
      e.createShape({type:'ca-text', parentId, x:10, y:95, opacity:0.5,
        props:{w:260, autoSize:false, text:'FogInk', color:'#31415599', size:18, rich:{
          type:'doc', content:[{type:'paragraph', content:[{type:'text', text:'Fog'},
            {type:'text', text:'Ink', marks:[{type:'textStyle', attrs:{color:'#331100'}}]}]}]}}})
      e.createShape({type:'ca-text', parentId, x:10, y:125, opacity:0.8,
        props:{text:'Plain', color:'#AB235566', size:15}})
      e.createShape({type:'ca-text', parentId, opacity:0, props:{text:'Hidden'}})
      e.select(parentId)
    }""")
    with ZipFile(await _editable_pptx(page)) as deck:
        slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
        with Image.open(BytesIO(deck.read("docProps/thumbnail.png"))) as im:
            cover = im.convert("RGB")
        # Only the original asset needs native alpha. The flipped raster already has it.
        pictures = slide.findall(".//{*}pic")
        assert len(pictures) == 2
        assert [a.get("amt") for a in slide.findall(".//{*}blip/{*}alphaModFix")] == ["25000"]
        assert pictures[0].find(".//{*}alphaModFix") is not None
        assert [r.text for r in slide.findall(".//{*}t")] == ["Fog", "Ink", "Plain"]
        colors = {c.get("val"): c.find("{*}alpha").get("val") for c in slide.findall(".//{*}srgbClr")
                  if c.find("{*}alpha") is not None}
        expected = {"AB2355": "16000", "000000": "20000", "112233": "10000", "314155": "15000", "331100": "25000"}
        assert colors.items() >= expected.items()
        for x, gray in [(52, 191), (142, 191), (232, 204)]:
            assert all(abs(v - gray) <= 1 for v in cover.getpixel((x, 52)))


async def _offscreen_text(page):
    frame, label = await page.evaluate("""async () => {
      const e = window.__caEditor
      const cmd = async (tool, args) => {
        const r = await window.__comfyartE2E.command(tool, args)
        if (!r.ok) throw Error(r.error)
        return r.result
      }
      const {id: frame} = await cmd('create_frame', {x:12000, y:0, width:480, height:320})
      const {id: label} = await cmd('add_text', {
        frame, x:12, y:15, text:'Moonrise Field Guide', font_size:24, line_height:1,
      })
      e.createShape({type:'ca-text', id:'shape:city', parentId:frame, x:12, y:150,
        props:{text:'Oslo', size:20, w:280, h:32}})
      e.selectNone()
      return [frame, label]
    }""")
    measured = """id => {
      const e = window.__caEditor
      return [id, 'shape:city'].every(k => e.getShape(k).props.h > 1 && e.getCulledShapes().has(k))
    }"""
    await page.wait_for_function(measured, arg=label)
    changed, original = await page.evaluate("""async ([frame, id]) => {
      const e = window.__caEditor, cmd = window.__comfyartE2E.command
      const revision = async () => (await cmd('get_canvas', {export_revisions_for:[frame]}))
        .result.export_revisions[frame].content_revision
      const before = await revision(), city = e.getShape('shape:city').props.w
      const invalid = await cmd('update_shapes', {updates:[{id, text:'Discard'}, {id, width:0}]})
      if (invalid.ok || await revision() !== before) throw Error('invalid batch applied')
      const r = await cmd('update_shapes', {updates:[{id, width:145}]})
      if (!r.ok) throw Error(r.error)
      const resized = await revision()
      e.updateShape({id:'shape:city', type:'ca-text', props:{text:'Oslo Harbour'}})
      return [before !== resized, city]
    }""", [frame, label])
    await page.wait_for_function(measured, arg=label)
    state = await page.evaluate("""([frame, id]) => {
      const e = window.__caEditor
      const {w, h, autoSize} = e.getShape(id).props
      const city = e.getShape('shape:city').props
      e.select(frame)
      return [w, h, autoSize, city.w]
    }""", [frame, label])
    width, height, auto, city_width = state
    assert (width, auto) == (145, False) and height >= 46
    assert changed and 1 < original < city_width < 240
    path = await _editable_pptx(page)
    with ZipFile(path) as deck:
        slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
        boxes = {s.findtext(".//{*}t"): s.find(".//{*}xfrm/{*}ext") for s in slide.findall(".//{*}sp")}
        scale = 13.333 * 914400 / 480  # slide width in EMU per canvas pixel
        for title, expected in [("Moonrise Field Guide", width), ("Oslo Harbour", city_width)]:
            assert abs(int(boxes[title].get("cx")) / scale - expected) < 0.01
    return path
