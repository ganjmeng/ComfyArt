"""Verify a public MCP artboard export against the PNG persisted by the editor."""

from asyncio import sleep
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from shutil import which
from urllib.parse import urljoin

from PIL import Image
import pytest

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
        result["sha256"] = sha256(file.read_bytes()).hexdigest()
        return result

    monkeypatch.setattr(canvas, "_relay_run", relay)
    monkeypatch.setattr(canvas, "view_path", lambda address: file if address == url else None)
    handler = canvas.TOOLS["export_artboard"]["handler"]
    if error:
        with pytest.raises(ValueError, match=error):
            await handler(args)
    else:
        assert (await handler(args))["sha256"] == sha256(file.read_bytes()).hexdigest()
        rendered = file.read_bytes()
        Image.new("RGB", size, "#ABCDEF").save(file, format="PNG")
        async def stale(*args):
            result = await relay(*args)
            return {**result, "sha256": sha256(rendered).hexdigest()}
        monkeypatch.setattr(canvas, "_relay_run", stale)
        with pytest.raises(ValueError, match="saved PNG bytes"):
            await handler(args)


async def test_mcp_export_saves_exact_png_and_keeps_editable_artboard(app_url, mock_ws, ws_forward):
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
            await page.goto(app_url + "?project=artboard-export-png&new=1")
            await page.locator(".lm-loader").wait_for(state="hidden")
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

            await call("add_shape", {"kind": "rect", "x": -4000, "y": 0, "width": 120, "height": 80})
            frame = (await call("create_frame", {"x": 4000, "y": 0, "name": ".SONA / Receipt", "width": 220, "height": 205}))["id"]
            args = {"id": frame, "width": 220, "height": 205, "background": False}
            tile = {"x": 170, "y": 20, "width": 25, "height": 25}
            batch = {"kind": "rect", "frame": frame, "fill": "#224466"}
            await call("add_shape", {**batch, "items": [tile, {**tile, "height": 0}]}, error="items[1]")
            await call("export_artboard", args, error="non-empty artboard")
            tiles = (await call("add_shape", {**batch, "items": [tile, {**tile, "x": 180, "fill": "#FF9900"}]}))["shapes"]
            assert len(set(tiles)) == 2
            child = (await call("add_shape", {
                "frame": frame, "kind": "rect", "x": 7, "y": 9, "width": 120, "height": 80, "fill": "#1E3445",
            }))["id"]
            stops = [{"offset": 0, "color": "#123F"}, {"offset": 1, "color": "#11223300"}]
            fade = {"frame": frame, "kind": "rect", "x": 7, "y": 175, "width": 120, "height": 20,
                    "gradient": {"type": "linear", "angle": 0, "stops": stops}}
            for target in (child, "shape:missing"):
                await call("add_gradient_shape", {**fade, "frame": target}, error="destination must be a frame")
            overlay = (await call("add_gradient_shape", fade))["id"]
            label = (await call("add_text", {
                "frame": frame, "x": 10, "y": 100, "width": 180, "font_size": 20, "line_height": 1.0,
                "letter_spacing": -0.5, "text": "Title",
            }))["id"]
            page_shape_ids = "() => window.__caEditor.getCurrentPageShapes().map(shape => shape.id)"
            before_arrow = set(await page.evaluate(page_shape_ids))
            arrow = (await call("add_shape", {
                "kind": "arrow", "frame": frame, "x": 145, "y": 78, "end_x": 205, "end_y": 78,
                "bend": -12, "stroke": "#C52468", "stroke_width": 5,
            }))["id"]
            assert set(await page.evaluate(page_shape_ids)) == before_arrow | {arrow}
            path = await page.evaluate("id => window.__caEditor.getShape(id)", arrow)
            assert (path["parentId"], path["type"], path["props"]["kind"]) == (frame, "ca-shape", "path")

            async def measured_height(previous, spacing=None):
                await page.wait_for_function("([id,h]) => window.__caEditor.getShape(id).props.h > h",
                                             arg=[label, previous], timeout=3000)
                shapes = (await call("get_canvas", {}))["shapes"]
                layer = next(s for s in shapes if s["id"] == label)
                if spacing is not None:
                    assert layer["letter_spacing"] == spacing
                return layer["height"]

            single = await measured_height(1, -0.5)
            await call("update_shapes", {"updates": [{"id": label, "text": "Title\nCaption"}]})
            double = await measured_height(single)
            assert 19 <= double - single <= 21
            await call("update_shapes", {"updates": [{"id": label, "line_height": 1.25}]})
            spaced = await measured_height(double, -0.5)
            assert 49 <= spaced <= 51
            await call("update_shapes", {"updates": [{"id": label, "letter_spacing": 22}]})
            assert await measured_height(spaced, 22) > spaced
            await call("update_shapes", {"updates": [{"id": label, "letter_spacing": 0}]})
            assert await measured_height(double, 0) == spaced
            await call("style_text", {"id": label, "font_size": 24, "letter_spacing": -21}, error="letter_spacing")
            await call("update_shapes", {"updates": [{"id": label, "line_height": 0.4}]}, error="line_height")
            await call("style_text", {"id": label}, error="requires id and at least one text style")
            await call("style_text", {"id": label, "font": " , "}, error="font must")
            await call("style_text", {"id": label, "font": "serif"})
            assert (await call("get_canvas", {"ids": [label]}))["shapes"][0]["font"] == "serif"
            await call("style_text", {"id": label, "font_size": 0}, error="finite positive")
            for invalid, hint in [({"font": "mono"}, "require an editable text shape"),
                                  ({"font_weight": 700}, "require an editable text shape"),
                                  ({"line_height": 1}, "require an editable text shape"),
                                  ({"letter_spacing": 1}, "require an editable text shape"),
                                  ({"text": "Wrong layer"}, "get_canvas")]:
                await call("update_shapes", {"updates": [{"id": label, "text": "Unexpected"},
                                                          {"id": child, **invalid}]}, error=hint)
            await call("style_text", {"id": label, "font_size": 24, "font_weight": 650,
                                      "line_height": 1.5, "letter_spacing": 1.5})
            await call("update_shapes", {"updates": [{"id": label, "font": " sans-serif "}]})
            styled = await measured_height(spaced)
            scene = await call("get_canvas", {})
            layers = {s["id"]: s for s in scene["shapes"]}
            assert [layers[key]["kind"] for key in (child, *tiles, arrow)] == ["rect", "rect", "rect", "path"]
            wanted = [s for s in scene["shapes"] if s["id"] in (child, label, arrow)]
            subset = await call("get_canvas", {"ids": [arrow, label, child, "shape:missing"], "offset": 1})
            assert subset["shapes"] == wanted[1:]
            assert not (await call("get_canvas", {"ids": []}))["shapes"]
            text = layers[label]
            assert text["font"] == "sans-serif"
            assert 71 <= styled <= 73 and text["line_height"] == 1.5 and text["letter_spacing"] == 1.5
            assert (text["font_size"], text["font_weight"], text["name"]) == (24, 650, "Title\nCaption")

            async def centered():
                return await page.evaluate("""id => {
                  const e = window.__caEditor
                  const v = e.getViewportPageBounds(), b = e.getShapePageBounds(id)
                  return v.contains(b) && Math.abs(v.center.x-b.center.x)<2 && Math.abs(v.center.y-b.center.y)<2
                }""", frame)

            await call("export_artboard", {**args, "height": 206}, error="must match the artboard at 1x")
            assert not await centered()
            result = await call("export_artboard", args)
            assert await centered()
            assert await measured_height(double, 1.5) == styled
            assert (result["id"], result["width"], result["height"], result["format"]) == (frame, 220, 205, "png")
            media = await page.request.get(urljoin(page.url, result["url"]), max_redirects=0)
            assert media.ok
            data = await media.body()
            with Image.open(BytesIO(data)) as image:
                assert image.format == "PNG" and image.size == (220, 205)
                assert image.getpixel((175, 25))[:3] == (34, 68, 102)
                assert image.getpixel((190, 25))[:3] == (255, 153, 0)
                for region in ((165, 55, 185, 90), (198, 69, 211, 88)):
                    assert sum(n for n, rgb in image.crop(region).convert("RGB").getcolors(1000) if rgb == (197, 36, 104)) > 10
                alpha = image.getchannel("A")
                assert alpha.getpixel((9, 185)) >= 240 and alpha.getpixel((124, 185)) <= 16
                assert 80 < alpha.getpixel((67, 185)) < 170
            assert result["sha256"] == sha256(data).hexdigest()
            for _ in range(40):
                project_data = await page.request.get(urljoin(page.url, f"/api/comfyart/projects/{project}"))
                if project_data.ok:
                    records = (await project_data.json())["document"]["store"]
                    if records.get(frame, {}).get("meta", {}).get("exported", {}).get("url") == result["url"]:
                        break
                await sleep(0.1)
            assert [records[t]["x"] for t in tiles] == [170, 180]
            assert records[child]["parentId"] == frame
            assert records[frame]["meta"]["exported"]["url"] == result["url"]
            await page.goto(app_url + f"?project={project}")
            await page.wait_for_function("id => Boolean(window.__caEditor?.getShape(id))", arg=child)
            ids = [frame, child, overlay, label, arrow]
            reopened = await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id))", ids)
            assert reopened == [records[id] for id in ids]
            await page.evaluate("id => void window.__caEditor.setEditingShape(id)", arrow)
            await page.locator(".ca-pathedit__node").first.wait_for(state="visible")
            await page.locator(".ca-pathedit__handle").first.wait_for(state="visible")
            await page.evaluate("() => void window.__caEditor.setEditingShape(null)")
            props = records[overlay]["props"]
            assert (props["fillType"], props["angle"], props["stops"]) == ("linear", 0, stops)
            assert await centered()
            assert await measured_height(double, 1.5) == styled
            query = {"export_revisions_for": [frame]}
            live = (await call("get_canvas", query))["export_revisions"][frame]
            assert live["content_revision"] == result["content_revision"]
            await call("add_text", {"frame": frame, "text": "Revised title", "x": 10, "y": 10})
            revised = (await call("get_canvas", query))["export_revisions"][frame]
            assert revised["content_revision"] != live["content_revision"]
            updated = await call("export_artboard", args)
            assert updated["url"] != result["url"]
            assert updated["content_revision"] == revised["content_revision"]
            assert await (await page.request.get(urljoin(page.url, result["url"]))).body() == data
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()


async def test_editor_svg_exports_ellipses_with_distinct_gradient_and_clip_ids(app_url, mock_ws):
    if not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file():
        pytest.skip("needs built dist")
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(executable_path=which("chromium"))
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            page = await browser.new_page()
            await page.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await page.goto(app_url + "?project=native-ellipse-svg&new=1")
            await page.wait_for_function("() => Boolean(window.__caEditor)")
            result = await page.evaluate("""async () => {
                const editor = window.__caEditor
                const ids = ['shape:oval-a', 'shape:ovala']
                const colors = [['#ff0000', '#550000'], ['#0000ff', '#000055']]
                editor.createShapes(ids.map((id, index) => ({
                    id, type: 'ca-shape', x: index * 100, y: 0,
                    props: {
                        kind: 'ellipse', w: 80, h: 60, fillType: 'linear', angle: 0,
                        stops: colors[index].map((color, offset) => ({ color, offset })),
                        stroke: '#00ff00', strokeWidth: 6, strokeAlign: 'inside',
                    },
                })))
                const { svg } = await editor.getSvgString(ids, { padding: 0, background: false })
                const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
                const references = (attribute, tag) => {
                    const elements = [...doc.querySelectorAll(`[${attribute}^="url(#"]`)]
                    const ids = elements.map(element => element.getAttribute(attribute).slice(5, -1))
                    return [...new Set(ids)].map(id =>
                        [...doc.getElementsByTagName(tag)].filter(element => element.id === id).length)
                }
                const bitmap = new Image()
                bitmap.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg)
                await bitmap.decode()
                const canvas = document.createElement('canvas')
                canvas.width = bitmap.width
                canvas.height = bitmap.height
                const ctx = canvas.getContext('2d')
                ctx.drawImage(bitmap, 0, 0)
                const pixel = (x, y) => [...ctx.getImageData(x, y, 1, 1).data]
                return {
                    foreignObject: Boolean(doc.querySelector('foreignObject')),
                    gradients: references('fill', 'linearGradient'),
                    clips: references('clip-path', 'clipPath'),
                    left: [pixel(20, 30), pixel(60, 30)],
                    right: [pixel(120, 30), pixel(160, 30)],
                    strokes: [pixel(3, 30), pixel(103, 30)],
                    gap: pixel(83, 30),
                }
            }""")
            assert not result["foreignObject"]
            assert result["gradients"] == result["clips"] == [1, 1]
            (left_light, left_dark), (right_light, right_dark) = result["left"], result["right"]
            assert left_light[0] > left_dark[0] > 85 and left_light[1:] == left_dark[1:] == [0, 0, 255]
            assert right_light[2] > right_dark[2] > 85 and right_light[:2] == right_dark[:2] == [0, 0]
            assert right_light[3] == right_dark[3] == 255
            assert result["strokes"] == [[0, 255, 0, 255]] * 2
            assert result["gap"][3] == 0
        finally:
            await browser.close()


async def test_editor_svg_exports_scaled_doodle_and_single_point(app_url, mock_ws):
    if not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file():
        pytest.skip("needs built dist")
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(executable_path=which("chromium"))
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            page = await browser.new_page()
            await page.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await page.goto(app_url + "?project=native-doodle-svg&new=1")
            await page.wait_for_function("() => Boolean(window.__caEditor)")
            result = await page.evaluate("""async () => {
                const editor = window.__caEditor
                editor.setCamera({ x: 0, y: 0, z: 1 })
                const ids = ['shape:svg-doodle-curve', 'shape:svg-doodle-dot']
                editor.createShapes([
                    { id: ids[0], type: 'doodle', x: 20, y: 40, props: {
                        w: 96, h: 30, nw: 48, nh: 60,
                        points: '0,0 23,60 48,36', color: '#2468ac', size: 5,
                    } },
                    { id: ids[1], type: 'doodle', x: 145, y: 64, props: {
                        w: 1, h: 1, nw: 1, nh: 1,
                        points: '0,0', color: '#df572a', size: 9,
                    } },
                ])
                const { svg } = await editor.getSvgString(ids, { padding: 16, background: false })
                const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
                if (doc.querySelector('foreignObject')) return null
                const root = document.importNode(doc.documentElement, true)
                document.body.append(root)
                try {
                    return [...root.querySelectorAll('path')].map(path => {
                        const style = getComputedStyle(path)
                        const length = path.getTotalLength()
                        const matrix = root.getCTM().inverse().multiply(path.getCTM())
                        const at = t => path.getPointAtLength(length * t).matrixTransform(matrix)
                        return { color: style.stroke, cap: style.strokeLinecap, length,
                            dx: at(1).x - at(0).x, dy: at(1).y - at(0).y, rise: at(0.5).y - at(0).y }
                    })
                } finally {
                    root.remove()
                }
            }""")
            dot = page.locator('[data-shape-id="shape:svg-doodle-dot"] svg path')
            offset = await dot.evaluate("""path => {
                const start = path.getPointAtLength(0).matrixTransform(path.getScreenCTM())
                return start.y - window.__caEditor.pageToScreen({ x: 145, y: 64 }).y
            }""")
            assert abs(offset) < 0.5
        finally:
            await browser.close()
    assert result is not None, "Doodles must render without HTML support"
    assert len(result) == 2
    paths = {path["color"]: path for path in result}
    curve, dot = paths["rgb(36, 104, 172)"], paths["rgb(223, 87, 42)"]
    assert (curve["dx"], curve["dy"]) == pytest.approx((96, 18))
    assert curve["rise"] > 14
    assert curve["cap"] == dot["cap"] == "round"
    assert dot["length"] > 0


async def test_editor_svg_distinguishes_unicode_qr_payloads(app_url, mock_ws):
    if not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file():
        pytest.skip("needs built dist")

    # U+4E2D truncates to 0x2D under the encoder's old low-byte conversion.
    urls = ["https://example.invalid/中", "https://example.invalid/-", "https://example.invalid/%E4%B8%AD"]
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(executable_path=which("chromium"))
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            page = await browser.new_page()
            await page.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await page.goto(app_url + "?project=native-qr-unicode-svg&new=1")
            await page.wait_for_function("() => Boolean(window.__caEditor)")
            result = await page.evaluate("""async urls => {
                const editor = window.__caEditor
                const ids = urls.map((_, index) => `shape:qr-unicode-${index}`)
                editor.createShapes(urls.map((url, index) => ({
                    id: ids[index], type: 'ca-qr', x: index * 250, y: 0,
                    props: { w: 240, h: 240, url, color: '#123456' },
                })))
                const paths = []
                for (const id of ids) {
                    const { svg } = await editor.getSvgString([id], { padding: 0, background: false })
                    const doc = new DOMParser().parseFromString(svg, 'image/svg+xml')
                    paths.push(doc.querySelector('path[fill="#123456"]')?.getAttribute('d'))
                }
                const update = url => editor.updateShape({ id: ids[0], type: 'ca-qr', props: { url } })
                update('中'.repeat(778))  // 2334 bytes exceeds QR version 40-M.
                let rejected = false
                try { await editor.getSvgString([ids[0]]) } catch { rejected = true }
                update(urls[0])
                return { paths, rejected }
            }""", urls)
            assert result['rejected']
            paths = result['paths']
        finally:
            await browser.close()

    assert all(paths), "All QR codes must export nonempty SVG paths"
    assert paths[0] != paths[1]
    assert paths[0] == paths[2]
