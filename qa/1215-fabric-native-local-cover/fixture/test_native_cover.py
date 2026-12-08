"""Replay source-only fabric-cover enlargement and a center-crop control."""

from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageChops
from playwright.async_api import async_playwright

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


PINS = ["cab4557fec223042f625e2ec28fa5f4b2fe2d815", "83f6015edc36081c3ca34f221c6553316a8434b0",
        "bfb5aa1fd3ef4ba5900bf351c91148741928fe20"]
SIDE = 1024
PAID_SHA = "a4451877cd88dfa9bef0930cc455d08d42ff8d32bab6af59e8e57118c0dc3085"
BOOK_XYXY = (214, 114, 808, 904)
PATCH_XYXY = (200, 103, 816, 918)
LOCAL_XYWH = (108, 38, 713, 943)
CENTER_CROP = (70, 70, 954, 954)
RIGHT_PROPS = (824, 0, SIDE, SIDE)
FEATHER_XYXY = (8, 8, 6, 8)
PROJECT = "fabric-book-native-placement-qa"


def digest(raw):
    return sha256(raw).hexdigest()


def projection(bounds, crop, place):
    x, y, right, bottom = bounds
    left, top, r, b = crop
    px, py, width, height = place
    return [px + (x - left) * width / (r - left),
            py + (y - top) * height / (b - top),
            px + (right - left) * width / (r - left),
            py + (bottom - top) * height / (b - top)]


def share(bounds):
    x, y, right, bottom = bounds
    return (right - x) * (bottom - y) / SIDE**2


async def test_native_local_book_enlargement(app_url, mock_ws, ws_forward):
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins == PINS
    source = Path(os.environ["NATIVE_SCALE_SOURCE"]).read_bytes()
    out = Path(os.environ["NATIVE_SCALE_OUT"])
    assert digest(source) == PAID_SHA
    with Image.open(BytesIO(source)) as paid:
        assert paid.size == (SIDE, SIDE) and paid.format == "PNG"
        paid_rgb = paid.convert("RGB")
    write_settings(**{"enable-mcp": True})
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1550, "height": 1000}, locale="en-US",
                                            reduced_motion="reduce", service_workers="block")
        forbidden = []

        async def deny_external(route):
            forbidden.append(urlsplit(route.request.url).netloc)
            await route.abort()

        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), deny_external)
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
        await page.goto(app_url + f"?project={PROJECT}&new=1")
        await page.wait_for_function("() => !!window.__caEditor")
        project, _ = await _bind_open_project(page)
        rpc = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
        calls = []

        async def tool(name, arguments):
            calls.append(name)
            response = await page.request.post(rpc, data={
                "jsonrpc": "2.0", "id": len(calls), "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            })
            assert response.ok, response.status
            result = (await response.json())["result"]
            assert not result.get("isError"), result
            [content] = result["content"]
            return json.loads(content["text"])

        async def read_asset(url):
            full = urljoin(app_url, url)
            assert urlsplit(full).netloc == urlsplit(app_url).netloc
            response = await page.request.get(full, max_redirects=0)
            assert response.ok, response.status
            return await response.body()

        async def ingest(filename, raw):
            await page.locator(".ca-composer__foot input[type=file]").set_input_files({
                "name": filename, "mimeType": "image/png", "buffer": raw,
            })
            await page.wait_for_function("""name => {
                const editor = window.__caEditor;
                return editor.getCurrentPageShapes().some(shape => shape.type === 'image' &&
                       editor.getAsset(shape.props.assetId)?.props.name === name);
            }""", arg=filename)
            asset = await page.evaluate("""name => {
                const editor = window.__caEditor;
                const shape = editor.getCurrentPageShapes().find(shape => shape.type === 'image' &&
                              editor.getAsset(shape.props.assetId)?.props.name === name);
                return {shape: shape.id, url: editor.getAsset(shape.props.assetId).props.src};
            }""", filename)
            assert await read_asset(asset["url"]) == raw
            return asset

        paid_asset = await ingest("fabric-paid-original.png", source)
        # Source RGB is never painted. Only alpha of the already-cropped margin is feathered.
        content = await page.evaluate("""async ([url, [x, y, right, bottom], [left, top, r, b]]) => {
            const image = new Image();
            image.src = url;
            await image.decode();
            const canvas = document.createElement('canvas');
            const width = canvas.width = right - x;
            const height = canvas.height = bottom - y;
            const ctx = canvas.getContext('2d', {colorSpace: 'srgb'});
            ctx.drawImage(image, x, y, width, height, 0, 0, width, height);
            const pixels = ctx.getImageData(0, 0, width, height);
            for (let j=0; j<height; j++) {
                for (let i=0; i<width; i++) {
                    const alpha = Math.min(1, i/left, j/top, (width-1-i)/r, (height-1-j)/b);
                    pixels.data[(j*width+i)*4+3] = Math.round(255 * alpha);
                }
            }
            ctx.putImageData(pixels, 0, 0);
            return canvas.toDataURL('image/png').split(',')[1];
        }""", [urljoin(app_url, paid_asset["url"]), PATCH_XYXY, FEATHER_XYXY])
        patch_raw = b64decode(content)
        patch_digest = digest(patch_raw)
        with Image.open(BytesIO(patch_raw)) as patch:
            assert patch.mode == "RGBA" and patch.size == (616, 815)
            alpha = patch.getchannel("A")
            opaque_pad = (FEATHER_XYXY[0], FEATHER_XYXY[1], patch.width-FEATHER_XYXY[2], patch.height-FEATHER_XYXY[3])
            assert alpha.crop(opaque_pad).getextrema() == (255, 255)
            left, top, _, _ = PATCH_XYXY
            original_opaque = paid_rgb.crop(tuple(val + shift for val, shift in
                                                  zip(opaque_pad, (left, top, left, top), strict=True)))
            assert ImageChops.difference(original_opaque, patch.convert("RGB").crop(opaque_pad)).getbbox() is None
        crop_asset = await ingest("fabric-source-only-feathered-cover.png", patch_raw)

        async def board(name, x):
            return (await tool("create_frame", {"name": name, "x": x, "y": 0, "width": SIDE, "height": SIDE}))["id"]

        async def place(asset, frame, coords, crop):
            x, y, w, h = coords
            norm = {name: val / SIDE for name, val in zip(("left", "top", "right", "bottom"), crop, strict=True)}
            return (await tool("place_image", {"id": asset["shape"], "frame": frame, "x": x,
                                               "y": y, "width": w, "height": h, "crop": norm}))["id"]

        async def export(frame):
            result = await tool("export_artboard", {"id": frame, "width": SIDE, "height": SIDE, "background": False})
            raw = await read_asset(result["url"])
            assert [result["width"], result["height"]] == [SIDE, SIDE] and digest(raw) == result["sha256"]
            with Image.open(BytesIO(raw)) as image:
                assert image.size == (SIDE, SIDE) and image.format == "PNG"
                return raw, image.convert("RGB")

        preview_box = (0, 0, SIDE, SIDE)
        control = await board("THREAD & WOOL · 居中裁切压力对照", 0)
        await place(paid_asset, control, preview_box, CENTER_CROP)
        control_raw, control_rgb = await export(control)
        local = await board("THREAD & WOOL · 样本书局部放大", 1220)
        base = await place(paid_asset, local, preview_box, preview_box)
        base_raw, base_rgb = await export(local)
        assert ImageChops.difference(paid_rgb, base_rgb).getbbox() is None
        # Full normalized crop for the independent alpha asset.
        layer = await place(crop_asset, local, LOCAL_XYWH, preview_box)
        derived_raw, derived_rgb = await export(local)
        changed = ImageChops.difference(derived_rgb, base_rgb)
        measured = changed.getbbox()
        x, y, w, h = LOCAL_XYWH
        assert measured and measured[0] >= x and measured[1] >= y and measured[2] <= x+w and measured[3] <= y+h
        assert changed.crop(RIGHT_PROPS).getbbox() is None
        geometry = projection(BOOK_XYXY, PATCH_XYXY, LOCAL_XYWH)
        assert .595 < share(geometry) < .605
        assert geometry[0] < BOOK_XYXY[0] and geometry[1] < BOOK_XYXY[1]
        assert geometry[2] > BOOK_XYXY[2] and geometry[3] > BOOK_XYXY[3]
        assert geometry[2] < RIGHT_PROPS[0]

        endpoint = urljoin(app_url, f"/api/comfyart/projects/{project}")
        await page.wait_for_function("""async ([url, ids]) => {
            const response = await fetch(url);
            const data = await response.json();
            return ids.every(id => data.document?.store?.[id]);
        }""", arg=[endpoint, [local, base, layer]])
        ws_forward.clear()
        mcp_commands._pages.clear()
        await page.goto(app_url + f"?project={project}")
        await page.wait_for_function("() => !!window.__caEditor")
        await _bind_open_project(page)
        assert await read_asset(paid_asset["url"]) == source and await read_asset(crop_asset["url"]) == patch_raw
        reopened, _ = await export(local)
        assert reopened == derived_raw
        await tool("focus", {"ids": [local]})
        await page.evaluate("() => { window.__caEditor.zoomToSelection({animation: {duration: 0}}); }")
        await page.wait_for_function("""ids => ids.every(id => {
            const image = document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
            return image?.complete && image.naturalWidth > 0;
        })""", arg=[base, layer])
        await page.screenshot(path=out / "native-local-reopened.jpg", type="jpeg", quality=85)
        assert not forbidden and not mock_ws["submits"] and not mock_ws["quotes"]
        control_rgb.save(out / "native-center-crop-preview.jpg", quality=92, optimize=True)
        (out / "native-book-local-1x.png").write_bytes(derived_raw)
        evidence = {
            "pins": PINS, "size": [SIDE, SIDE], "paid_original": PAID_SHA, "base_export": digest(base_raw),
            "archived_source_rgb_exact": True, "feathered_source_patch_sha256": patch_digest,
            "patch_source_bounds_xyxy": PATCH_XYXY, "patch_feather_px": FEATHER_XYXY,
            "book_source_bounds_xyxy": BOOK_XYXY, "book_source_rectangle_share": share(BOOK_XYXY),
            "central_crop_xyxy": CENTER_CROP, "central_crop_export_sha256": digest(control_raw),
            "central_crop_projected_share": share(projection(BOOK_XYXY, CENTER_CROP, preview_box)),
            "native_cover_layer_xywh": LOCAL_XYWH, "native_projected_cover_bounds": geometry,
            "native_projected_cover_share": share(geometry), "changed_bounds_xyxy": measured,
            "protected_right_region_xyxy": RIGHT_PROPS, "protected_right_region_changed_pixels": 0,
            "final_export_sha256": digest(derived_raw), "reopened_export_sha256": digest(reopened),
            "native_shapes_in_kept_artboard": 2, "scissor_tip_exists_in_paid_original": False,
            "scissor_tip_was_synthesized": False, "full_skill_hold": True,
            "provider_quotes": 0, "provider_submits": 0, "external_browser_requests": 0, "new_spend_usd": 0,
            "calls": calls,
        }
        (out / "receipt.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
