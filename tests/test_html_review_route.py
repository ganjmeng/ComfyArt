"""Verify responsive static HTML review through the local MCP browser relay."""

import base64
import io
import json
import re
from pathlib import Path
from shutil import which
from urllib.parse import urljoin

import pytest
from PIL import Image

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws, pw  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

HTML = """<!doctype html>
<style>
body { margin: 0; background: #d84a21; }
@media (min-width: 400px) { body { background: #9946b7; } }
@media (min-width: 700px) { body { background: #2348c0; } }
</style>
<body><script>document.body.style.background = '#18a568';</script></body>
"""


async def test_single_html_review_keeps_css_viewport_when_png_is_scaled(app_url, mock_ws, ws_forward):
    chromium = which("chromium")
    if not chromium or not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file():
        pytest.skip("needs Chromium and built dist/")
    write_settings(**{"enable-mcp": True})
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=chromium)
        try:
            context = await browser.new_context(service_workers="block")
            await context.route(lambda url: not url.startswith(app_url.split("/comfyart", 1)[0]),
                                lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.goto(app_url + "?project=html-review-route&new=1")
            await page.locator(".ca-composer__mode").wait_for()
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            project, _ = await _bind_open_project(page)

            async def call(name, **arguments):
                response = await page.request.post(urljoin(page.url, f"/api/comfyart/mcp?project={project}"), data={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                })
                assert response.ok
                result = (await response.json())["result"]
                assert not result.get("isError"), result
                return result["content"]

            placed = await call("place_html", html=HTML, width=840, height=540)
            shape_id = json.loads(placed[0]["text"])["id"]
            body = page.frame_locator("iframe.ca-embed__html").locator("body[style]")
            assert await body.evaluate("e => e.style.backgroundColor") == "rgb(24, 165, 104)"

            for viewport, size, color, explicit in (
                ({"width": 840, "height": 540}, (140, 90), "#2348C0", False),
                ({"width": 360, "height": 600}, (84, 140), "#D84A21", True),
                ({"width": 420, "height": 600}, (98, 140), "#9946B7", True),
            ):
                options = {"html_viewport": viewport} if explicit else {}
                points = [{"x": 20, "y": 20}]
                raw, png = await call("view_canvas", ids=[shape_id], max_px=140, sample_points=points, **options)
                meta = json.loads(raw["text"])
                assert meta["id"] == shape_id and meta["html_static"] is True
                assert meta["html_viewport"] == viewport and "Static" in meta["review_hint"]
                assert (meta["width"], meta["height"]) == size
                assert meta["color_samples"] == [{**points[0], "hex": color, "alpha": 255}]
                assert png["mimeType"] == "image/png"
                with Image.open(io.BytesIO(base64.b64decode(png["data"]))) as image:
                    assert image.format == "PNG" and image.size == size
                    assert image.convert("RGB").getpixel((20, 20)) == tuple(bytes.fromhex(color[1:]))
        finally:
            await browser.close()
