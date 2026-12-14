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


@pytest.mark.parametrize("label", SOURCES)
async def test_archived_image(app_url, mock_ws, ws_forward, label):
    from conftest import write_settings
    write_settings(**{"enable-mcp":True})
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
                    await page.get_by_test_id("project-reference-toggle").click()
                    await page.get_by_test_id("project-reference-file").set_input_files(str(src))
                    card = page.get_by_test_id("project-reference-card")
                    await card.hover()
                    await card.get_by_test_id("project-reference-menu").click()
                    await page.get_by_role("button", name="放到画布", exact=True).click()
                    await page.get_by_test_id("project-reference-toggle").click()
                await page.wait_for_function("""() => window.__caEditor.getCurrentPageShapes().some(
                    s => s.type === 'image' && window.__caEditor.getAsset(s.props.assetId)?.props.src.includes('/view?'))""")

                from test_a_class_fullapp_e2e_911 import _bind_open_project
                await _bind_open_project(page)

                async def call(tool, args):
                    response = await page.request.post(urljoin(page.url, "/api/comfyart/mcp?project=" + project),
                        data={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":tool,"arguments":args}})
                    packet = await response.json()
                    assert "result" in packet, str(packet.get("error"))[:150]
                    reply = packet["result"]
                    text = reply["content"][0]["text"]
                    assert not reply.get("isError"), text[:240]
                    return json.loads(text)

                if not cold:
                    [shape] = await canvas(page)
                    assert shape["display"][0] == 400
                    peek = await call("view_canvas", {"ids":[shape["id"]],"max_px":320})
                    [info] = (await call("get_canvas", {"ids":[shape["id"]]}))["shapes"]
                    w,h = map(int,info["pixels"].split("x"))
                    overview = [peek.get(k) for k in ("source_width","source_height")]
                    assert overview in ([None,None],[w,h])
                    assert [w,h] == shape["pixels"] == spec["pixels"]
                    size = {"width":w,"height":h}
                    fid = (await call("create_frame", {**size,"name":"Original pixels"}))["id"]
                    placement = await call("place_image", {**size,"frame":fid,"id":shape["id"],"x":0,"y":0,
                                "crop":{"left":0,"top":0,"right":1,"bottom":1}})
                    assert placement["scale_x"] == placement["scale_y"] == 1
                else:
                    await page.wait_for_function("fid => !!window.__caEditor.getShape(fid)",arg=fid)
                pair = await canvas(page)
                assert len(pair)==2 and shape in pair and all(p["asset"]==shape["asset"] for p in pair)
                receipt = await call("export_artboard",{"id":fid,**size})
                response = await page.request.get(urljoin(page.url,receipt["url"]))
                assert response.ok
                data = await response.body()
                path = out / ("after.png" if cold else "before.png")
                path.write_bytes(data)
                assert receipt["sha256"] == sha256(data).hexdigest()
                if not cold:
                    for _ in range(100):
                        r = await page.request.get(urljoin(page.url, "/api/comfyart/projects/"+project))
                        if r.ok and placement["id"] in (await r.json())["document"]["store"]:
                            break
                        await page.wait_for_timeout(150)
                    else:
                        pytest.fail("placement was not saved")
            finally:
                ws_forward.clear()
                await browser.close()
    assert not mock_ws["quotes"] and not mock_ws["submits"]
    assert (out/"before.png").read_bytes() == data
    def pixels(file):
        with Image.open(file) as image:
            assert list(image.size)==spec["pixels"]
            return sha256(image.convert("RGBA").tobytes()).hexdigest()
    same = pixels(src) == pixels(path)
    result = dict(overview=overview,original=spec["pixels"],display=shape["display"],export=[w,h],
                  same_rgba=same, sha256=receipt["sha256"], cold_byte_equal=True)
    (out/"receipt.json").write_text(json.dumps(result,indent=2)+"\n")
    assert same
