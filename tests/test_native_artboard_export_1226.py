"""Verify a public MCP artboard export against the PNG persisted by the editor."""

from asyncio import sleep
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from random import Random
import re
from shutil import which
from urllib.parse import urljoin

from PIL import Image
import pytest

from ComfyArt.api import mcp_commands
from ComfyArt.api.mcp_tools import canvas
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws, pw  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


@pytest.mark.parametrize("encoding, size, revision, error", [
    ("PNG", (220, 205), "b" * 64, None),
    ("PNG", (221, 205), "b" * 64, "saved PNG dimensions do not match"),
    ("JPEG", (220, 205), "b" * 64, "saved PNG dimensions do not match"),
    ("corrupt", (220, 205), "b" * 64, "PNG could not be read"),
    ("PNG", (220, 205), None, "reopen the canvas and export again"),
])
async def test_artboard_receipt_checks_saved_bytes(tmp_path, monkeypatch, encoding, size, revision, error):
    url = "/api/view?filename=finished.png&subfolder=comfyart&type=input"
    file = tmp_path / "finished.png"
    if encoding == "corrupt":
        file.write_bytes(b"not an image")
    else:
        Image.new("RGB", size, "#9299A2").save(file, format=encoding)
    args = {"id": "shape:frame", "width": 220, "height": 205}

    async def relay(action, payload, fallback, _timeout):
        assert action == "export_artboard" and payload == args and not fallback
        result = {**args, "url": url, "format": "png", "status": "done"}
        if revision is not None:
            result["content_revision"] = revision
        return result

    monkeypatch.setattr(canvas, "_relay_run", relay)
    monkeypatch.setattr(canvas, "view_path", lambda address: file if address == url else None)
    handler = canvas.TOOLS["export_artboard"]["handler"]
    if error:
        with pytest.raises(ValueError, match=error):
            await handler(args)
    else:
        assert (await handler(args))["sha256"] == sha256(file.read_bytes()).hexdigest()


@pytest.mark.parametrize("changed", [False, True])
async def test_canvas_digest_binds_same_size_saved_png_to_rendered_bytes(tmp_path, monkeypatch, changed):
    url = "/api/view?filename=finished.png&subfolder=comfyart&type=input"
    path = tmp_path / "finished.png"
    image = Image.new("RGB", (220, 205), "#9299A2")
    image.save(path)
    rendered_digest = sha256(path.read_bytes()).hexdigest()
    if changed:
        image.putpixel((10, 10), (0, 0, 0))
        image.save(path)
    args = {"id": "shape:frame", "width": 220, "height": 205}

    async def relay(action, payload, fallback, _timeout):
        assert action == "export_artboard" and payload == args and not fallback
        return {**args, "url": url, "format": "png", "status": "done",
                "content_revision": "b" * 64, "sha256": rendered_digest}

    monkeypatch.setattr(canvas, "_relay_run", relay)
    monkeypatch.setattr(canvas, "view_path", lambda address: path if address == url else None)
    handler = canvas.TOOLS["export_artboard"]["handler"]
    if changed:
        with pytest.raises(ValueError, match="saved PNG bytes do not match"):
            await handler(args)
    else:
        assert (await handler(args))["sha256"] == rendered_digest


@pytest.mark.parametrize("fill_mode", ["solid", "linear-gradient", "required-gradient", "required-radial"])
async def test_mcp_export_saves_exact_png_and_keeps_editable_artboard(app_url, mock_ws, ws_forward, fill_mode):
    gradient = fill_mode != "solid"
    gradient_type = "radial" if fill_mode == "required-radial" else "linear"
    required_gradient = fill_mode.startswith("required-")
    if not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file():
        pytest.skip("needs built dist")
    write_settings(**{"enable-mcp": True})
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(executable_path=which("chromium"))
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            context = await browser.new_context(device_scale_factor=2)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            project_name = f"artboard-export-{fill_mode}"
            await page.goto(app_url + f"?project={project_name}&new=1")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.wait_for_function("() => Boolean(window.__caEditor)")
            project, _ = await _bind_open_project(page)

            async def call(name, arguments, error=None):
                reply = await page.request.post(urljoin(page.url, f"/api/comfyart/mcp?project={project}"), data={
                    "jsonrpc": "2.0", "id": name, "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                })
                assert reply.ok
                result = (await reply.json())["result"]
                [content] = result["content"]
                if error:
                    assert result["isError"] and error in content["text"]
                    return None
                assert not result["isError"], result
                return json.loads(content["text"])

            frame = (await call("create_frame", {"name": ".SONA / Receipt", "width": 220, "height": 205}))["id"]
            args = {"id": frame, "width": 220, "height": 205, "background": False}
            await call("export_artboard", args, error="non-empty artboard")
            shape_args = {"frame": frame, "kind": "rect", "x": 7, "y": 9, "width": 120, "height": 80,
                          "fill": "#1E3445"}
            stops = [{"offset": 0, "color": "#1E3445FF"}, {"offset": 1, "color": "#1E344500"}]
            if gradient:
                shape_args["gradient"] = {"type": gradient_type, "angle": 0, "stops": stops}
            shape_tool = "add_gradient_shape" if required_gradient else "add_shape"
            if required_gradient:
                del shape_args["fill"]
                await call(shape_tool, {**shape_args, "frame": "shape:nonexistent"}, error="destination must be a frame")
                scene = await call("get_canvas", {})
                assert {s["id"] for s in scene["shapes"]} == {frame}
            child = (await call(shape_tool, shape_args))["id"]
            text = (await call("add_text", {"frame": frame, "text": "Edit me", "x": 8, "y": 112,
                                             "font_size": 12, "font_weight": 400}))["id"]
            if required_gradient:
                await call(shape_tool, {**shape_args, "frame": text}, error="destination must be a frame")
                scene = await call("get_canvas", {})
                assert {s["id"] for s in scene["shapes"]} == {frame, child, text}
            await call("update_shapes", {"updates": [{"id": text, "font_size": 0}]}, error="finite positive number")
            await call("update_shapes", {"updates": [{"id": text, "font_weight": 1001}]}, error="integer from 1 to 1000")
            await call("update_shapes", {"updates": [{"id": text, "font_size": 24, "font_weight": 650}]})
            await call("style_text", {"id": child, "font_size": 25}, error="require an editable text shape")
            await call("style_text", {"id": text}, error="requires id and font_size")
            await call("style_text", {"id": text, "font_size": 26})
            scene = await call("get_canvas", {})
            editable = next(item for item in scene["shapes"] if item["id"] == text)
            assert (editable["font_size"], editable["font_weight"], editable["name"]) == (26, 650, "Edit me")
            await call("export_artboard", {**args, "height": 206}, error="must match the artboard at 1x")
            result = await call("export_artboard", args)
            assert (result["id"], result["width"], result["height"], result["format"]) == (frame, 220, 205, "png")
            media = await page.request.get(urljoin(page.url, result["url"]), max_redirects=0)
            assert media.ok
            data = await media.body()
            with Image.open(BytesIO(data)) as image:
                assert image.format == "PNG" and image.size == (220, 205)
                if gradient:
                    alpha = image.convert("RGBA").getchannel("A")
                    start, middle = (67, 97) if gradient_type == "radial" else (9, 67)
                    assert alpha.getpixel((start, 49)) >= 240
                    assert 80 < alpha.getpixel((middle, 49)) < 170
                    assert alpha.getpixel((124, 49)) <= 16
                    if gradient_type == "radial":
                        assert alpha.getpixel((9, 49)) <= 16
            assert result["sha256"] == sha256(data).hexdigest()
            assert re.fullmatch(r"[0-9a-f]{64}", result["content_revision"])
            revision_request = {"export_revisions_for": [frame]}
            expected_revision = {"width": 220, "height": 205, "content_revision": result["content_revision"]}
            live = await call("get_canvas", revision_request)
            assert live["export_revisions"] == {frame: expected_revision}
            assert live["shapes"] == [{"id": frame, "type": "frame", "width": 220, "height": 205}]
            for _ in range(40):
                project_data = await page.request.get(urljoin(page.url, f"/api/comfyart/projects/{project}"))
                if project_data.ok:
                    records = (await project_data.json())["document"]["store"]
                    if records.get(frame, {}).get("meta", {}).get("exported", {}).get("url") == result["url"]:
                        break
                await sleep(0.1)
            assert records[child]["parentId"] == frame
            props = records[child]["props"]
            if gradient:
                assert (props["fillType"], props["angle"], props["stops"]) == (gradient_type, 0, stops)
            else:
                assert (props["fillType"], props["fill"]) == ("solid", "#1E3445")
            assert records[frame]["meta"]["exported"]["url"] == result["url"]
            assert records[frame]["meta"]["exported"]["sha256"] == result["sha256"]
            assert (records[text]["props"]["text"], records[text]["props"]["size"], records[text]["props"]["weight"]) == (
                "Edit me", 26, 650,
            )
            ws_forward.clear()
            mcp_commands._pages.clear()
            await page.goto(app_url + f"?project={project}")
            await page.wait_for_function("id => Boolean(window.__caEditor?.getShape(id))", arg=child)
            reopened = await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id))", [frame, child, text])
            assert reopened == [records[frame], records[child], records[text]]
            await _bind_open_project(page)
            saved = await page.request.get(urljoin(page.url, result["url"]), max_redirects=0)
            assert saved.ok and sha256(await saved.body()).hexdigest() == result["sha256"]
            assert (await call("get_canvas", revision_request))["export_revisions"] == {frame: expected_revision}
            await call("update_shapes", {"updates": [{"id": text, "text": "Revision two"}]})
            modified = (await call("get_canvas", revision_request))["export_revisions"][frame]
            assert (modified["width"], modified["height"]) == (220, 205)
            assert modified["content_revision"] != result["content_revision"]
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()


async def test_shared_artboard_photo_export_does_not_depend_on_export_order(app_url, mock_ws, ws_forward):
    if not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file() or not which("chromium"):
        pytest.skip("needs built dist and Chromium")
    write_settings(**{"enable-mcp": True})
    pixels = BytesIO()
    Image.frombytes("L", (1024, 512), Random(4371).randbytes(1024 * 512)).convert("RGB").save(pixels, "PNG")

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=which("chromium"))
        try:
            context = await browser.new_context(device_scale_factor=1, service_workers="block")
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.goto(app_url + "?project=artboard-shared-photo-order&new=1")
            await page.wait_for_function("() => Boolean(window.__caEditor)")
            project, _ = await _bind_open_project(page)
            endpoint = urljoin(page.url, f"/api/comfyart/mcp?project={project}")

            async def tool(name, args):
                response = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": name, "method": "tools/call",
                    "params": {"name": name, "arguments": args},
                })
                assert response.ok
                reply = (await response.json())["result"]
                assert not reply["isError"], reply
                return json.loads(reply["content"][0]["text"])

            async def exported(frame, width, height):
                receipt = await tool("export_artboard", {"id": frame, "width": width, "height": height})
                response = await page.request.get(urljoin(page.url, receipt["url"]), max_redirects=0)
                assert response.ok
                png = await response.body()
                assert sha256(png).hexdigest() == receipt["sha256"]
                with Image.open(BytesIO(png)) as output:
                    assert output.format == "PNG" and output.size == (width, height)
                return png

            await page.locator(".ca-dock input[type=file][accept*=image]").set_input_files({
                "name": "shared-order-photo.png", "mimeType": "image/png", "buffer": pixels.getvalue(),
            })
            source = await page.wait_for_function(r"""() => {
              const e = window.__caEditor
              return e.getCurrentPageShapes().find(s => s.type === 'image' &&
                /\/view[?]/.test(e.getAsset(s.props.assetId)?.props.src || ''))?.id
            }""")
            image_id = await source.json_value()
            desktop = (await tool("create_frame", {"name": "Large", "x": 1000, "y": 0,
                                                     "width": 680, "height": 360}))["id"]
            mobile = (await tool("create_frame", {"name": "Small", "x": 1800, "y": 0,
                                                    "width": 280, "height": 140}))["id"]
            large_image = (await tool("place_image", {"id": image_id, "frame": desktop, "x": 20, "y": 20,
                                                      "width": 640, "height": 320,
                                                      "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1}}))["id"]
            cropped = (await tool("place_image", {"id": image_id, "frame": mobile, "x": 20, "y": 20, "width": 240,
                                                   "height": 90, "crop": {"left": 0, "top": .125, "right": 1, "bottom": .875}}))["id"]
            assets = await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id).props.assetId)",
                                         [image_id, large_image, cropped])
            assert assets[0] and assets == [assets[0]] * 3
            large_first = await exported(desktop, 680, 360)
            small_second = await exported(mobile, 280, 140)
            for _ in range(40):
                saved = await page.request.get(urljoin(page.url, f"/api/comfyart/projects/{project}"))
                if saved.ok:
                    records = (await saved.json())["document"]["store"]
                    if records.get(mobile, {}).get("meta", {}).get("exported"):
                        break
                await sleep(.1)
            assert records[mobile]["meta"]["exported"] and cropped in records
            ws_forward.clear()
            mcp_commands._pages.clear()
            await page.goto(app_url + f"?project={project}")
            await page.wait_for_function("id => Boolean(window.__caEditor?.getShape(id))", arg=cropped)
            await _bind_open_project(page)
            small_first = await exported(mobile, 280, 140)
            large_second = await exported(desktop, 680, 360)
            assert small_first == small_second
            assert large_first == large_second
            with Image.open(BytesIO(small_first)) as output:
                photo = output.convert("RGBA").crop((24, 24, 256, 106))
                assert photo.getchannel("A").getextrema() == (255, 255)
                darkest, lightest = photo.convert("L").getextrema()
                assert lightest - darkest > 30
        finally:
            await browser.close()
