"""Native MCP text and solid rectangles require an editable destination frame."""

import json
import re
from pathlib import Path
from shutil import which
from urllib.parse import urljoin

import pytest

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws, pw  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")


async def test_native_mcp_add_text_and_shape_frame_targets(app_url, mock_ws, ws_forward):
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
            await page.goto(app_url + "?project=native-mcp-frame-targets&new=1")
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

            async def add(name, arguments):
                result = await call(name, arguments)
                assert not result["isError"], result
                return json.loads(result["content"][0]["text"])["id"]

            async def assert_placement(shape_id, parent_id, x, y):
                shape = await page.evaluate("id => window.__caEditor.getShape(id)", shape_id)
                assert (shape["parentId"], shape["x"], shape["y"]) == (parent_id, x, y)

            page_id = await page.evaluate("() => window.__caEditor.getCurrentPageId()")
            writes = [
                ("add_text", {"text": "Editable title", "width": 120}),
                ("add_shape", {"kind": "rect", "width": 64, "height": 32, "fill": "#4580bc"}),
            ]
            page_shapes = []
            for name, properties in writes:
                shape_id = await add(name, {**properties, "x": 17, "y": 29})
                await assert_placement(shape_id, page_id, 17, 29)
                page_shapes.append(shape_id)

            stale_frame = await add("create_frame", {"name": "Deleted", "width": 320, "height": 180})
            await page.evaluate("id => { window.__caEditor.deleteShapes([id]); }", stale_frame)
            locked_frame = await add("create_frame", {"name": "Locked", "width": 320, "height": 180})
            await page.evaluate("""id => {
                window.__caEditor.updateShape({id, type: 'frame', isLocked: true});
            }""", locked_frame)
            frame = await add("create_frame", {"name": "Editable", "x": 400, "y": 300,
                                              "width": 320, "height": 180})
            read_shapes = "() => window.__caEditor.getCurrentPageShapes()"
            before = await page.evaluate(read_shapes)
            assert stale_frame not in {shape["id"] for shape in before}
            assert next(shape for shape in before if shape["id"] == locked_frame)["isLocked"]

            for name, properties in writes:
                for target in (stale_frame, page_shapes[1], locked_frame):
                    rejected = await call(name, {**properties, "frame": target, "x": 21, "y": 37})
                    assert rejected["isError"], (name, target, rejected)
                    assert await page.evaluate(read_shapes) == before, (name, target)

            for name, properties in writes:
                shape_id = await add(name, {**properties, "frame": frame, "x": 21, "y": 37})
                await assert_placement(shape_id, frame, 21, 37)
            assert not mock_ws["submits"] and not mock_ws["quotes"]
        finally:
            await browser.close()
