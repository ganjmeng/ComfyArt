"""Exercise the real frame toolbar, ExportDialog, tldraw exporter and browser download."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

from PIL import Image
from playwright.async_api import async_playwright

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

OUT = Path(os.environ["RASTER_PROOF_OUT"])
FRAME_W, FRAME_H = 640, 632


async def place_native_frames(page):
    return await page.evaluate("""({width, height}) => {
      const editor = window.__caEditor;
      const specs = [
        {id:'shape:export-regular', name:'普通画板', x:0, meta:{}},
        {id:'shape:export-styled', name:'带样式画板', x:900,
         meta:{style:{fill:'#f5e4ce',stroke:'#525a78',radius:36}}}
      ];
      editor.createShapes(specs.map(row => ({id:row.id,type:'frame',x:row.x,y:0,
        props:{w:width,h:height,name:row.name},meta:row.meta})));
      for (const row of specs) {
        editor.createShape({id:row.id+'-rect',type:'geo',parentId:row.id,x:132,y:135,
          props:{geo:'rectangle',w:350,h:330,fill:'solid',color:'blue'}});
      }
      return Object.fromEntries(specs.map(row=>[row.id,editor.getShape(row.id).props]));
    }""",{"width":FRAME_W,"height":FRAME_H})


async def canvas_pixels(page, frame):
    value = await page.evaluate("""id => {
        const shape=window.__caEditor.getShape(id)
        return [shape.props.w,shape.props.h]
    }""",frame)
    assert value == [FRAME_W,FRAME_H]
    return value


async def test_raster_scales_on_artboard_toolbar(app_url, mock_ws):
    write_settings(**{"memory-enabled":False,"proactive-memory":False,"proactive-skills":False,
                      "proactive-review":False,"enable-bot":False})
    head,tree = subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
    data = {"head":head,"tree":tree,"runs":[],"provider_calls":0,"mode":"native_artboard_toolbar",
            "fixture_dimensions":[FRAME_W,FRAME_H],"device_pixel_ratio":2}
    async with async_playwright() as playwright:
        browser=await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context=await browser.new_context(viewport={"width":390,"height":844},has_touch=True,is_mobile=True,
                                          device_scale_factor=2, locale="zh-CN",accept_downloads=True,
                                          service_workers="block")
        host=urlsplit(app_url).netloc

        async def local_only(route):
            if urlsplit(route.request.url).netloc!=host:
                await route.abort()
            else:
                await route.continue_()

        await context.route(re.compile(r"^https?://"),local_only)
        await context.add_init_script(
            "localStorage.setItem('comfyart.e2e','1');"
            "localStorage.setItem('comfyart.lang','zh');"
            "localStorage.setItem('comfyart.theme','light')"
        )

        async def open_board(frame):
            page = await context.new_page()
            await page.goto(app_url)
            await page.get_by_role("button",name="新建项目",exact=True).tap(timeout=15000)
            await page.wait_for_function("Boolean(window.__caEditor)",timeout=20000)
            frames = await place_native_frames(page)
            assert len(frames) == 2
            chat = page.get_by_title("收起对话区",exact=True)
            if await chat.is_visible():
                await chat.tap()
            await page.locator(".ca-tools").get_by_title("图层",exact=True).tap(timeout=5000)
            name = frames[frame]["name"]
            layer = page.locator(".ca-layer").filter(has=page.get_by_text(name,exact=True))
            await layer.tap(timeout=5000)
            assert await layer.get_attribute("data-on") == "true"
            await page.locator(".ca-side").get_by_title("关闭",exact=True).tap(timeout=5000)
            await page.locator(".tl-container").focus(timeout=5000)
            await page.keyboard.press("Shift+Digit2")
            toolbar = page.locator(".ca-toolbar--frame")
            await toolbar.wait_for()
            return page, toolbar

        try:
            page, toolbar = await open_board("shape:export-regular")
            play = toolbar.get_by_title("全屏播放",exact=True)
            await play.scroll_into_view_if_needed(timeout=5000)
            await play.tap(timeout=5000)
            slide = page.locator(".ca-slideshow")
            picture = slide.locator("img")
            await picture.wait_for(timeout=8000)
            await page.wait_for_function("document.querySelector('.ca-slideshow img')?.naturalWidth > 0")
            data["slideshow_asset_dimensions"] = await picture.evaluate("img => [img.naturalWidth,img.naturalHeight]")
            assert data["slideshow_asset_dimensions"] == [2560,2528]
            await slide.get_by_title("退出",exact=True).tap(timeout=5000)
            await slide.wait_for(state="hidden")
            await page.close()

            for style in ("regular","styled"):
                frame = f"shape:export-{style}"
                for format_name,pil_name in (("PNG","PNG"),("JPG","JPEG")):
                    for scale in (1,2,3):
                        page, toolbar = await open_board(frame)
                        export = toolbar.get_by_title("导出画板",exact=True)
                        await export.scroll_into_view_if_needed(timeout=7000)
                        await export.tap(timeout=7000)
                        await page.get_by_text("导出选项",exact=True).wait_for()
                        await page.get_by_role("button",name=format_name,exact=True).tap()
                        selected_format=await page.get_by_role("button",name=format_name,exact=True).get_attribute("data-on")
                        scale_chip=page.get_by_role("button",name=f"{scale}x",exact=True)
                        await scale_chip.tap()
                        selected_scale=await scale_chip.get_attribute("data-on")
                        assert selected_format==selected_scale=="true"
                        if scale==1:
                            await page.screenshot(path=str(OUT/f"{style}-{format_name.lower()}-selected-1x.png"))
                        async with page.expect_download(timeout=20000) as completed:
                            await page.locator(".ca-panel__foot").get_by_role("button",name="导出",exact=True).tap()
                        item=await completed.value
                        content=(await item.path()).read_bytes()
                        name=f"{style}-{scale}x.{format_name.lower()}"
                        (OUT/name).write_bytes(content)
                        with Image.open(BytesIO(content)) as actual:
                            actual.load()
                            assert actual.format==pil_name
                            sample=actual.convert("RGB").getpixel((round(actual.width*.78),round(actual.height*.76)))
                            result={"style":style,"format":actual.format,"scale_label":f"{scale}x",
                                    "scale_on":selected_scale,"format_on":selected_format,"file":name,
                                    "physical_dimensions":list(actual.size),"sample_rgb":list(sample),
                                    "expected_dimensions":[FRAME_W*scale,FRAME_H*scale],
                                    "sha256":sha256(content).hexdigest()}
                            data["runs"].append(result)
                        assert await canvas_pixels(page,frame)==[FRAME_W,FRAME_H]
                        await page.get_by_text("导出选项",exact=True).wait_for(state="hidden")
                        await page.close()
            assert not mock_ws["submits"] and not mock_ws["quotes"]
        finally:
            data["provider_calls"]=len(mock_ws["quotes"])+len(mock_ws["submits"])
            (OUT/"receipt.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
            await context.close()
            await browser.close()
    assert len(data["runs"])==12
    mismatches=[row for row in data["runs"] if row["physical_dimensions"]!=row["expected_dimensions"]]
    assert not mismatches, [(row["style"],row["format"],row["scale_label"],
                             row["expected_dimensions"],row["physical_dimensions"]) for row in mismatches]
    # The styled frame still uses its own fill for both browser formats.
    styled=[row for row in data["runs"] if row["style"]=="styled"]
    assert all(max(abs(a-b) for a,b in zip(row["sample_rgb"],(245,228,206),strict=True))<=4 for row in styled)
