"""Keep the editable SVG in a native HTML board and compare exact reopened pixels."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin

from PIL import Image, ImageChops
from playwright.async_api import async_playwright

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

SOURCE = Path(os.environ["KIGU_NATIVE_EXACT"])
OUT = Path(os.environ["KIGU_NATIVE_OUT"])


async def test_native_smallmark_html_board_reopens_exact_pixels(app_url, mock_ws, ws_forward):
    project = "kigu-isolated-smallmark-proof"
    labels = ("baseline", "adapted")
    sizes = (32, 64)
    source = {label:(SOURCE / f"{label}-editable.svg").read_text() for label in labels}
    graphics = []
    for label in labels:
        for size in sizes:
            svg = source[label].replace('width="2048" height="2048" viewBox=', f'width="{size}" height="{size}" viewBox=', 1)
            graphics.append(f'<div id="{label}-{size}" style="width:{size}px;height:{size}px">{svg}</div>')
    html = ("""<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy"
            content="default-src 'none'; style-src 'unsafe-inline'">
            <style>body{margin:24px;background:#eeede8;font:16px/20px sans-serif}
            h1{font:700 30px/36px sans-serif;margin:0 0 20px}
            main{display:flex;gap:28px;align-items:start} svg{display:block}</style>
            <h1>KIGU · 32 / 64 px</h1><main>""" + "".join(graphics) + "</main>")
    write_settings(**{"enable-mcp": True})
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1100,"height": 800}, device_scale_factor=1, locale="en-US")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route:route.abort())
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket:ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("""localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light');""")
        await page.goto(app_url+f"?project={project}&new=1")
        await page.wait_for_function("() => !!window.__caEditor")
        project,_ = await _bind_open_project(page)
        calls = []

        async def tool(name,args):
            calls.append(name)
            response = await page.request.post(urljoin(app_url,f"/api/comfyart/mcp?project={project}"),data={
                "jsonrpc":"2.0","id":len(calls),"method":"tools/call",
                "params":{"name":name,"arguments":args}})
            assert response.ok
            result=(await response.json())["result"]
            assert not result.get("isError"), result
            return json.loads(result["content"][0]["text"])

        board = (await tool("place_html", {"html":html,"name":"KIGU · Editable inline vectors","width":680,"height":280,"x":0,"y":0}))["id"]
        endpoint = urljoin(app_url,f"/api/comfyart/projects/{project}")
        for _ in range(80):
            response = await page.request.get(endpoint)
            assert response.ok
            snapshot = await response.json()
            stored = snapshot.get("document", {}).get("store", {}).get(board)
            if stored:
                break
            await page.wait_for_timeout(125)
        else:
            raise AssertionError("The original HTML board did not appear in the persisted project snapshot")
        assert stored["props"]["html"]==html
        seen = []
        cross_render = {}
        for opened in range(2):
            if opened:
                ws_forward.clear()
                mcp_commands._pages.clear()
                await page.goto(app_url+f"?project={project}")
                await page.wait_for_function("() => !!window.__caEditor")
                await _bind_open_project(page)
            pane = await tool("focus",{"ids":[board]})
            assert pane["selected"]==[board]
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.get_by_role("button",name="Preview",exact=True).click()
            iframe = page.locator(".ca-htmlpreview iframe")
            await iframe.wait_for()
            child = await (await iframe.element_handle()).content_frame()
            assert len(await child.locator("svg path").all()) == 24
            hashes = {}
            for label in labels:
                for size in sizes:
                    key = f"{label}-{size}"
                    node = child.locator(f"#{key} svg")
                    bounds=await node.bounding_box()
                    assert bounds["width"]==bounds["height"]==size
                    png=await node.screenshot(scale="css",animations="disabled")
                    actual = Image.open(BytesIO(png)).convert("RGB")
                    assert actual.size == (size, size)
                    reference = Image.open(SOURCE / f"{key}.png").convert("RGB")
                    delta = ImageChops.difference(actual, reference)
                    cross_render[key] = {"pixels_changed": sum(p != (0, 0, 0) for p in delta.get_flattened_data()),
                                         "maximum_channel_delta": max(peak for _, peak in delta.getextrema())}
                    if label == "adapted":
                        scale = size // 32
                        pixels = [actual.getpixel((x, 7*scale))[0] for x in range(9*scale, 12*scale)]
                        assert pixels == [20]*scale + [255]*scale + [20]*scale
                        if size == 32:
                            assert actual.getpixel((6, 12)) == (255, 255, 255)
                    hashes[key]=sha256(png).hexdigest()
                    if opened:
                        (OUT/f"reopened-{key}.png").write_bytes(png)
            seen.append(hashes)
            if opened:
                await iframe.screenshot(path=OUT/"native-preview-reopened.png")
        assert seen[0]==seen[1]
        assert not mock_ws["quotes"] and not mock_ws["submits"]
        pins=subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True,stderr=subprocess.DEVNULL).splitlines()
        (OUT/"native-proof.json").write_text(json.dumps({
            "pins":pins,"native_type":stored["type"],"editable_html_source":True,"inline_vector_paths":24,
            "same_saved_html":True,"reopened_hashes":seen[1],"same_reopened_png_bytes":True,
            "standalone_rgb_difference":cross_render,"critical_scanlines_match":True,
            "tool_calls":calls,"provider_calls":0,
        },indent=2)+"\n")
        await browser.close()
