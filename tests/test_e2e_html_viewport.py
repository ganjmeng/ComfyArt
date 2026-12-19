"""Read responsive HTML previews through the real browser MCP relay."""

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

pytestmark = pytest.mark.skipif(
    not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file(),
    reason="needs built dist/",
)

HTML = """<!doctype html>
<style>
body { margin: 0; background: #e52b38; }
picture > img:first-child { display: none; }
@media (min-width: 700px) { body { background: #2354d8; } }
</style>
<body>
<picture>
  <source media="(max-width: 600px)" srcset="MOBILE_PNG">
  <img src="DESKTOP_PNG" width="100" height="100">
</picture>
<picture hidden>
  <source srcset="DESKTOP_PNG 1x, /preview-probe/mixed.png 2x">
  <img src="/preview-probe/resource.png">
</picture>
<script>
document.body.style.background = '#26a269';
window.onload = () => document.body.dataset.ready = '1';
</script>
</body>
"""


async def test_view_canvas_html_viewport_is_responsive_and_static(app_url, mock_ws, ws_forward):
    chromium = which("chromium")
    if not chromium:
        pytest.skip("Chromium not available")

    def png_url(color):
        buffer = io.BytesIO()
        Image.new("RGB", (4, 4), color).save(buffer, "PNG")
        return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")

    mobile_color = (255, 200, 0)
    desktop_color = (76, 214, 222)
    write_settings(**{"enable-mcp": True})
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=chromium)
        try:
            context = await browser.new_context(service_workers="block")
            requests = []

            async def record_probe(route):
                requests.append(route.request.url.rsplit("/", 1)[-1])
                await route.fulfill(status=404, headers={"cache-control": "no-store"})

            await context.route(re.compile(r"/preview-probe/"), record_probe)
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.goto(app_url + "?project=html-viewport&new=1")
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

            source = (HTML.replace("/preview-probe/", urljoin(app_url, "/preview-probe/"))
                      .replace("MOBILE_PNG", png_url(mobile_color))
                      .replace("DESKTOP_PNG", png_url(desktop_color)))
            placed = await call("place_html", html=source, width=390, height=480)
            await page.frame_locator("iframe.ca-embed__html").locator("body[data-ready]").wait_for(
                state="attached", timeout=6000)
            shape_id = json.loads(placed[0]["text"])["id"]
            # The normal sandbox executes JS. The static read must not run it again.
            body = page.frame_locator("iframe.ca-embed__html").locator("body")
            assert await body.evaluate("e => e.style.backgroundColor") == "rgb(38, 162, 105)"
            initial_requests = requests.copy()
            frames = len(page.frames)

            raw, _ = await call("view_canvas", ids=[shape_id])
            assert "html_viewport" in json.loads(raw["text"])["review_hint"]
            for viewport, limit, size, color, picture_color in (
                ((390, 480), None, (390, 480), (229, 43, 56), mobile_color),
                ((960, 540), 480, (480, 270), (35, 84, 216), desktop_color),
            ):
                options = {} if limit is None else {"max_px": limit}
                text, png = await call("view_canvas", ids=[shape_id],
                                       html_viewport=dict(zip(("width", "height"), viewport)), **options)
                meta = json.loads(text["text"])
                assert meta["id"] == shape_id and meta["html_static"] is True
                assert (meta["width"], meta["height"]) == size
                assert meta["html_viewport"] == dict(zip(("width", "height"), viewport))
                assert "Static" in meta["review_hint"] and meta["omitted"] == 3  # Mixed candidate list, remote image and script.
                assert png["mimeType"] == "image/png"
                with Image.open(io.BytesIO(base64.b64decode(png["data"]))) as image:
                    assert image.format == "PNG" and image.size == size
                    pixels = image.convert("RGB")
                    assert pixels.getpixel((size[0] // 2, size[1] // 2)) == color
                    assert pixels.getpixel((25, 25)) == picture_color
                assert requests == initial_requests
                assert len(page.frames) == frames
        finally:
            await browser.close()
