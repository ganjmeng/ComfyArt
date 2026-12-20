"""MCP image edits, including crops, edge keys, and perspective, create editable placements without altering the source."""

import json
from base64 import b64decode
from io import BytesIO
from math import ceil
from struct import iter_unpack
import re
from asyncio import sleep
from pathlib import Path
from shutil import which
from urllib.parse import urljoin

import pytest
from PIL import Image

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import _png, app_url, mock_ws, pw  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


def _draw_source(draw):
    draw.rectangle((0, 0, 511, 511), fill="white")
    draw.rectangle((96, 96, 223, 255), fill=(80, 130, 200))
    draw.rectangle((190, 220, 196, 226), fill="white")
    draw.point((32, 32), fill=(230, 230, 230))
    draw.line((400, 400, 401, 400), fill=(230, 230, 230))
    draw.line((500, 500, 503, 500), fill=(230, 230, 230))  # outside the placement crop


SOURCE = _png(_draw_source)

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")


async def test_place_image_mcp_preserves_a_source_and_rejects_invalid_geometry(app_url, mock_ws, ws_forward):
    write_settings(**{"enable-mcp": True})
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(executable_path=which("chromium"))
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            context = await browser.new_context()
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.goto(app_url + "?project=place-image-911&new=1")
            await page.locator(".ca-composer__mode").wait_for()
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            project, _ = await _bind_open_project(page)
            async def call(name, arguments):
                reply = await page.request.post(urljoin(page.url, f"/api/comfyart/mcp?project={project}"), data={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                })
                assert reply.ok
                return (await reply.json())["result"]

            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files([
                {"name": "crop-source.png", "mimeType": "image/png", "buffer": SOURCE},
            ])
            await page.wait_for_function("""() => window.__caEditor.getCurrentPageShapes().some(
              image => image.type === 'image' && window.__caEditor.getAsset(image.props.assetId)?.props.src.includes('/view?'))""")
            await page.evaluate("""() => {
              const editor = window.__caEditor;
              const image = editor.getCurrentPageShapes().find(shape => shape.type === 'image');
              editor.updateShape({id: image.id, type: 'image', props: {w: 64, h: 64}});
            }""")
            original = await page.evaluate("""() => {
              const editor = window.__caEditor;
              const image = editor.getCurrentPageShapes().find(shape => shape.type === 'image');
              const asset = editor.getAsset(image.props.assetId);
              return { image, asset };
            }""")
            detail = {"ids": [original["image"]["id"]], "crop": {"x": 95, "y": 95, "width": 3, "height": 3}}
            overview = await call("view_canvas", {"ids": detail["ids"], "max_px": 32})
            info = json.loads(overview["content"][0]["text"])
            assert (info["id"], info["source_width"], info["source_height"]) == (detail["ids"][0], 512, 512)
            assert info["bounds"]["width"] == 64
            with Image.open(BytesIO(b64decode(overview["content"][1]["data"]))) as thumb:
                assert thumb.size == (info["width"], info["height"]) == (32, 32)
            preview = await call("view_canvas", detail)
            assert not preview["isError"]
            assert json.loads(preview["content"][0]["text"])["bounds"]["width"] == 3 / 8
            with Image.open(BytesIO(b64decode(preview["content"][1]["data"]))) as patch:
                assert patch.size == (3, 3)
                assert patch.convert("RGB").getpixel((1, 1)) == (80, 130, 200)
                assert patch.convert("RGB").getpixel((0, 0)) != (80, 130, 200)
            new_frame = await call("create_frame", {"name": "Crop proof", "width": 320, "height": 180})
            assert not new_frame["isError"]
            frame_id = json.loads(new_frame["content"][0]["text"])["id"]
            exact = {
                "id": original["image"]["id"], "frame": frame_id, "x": 0, "y": 0, "width": 160, "height": 180,
                "crop": {"left": 0.05, "top": 0, "right": 0.85, "bottom": 0.9},
            }
            for bad, error in [
                ({"crop": {"left": 0, "top": 0, "right": 0, "bottom": 0.9}}, "normalized bounds"),
                ({"x": 161}, "inside the frame"),
                ({"width": 200}, "aspect ratio"),
                ({"id": frame_id}, "source must be an image"),
                ({"frame": original["image"]["id"]}, "destination must be a frame"),
            ]:
                rejected = await call("place_image", {**exact, **bad})
                assert rejected["isError"] and error in rejected["content"][0]["text"]
            assert await page.evaluate("(id) => window.__caEditor.getSortedChildIdsForParent(id)", frame_id) == []

            placed = await call("place_image", exact)
            assert not placed["isError"]
            receipt = json.loads(placed["content"][0]["text"])
            new_id = receipt.pop("id")
            assert receipt == pytest.approx({
                "crop_width_px": 409.6, "crop_height_px": 460.8,
                "scale_x": 160 / 409.6, "scale_y": 180 / 460.8,
            })
            after = await page.evaluate("""([source, clone]) => {
              const editor = window.__caEditor;
              const image = editor.getShape(source);
              return {image, asset: editor.getAsset(image.props.assetId), clone: editor.getShape(clone)};
            }""", [original["image"]["id"], new_id])
            assert after["image"] == original["image"] and after["asset"] == original["asset"]
            clone = after["clone"]
            assert new_id != original["image"]["id"] and clone["parentId"] == frame_id
            assert clone["props"]["assetId"] == original["asset"]["id"]
            assert clone["props"]["crop"] == {"topLeft": {"x": 0.05, "y": 0}, "bottomRight": {"x": 0.85, "y": 0.9}}
            assert [clone["props"]["w"], clone["props"]["h"]] == [160, 180]

            trimmed = await call("view_canvas", {"ids": [new_id]})
            assert not trimmed["isError"] and "source_width" not in json.loads(trimmed["content"][0]["text"])
            hidden = await call("view_canvas", {**detail, "ids": [new_id]})
            assert hidden["isError"] and "uncropped" in hidden["content"][0]["text"]
            recrop = await call("place_image", {
                **exact, "id": new_id, "x": 160,
                "crop": {"left": 0.2, "top": 0.1, "right": 1, "bottom": 1},
            })
            assert not recrop["isError"]
            second = json.loads(recrop["content"][0]["text"])
            recrop_id = second.pop("id")
            assert second == pytest.approx(receipt)
            saved = False
            for _ in range(40):
                response = await page.request.get(urljoin(page.url, f"/api/comfyart/projects/{project}"))
                if response.ok and recrop_id in (await response.json())["document"]["store"]:
                    saved = True
                    break
                await sleep(0.1)
            assert saved
            await page.goto(app_url + f"?project={project}")
            await page.wait_for_function("id => Boolean(window.__caEditor?.getShape(id))", arg=recrop_id)
            final = await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id))",
                                        [original["image"]["id"], new_id, recrop_id])
            assert final[0] == original["image"] and final[1] == clone
            assert final[2]["parentId"] == frame_id and final[2]["x"] == 160
            assert final[2]["props"]["assetId"] == original["asset"]["id"]
            assert final[2]["props"]["crop"] == {"topLeft": {"x": 0.2, "y": 0.1}, "bottomRight": {"x": 1, "y": 1}}
            # The two crops share a source but occupy different pixels in the PSD.
            await page.evaluate("""([left, right]) => {
              const ed = window.__caEditor;
              ed.updateShape({id: right, type: 'image', props: {flipX: true}});
              ed.select(left, right);
              ed.zoomToSelection({animation: {duration: 0}});
            }""", [new_id, recrop_id])
            snapshot = await call("get_canvas", {"ids": [original["image"]["id"], new_id, recrop_id]})
            canvas = json.loads(snapshot["content"][0]["text"])
            assert "image_overlap" not in canvas
            layers = {s["id"]: s for s in canvas["shapes"]}
            assert "crop" not in layers[original["image"]["id"]]
            assert layers[new_id]["crop"] == exact["crop"] and "flip_x" not in layers[new_id]
            assert layers[recrop_id]["crop"] == {"left": 0, "top": 0.1, "right": 0.8, "bottom": 1}
            assert layers[recrop_id]["flip_x"] and "flip_y" not in layers[recrop_id]
            await page.locator('.ca-toolbar button[title="Download"], .ca-toolbar button[title="下载"]').click()
            async with page.expect_download() as pending:
                await page.get_by_role("button", name=re.compile("PSD")).click()
            psd = await (await pending.value).path()
            with Image.open(psd) as image:
                assert image.format == "PSD" and image.n_frames == 2
                w, h = image.size
                rgb = image.convert("RGB")
                for x in (0.23, 0.86):
                    assert rgb.getpixel((round(w * x), h // 3)) == (80, 130, 200)
            await page.evaluate("""id => window.__caEditor.updateShape({
              id, type: 'image', props: {flipX: false, flipY: true}
            }) && true""", recrop_id)
            mirror = await call("get_canvas", {"ids": [recrop_id]})
            vertical, = json.loads(mirror["content"][0]["text"])["shapes"]
            assert vertical["flip_y"] and "flip_x" not in vertical
            assert vertical["crop"] == {"left": 0.2, "top": 0, "right": 1, "bottom": 0.9}

            edge_key = {"color": "#ffffff", "tolerance": 15, "softness": 20}
            children = "(id) => window.__caEditor.getSortedChildIdsForParent(id)"
            before_key = await page.evaluate(children, frame_id)
            for invalid in ({"color": "white"}, {"tolerance": -1}, {"softness": 129}):
                rejected = await call("place_image", {**exact, "edge_key": {**edge_key, **invalid}})
                assert rejected["isError"]
            blank = await call("place_image", {**exact, "edge_key": edge_key, "width": 64, "height": 64,
                                               "crop": {"left": 0.75, "top": 0, "right": 1, "bottom": 0.25}})
            assert blank["isError"] and "transparent" in blank["content"][0]["text"]
            assert await page.evaluate(children, frame_id) == before_key

            keyed = await call("place_image", {**exact, "edge_key": edge_key})
            assert not keyed["isError"]
            keyed_receipt = json.loads(keyed["content"][0]["text"])
            keyed_id = keyed_receipt.pop("id")
            assert keyed_receipt.pop("cleared_pixels") == 512 * 512 - 128 * 160 - 7
            assert keyed_receipt.pop("softened_pixels") == 7
            hint = keyed_receipt.pop("edge_review_crop")
            assert hint == {"x": 80, "y": 20, "width": 160, "height": 160}
            edge = await call("view_canvas", {"ids": [frame_id], "crop": hint})
            assert not edge["isError"]
            with Image.open(BytesIO(b64decode(edge["content"][1]["data"]))) as patch:
                assert patch.size == (160, 160)
            assert keyed_receipt == pytest.approx(receipt)
            keyed_state = await page.evaluate("""([sourceId, keyedId]) => {
              const editor = window.__caEditor;
              const image = editor.getShape(sourceId);
              const keyed = editor.getShape(keyedId);
              return {image, asset: editor.getAsset(image.props.assetId),
                      keyed, keyedAsset: editor.getAsset(keyed.props.assetId)};
            }""", [original["image"]["id"], keyed_id])
            assert keyed_state["image"] == original["image"] and keyed_state["asset"] == original["asset"]
            for field in ("parentId", "x", "y"):
                assert keyed_state["keyed"][field] == clone[field]
            for field in ("w", "h", "crop"):
                assert keyed_state["keyed"]["props"][field] == clone["props"][field]
            keyed_src = keyed_state["keyedAsset"]["props"]["src"]
            assert keyed_state["keyedAsset"]["id"] != original["asset"]["id"]
            assert keyed_src != original["asset"]["props"]["src"]
            keyed_file = await page.request.get(urljoin(page.url, keyed_src))
            assert keyed_file.ok
            with Image.open(BytesIO(await keyed_file.body())) as png:
                assert png.format == "PNG" and png.mode == "RGBA" and png.size == (512, 512)
                assert png.getpixel((0, 0))[3] == 0
                assert 0 < png.getpixel((32, 32))[3] < 255
                assert png.getpixel((193, 223)) == (255, 255, 255, 255)
                assert png.getpixel((100, 100)) == (80, 130, 200, 255)

            perspective = {
                **exact, "x": 14, "y": 20, "width": 112, "height": 72,
                "crop": {"left": 112 / 512, "top": 112 / 512, "right": 208 / 512, "bottom": 240 / 512},
                "perspective": {"quad": [0.15, 0.12, 0.9, 0.05, 0.8, 0.9, 0.2, 0.75], "feather_px": 1},
            }
            before_projection = await page.evaluate(children, frame_id)
            for invalid in (
                {"edge_key": edge_key},
                {"perspective": {"quad": [0, 0, 1, 1, 1, 0, 0, 1], "feather_px": 1}},
            ):
                assert (await call("place_image", {**perspective, **invalid}))["isError"]
            assert await page.evaluate(children, frame_id) == before_projection

            projected = await call("place_image", perspective)
            assert not projected["isError"], projected["content"]
            projection = json.loads(projected["content"][0]["text"])
            assert "scale_x" not in projection and "scale_y" not in projection
            warped = await page.evaluate("""([sourceId, warpedId]) => {
              const editor = window.__caEditor;
              const image = editor.getShape(sourceId);
              const shape = editor.getShape(warpedId);
              return {image, asset: editor.getAsset(image.props.assetId), shape,
                      warpedAsset: editor.getAsset(shape.props.assetId)};
            }""", [original["image"]["id"], projection["id"]])
            assert warped["image"] == original["image"] and warped["asset"] == original["asset"]
            shape = warped["shape"]
            assert (shape["type"], shape["parentId"], shape["x"], shape["y"]) == ("image", frame_id, 14, 20)
            props = shape["props"]
            assert (props["w"], props["h"], props["crop"]) == (112, 72, None)
            assert props["assetId"] != original["asset"]["id"]
            projected_src = warped["warpedAsset"]["props"]["src"]
            assert "/view?" in projected_src
            projected_file = await page.request.get(urljoin(page.url, projected_src))
            assert projected_file.ok
            with Image.open(BytesIO(await projected_file.body())) as png:
                assert (png.format, png.mode, png.size) == ("PNG", "RGBA", (112, 72))
                assert png.getpixel((56, 36)) == (80, 130, 200, 255)
                # The white mark centered at (193.5, 223.5) projects to (77.53, 56.67).
                assert png.getpixel((77, 56)) == (255, 255, 255, 255)
                assert all(png.getpixel(corner)[3] == 0 for corner in ((0, 0), (111, 0), (111, 71), (0, 71)))
                histogram = png.getchannel("A").histogram()
                assert sum(histogram[1:255]) > 0
                assert projection["projected_pixels"] == sum(histogram[1:])

            cylinder = {"sweep_deg": 120, "bow": 0.2, "shade": 0.6}
            wrap = {"quad": [0, 0, 1, 0, 1, 1, 0, 1], "feather_px": 1, "cylinder": cylinder}
            before_wrap = await page.evaluate(children, frame_id)
            for invalid in (
                {"sweep_deg": 120, "bow": 0.2},
                {**cylinder, "sweep_deg": 181},
                {**cylinder, "bow": -0.26},
                {**cylinder, "shade": 1.01},
            ):
                rejected = await call("place_image", {**perspective, "perspective": {**wrap, "cylinder": invalid}})
                assert rejected["isError"]
            assert await page.evaluate(children, frame_id) == before_wrap

            wrapped = await call("place_image", {**perspective, "perspective": wrap})
            assert not wrapped["isError"], wrapped["content"]
            wrapped_id = json.loads(wrapped["content"][0]["text"])["id"]
            wrapped_src = await page.evaluate("""id => {
              const editor = window.__caEditor;
              return editor.getAsset(editor.getShape(id).props.assetId).props.src;
            }""", wrapped_id)
            wrapped_file = await page.request.get(urljoin(page.url, wrapped_src))
            assert wrapped_file.ok
            with Image.open(BytesIO(await wrapped_file.body())) as png:
                assert (png.mode, png.size) == ("RGBA", (112, 72))
                assert png.getpixel((56, 5))[3] == png.getpixel((5, 66))[3] == 0
                assert png.getpixel((5, 5))[3] == png.getpixel((56, 66))[3] == 255
                center, edge = (png.getpixel((x, 36)) for x in (56, 5))
                assert center == (80, 130, 200, 255)
                # Arc length, not linear x, maps this shaded point to the white source mark.
                assert png.getpixel((98, 57)) == (180, 180, 180, 255)
                assert edge[3] == 255 and all(e < c for e, c in zip(edge[:3], center[:3]))

            async def overlap(first, second):
                result = await call("get_canvas", {"image_overlap": [first, second]})
                assert not result["isError"]
                return json.loads(result["content"][0]["text"])["image_overlap"]

            shared = await overlap(keyed_id, new_id)
            assert (shared["frame"], shared["lower"], shared["upper"]) == (frame_id, new_id, keyed_id)
            assert 0 < shared["shared_pixels"] == shared["opaque_lower_pixels"] < 160 * 180
            assert "gap_px" not in shared
            bounds = shared["bounds"]
            assert bounds["x"] > 0 and bounds["y"] > 0
            assert bounds["x"] + bounds["width"] < 160 and bounds["y"] + bounds["height"] < 180

            solid = {
                **exact, "x": 144, "width": 16, "height": 16,
                "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1},
            }
            corner = await call("place_image", solid)
            assert not corner["isError"]
            corner_id = json.loads(corner["content"][0]["text"])["id"]
            clearance = await overlap(corner_id, keyed_id)
            expected = {
                "frame": frame_id, "lower": keyed_id, "upper": corner_id,
                "shared_pixels": 0, "opaque_lower_pixels": 0, "bounds": None,
            }
            assert {key: clearance[key] for key in expected} == expected

            nearby = await call("place_image", {**solid, "x": 124, "y": 20})
            assert not nearby["isError"]
            nearby_id = json.loads(nearby["content"][0]["text"])["id"]
            gap = await overlap(corner_id, nearby_id)
            assert gap["shared_pixels"] == 0
            assert gap["gap_px"] == 4  # Closest nonzero alpha pixels are (139, 20) and (144, 15).
            crop = gap["gap_crop"]
            assert 0 <= crop["x"] <= 139 < 144 < crop["x"] + crop["width"] <= 320
            assert 0 <= crop["y"] <= 15 < 20 < crop["y"] + crop["height"] <= 180
            assert not (await call("view_canvas", {"ids": [frame_id], "crop": crop}))["isError"]
            await page.evaluate("""id => {
              const editor = window.__caEditor;
              const shape = editor.getShape(id);
              editor.updateShape({id, type: 'image', x: shape.x + 4, y: shape.y - 4});
            }""", nearby_id)
            touching = await overlap(corner_id, nearby_id)
            assert touching["shared_pixels"] == touching["gap_px"] == 0
            position = {"id": nearby_id, "type": "image", "x": 140, "y": 12}
            update = "shape => window.__caEditor.updateShape(shape) && true"
            await page.evaluate(update, position)
            overlapping = await overlap(corner_id, nearby_id)
            assert overlapping["upper"] == nearby_id and overlapping["shared_pixels"] == 48
            suggestions = overlapping["separate_upper"]
            assert {(move["dx"], move["dy"]) for move in suggestions} == {(-12, 0), (20, 0), (0, 4)}
            move = suggestions[0]
            assert (move["dx"], move["dy"]) == (0, 4)
            moved = await call("update_shapes", {"updates": [{
                "id": nearby_id, "x": move["x"], "y": move["y"],
            }]})
            assert not moved["isError"]
            assert (await overlap(corner_id, nearby_id))["shared_pixels"] == 0
            await page.evaluate(update, {**position, "isLocked": True})
            locked = await overlap(corner_id, nearby_id)
            assert locked["shared_pixels"] == 48 and "separate_upper" not in locked
            await page.evaluate(update, {"id": nearby_id, "type": "image", "isLocked": False})
            await page.evaluate("id => { window.__caEditor.deleteShapes([id]) }", nearby_id)
            # Suppressing a layer must not be reported as successful clearance.
            await page.evaluate("id => { window.__caEditor.updateShape({id, type:'image', opacity:0}) }", corner_id)
            hidden = await call("get_canvas", {"image_overlap": [corner_id, keyed_id]})
            assert hidden["isError"]
            for invalid in ([keyed_id, keyed_id], [keyed_id, original["image"]["id"]]):
                rejected = await call("get_canvas", {"image_overlap": invalid})
                assert rejected["isError"]
            # Rings use full source pixels, independent of frame scale and normalized crop.
            outer = [[95, 95], [224, 95], [224, 256], [95, 256]]
            hole = [[190, 220], [197, 220], [197, 227], [190, 227]]
            before = await page.evaluate(children, frame_id)
            for bad in ([], [outer[:2]], [outer, outer], [outer + [[513, 9]]], [[[1, 1], [2, 2], [3, 3]]]):
                assert (await call("place_image", {**exact, "clip_polygons": bad}))["isError"]
            clipped = {**exact, "clip_polygons": [outer, hole, [[300, 20], [320, 20], [300, 40]]]}
            assert (await call("place_image", {**clipped, "edge_key": edge_key}))["isError"]
            assert await page.evaluate(children, frame_id) == before
            placed = await call("place_image", clipped)
            assert not placed["isError"]
            sid = json.loads(placed["content"][0]["text"])["id"]
            url = await page.evaluate("""id => {
              const e = window.__caEditor
              return e.getAsset(e.getShape(id).props.assetId).props.src
            }""", sid)
            with Image.open(BytesIO(await (await page.request.get(urljoin(page.url, url))).body())) as png:
                assert png.size == (512, 512) and png.mode == "RGBA"
                assert png.getpixel((100, 100)) == (80, 130, 200, 255)
                assert png.getpixel((193, 223))[3] == png.getpixel((0, 0))[3] == 0
                assert png.getpixel((302, 22))[3] == 255

            adjust = {"contrast": 100}
            adjusted = {**exact, "id": keyed_id, "x": 160, "adjust": adjust}
            before = await page.evaluate(children, frame_id)
            for invalid in (
                {"adjust": {}}, {"adjust": {"contrast": True}}, {"adjust": {"contrast": 1.5}},
                {"adjust": {"contrast": 101}}, {"adjust": {"unknown": 0}},
                {"edge_key": edge_key}, {"clip_polygons": [outer]},
            ):
                assert (await call("place_image", {**adjusted, **invalid}))["isError"]
            assert await page.evaluate(children, frame_id) == before
            placed = await call("place_image", adjusted)
            assert not placed["isError"]
            result = json.loads(placed["content"][0]["text"])
            adjusted_id = result.pop("id")
            assert result.pop("adjust") == adjust
            tone = result.pop("tone_review")
            assert result == pytest.approx(receipt)
            edited = await page.evaluate("""([sourceId, editedId]) => {
              const editor = window.__caEditor;
              const source = editor.getShape(sourceId);
              const edited = editor.getShape(editedId);
              return {source, edited, asset: editor.getAsset(edited.props.assetId)};
            }""", [keyed_id, adjusted_id])
            assert edited["source"] == keyed_state["keyed"]
            assert edited["edited"]["parentId"] == frame_id
            assert edited["edited"]["x"] == 160
            assert edited["edited"]["props"]["crop"] == clone["props"]["crop"]
            adjusted_src = edited["asset"]["props"]["src"]
            assert edited["asset"]["id"] != keyed_state["keyedAsset"]["id"] and adjusted_src != keyed_src
            adjusted_file = await page.request.get(urljoin(page.url, adjusted_src))
            unchanged = await page.request.get(urljoin(page.url, keyed_src))
            assert adjusted_file.ok and unchanged.ok
            keyed_bytes = await keyed_file.body()
            assert await unchanged.body() == keyed_bytes
            with Image.open(BytesIO(keyed_bytes)) as before_png, Image.open(BytesIO(await adjusted_file.body())) as png:
                assert png.format == "PNG" and png.mode == "RGBA" and png.size == before_png.size
                assert png.getchannel("A").tobytes() == before_png.getchannel("A").tobytes()
                red, _, blue, _ = png.getpixel((100, 100))
                assert red < 80 and blue == 255

                crop = exact["crop"]
                sample_box = (
                    ceil(crop["left"] * png.width - 0.5), ceil(crop["top"] * png.height - 0.5),
                    ceil(crop["right"] * png.width - 0.5), ceil(crop["bottom"] * png.height - 0.5),
                )
                expected = dict.fromkeys(("sampled_px", "new_low_px", "new_high_px", "new_black_px", "new_white_px"), 0)
                old_pixels = iter_unpack("4B", before_png.crop(sample_box).tobytes())
                new_pixels = iter_unpack("4B", png.crop(sample_box).tobytes())
                for old, new in zip(old_pixels, new_pixels, strict=True):
                    if not old[3]:
                        continue
                    expected["sampled_px"] += 1
                    expected["new_low_px"] += any(a != 0 and b == 0 for a, b in zip(old[:3], new[:3]))
                    expected["new_high_px"] += any(a != 255 and b == 255 for a, b in zip(old[:3], new[:3]))
                    expected["new_black_px"] += old[:3] != (0, 0, 0) and new[:3] == (0, 0, 0)
                    expected["new_white_px"] += old[:3] != (255, 255, 255) and new[:3] == (255, 255, 255)

                assert 0 < expected["new_white_px"] < expected["new_high_px"] < expected["sampled_px"]
                hotspot = tone.pop("crop")
                region = tone.pop("frame_crop")
                assert tone == expected
                # The largest changed region is the colored rectangle, in the right-hand placement.
                assert 0 <= region["x"] <= 192 < region["x"] + region["width"] <= 320
                assert 0 <= region["y"] <= 60 < region["y"] + region["height"] <= 180
                assert set(hotspot) == {"x", "y", "width", "height"}
                assert all(type(value) is int for value in hotspot.values())
                left, top, right, bottom = sample_box
                assert left <= hotspot["x"] < hotspot["x"] + hotspot["width"] <= right
                assert top <= hotspot["y"] < hotspot["y"] + hotspot["height"] <= bottom

            neutral = await call("place_image", {**adjusted, "adjust": {"contrast": 0}})
            unchanged_tone = json.loads(neutral["content"][0]["text"])["tone_review"]
            assert unchanged_tone == {**dict.fromkeys(expected, 0), "sampled_px": expected["sampled_px"]}

            source = await page.request.get(urljoin(page.url, original["asset"]["props"]["src"]))
            assert source.ok and await source.body() == SOURCE
            assert not mock_ws["submits"] and not mock_ws["quotes"]
        finally:
            await browser.close()


async def test_place_image_mcp_projects_transparent_png(app_url, mock_ws, ws_forward):
    color = (255, 85, 0)
    clear = (0, 0, 255, 0)
    image = Image.new("RGBA", (24, 24), clear)
    image.paste((*color, 255), (4, 3, 22, 21))
    image.paste((*color, 153), (8, 4, 16, 7))
    image.paste(clear, (8, 8, 16, 17))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    source_bytes = buffer.getvalue()

    write_settings(**{"enable-mcp": True})
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(executable_path=which("chromium"))
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            context = await browser.new_context()
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.goto(app_url + "?project=transparent-perspective-911&new=1")
            await page.locator(".ca-composer__mode").wait_for()
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            project, _ = await _bind_open_project(page)

            async def call(name, arguments):
                reply = await page.request.post(urljoin(page.url, f"/api/comfyart/mcp?project={project}"), data={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                })
                assert reply.ok
                return (await reply.json())["result"]

            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files([
                {"name": "transparent-source.png", "mimeType": "image/png", "buffer": source_bytes},
            ])
            await page.wait_for_function("""() => window.__caEditor.getCurrentPageShapes().some(
              shape => shape.type === 'image' && window.__caEditor.getAsset(shape.props.assetId)?.props.src.includes('/view?'))""")
            image_state = """id => {
              const editor = window.__caEditor;
              const shape = id ? editor.getShape(id) : editor.getCurrentPageShapes().find(shape => shape.type === 'image');
              return {shape, asset: editor.getAsset(shape.props.assetId)};
            }"""
            original = await page.evaluate(image_state)
            source_id = original["shape"]["id"]
            frame = await call("create_frame", {"name": "Alpha projection", "width": 160, "height": 100})
            assert not frame["isError"], frame["content"]
            frame_id = json.loads(frame["content"][0]["text"])["id"]
            quad = {"quad": [0.10, 0.08, 0.90, 0.08, 0.96, 0.92, 0.04, 0.92], "feather_px": 0}
            place = {
                "id": source_id, "frame": frame_id, "x": 0, "y": 0, "width": 69, "height": 63,
                "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1}, "perspective": quad,
            }
            empty = await call("place_image", {**place, "crop": {**place["crop"], "right": 1 / 8}})
            assert empty["isError"] and "transparent" in empty["content"][0]["text"], empty["content"]
            assert await page.evaluate("id => window.__caEditor.getSortedChildIdsForParent(id)", frame_id) == []

            curved = {**quad, "cylinder": {"sweep_deg": 120, "bow": 0.12, "shade": 0}}
            masks = []
            for x, perspective in ((0, quad), (75, curved)):
                result = await call("place_image", {**place, "x": x, "perspective": perspective})
                assert not result["isError"], result["content"]
                receipt = json.loads(result["content"][0]["text"])
                projected = await page.evaluate(image_state, receipt["id"])
                shape, asset = projected["shape"], projected["asset"]
                assert (shape["type"], shape["parentId"], shape["x"]) == ("image", frame_id, x)
                assert asset["id"] != original["asset"]["id"]
                response = await page.request.get(urljoin(page.url, asset["props"]["src"]))
                assert response.ok
                with Image.open(BytesIO(await response.body())) as png:
                    assert (png.format, png.mode, png.size) == ("PNG", "RGBA", (69, 63))
                    assert png.getpixel((34, 34))[3] == 0  # Interior hole, away from the projected perimeter.
                    alpha = png.getchannel("A")
                    masks.append(alpha.tobytes())
                    histogram = alpha.histogram()
                    assert histogram[153] > 0 and histogram[255] > 0
                    assert receipt["projected_pixels"] == sum(histogram[1:])
                    # Partial alpha other than the source's 153 comes from bilinear sampling.
                    edge_colors = [
                        (r, g, b) for r, g, b, a in iter_unpack("4B", png.tobytes()) if 40 <= a <= 215 and a != 153
                    ]
                    assert edge_colors and all(rgb == pytest.approx(color, abs=4) for rgb in edge_colors)

            assert masks[0] != masks[1]
            assert await page.evaluate(image_state, source_id) == original
            response = await page.request.get(urljoin(page.url, original["asset"]["props"]["src"]))
            assert response.ok and await response.body() == source_bytes
            assert not mock_ws["submits"] and not mock_ws["quotes"]
        finally:
            await browser.close()
