"""An MCP crop creates one new editable placement of an existing canvas asset."""

import json
from base64 import b64decode
from io import BytesIO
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

SOURCE = _png(lambda d: d.rectangle((96, 96, 223, 255), fill=(80, 130, 200)))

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
            source = await page.request.get(urljoin(page.url, original["asset"]["props"]["src"]))
            assert source.ok and await source.body() == SOURCE
            # The two crops share a source but occupy different pixels in the PSD.
            layer_name = "左侧裁切"
            await page.evaluate("""([left, right, name]) => {
              const ed = window.__caEditor;
              ed.updateShape({id: left, type: 'image', meta: {name}});
              ed.updateShape({id: right, type: 'image', props: {flipX: true}});
              ed.select(left, right);
              ed.zoomToSelection({animation: {duration: 0}});
            }""", [new_id, recrop_id, layer_name])
            snapshot = await call("get_canvas", {"ids": [original["image"]["id"], new_id, recrop_id]})
            layers = {s["id"]: s for s in json.loads(snapshot["content"][0]["text"])["shapes"]}
            assert "crop" not in layers[original["image"]["id"]]
            assert layers[new_id]["crop"] == exact["crop"] and "flip_x" not in layers[new_id]
            assert layers[recrop_id]["crop"] == {"left": 0, "top": 0.1, "right": 0.8, "bottom": 1}
            assert layers[recrop_id]["flip_x"] and "flip_y" not in layers[recrop_id]

            async def export_layers(ids, expected_names):
                await page.evaluate("""ids => {
                  const ed = window.__caEditor;
                  ed.select(...ids);
                  ed.zoomToSelection({animation: {duration: 0}});
                }""", ids)
                toolbar = page.locator(".ca-toolbar")
                await toolbar.get_by_role("button", name=re.compile("^(Download|下载)$")).click()
                async with page.expect_download() as pending:
                    await page.get_by_role("button", name=re.compile("PSD")).click()
                path = Path(await (await pending.value).path())
                data = path.read_bytes()
                names = []
                # The PSD luni block starts with a byte length and a UTF-16 code unit count.
                for block in re.finditer(rb"8BIMluni.{4}(.{4})", data, re.DOTALL):
                    count = int.from_bytes(block[1], "big")
                    start = block.end()
                    names.append(data[start:start + count * 2].decode("utf-16-be"))
                assert sorted(names) == sorted(expected_names)
                with Image.open(path) as image:
                    assert image.format == "PSD" and image.n_frames == len(ids)
                    return image.convert("RGB")

            # A decorative layer extends past two edges. Preserve source density in both exports.
            bleed = await page.evaluate("""parentId => {
              const id = 'shape:bleed';
              window.__caEditor.createShape({id, type: 'ca-shape', parentId, x: -20, y: -10,
                props: {kind: 'rect', w: 40, h: 30, fill: '#aa3018', stroke: ''}});
              return id;
            }""", frame_id)
            partial = await export_layers([bleed, new_id], ["ca-shape", layer_name])
            assert partial.size == (576, 608)  # 180 × 190 at 512 / 160
            rgb = await export_layers(
                [bleed, new_id, recrop_id], ["ca-shape", layer_name, original["asset"]["props"]["name"]],
            )
            assert rgb.size == (1024, 576)  # 320 × 180 at the same scale
            assert rgb.getpixel((12, 12)) == (170, 48, 24)
            w, h = rgb.size
            for x in (0.23, 0.86):
                assert rgb.getpixel((round(w * x), h // 3)) == (80, 130, 200)
            await page.evaluate("""id => window.__caEditor.updateShape({
              id, type: 'image', props: {flipX: false, flipY: true}
            }) && true""", recrop_id)
            mirror = await call("get_canvas", {"ids": [recrop_id]})
            vertical, = json.loads(mirror["content"][0]["text"])["shapes"]
            assert vertical["flip_y"] and "flip_x" not in vertical
            assert vertical["crop"] == {"left": 0.2, "top": 0, "right": 1, "bottom": 0.9}
            assert not mock_ws["submits"] and not mock_ws["quotes"]
        finally:
            await browser.close()


async def test_psd_preserves_source_density_for_rotated_images(app_url, ws_forward):
    source = BytesIO()
    Image.new("RGB", (160, 480), (80, 130, 200)).save(source, "PNG")
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(executable_path=which("chromium"))
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            context = await browser.new_context()
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.goto(app_url + "?project=psd-rotated-density&new=1")
            await page.locator(".ca-composer__mode").wait_for()
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await _bind_open_project(page)

            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(
                {"name": "rotated-density.png", "mimeType": "image/png", "buffer": source.getvalue()},
            )
            await page.wait_for_function("""() => window.__caEditor.getCurrentPageShapes().some(
              image => image.type === 'image' && window.__caEditor.getAsset(image.props.assetId)?.props.src.includes('/view?'))""")
            await page.evaluate("""() => {
              const ed = window.__caEditor;
              const image = ed.getCurrentPageShapes().find(shape => shape.type === 'image');
              const placement = {type: 'image', y: 100, rotation: Math.PI / 2, props: {...image.props, w: 80, h: 240}};
              const copy = 'shape:rotated-density-copy';
              ed.updateShape({...placement, id: image.id, x: 320});
              ed.createShape({...placement, id: copy, x: 600});
              ed.select(image.id, copy);
              ed.zoomToSelection({animation: {duration: 0}});
            }""")

            toolbar = page.locator(".ca-toolbar")
            await toolbar.get_by_role("button", name=re.compile("^(Download|下载)$")).click()
            async with page.expect_download() as pending:
                await page.get_by_role("button", name=re.compile("PSD")).click()
            with Image.open(await (await pending.value).path()) as psd:
                assert psd.format == "PSD" and psd.n_frames == 2
                # Each rotated layer spans 240 page units, but its 80-unit width sets 2x density.
                assert psd.size == (1040, 160)
        finally:
            await browser.close()
