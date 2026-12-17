"""Check that a read-only preview crop matches the original artboard render."""

from base64 import b64decode
from io import BytesIO
from shutil import which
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
        browser = await playwright.chromium.launch(executable_path=which("chromium"))
        try:
            async with await browser.new_context(device_scale_factor=2) as context:
                await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
                await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
                page = await context.new_page()
                await page.add_init_script("localStorage.setItem('comfyart.theme', 'dark')")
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

                frame_args = {"name": "Review", "x": 120, "y": 180, "width": 260, "height": 180}
                frame_count = "() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'frame').length"
                before = await page.evaluate(frame_count)
                for fill in ("#abc", "#f4ece0ff", "#f4eczz", "red", None):
                    await call("create_frame", {**frame_args, "fill": fill}, error="fill")
                assert await page.evaluate(frame_count) == before

                # A single frame on the page still needs an explicit id to opt out of the editor backdrop.
                clear, _ = await call("create_frame", {**frame_args, "x": 500})
                clear_id = clear["id"]
                patch, _ = await call("add_shape", {"kind": "rect", "frame": clear_id, "x": 30, "y": 35,
                                                    "width": 60, "height": 40, "fill": "#274f8e"})
                await call("update_shapes", {"updates": [{"id": patch["id"], "opacity": 0.5}]})
                preview = {"ids": [clear_id], "max_px": 260}
                _, [dark] = await call("view_canvas", preview)
                _, [whole_page] = await call("view_canvas", {"max_px": 260})
                with Image.open(BytesIO(dark)) as image:
                    alpha = image.convert("RGBA").getchannel("A")
                    assert alpha.getpixel((10, 10)) == 0
                    assert alpha.getpixel((50, 55)) in (127, 128)
                with Image.open(BytesIO(whole_page)) as image:
                    assert image.convert("RGBA").getchannel("A").getextrema() == (255, 255)

                fill = "#f4ece0"
                frame, _ = await call("create_frame", {**frame_args, "fill": fill})
                fid = frame["id"]
                scene, _ = await call("get_canvas", {"ids": [fid]})
                [artboard] = scene["shapes"]
                assert artboard["id"] == fid and artboard["fill"] == fill
                assert await page.evaluate("id => window.__caEditor.getShape(id).meta.style.fill", fid) == fill
                await call("add_shape", {"kind": "rect", "frame": fid, "x": 30, "y": 35, "width": 60,
                                         "height": 40, "fill": "#274f8e"})
                await call("add_text", {"frame": fid, "x": 134, "y": 56, "width": 102, "font_size": 25,
                                        "text": "Cut at edge", "color": "#000000"})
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
                measured = {**crop, "width": 80, "contrast_against": fill}
                tight, _ = await call("view_canvas", {**params, "crop": measured, "max_px": 20})
                assert tight["contrast_margins_px"] == {"left": 0, "top": 0, "right": 20, "bottom": 40}
                blank, _ = await call("view_canvas", {**params, "crop": {**measured, "y": 90}})
                assert blank["contrast_margins_px"] is None
                mobile, [mobile_png] = await call("view_canvas", {**params, "max_px": 75})
                assert (mobile["width"], mobile["height"]) == (75, 40)
                with Image.open(BytesIO(mobile_png)) as image:
                    assert image.size == (75, 40) and image.convert("RGB").getpixel((5, 5)) == (39, 79, 142)
                assert await page.evaluate(delivery, fid) is None

                export_args = {"id": fid, "width": 260, "height": 180}
                receipt, _ = await call("export_artboard", export_args)
                saved = await page.request.get(urljoin(page.url, receipt["url"]))
                assert saved.ok
                with Image.open(BytesIO(await saved.body())) as full, Image.open(BytesIO(full_size_crop)) as closeup:
                    assert full.convert("RGBA").getpixel((250, 170)) == (244, 236, 224, 255)
                    # The editor's dark theme must not lift black ink on a solid artboard.
                    ink = full.crop((134, 56, 236, 149)).convert("RGB")
                    assert sum(count for count, rgb in ink.getcolors(ink.width * ink.height) if max(rgb) < 30) > 20
                    assert ImageChops.difference(full.crop((30, 35, 180, 115)).convert("RGB"),
                                                 closeup.convert("RGB")).getbbox() is None
                box = page.locator(".ca-text__box").filter(has_text="Cut at edge")
                assert await box.evaluate("e => getComputedStyle(e).color") == "rgb(0, 0, 0)"
                # Clearing the frame fill restores #307's legibility treatment. Restoring
                # the fill should immediately restore the design, without changing the text.
                for paper, expected in [("", "rgb(242, 242, 242)"), (fill, "rgb(0, 0, 0)")]:
                    await page.evaluate("""([id, fill]) => void window.__caEditor.updateShape({
                        id, type: 'frame', meta: { style: { fill } }
                    })""", [fid, paper])
                    await page.wait_for_function("([el, color]) => getComputedStyle(el).color === color",
                                                 arg=[await box.element_handle(), expected])
                await page.evaluate("""() => {
                    document.documentElement.dataset.theme = 'light'
                    window.__caEditor.user.updateUserPreferences({ colorScheme: 'light' })
                }""")
                _, [light] = await call("view_canvas", preview)
                assert dark == light
                receipt, _ = await call("export_artboard", {**export_args, "background": False})
                saved = await page.request.get(urljoin(page.url, receipt["url"]))
                assert saved.ok
                with Image.open(BytesIO(await saved.body())) as full:
                    assert full.convert("RGBA").getpixel((250, 170)) == (244, 236, 224, 255)
                    assert not ImageChops.difference(ink, full.crop((134, 56, 236, 149)).convert("RGB")).getbbox()
                await call("update_shapes", {"updates": [{"id": fid, "rotation": 90}]})
                await call("view_canvas", params, error="upright artboard")
                assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
