"""Replay an archived PNG through unmodified import, project save, cold open and download."""
import json
import os
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from shutil import which
from urllib.parse import urljoin

import pytest
from PIL import Image
from test_e2e_comment_edit import app_url, mock_ws, pw
from test_skill_e2e_portrait_studio import ws_forward

CASE = Path(os.environ["CASE_DIR"])
SOURCES = json.loads((CASE / "sources.json").read_text())


async def canvas(page):
    return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
      .filter(s => s.type === 'image').map(s => {
        const a = window.__caEditor.getAsset(s.props.assetId)
        return {id:s.id, asset:a.id, src:a.props.src, pixels:[a.props.w,a.props.h],
                display:[s.props.w,s.props.h], x:s.x, y:s.y}
      })""")


async def export_png(page, shape, path):
    await page.keyboard.press("Escape")
    await page.evaluate("id => {window.__caEditor.select(id)}", shape["id"])
    await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
    dialog = page.locator(".ca-modal").filter(has_text="导出选项")
    await dialog.get_by_role("button", name="1x", exact=True).click()
    async with page.expect_download() as pending:
        await dialog.get_by_role("button", name="导出", exact=True).click()
    await (await pending.value).save_as(path)


async def download_original(page, shape, path):
    point = await page.evaluate("""id => {
      const ed = window.__caEditor
      ed.select(id)
      ed.zoomToSelection({animation:{duration:0}})
      const {x,y}=ed.pageToScreen(ed.getShapePageBounds(id).center)
      return {x,y}
    }""", shape["id"])
    await page.mouse.click(point["x"], point["y"], button="right")
    await page.get_by_role("menuitem", name="放大查看", exact=True).click()
    lightbox = page.locator(".ca-lightbox")
    async with page.expect_download() as pending:
        await lightbox.locator("a[download]").press("Enter")
    await (await pending.value).save_as(path)
    await page.keyboard.press("Escape")
    await lightbox.wait_for(state="hidden")


@pytest.mark.parametrize("label", SOURCES)
async def test_archived_image(app_url, mock_ws, ws_forward, label):
    pin = json.loads((CASE / "pin.json").read_text())
    assert subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],
                                   text=True).splitlines() == [pin[k] for k in ("head","tree","dist")]
    spec = SOURCES[label]
    src = Path(os.environ["INPUT_ROOT"]) / spec["path"]
    assert sha256(src.read_bytes()).hexdigest() == spec["sha256"]
    out = Path(os.environ["QA_OUT"]) / label
    out.mkdir()
    project = "archive-" + label
    async with pw.async_playwright() as p:
        for cold in (False, True):
            browser = await p.chromium.launch(executable_path=which("chromium"))
            try:
                ctx = await browser.new_context(locale="zh-CN", accept_downloads=True)
                await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda r:r.abort())
                await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda sock:ws_forward.append(sock))
                page = await ctx.new_page()
                await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
                await page.goto(app_url + "?project=" + project + ("" if cold else "&new=1"))
                await page.locator(".ca-composer__mode").wait_for()
                await page.locator(".lm-loader").wait_for(state="hidden")
                await page.keyboard.press("Escape")
                if not cold:
                    assert not await canvas(page)
                    await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(str(src))
                await page.wait_for_function("""() => window.__caEditor.getCurrentPageShapes().some(
                    s => s.type === 'image' && window.__caEditor.getAsset(s.props.assetId)?.props.src.includes('/view?'))""")
                [shape] = await canvas(page)
                assert shape["pixels"] == spec["pixels"]
                response = await page.request.get(urljoin(page.url, shape["src"]))
                assert response.ok and await response.body() == src.read_bytes()
                if cold:
                    assert shape == saved
                    await download_original(page, shape, out / "original.png")
                    assert (out / "original.png").read_bytes() == src.read_bytes()
                    await export_png(page, shape, out / "after.png")
                else:
                    saved = shape
                    await export_png(page, shape, out / "before.png")
                    for _ in range(80):
                        r = await page.request.get(urljoin(page.url, "/api/comfyart/projects/" + project))
                        if r.ok and shape["id"] in (await r.json())["document"]["store"]:
                            break
                        await page.wait_for_timeout(150)
                    else:
                        pytest.fail("project did not persist image")
            finally:
                await browser.close()
    assert not mock_ws["submits"] and not mock_ws["quotes"]
    before, after = [Image.open(out / f"{name}.png") for name in ("before","after")]
    assert before.format == after.format == "PNG"
    assert before.size == after.size == tuple(shape["display"])
    assert before.convert("RGBA").tobytes() == after.convert("RGBA").tobytes()
    result = dict(original=spec["pixels"], display=shape["display"], cold_rgba_equal=True,
                  source_rgba_equal=after.convert("RGBA").tobytes()==Image.open(src).convert("RGBA").tobytes(),
                  hashes={f.name:sha256(f.read_bytes()).hexdigest() for f in sorted(out.glob("*.png"))})
    (out / "receipt.json").write_text(json.dumps(result,indent=2)+"\n")
