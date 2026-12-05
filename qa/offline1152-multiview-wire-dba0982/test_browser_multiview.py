"""Exercise the built canvas's multi-view tool against the shared loopback provider."""
import hashlib
import io
import json
import struct
import subprocess
from pathlib import Path
from urllib.parse import urljoin

from PIL import Image, ImageDraw
from playwright.async_api import async_playwright
import pytest

import test_e2e_comment_edit as canvas_fixture
from test_e2e_comment_edit import app_url, mock_ws
from test_wavespeed import MULTIVIEW_3D, VIEW_NAMES, _assert_multiview_uploads
from ComfyArt.api import wavespeed

OUTPUT = Path(__file__).resolve().parent / "exact"
COLORS = ("#f3adb3", "#91c7f8", "#bae7be", "#f9db9f")


def reference_png(role, color):
    image = Image.new("RGB", (180, 120), color)
    draw = ImageDraw.Draw(image)
    draw.rectangle((34, 26, 146, 94), fill="#ffffff")
    draw.text((54, 50), role.upper(), fill="#17202a", font_size=18)
    data = io.BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


def triangle_glb():
    vertices = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    asset = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "buffers": [{"byteLength": len(vertices)}],
        "bufferViews": [{"buffer": 0, "byteLength": len(vertices), "target": 34962}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                       "min": [0, 0, 0], "max": [1, 1, 0]}],
    }
    descriptor = json.dumps(asset).encode()
    descriptor += b" " * (-len(descriptor) % 4)
    chunks = struct.pack("<I4s", len(descriptor), b"JSON") + descriptor
    chunks += struct.pack("<I4s", len(vertices), b"BIN\0") + vertices
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


@pytest.mark.parametrize("duplicate", [False, True], ids=["distinct", "missing-back"])
async def test_chromium_multiview_provider_wire(app_url, mock_ws, monkeypatch, duplicate):
    monkeypatch.setattr(canvas_fixture, "RESULT", triangle_glb())
    label = "duplicated-back" if duplicate else "distinct-views"
    if duplicate:
        build_payload = wavespeed.build_payload

        async def reuse_front(session, schema, inputs, model):
            content = await build_payload(session, schema, inputs, model)
            if model == MULTIVIEW_3D:
                content["images"][2] = content["images"][0]
            return content

        monkeypatch.setattr(wavespeed, "build_payload", reuse_front)

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 800})
        await page.context.route("**/*", local_only)
        await page.add_init_script(
            "localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')"
        )
        await page.goto(app_url + "?project=multiview-" + label + "&new=1")
        await page.wait_for_function("() => Boolean(window.__caEditor)")
        modal = page.locator(".ca-modal:visible")
        if await modal.count():
            await page.keyboard.press("Escape")
        pictures = [reference_png(role, color) for role, color in zip(VIEW_NAMES, COLORS, strict=True)]
        files = []
        for role, data in zip(VIEW_NAMES, pictures, strict=True):
            reply = await page.request.post(
                urljoin(app_url, "/api/upload/image"),
                multipart={"image": {"name": f"{role}.png", "mimeType": "image/png", "buffer": data}},
            )
            assert reply.ok, await reply.text()
            files.append(await reply.json())
        # Deliberately create/select in reverse; the on-screen left-to-right order defines the views.
        await page.evaluate("""files => {
          const editor = window.__caEditor
          files.map((file, position) => ({ file, position })).reverse().forEach(({ file, position }) => {
            const assetId = 'asset:view-' + position
            const src = '/api/view?' + new URLSearchParams({filename: file.name, type: file.type, subfolder: file.subfolder})
            editor.createAssets([{ id: assetId, type: 'image', typeName: 'asset', meta: {},
              props: { name: file.name, src, w: 180, h: 120, mimeType: 'image/png', isAnimated: false } }])
            editor.createShape({ type: 'image', x: position * 222, y: 320, props: { assetId, w: 180, h: 120 } })
          })
          const imageShapes = editor.getCurrentPageShapes().filter(shape => shape.type === 'image')
          editor.select(...imageShapes.map(shape => shape.id))
          editor.zoomToSelection({ animation: { duration: 0 } })
        }""", files)
        action = page.get_by_role("button", name="Multi-view to 3D")
        await action.wait_for(timeout=10000)
        tooltip = await action.get_attribute("title")
        assert "front, left, back and right" in tooltip
        toolbar = page.locator(".ca-toolbar").filter(has=action)
        await page.locator(".tl-image").nth(3).wait_for()
        await page.wait_for_function("""() => [...document.querySelectorAll('.tl-image img, img.tl-image')]
            .filter(i => i.complete && i.naturalWidth > 0).length >= 4""")
        OUTPUT.mkdir(exist_ok=True)
        if not duplicate:
            await toolbar.screenshot(path=str(OUTPUT / "multiview-toolbar.png"))
            await page.screenshot(path=str(OUTPUT / "multiview-canvas.png"))
        async with page.expect_response(lambda r: r.url.endswith("/comfyart/wavespeed/run")) as response:
            await action.click()
        run = await response.value
        assert run.ok, await run.text()
        result = await run.json()
        await page.wait_for_function(
            "() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'ca-model').length === 1"
        )
        props = await page.evaluate(
            "() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'ca-model').map(s => s.props)"
        )
        assert props[0]["ext"] == "glb"
        saved = await page.request.get(urljoin(app_url, props[0]["src"]))
        assert saved.ok and await saved.body() == triangle_glb()
        ((model, body),) = mock_ws["submits"]
        assert model == MULTIVIEW_3D
        uploads = {url: entry["data"] for url, entry in mock_ws["uploads"].items()}
        assert len(uploads) == 4
        if duplicate:
            with pytest.raises(AssertionError, match="3D POST must reference"):
                _assert_multiview_uploads(body["images"], uploads, pictures)
        else:
            _assert_multiview_uploads(body["images"], uploads, pictures)
        by_digest = {hashlib.sha256(data).hexdigest(): role for role, data in zip(VIEW_NAMES, pictures, strict=True)}
        wire_roles = [by_digest[hashlib.sha256(uploads[url]).hexdigest()] for url in body["images"]]
        screenshot = "multiview-canvas.png" if not duplicate else None
        (OUTPUT / f"{label}.json").write_text(json.dumps({
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "clicked_tool": await action.text_content() if await action.count() else "Multi-view to 3D",
            "tooltip": tooltip,
            "browser_run_inputs": run.request.post_data_json["inputs"],
            "browser_run_result": result,
            "actual_mock_provider_request": {"path": f"/api/v3/{model}", "body": body},
            "actual_uploads": {url: hashlib.sha256(data).hexdigest() for url, data in uploads.items()},
            "expected_sha256_by_view": {role: digest for digest, role in by_digest.items()},
            "actual_view_roles": wire_roles,
            "canvas_model_count": len(props),
            "canvas_model_sha256": hashlib.sha256(await saved.body()).hexdigest(),
            "screenshot": screenshot,
        }, indent=2) + "\n")
        print(label, wire_roles, "model placed:", len(props))
        await browser.close()


async def local_only(route):
    from urllib.parse import urlsplit
    url = urlsplit(route.request.url)
    if url.scheme not in {"http", "https"} or url.hostname in {"localhost", "127.0.0.1", "::1"}:
        await route.continue_()
    else:
        await route.abort()
