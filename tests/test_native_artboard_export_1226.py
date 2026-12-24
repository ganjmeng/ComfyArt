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
        # A legacy editor can save a valid PNG while ignoring new requirements.
        args["absent_text"] = ["retired address"]
        with pytest.raises(ValueError, match="Removal check unavailable"):
            await handler(args)
        del args["absent_text"]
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

            before = (await call("get_canvas", {}))["shapes"]
            await call("add_text", {}, error="text")
            await call("create_frame", {}, error="width")
            await call("add_text", {"text": "Title", "frame": "shape:missing"}, error="editable shape")
            await call("create_frame", {"width": 100, "height": 100, "children": ["shape:missing"]}, error="editable shape")
            assert (await call("get_canvas", {}))["shapes"] == before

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
                "frame": frame, "x": 10, "y": 100, "font_size": 20, "line_height": 1.0,
                "letter_spacing": -0.5, "text": "Title", "text_stroke": "#123ABC",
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

            # An overview is not safe replacement copy. Read the exact layer across JSON pages.
            copy = "A" * 199 + "🌿\n" + '"\\' * 1050 + "  末行  "
            await call("update_shapes", {"updates": [{"id": label, "text": copy}]})
            target = {"ids": [label]}
            preview = (await call("get_canvas", target))["shapes"][0]
            assert preview["auto_size"] and preview["align"] == "left"
            assert preview["name"] == "A" * 199 and preview["text_truncated"] and "text" not in preview
            chunks = []
            cursor = 0
            while cursor is not None:
                part, = (await call("get_canvas", {**target, "text_offset": cursor}))["shapes"]
                assert part["id"] == label and part["text_offset"] == cursor
                chunks.append(part["text"])
                cursor = part.get("next_text_offset")
                assert cursor is None or cursor > part["text_offset"]
            assert len(chunks) > 1 and "".join(chunks) == copy
            await call("get_canvas", {"ids": [child], "text_offset": 0}, error="editable text")
            # The matching phrase is beyond the preview boundary, inside a longer text layer.
            search = {"ids": [frame], "find_text": "末行"}
            assert (await call("get_canvas", search))["text_hits"] == [{"frame": frame, "ids": [label]}]
            await call("get_canvas", {**search, "ids": [child]}, error="Expected frames")
            # Both names hide the differing character, which shares the first UTF-16 unit.
            prefix = "A" * 205
            proof = (await call("add_text", {"x": -3000, "y": 0, "text": prefix + "🌿"}))["id"]
            compare = {"compare_text_to": proof, "ids": [label]}
            await call("update_shapes", {"updates": [{"id": label, "text": prefix + "🌱"}]})
            layer, = (await call("get_canvas", compare))["shapes"]
            assert not layer["text_matches"] and layer["first_difference"] == len(prefix)
            await call("get_canvas", {**compare, "ids": [child]}, error="editable text")
            await call("get_canvas", {**compare, "ids": [proof]}, error="distinct")
            await call("update_shapes", {"updates": [{"id": proof, "text": "Title"}, {"id": label, "text": "Title"}]})
            # A width revision can repeat the original copy without flattening inline marks.
            rich = {"type": "doc", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "Title", "marks": [{"type": "italic"}]},
            ]}]}
            await page.evaluate("""([id, rich]) => {
              window.__caEditor.updateShape({id, type: 'ca-text', props: {rich}})
            }""", [label, rich])
            assert (await call("get_canvas", compare))["shapes"][0]["text_matches"]
            assert (await call("get_canvas", search))["text_hits"] == [{"frame": frame, "ids": []}]
            # Rich text counts. An identical layer outside the frame does not.
            hits = await call("get_canvas", {**search, "find_text": "Tit"})
            assert hits["text_hits"] == [{"frame": frame, "ids": [label]}]
            await call("delete_shapes", {"ids": [proof]})
            await call("update_shapes", {"updates": [{"id": label, "width": 0}]}, error="finite positive")
            await call("update_shapes", {"updates": [{"id": label, "width": 180, "align": "right", "text": "Title"}]})
            single = await measured_height(1, -0.5)
            read_props = "id => window.__caEditor.getShape(id).props"
            resized = await page.evaluate(read_props, label)
            assert resized["align"] == "right"
            assert not resized["autoSize"] and resized["w"] == 180 and resized["rich"] == rich
            # Query the label alone. The frame is far from the page origin.
            await call("update_shapes", {"updates": [{"id": label, "x": 4180, "width": 60}]})
            bounds = (await call("get_canvas", {"ids": [label]}))["shapes"][0]
            assert bounds["text_box_overflow"] == {"right": 20}
            await call("update_shapes", {"updates": [{"id": label, "x": 4010, "width": 180}]})
            assert "text_box_overflow" not in (await call("get_canvas", {"ids": [label]}))["shapes"][0]

            await call("update_shapes", {"updates": [{"id": label, "text": "Title\nCaption"}]})
            assert (await page.evaluate(read_props, label))["rich"] is None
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
            await call("style_text", {"id": label, "align": "justify"}, error="align")
            initial = (await call("get_canvas", {"ids": [label]}))["shapes"][0]
            assert initial["text_stroke"] == "#123ABC"
            await call("style_text", {"id": label, "font": "serif", "text_stroke": "#ABC123", "align": "center"})
            restyled = (await call("get_canvas", {"ids": [label]}))["shapes"][0]
            assert restyled["align"] == "center" and not restyled["auto_size"]
            assert restyled["font"] == "serif"
            assert restyled["text_stroke"] == "#ABC123"
            await call("style_text", {"id": label, "font_size": 0}, error="finite positive")
            for invalid, hint in [({"font": "mono"}, "require an editable text shape"),
                                  ({"font_weight": 700}, "require an editable text shape"),
                                  ({"line_height": 1}, "require an editable text shape"),
                                  ({"letter_spacing": 1}, "require an editable text shape"),
                                  ({"align": "right"}, "get_canvas"),
                                  ({"text_stroke": "#456DEF"}, "require an editable text shape"),
                                  ({"text": "Wrong layer"}, "get_canvas")]:
                await call("update_shapes", {"updates": [{"id": label, "text": "Unexpected", "text_stroke": "#FFFFFF"},
                                                          {"id": child, **invalid}]}, error=hint)
            assert (await call("get_canvas", {"ids": [label]}))["shapes"][0]["text_stroke"] == "#ABC123"
            await call("style_text", {"id": label, "font_size": 24, "font_weight": 650,
                                      "line_height": 1.5, "letter_spacing": 1.5})
            await call("update_shapes", {"updates": [{"id": label, "font": " sans-serif ", "text_stroke": "", "align": "left"}]})
            styled = await measured_height(spaced)
            scene = await call("get_canvas", {})
            layers = {s["id"]: s for s in scene["shapes"]}
            assert [layers[key]["kind"] for key in (child, *tiles, arrow)] == ["rect", "rect", "rect", "path"]
            wanted = [s for s in scene["shapes"] if s["id"] in (child, label, arrow)]
            subset = await call("get_canvas", {"ids": [arrow, label, child, "shape:missing"], "offset": 1})
            assert subset["shapes"] == wanted[1:]
            assert not (await call("get_canvas", {"ids": []}))["shapes"]
            text = layers[label]
            assert text["font"] == "sans-serif" and text["align"] == "left"
            assert text["text_stroke"] == ""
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
            # The upload service reuses the path for identical names and bytes.
            copies = []
            for x in (1200, 1600):
                board = await call("create_frame", {"name": "Badge", "x": x, "y": 0, "width": 180, "height": 120})
                await call("add_shape", {"kind": "rect", "frame": board["id"], "x": 0, "y": 0,
                                         "width": 180, "height": 120, "fill": "#214962"})
                copies.append(await call("export_artboard", {"id": board["id"], "width": 180, "height": 120}))
            assert copies[0]["sha256"] == copies[1]["sha256"]
            assert copies[0]["url"] != copies[1]["url"]
            repeated = await call("export_artboard", {"id": board["id"], "width": 180, "height": 120})
            assert repeated["url"] == copies[1]["url"]
            # A distant swatch must not shrink the finished set. Once a board
            # changes, reopen the full workspace instead of framing old exports.
            deliveries = [updated, *copies]
            for edited in (False, True):
                if edited:
                    change = await call("add_text", {"frame": copies[0]["id"], "text": "New", "x": 10, "y": 10})
                for _ in range(40):
                    saved = await page.request.get(urljoin(page.url, f"/api/comfyart/projects/{project}"))
                    records = (await saved.json())["document"]["store"]
                    if edited and change["id"] in records:
                        break
                    if not edited and all(records.get(p["id"], {}).get("meta", {}).get("exported", {}).get("url")
                                          == p["url"] for p in deliveries):
                        break
                    await sleep(0.1)
                else:
                    pytest.fail("artboard edits did not persist")
                await page.goto(app_url + f"?project={project}")
                await page.wait_for_function("id => !!window.__caEditor?.getShape(id)", arg=board["id"])
                assert await page.evaluate("""([ids, edited]) => {
                  const e = window.__caEditor, view = e.getViewportPageBounds()
                  const bounds = ids.map(id => e.getShapePageBounds(id))
                  const center = edited ? e.getCurrentPageBounds().center.x
                    : (Math.min(...bounds.map(b => b.minX)) + Math.max(...bounds.map(b => b.maxX))) / 2
                  return bounds.every(b => view.contains(b)) && Math.abs(view.center.x - center) < 2
                }""", [[p["id"] for p in deliveries], edited])
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
