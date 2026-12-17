"""Check read-only artboard preview crops and text overlap diagnostics."""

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
                title, _ = await call("add_text", {"frame": fid, "x": 134, "y": 56, "width": 102,
                                                 "font_size": 25, "text": "Cut at edge", "color": "#181f2f"})
                label, _ = await call("add_text", {"frame": fid, "x": 232, "y": 56, "width": 20,
                                                 "font_size": 16, "text": "A"})
                other, _ = await call("create_frame", {"name": "Other", "x": 420, "y": 180,
                                                      "width": 100, "height": 100})
                text_ids = [title["id"], label["id"]]
                for x, text in ((0, "B"), (16, "C")):
                    item, _ = await call("add_text", {"frame": other["id"], "x": x, "y": 56, "width": 20,
                                                     "font_size": 16, "text": text})
                    text_ids.append(item["id"])
                await page.wait_for_function(
                    "ids => ids.every(id => window.__caEditor.getShapePageBounds(id)?.h > 1)", arg=text_ids,
                )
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

                preview = {"ids": [fid], "max_px": 75}
                full_view, [_] = await call("view_canvas", preview)
                assert full_view["text_box_overlaps"] == [[title["id"], label["id"]]]
                assert "_text_boxes" not in full_view
                overlap_crop = full_view["text_overlap_crop"]
                x, y, width, height = (overlap_crop[k] for k in ("x", "y", "width", "height"))
                assert x <= 232 < 236 <= x + width and y <= 56 < y + height
                overlap_view, [overlap_png] = await call("view_canvas", {"ids": [fid], "crop": overlap_crop})
                assert overlap_view["crop"] == overlap_crop
                assert {"text_box_overlaps", "text_overlap_crop", "_text_boxes"}.isdisjoint(overlap_view)
                assert await page.evaluate(delivery, fid) is None

                receipt, _ = await call("export_artboard", {"id": fid, "width": 260, "height": 180})
                saved = await page.request.get(urljoin(page.url, receipt["url"]))
                assert saved.ok
                with (Image.open(BytesIO(await saved.body())) as full,
                      Image.open(BytesIO(full_size_crop)) as closeup,
                      Image.open(BytesIO(overlap_png)) as overlap):
                    assert ImageChops.difference(full.crop((30, 35, 180, 115)).convert("RGB"),
                                                 closeup.convert("RGB")).getbbox() is None
                    assert overlap.size == (width, height)
                    assert ImageChops.difference(full.crop((x, y, x + width, y + height)).convert("RGB"),
                                                 overlap.convert("RGB")).getbbox() is None

                # update_shapes takes page coordinates. The title ends at artboard x=236.
                await call("update_shapes", {"updates": [{"id": label["id"], "x": 120 + 236}]})
                touching, [_] = await call("view_canvas", preview)
                assert {"text_box_overlaps", "text_overlap_crop"}.isdisjoint(touching)
                details = {row["id"]: row["crop"] for row in touching["text_detail_crops"]}
                assert set(details) == {title["id"], label["id"]}
                rect = details[label["id"]]
                assert rect["x"] == 236 - 64 and rect["x"] + rect["width"] == 260
                detail, [_] = await call("view_canvas", {"ids": [fid], "crop": rect})
                assert detail["crop"] == rect and "text_detail_crops" not in detail

                await call("update_shapes", {"updates": [{"id": fid, "rotation": 90}]})
                await call("view_canvas", params, error="upright artboard")
                assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
