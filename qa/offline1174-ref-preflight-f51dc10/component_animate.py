"""Drive the real canvas command relay and provider adapter with loopback servers."""
import asyncio
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin

from aiohttp import web
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import PROJECT
from server import PromptServer
import test_e2e_comment_edit as app_fixture
from test_e2e_comment_edit import app_url
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_wavespeed import _png

WAN = "alibaba/wan-3.0/image-to-video"
ROOT = Path(__file__).resolve().parent


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    # Add upload-byte observation to the older main checkout's existing HTTP fixture.
    real_handle = web.Application._handle
    uploads = {}

    async def capture(app, request):
        if request.method != "POST" or request.path != "/api/v3/media/upload/binary":
            return await real_handle(app, request)
        async for part in await request.multipart():
            if part.name == "file":
                url = str(request.url.with_path(f"/cdn/up-{len(uploads) + 1}.png"))
                uploads[url] = {"data": bytes(await part.read())}
                return web.json_response({"code": 200, "data": {"download_url": url}})
        raise web.HTTPBadRequest(text="expected a file")

    monkeypatch.setattr(web.Application, "_handle", capture)
    async for state in app_fixture.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["uploads"] = uploads
        yield state


async def test_browser_animation_parity(app_url, mock_ws, monkeypatch):
    monkeypatch.setattr(app_fixture, "MODELS", [*app_fixture.MODELS, app_fixture.FIXTURE[WAN]])
    mock_ws["price"][WAN] = 0.18
    output = ROOT / "mock-silent-3-4.mp4"
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
        "color=c=steelblue:s=48x64:d=4", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", str(output),
    ], check=True)

    async def clip(_request):
        return web.FileResponse(output)

    clip_app = web.Application()
    clip_app.router.add_get("/synthetic.mp4", clip)
    clip_server = TestServer(clip_app)
    await clip_server.start_server()
    real_json = web.json_response

    def complete_video(data, *args, **kwargs):
        content = data.get("data") if isinstance(data, dict) else None
        if isinstance(content, dict) and content.get("status") == "completed" and content.get("outputs"):
            content = {**content, "outputs": [str(clip_server.make_url("/synthetic.mp4"))]}
            data = {**data, "data": content}
        return real_json(data, *args, **kwargs)

    monkeypatch.setattr(web, "json_response", complete_video)
    sockets = []
    server = PromptServer.instance
    real_send = server.send_sync

    def send(event, data, sid=None):
        real_send(event, data, sid)
        for socket in sockets:
            socket.send(json.dumps({"type": event, "data": data}))

    monkeypatch.setattr(server, "send_sync", send)
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            context = await browser.new_context(viewport={"width": 1280, "height": 800})
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: sockets.append(socket))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.goto(app_url + "?project=animation-smoke&new=1")
            await page.wait_for_function("() => Boolean(window.__caEditor)")
            project, _ = await _bind_open_project(page)
            files = []
            originals = [_png(60, 80), _png(45, 60)]
            for name, data in zip(("still.png", "ending.png"), originals, strict=True):
                reply = await page.request.post(
                    urljoin(app_url, "/api/upload/image"),
                    multipart={"image": {"name": name, "mimeType": "image/png", "buffer": data}},
                )
                assert reply.ok, await reply.text()
                files.append(await reply.json())
            first, ending = await page.evaluate("""files => {
              const ed = window.__caEditor;
              return files.map((file, i) => {
                const shape_id = 'shape:frame-' + i;
                const asset_id = 'asset:frame-' + i;
                const src = '/api/view?' + new URLSearchParams({ filename: file.name, type: file.type, subfolder: file.subfolder });
                ed.createAssets([{ id: asset_id, type: 'image', typeName: 'asset', meta: {},
                  props: { name: file.name, src, w: 60, h: 80, mimeType: 'image/png', isAnimated: false } }]);
                ed.createShape({ id: shape_id, type: 'image', x: 150 + 160 * i, y: 250,
                  props: { assetId: asset_id, w: 120, h: 160 } });
                return { shape_id, asset_id, src, kind: 'image' };
              });
            }""", files)
            args = {"id": first["shape_id"], "prompt": "Subtle light drift", "duration": 4,
                    "ratio": "3:4", "generate_audio": False, "last_frame": ending["shape_id"]}
            catalog = await wavespeed.catalog()
            model, quote = canvas.quote_route("animate_image", args, catalog=catalog)
            assert model == WAN
            assert (await wavespeed.quote(model, quote)) == (0.18, "quote")
            overlaid = {**args, "_approved_animation": {"model": model, "max_usd": 0.18}, "_approved_source": first}
            token = PROJECT.set(project)
            try:
                bad_receipt = {**overlaid, "_approved_source": {**first, "src": ending["src"]}}
                blocked = await canvas.TOOLS["animate_image"]["handler"](bad_receipt)
                assert blocked["kind"] == "animationSourceChanged" and blocked["submitted"] is False
                assert not mock_ws["submits"] and not mock_ws["uploads"]
                async with page.expect_response(lambda reply: reply.url.endswith("/comfyart/wavespeed/run")) as actual:
                    run = await canvas.TOOLS["animate_image"]["handler"](overlaid)
                response = await actual.value
                assert response.ok
                assert run["ids"]
            finally:
                PROJECT.reset(token)

            await page.wait_for_function("() => window.__caEditor.getCurrentPageShapes().some(s => s.type === 'video')")
            video = page.locator("video").last
            await video.wait_for()
            await video.scroll_into_view_if_needed()
            await page.wait_for_function("() => [...document.querySelectorAll('video')].some(v => v.readyState >= 2)")
            await page.evaluate("() => { window.__caEditor.zoomToFit({ animation: { duration: 0 } }); }")
            await page.wait_for_timeout(2000)
            await page.screenshot(path=str(ROOT / "animation-canvas.png"))
            ((actual_model, submitted),) = mock_ws["submits"]
            assert actual_model == WAN
            assert [mock_ws["uploads"][submitted[key]]["data"] for key in ("image", "last_image")] == originals
            assert {"duration": 4, "aspect_ratio": "3:4", "generate_audio": False}.items() <= submitted.items()
            evidence = {
                "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "approved_model": model,
                "price_requests": mock_ws["quotes"],
                "browser_run_http": {"status": response.status, "body": response.request.post_data_json},
                "provider_post": {"model": actual_model, "body": submitted},
                "uploaded_frame_sha256": {key: hashlib.sha256(mock_ws["uploads"][submitted[key]]["data"]).hexdigest()
                                          for key in ("image", "last_image")},
                "stale_source": "rejected before uploads and submit",
                "video_placed": True,
            }
            (ROOT / "animation-browser-wire.json").write_text(json.dumps(evidence, indent=2) + "\n")
            await browser.close()
    finally:
        await clip_server.close()
