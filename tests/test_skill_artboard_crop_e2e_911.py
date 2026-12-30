"""Check that a read-only preview crop matches the original artboard render."""

from base64 import b64decode
from io import BytesIO
import json
import re
from urllib.parse import urljoin

from PIL import Image, ImageChops

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


async def test_skill_artboard_crop_uses_exact_full_png_before_resizing(app_url, mock_ws, ws_forward):
    write_settings(**{"enable-mcp": True})
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            async with await browser.new_context(device_scale_factor=2) as context:
                await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
                await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
                page = await context.new_page()
                await page.goto(app_url + "?project=artboard-review-crop&new=1")
                await page.locator(".lm-loader").wait_for(state="hidden")
                await page.wait_for_function("() => Boolean(window.__caEditor)")
                project, _ = await _bind_open_project(page)

                async def call(name, args, error=None):
                    response = await page.request.post(urljoin(page.url, f"/api/comfyart/mcp?project={project}"), data={
                        "jsonrpc": "2.0", "id": name, "method": "tools/call", "params": {"name": name, "arguments": args},
                    })
                    assert response.ok
                    result = (await response.json())["result"]
                    details = result["content"][0]["text"]
                    if error:
                        assert result["isError"] and error in details
                        return
                    assert not result.get("isError"), result
                    images = [b64decode(item["data"]) for item in result["content"] if item["type"] == "image"]
                    return json.loads(details), images

                frame, _ = await call("create_frame", {"name": "Review", "x": 120, "y": 180, "width": 260, "height": 180})
                fid = frame["id"]
                await call("add_shape", {"kind": "rect", "frame": fid, "x": 0, "y": 0, "width": 260,
                                         "height": 180, "fill": "#f4ece0"})
                await call("add_shape", {"kind": "rect", "frame": fid, "x": 30, "y": 35, "width": 60,
                                         "height": 40, "fill": "#274f8e"})
                await call("add_text", {"frame": fid, "x": 134, "y": 56, "width": 102, "font_size": 25,
                                        "text": "Cut at edge", "color": "#181f2f"})
                crop = {"x": 30, "y": 35, "width": 150, "height": 80}
                params = {"ids": [fid], "crop": crop}
                await call("view_canvas", {"crop": crop}, error="exactly one artboard")
                await call("view_canvas", {**params, "crop": {**crop, "x": 120}}, error="inside the artboard")
                await call("view_canvas", {**params, "crop": {**crop, "y": 35.5}}, error="integer-pixel")
                await call("view_canvas", {**params, "max_px": 0}, error="positive integer")

                delivery = "id => window.__caEditor.getShape(id).meta.exported ?? null"
                assert await page.evaluate(delivery, fid) is None
                view, [full_size_crop] = await call("view_canvas", params)
                assert view == {
                    "id": fid, "width": 150, "height": 80, "source_width": 260, "source_height": 180,
                    "crop": crop, "bounds": {"x": 150, "y": 215, "width": 150, "height": 80},
                }
                measured = {**crop, "width": 80, "contrast_against": "#f4ece0"}
                tight, _ = await call("view_canvas", {**params, "crop": measured, "max_px": 20})
                assert tight["contrast_margins_px"] == {"left": 0, "top": 0, "right": 20, "bottom": 40}
                blank, _ = await call("view_canvas", {**params, "crop": {**measured, "y": 90}})
                assert blank["contrast_margins_px"] is None
                mobile, [mobile_png] = await call("view_canvas", {**params, "max_px": 75})
                assert (mobile["width"], mobile["height"]) == (75, 40)
                with Image.open(BytesIO(mobile_png)) as image:
                    assert image.size == (75, 40) and image.convert("RGB").getpixel((5, 5)) == (39, 79, 142)
                assert await page.evaluate(delivery, fid) is None

                receipt, _ = await call("export_artboard", {"id": fid, "width": 260, "height": 180})
                saved = await page.request.get(urljoin(page.url, receipt["url"]))
                assert saved.ok
                with Image.open(BytesIO(await saved.body())) as full, Image.open(BytesIO(full_size_crop)) as closeup:
                    assert ImageChops.difference(full.crop((30, 35, 180, 115)).convert("RGB"),
                                                 closeup.convert("RGB")).getbbox() is None
                await call("update_shapes", {"updates": [{"id": fid, "rotation": 90}]})
                await call("view_canvas", params, error="upright artboard")
                assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()


async def test_crop_text_bounds_keep_source_coordinates(app_url, mock_ws, ws_forward):
    write_settings(**{"enable-mcp": True})
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            async with await browser.new_context(device_scale_factor=2) as context:
                await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
                await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
                page = await context.new_page()
                await page.goto(app_url + "?project=native-text-boxes&new=1")
                await page.locator(".lm-loader").wait_for(state="hidden")
                await page.wait_for_function("() => Boolean(window.__caEditor)")
                project, _ = await _bind_open_project(page)

                async def call(name, args, error=None):
                    response = await page.request.post(urljoin(page.url, f"/api/comfyart/mcp?project={project}"), data={
                        "jsonrpc": "2.0", "id": name, "method": "tools/call", "params": {"name": name, "arguments": args},
                    })
                    assert response.ok
                    result = (await response.json())["result"]
                    details = result["content"][0]["text"]
                    if error:
                        assert result["isError"] and error in details
                        return
                    assert not result.get("isError"), result
                    images = [b64decode(item["data"]) for item in result["content"] if item["type"] == "image"]
                    return json.loads(details), images

                frame, _ = await call("create_frame", {"name": "Review", "x": 120, "y": 180, "width": 260, "height": 180})
                fid = frame["id"]
                async def label(x, width):
                    layer, _ = await call("add_text", {"frame": fid, "x": x, "y": 24, "width": width,
                                                       "font_size": 14, "text": "AA"})
                    return layer["id"]

                inside = await label(40, 60)
                outside = await label(10, 30)
                crossed = await label(116, 40)
                hidden = await label(170, 50)
                await page.evaluate("""id => { window.__caEditor.updateShape({ id, type: "ca-text", opacity: 0 }) }""", hidden)
                await page.wait_for_function("ids => ids.every(id => window.__caEditor.getShape(id).props.h > 1)",
                                             arg=[inside, outside, crossed])
                crop = {"x": 40, "y": 0, "width": 100, "height": 100}
                params = {"ids": [fid], "crop": crop, "max_px": 32}
                plain, png = await call("view_canvas", params)
                assert "text_bounds" not in plain
                result, checked_png = await call("view_canvas", {**params, "crop": {**crop, "check_text_bounds": True}})
                report = result.pop("text_bounds")
                assert result == plain and checked_png == png
                assert report["inside"] == report["outside"] == report["crossing"] == 1
                assert not report["unmeasured"] and not report["truncated"]
                assert {i["id"]: (i["status"], i["overflow_px"]) for i in report["issues"]} == {
                    outside: ("outside", {"left": 30}), crossed: ("crossing", {"right": 16}),
                }
                assert report["text_fit_origin_px"] is None
                wide = {**crop, "x": 0, "width": 146, "height": 180, "check_text_bounds": True}
                exact, _ = await call("view_canvas", {**params, "crop": wide})
                fit = exact["text_bounds"]["text_fit_origin_px"]
                assert fit == {"minX": 10, "maxX": 10, "minY": 0, "maxY": 0}
                fixed, _ = await call("view_canvas", {**params, "crop": {**wide, "x": fit["minX"]}})
                assert fixed["text_bounds"]["inside"] == 3 and not fixed["text_bounds"]["issues"]
                assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
