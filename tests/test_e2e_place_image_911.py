"""Public MCP layout tools preserve their source and export a real exact-size artifact."""

import hashlib
import io
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import SOURCE, app_url, mock_ws, pw  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")


async def test_place_image_mcp_preserves_a_source_and_rejects_invalid_geometry(app_url, mock_ws, ws_forward):
    write_settings(**{"enable-mcp": True})
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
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
            origin = app_url.split("/comfyart/")[0]

            async def call(name, arguments):
                reply = await page.request.post(f"{origin}/comfyart/mcp?project={project}", data={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                })
                assert reply.ok
                return (await reply.json())["result"]

            await page.locator('.ca-composer__foot input[type="file"]').set_input_files([
                {"name": "crop-source.png", "mimeType": "image/png", "buffer": SOURCE},
            ])
            await page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip").wait_for()
            original = await page.evaluate("""() => {
              const editor = window.__caEditor;
              const image = editor.getCurrentPageShapes().find(shape => shape.type === 'image');
              const asset = editor.getAsset(image.props.assetId);
              return { image, asset };
            }""")
            new_frame = await call("create_frame", {"name": "Crop proof", "width": 320, "height": 180})
            assert not new_frame["isError"]
            frame_id = json.loads(new_frame["content"][0]["text"])["id"]
            export = {"id": frame_id, "width": 320, "height": 180}
            empty = await call("export_artboard", export)
            assert empty["isError"] and "non-empty artboard" in empty["content"][0]["text"]
            exact = {
                "id": original["image"]["id"], "frame": frame_id, "x": 0, "y": 0, "width": 160, "height": 180,
                "crop": {"left": 0.05, "top": 0, "right": 0.85, "bottom": 0.9},
            }
            for bad, error in [
                ({"crop": {"left": 0, "top": 0, "right": 0, "bottom": 0.9}}, "normalized bounds"),
                ({"x": 161}, "inside the frame"),
                ({"width": 200}, "aspect ratio"),
                ({"id": frame_id}, "source must be an image"),
            ]:
                rejected = await call("place_image", {**exact, **bad})
                assert rejected["isError"] and error in rejected["content"][0]["text"]
            assert await page.evaluate("(id) => window.__caEditor.getSortedChildIdsForParent(id)", frame_id) == []

            placed = await call("place_image", exact)
            assert not placed["isError"]
            new_id = json.loads(placed["content"][0]["text"])["id"]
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
            wrong_size = await call("export_artboard", {**export, "width": 319})
            assert wrong_size["isError"] and "match the artboard at 1x" in wrong_size["content"][0]["text"]

            final = await call("export_artboard", export)
            assert not final["isError"], final
            artifact = json.loads(final["content"][0]["text"])
            assert {k: artifact[k] for k in export} == export
            assert (artifact["status"], artifact["format"]) == ("done", "png")
            data = await (await page.request.get(origin + artifact["url"])).body()
            with Image.open(io.BytesIO(data)) as png:
                assert png.format == "PNG" and png.size == (320, 180)
            assert artifact["sha256"] == hashlib.sha256(data).hexdigest()
            assert not mock_ws["submits"] and not mock_ws["quotes"]
        finally:
            await browser.close()
