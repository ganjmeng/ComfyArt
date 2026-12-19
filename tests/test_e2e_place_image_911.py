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
from PIL import Image, ImageDraw

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws, pw  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


def _swatches():
    image = Image.new("RGBA", (512, 512), (0, 0, 0, 255))
    d = ImageDraw.Draw(image)
    d.rectangle((96, 96, 223, 255), fill=(80, 130, 200, 255))
    d.point((128, 130), fill=(81, 129, 201, 85))
    d.point((1, 1), fill=(200, 80, 82, 255))  # just below 360°
    d.point((2, 1), fill=(120, 120, 120, 255))
    buffer = BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


SOURCE = _swatches()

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
            await page.evaluate("""([left, right]) => {
              const ed = window.__caEditor;
              ed.updateShape({id: right, type: 'image', props: {flipX: true}});
              ed.select(left, right);
              ed.zoomToSelection({animation: {duration: 0}});
            }""", [new_id, recrop_id])
            snapshot = await call("get_canvas", {"ids": [original["image"]["id"], new_id, recrop_id]})
            layers = {s["id"]: s for s in json.loads(snapshot["content"][0]["text"])["shapes"]}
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

            # A grade is local to one placement. Reset must restore the same asset and geometry.
            async def adjust(patch, image_id=recrop_id):
                result = await call("adjust_image", {"id": image_id, "adjust": patch})
                assert not result["isError"], result
                return json.loads(result["content"][0]["text"])["adjust"]

            assert await adjust({"contrast": 15}) == {"contrast": 15}
            assert await adjust({"exposure": -8}) == {"contrast": 15, "exposure": -8}
            graded = await call("get_canvas", {"ids": [new_id, recrop_id]})
            after = {s["id"]: s for s in json.loads(graded["content"][0]["text"])["shapes"]}
            assert after[new_id] == layers[new_id]
            assert after[recrop_id]["adjust"] == {"contrast": 15, "exposure": -8}
            assert after[recrop_id]["url"] != vertical["url"]

            hue_range = {"center": 215, "radius": 20}
            assert await adjust({"hue_range": hue_range}) == {
                "contrast": 15, "exposure": -8, "hue_range": hue_range,
            }
            scoped = {"contrast": 15, "exposure": -8, "saturation": -35, "hue_range": hue_range}
            assert await adjust({"saturation": -35}) == scoped
            async def layer(image_id=recrop_id):
                snapshot = await call("get_canvas", {"ids": [image_id]})
                return json.loads(snapshot["content"][0]["text"])["shapes"][0]

            async def pixels(image_layer):
                raw = await (await page.request.get(urljoin(page.url, image_layer["url"]))).body()
                with Image.open(BytesIO(raw)) as image:
                    rgba = image.convert("RGBA")
                    return [rgba.getpixel(point) for point in ((128, 130), (130, 130), (140, 130),
                                                              (170, 130), (1, 1), (2, 1))]

            source_pixels = await pixels(vertical)
            assert source_pixels == [
                (81, 129, 201, 85), (80, 130, 200, 255), (80, 130, 200, 255),
                (80, 130, 200, 255), (200, 80, 82, 255), (120, 120, 120, 255),
            ]
            scoped_layer = await layer()
            assert scoped_layer["adjust"] == scoped
            scoped_pixels = await pixels(scoped_layer)
            assert scoped_pixels[1] != source_pixels[1]
            assert scoped_pixels[4:] == source_pixels[4:]

            # The rectangle is measured in original pixels despite the crop and vertical flip.
            protect = {"left": 128.25 / 512, "top": 0.2, "right": 130.75 / 512, "bottom": 0.3}
            assert await adjust({"protect": protect}) == {**scoped, "protect": protect}
            hard_pixels = await pixels(await layer())
            assert hard_pixels[:2] == source_pixels[:2]
            assert hard_pixels[2:] == scoped_pixels[2:]

            protect = {**protect, "feather": 0.04}
            protected = {**scoped, "protect": protect}
            assert await adjust({"protect": protect}) == protected
            protected_layer = await layer()
            assert protected_layer["adjust"] == protected
            feathered = await pixels(protected_layer)
            assert feathered[:2] == source_pixels[:2]
            assert feathered[3:] == scoped_pixels[3:]
            for original_channel, soft_channel, graded_channel in zip(
                source_pixels[2][:3], feathered[2][:3], scoped_pixels[2][:3],
            ):
                assert min(original_channel, graded_channel) <= soft_channel <= max(original_channel, graded_channel)
            assert feathered[2] not in (source_pixels[2], scoped_pixels[2])

            # Region uses the original orientation and feathers inward by the source's short side.
            region = {"left": 132 / 512, "top": 0.2, "right": 192 / 512, "bottom": 0.4}
            assert await adjust({"region": region}) == {**protected, "region": region}
            regional = await pixels(await layer())
            assert regional[:2] == source_pixels[:2] and regional[4:] == source_pixels[4:]
            assert regional[2:4] == feathered[2:4]
            region = {**region, "feather": 0.04}
            assert await adjust({"region": region}) == {**protected, "region": region}
            regional_layer = await layer()
            assert regional_layer["adjust"] == {**protected, "region": region}
            soft_region = await pixels(regional_layer)
            assert soft_region[:2] == source_pixels[:2] and soft_region[3:] == regional[3:]
            assert soft_region[2] not in (source_pixels[2], regional[2])
            assert all(min(a, b) <= channel <= max(a, b)
                       for a, b, channel in zip(source_pixels[2], regional[2], soft_region[2], strict=True))

            hole = {"left": 168 / 512, "top": 0.2, "right": 172 / 512, "bottom": 0.4}
            assert await adjust({"protect": hole}) == {**scoped, "protect": hole, "region": region}
            masked = await pixels(await layer())
            assert masked[:2] == source_pixels[:2] and masked[3:] == source_pixels[3:]
            # Only the inward fade now applies at x=140. The old protection fade no longer overlaps it.
            assert scoped_pixels[2][2] < masked[2][2] < soft_region[2][2]
            wrap = {"center": 1, "radius": 12}
            assert await adjust({"hue_range": wrap}) == {**scoped, "hue_range": wrap, "protect": hole, "region": region}
            assert await pixels(await layer()) == source_pixels
            assert await adjust({"hue_range": hue_range, "protect": protect}) == {**protected, "region": region}
            assert await adjust({"region": None}) == protected
            protected_layer = await layer()
            assert await pixels(protected_layer) == feathered

            placed_grade = await call("place_image", {**exact, "id": recrop_id})
            assert not placed_grade["isError"], placed_grade
            graded_clone_id = json.loads(placed_grade["content"][0]["text"])["id"]
            copied = await layer(graded_clone_id)
            assert copied["adjust"] == protected
            assert copied["url"] == protected_layer["url"]
            assert await adjust({"hue_range": wrap}, graded_clone_id) == {**protected, "hue_range": wrap}
            wrapped = await pixels(await layer(graded_clone_id))
            assert wrapped[:4] == source_pixels[:4]
            assert wrapped[4] != source_pixels[4] and wrapped[5] == source_pixels[5]
            assert await adjust({"protect": None}, graded_clone_id) == {**scoped, "hue_range": wrap}
            unscoped = {key: value for key, value in protected.items() if key != "hue_range"}
            assert await adjust({"protect": protect, "hue_range": None}, graded_clone_id) == unscoped
            globally_graded = await pixels(await layer(graded_clone_id))
            assert globally_graded[:2] == source_pixels[:2]
            assert globally_graded[4] != source_pixels[4]
            assert await adjust(None, graded_clone_id) is None
            reset = await call("get_canvas", {"ids": [recrop_id, graded_clone_id]})
            reset_layers = {s["id"]: s for s in json.loads(reset["content"][0]["text"])["shapes"]}
            assert "adjust" not in reset_layers[graded_clone_id]
            assert reset_layers[graded_clone_id]["url"] == original["asset"]["props"]["src"]
            assert reset_layers[recrop_id]["adjust"] == protected
            assert reset_layers[recrop_id]["url"] == protected_layer["url"]

            assert await adjust(None) is None
            restored = await call("get_canvas", {"ids": [recrop_id]})
            assert json.loads(restored["content"][0]["text"])["shapes"] == [vertical]
            assert not mock_ws["submits"] and not mock_ws["quotes"]
        finally:
            await browser.close()
