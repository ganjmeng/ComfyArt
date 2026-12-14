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
                    for n,ref in enumerate(spec.get("references",[])):
                        file = Path(os.environ["INPUT_ROOT"]) / ref["path"]
                        assert sha256(file.read_bytes()).hexdigest() == ref["sha256"]
                        await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(str(file))
                        await page.wait_for_function("""n => window.__caEditor.getCurrentPageShapes().filter(
                          s => s.type === 'image' && window.__caEditor.getAsset(s.props.assetId)?.props.src.includes('/view?')).length===n""",arg=n+1)
                    references = await canvas(page)
                    await page.get_by_test_id("project-reference-toggle").click()
                    await page.get_by_test_id("project-reference-file").set_input_files(str(src))
                    card = page.get_by_test_id("project-reference-card")
                    await card.hover()
                    await card.get_by_test_id("project-reference-menu").click()
                    await page.get_by_role("button", name="放到画布", exact=True).click()
                    await page.get_by_test_id("project-reference-toggle").click()
                await page.wait_for_function("""n => window.__caEditor.getCurrentPageShapes().filter(
                    s => s.type === 'image' && window.__caEditor.getAsset(s.props.assetId)?.props.src.includes('/view?')).length>n""",arg=len(references))

                from test_a_class_fullapp_e2e_911 import _bind_open_project
                await _bind_open_project(page)


                endpoint = urljoin(page.url, "/api/comfyart/mcp?project=" + project)
                async def rpc(method, params):
                    r = await page.request.post(endpoint, data={
                        "jsonrpc":"2.0","id":1,"method":method,"params":params}, timeout=120000)
                    packet = await r.json()
                    assert "result" in packet, packet.get("error")
                    return packet["result"]

                def send(name, payload):
                    tmp = out / "response.tmp"
                    tmp.write_text(json.dumps(payload,ensure_ascii=False))
                    tmp.rename(out / name)

                if not cold:
                    import asyncio
                    import base64
                    [shape] = [item for item in await canvas(page) if item not in references]
                    assert shape["display"][0] == 400
                    allowed = {"get_canvas","view_canvas","create_frame","place_image","export_artboard",
                               "add_text","update_shapes","create_shape","get_selection"}
                    tools = {t["name"]:t for t in (await rpc("tools/list",{}))["tools"] if t["name"] in allowed}
                    send("tools.json", tools)
                    trace = []
                    receipt = None
                    for i in range(24):
                        request = out / f"request-{i}.json"
                        async with asyncio.timeout(360):
                            while not request.exists():
                                await asyncio.sleep(.15)
                        params = json.loads(request.read_text())
                        name = params["name"]
                        if name == "finish":
                            send(f"reply-{i}.json", {"ended":True})
                            break
                        assert name in tools
                        result = await rpc("tools/call",params)
                        blocks = result["content"]
                        try:
                            text = json.loads(blocks[0]["text"])
                        except ValueError:
                            text = blocks[0]["text"]
                        files = []
                        for j,b in enumerate(blocks):
                            if b["type"] == "image":
                                file = out / f"preview-{i}-{j}.png"
                                file.write_bytes(base64.b64decode(b["data"],validate=True))
                                files.append(file.name)
                        response = {"error":result.get("isError",False),"result":text,"images":files}
                        send(f"reply-{i}.json", response)
                        trace.append(dict(params, error=response["error"], images=files))
                        if name == "export_artboard" and not response["error"]:
                            receipt = text
                            export_args = params["arguments"]
                    else:
                        pytest.fail("operator did not finish")
                    assert receipt
                    fid = receipt["id"]
                    w,h = spec["pixels"]
                    assert [receipt["width"],receipt["height"]] == [w,h]
                    assert any(row["images"] for row in trace)
                    send("trace.json",trace)
                else:
                    await page.wait_for_function("id => !!window.__caEditor.getShape(id)", arg=fid)
                    result = await rpc("tools/call",{"name":"export_artboard","arguments":export_args})
                    assert not result.get("isError")
                    receipt = json.loads(result["content"][0]["text"])
                all_images = await canvas(page)
                assert all(ref in all_images for ref in references)
                pair = [item for item in all_images if item not in references]
                assert len(pair)==2 and shape in pair and all(p["asset"]==shape["asset"] for p in pair)
                [copy] = [item for item in pair if item != shape]
                assert copy["display"] == [w,h]
                assert await page.evaluate("([a,b]) => window.__caEditor.getShape(a).parentId === b",[copy["id"],fid])
                response = await page.request.get(urljoin(page.url,receipt["url"]))
                assert response.ok
                data = await response.body()
                path = out / ("after.png" if cold else "before.png")
                path.write_bytes(data)
                assert receipt["sha256"] == sha256(data).hexdigest()
                if not cold:
                    for _ in range(100):
                        r = await page.request.get(urljoin(page.url, "/api/comfyart/projects/"+project))
                        if r.ok and copy["id"] in (await r.json())["document"]["store"]:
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
    result = dict(original=spec["pixels"],display=shape["display"],export=[w,h],
                  same_rgba=same, sha256=receipt["sha256"], cold_byte_equal=True)
    (out/"receipt.json").write_text(json.dumps(result,indent=2)+"\n")
    assert same
