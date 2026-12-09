"""Read-only shared crops of the archived editable LinkedIn C comparison board."""

from base64 import b64decode
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
from urllib.parse import parse_qs, urljoin, urlsplit

from PIL import Image, ImageChops, ImageDraw, ImageFont
from playwright.async_api import async_playwright

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward


CONFIG = json.loads(Path(__file__).with_name("layout.json").read_text())
OUT = Path(os.environ["LINKEDIN_OUT"])
ARCHIVE = Path(os.environ["LINKEDIN_ARCHIVE"])
GRID = Path(os.environ["LINKEDIN_GRID"])
CANVAS = tuple(CONFIG["canvas"])
CROP_SIZE = tuple(CONFIG["crop_size"])
OFFSETS = tuple(CONFIG["crop_offsets"])
LIMITS = {1332: CROP_SIZE, 320: (320, 95), 390: (390, 116)}
PROJECT = "review-linkedin-c-crop-827fd93a"
GET_STATE = """ids => {
    const editor = window.__caEditor;
    return Object.fromEntries(ids.map(id => {
      const shape = editor.getShape(id);
      const props = {...shape.props};
      // Font measurement is transient; its actual output is checked by the PNG.
      if (shape.type === 'ca-text') delete props.h;
      return [id,{type:shape.type,x:shape.x,y:shape.y,parent:shape.parentId,props}];
    }));
}"""
DELIVERY = "id => window.__caEditor.getShape(id).meta.exported ?? null"
BROWSER_REFERENCE = """async ({url, crop, dims}) => {
    const response = await fetch(url);
    if (!response.ok) throw new Error('Native 1x export unavailable');
    const image = await createImageBitmap(await response.blob());
    try {
        const canvas = document.createElement('canvas');
        [canvas.width, canvas.height] = dims;
        const context = canvas.getContext('2d');
        context.imageSmoothingQuality = 'high';
        context.drawImage(image, crop.x, crop.y, crop.width, crop.height,
            0, 0, canvas.width, canvas.height);
        return canvas.toDataURL('image/png').split(',')[1];
    } finally { image.close(); }
}"""


def checked(path, key, dimensions=None, media_type="PNG"):
    data = path.read_bytes()
    assert sha256(data).hexdigest() == CONFIG[key], path
    if dimensions:
        with Image.open(BytesIO(data)) as image:
            assert image.size == dimensions and image.format == media_type
            image.verify()
    return data


def picture(data, mode="RGBA"):
    return Image.open(BytesIO(data)).convert(mode)


def equal_pixels(a, b):
    # Per-band comparison also checks RGB when alpha itself is equal.
    assert a.size == b.size
    assert all(band.getbbox() is None for band in ImageChops.difference(a, b).split())


def make_comparison(images, left):
    # Historical JPEG stays unchanged. Trim 16px per side for a common 4:1 comparator only.
    left_normalized = picture(left, "RGB").crop(CONFIG["lovart_normalization_crop"]).resize(
        CANVAS, Image.Resampling.LANCZOS
    )
    font = ImageFont.truetype("DejaVuSans.ttf", 13)
    title = ImageFont.truetype("DejaVuSans-Bold.ttf", 20)
    for offset in OFFSETS:
        sheet = Image.new("RGB", (842, 410), "#eff3f7")
        draw = ImageDraw.Draw(sheet)
        draw.text((21, 12), f"LinkedIn C · fixed 1332px source crop at x = {offset}", font=title, fill="#163148")
        draw.text((21, 48), "Lovart · historical selected C (normalized 4:1)", font=font, fill="#253d51")
        draw.text((439, 48), "ComfyArt · independent C preview (unselected)", font=font, fill="#253d51")
        for width, top in ((320, 95), (390, 218)):
            w, h = LIMITS[width]
            left_cell = left_normalized.crop((offset, 0, offset + CROP_SIZE[0], CROP_SIZE[1])).resize(
                (w, h), Image.Resampling.LANCZOS
            )
            sheet.paste(left_cell, (21, top))
            sheet.paste(picture(images[(offset, width)], "RGB"), (439, top))
            draw.text((21, top - 19), f"{w} × {h}px · left archive simulation", font=font, fill="#475e71")
            draw.text((439, top - 19), f"{w} × {h}px · actual shared MCP PNG", font=font, fill="#475e71")
        draw.text((21, 360), "Unmasked simulated crops. The actual viewport and direction have separate acceptance.",
                  font=font, fill="#475e71")
        sheet.save(OUT / f"linkedin-c-x{offset}-comparison.jpg", quality=90, optimize=True, subsampling=0)

    src = picture(images[(252, 1332)], "RGB")
    x1, y1, x2, y2 = CONFIG["viewport_avatar_reservation"]
    ImageDraw.Draw(src).rectangle((x1, y1, x2 - 1, y2 - 1), fill="#566c85")
    sheet = Image.new("RGB", (777, 195), "#eff3f7")
    draw = ImageDraw.Draw(sheet)
    draw.text((20, 10), "Viewport avatar simulation · crop x = 252",
              font=title, fill="#163148")
    for width, x in ((320, 20), (390, 359)):
        sheet.paste(src.resize(LIMITS[width], Image.Resampling.LANCZOS), (x, 47))
        draw.text((x, 167), f"{width}px · temporary test overlay", font=font, fill="#475e71")
    sheet.save(OUT / "linkedin-avatar-reservation-simulation.jpg", quality=90, optimize=True, subsampling=0)


async def test_archived_linkedin_c_crop_matches_1x_and_reopens(app_url, mock_ws, ws_forward, monkeypatch):
    from ComfyArt.api import wavespeed

    supplier_uploads = []

    async def reject_upload(*args, **kwargs):
        supplier_uploads.append(True)
        raise AssertionError("No supplier upload belongs to the crop fixture")

    monkeypatch.setattr(wavespeed, "_upload", reject_upload)
    assert os.environ["GATE"] == "1"
    assert check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"],
                        text=True, stderr=None).splitlines() == CONFIG["pins"]
    paid = checked(ARCHIVE / "qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png",
                   "paid_direction_board_sha256", (2048, 1536))
    left = checked(ARCHIVE / "911/lovart-ai/linkedin-banner/final-original.jpeg",
                   "lovart_final_sha256", (4128, 1024), "JPEG")
    frozen_png = checked(GRID / "direction-c-viewport-grid.png", "artboard_sha256", CANVAS)
    historical = json.loads(checked(GRID / "receipt.json", "historical_receipt_sha256"))
    assert historical["preview_sha256"] == CONFIG["artboard_sha256"]
    assert historical["right_direction_answer"] is None and historical["final_delivery_accepted"] is False
    snapshot = json.loads(checked(GRID / "project-snapshot.json", "snapshot_sha256"))
    store = snapshot["document"]["store"]
    [frame] = [key for key, value in store.items() if value.get("type") == "frame"]
    [asset] = [value for value in store.values() if value.get("typeName") == "asset"]
    asset_url = urljoin(app_url, asset["props"]["src"])
    query = parse_qs(urlsplit(asset_url).query)
    file_name = query["filename"][0]
    assert file_name == "archived-paid-board.png"
    assert query["type"] == ["input"] and query["subfolder"] == ["comfyart"]
    assert [store[frame][field] for field in ("x", "y")] == CONFIG["canvas_origin"]
    assert store[frame]["rotation"] == 0 and [store[frame]["props"][k] for k in ("w", "h")] == list(CANVAS)
    tracked = [frame, *[key for key, shape in store.items() if shape.get("parentId") == frame]]
    texts = [key for key in tracked if store[key].get("type") == "ca-text"]
    assert {store[key]["props"]["text"] for key in texts} == set(CONFIG["copy"]) and len(texts) == 3
    [texture] = [store[key] for key in tracked if store[key].get("type") == "image"]
    assert texture["props"]["assetId"] == asset["id"]
    crop_normalized = texture["props"]["crop"]
    assert [round(crop_normalized[side][axis] * size)
            for side in ("topLeft", "bottomRight") for axis, size in (("x", 2048), ("y", 1536))] == CONFIG["texture_crop"]
    # Mount the existing artboard in an isolated project with no prior export.
    assert store[frame].get("meta", {}).pop("exported")["width"] == CANVAS[0]
    write_settings(**{"enable-mcp": True})
    calls = Counter()
    async with async_playwright() as runtime:
        browser = await runtime.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900},
                                            locale="en-US", device_scale_factor=2,
                                            service_workers="block", accept_downloads=True)
        await context.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        direct_uploads = 0
        observed_browser_uploads = []
        context.on("request", lambda req: observed_browser_uploads.append(req.url)
                   if req.method == "POST" and urlsplit(req.url).path == "/api/upload/image" else None)
        try:
            uploaded = await context.request.post(urljoin(app_url, "/api/upload/image"), multipart={
                "image": {"name": file_name, "mimeType": "image/png", "buffer": paid},
                "subfolder": "comfyart", "type": "input",
            })
            assert uploaded.ok and (await uploaded.json())["name"] == file_name
            direct_uploads += 1
            assert await (await context.request.get(asset_url)).body() == paid
            backend = urljoin(app_url, f"/api/comfyart/projects/{PROJECT}")
            mounted = await context.request.put(backend, data={"snapshot": snapshot, "name": "Archived C geometry replay"})
            assert mounted.ok

            async def open_editor():
                page = await context.new_page()
                await page.goto(f"{app_url}?project={PROJECT}")
                await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))", arg=tracked)
                await page.locator(".lm-loader").wait_for(state="hidden")
                assert (await _bind_open_project(page))[0] == PROJECT
                await page.evaluate("() => document.fonts.ready")
                return page

            page = await open_editor()
            endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={PROJECT}")

            async def call(name, arguments):
                assert name in {"view_canvas", "export_artboard", "focus"}
                calls[name] += 1
                response = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": sum(calls.values()), "method": "tools/call",
                    "params": {"name": name, "arguments": arguments}}, timeout=35000)
                assert response.ok, (name, response.status)
                result = (await response.json())["result"]
                assert not result.get("isError"), (name, result)
                data = json.loads(next(item["text"] for item in result["content"] if item["type"] == "text"))
                if name != "view_canvas":
                    return data
                [image] = [item for item in result["content"] if item["type"] == "image"]
                assert image["mimeType"] == "image/png"
                return data, b64decode(image["data"], validate=True)

            settled = await page.evaluate(GET_STATE, tracked)
            assert {settled[key]["props"]["text"] for key in texts} == set(CONFIG["copy"])
            assert all(settled[key]["parent"] == frame for key in texts)
            assert await page.evaluate(DELIVERY, frame) is None

            async def previews():
                initial_meta = await page.evaluate(DELIVERY, frame)
                upload_count = len(observed_browser_uploads)
                results, raws = {}, {}
                for offset in OFFSETS:
                    crop = {"x": offset, "y": 0, "width": CROP_SIZE[0], "height": CROP_SIZE[1]}
                    for limit, dims in LIMITS.items():
                        metadata, data = await call("view_canvas", {"ids": [frame], "crop": crop, "max_px": limit})
                        bounds = {"x": CONFIG["canvas_origin"][0] + offset, "y": CONFIG["canvas_origin"][1],
                                  "width": CROP_SIZE[0], "height": CROP_SIZE[1]}
                        assert metadata == {"id": frame, "width": dims[0], "height": dims[1],
                                            "source_width": CANVAS[0], "source_height": CANVAS[1],
                                            "crop": crop, "bounds": bounds}, metadata
                        assert picture(data).size == dims
                        results[(offset, limit)] = {**metadata, "sha256": sha256(data).hexdigest()}
                        raws[(offset, limit)] = data
                assert len(observed_browser_uploads) == upload_count
                assert await page.evaluate(DELIVERY, frame) == initial_meta
                assert await page.evaluate(GET_STATE, tracked) == settled
                return results, raws

            reports, images = await previews()
            assert await page.evaluate(DELIVERY, frame) is None
            report = await call("export_artboard", {"id": frame, "width": CANVAS[0], "height": CANVAS[1]})
            assert report["id"] == frame and report["format"] == "png" and report["status"] == "done"
            url = urljoin(app_url, report["url"])
            response = await page.request.get(url)
            live_png = await response.body()
            assert response.ok and sha256(live_png).hexdigest() == report["sha256"]
            live = picture(live_png)
            equal_pixels(live, picture(frozen_png))
            for (offset, limit), data in images.items():
                crop = reports[(offset, limit)]["crop"]
                if limit == 1332:
                    reference = live.crop((offset, 0, offset + CROP_SIZE[0], CROP_SIZE[1]))
                else:
                    raw = await page.evaluate(BROWSER_REFERENCE, {"url": url, "crop": crop, "dims": LIMITS[limit]})
                    reference = picture(b64decode(raw, validate=True))
                equal_pixels(reference, picture(data))

            delivery = await page.evaluate(DELIVERY, frame)
            assert delivery["width"] == CANVAS[0] and delivery["height"] == CANVAS[1]
            for _ in range(80):
                saved = await page.request.get(backend)
                assert saved.ok
                saved_store = (await saved.json())["document"]["store"]
                if saved_store[frame]["meta"].get("exported") == delivery:
                    break
                await page.wait_for_timeout(125)
            else:
                raise AssertionError("Current delivery metadata did not persist")
            await page.close()
            ws_forward.clear()
            page = await open_editor()
            assert await (await page.request.get(asset_url)).body() == paid
            assert await page.evaluate(DELIVERY, frame) == delivery
            assert await page.evaluate(GET_STATE, tracked) == settled
            reopened_reports, reopened_images = await previews()
            assert reopened_reports == reports and reopened_images == images
            assert calls["view_canvas"] == 12 and calls["export_artboard"] == 1
            assert direct_uploads == 1 and len(observed_browser_uploads) == 1
            assert not mock_ws["quotes"] and not mock_ws["submits"] and not supplier_uploads
            for (offset, limit), data in images.items():
                (OUT / f"mcp-crop-x{offset}-{limit}.png").write_bytes(data)
            await call("focus", {"ids": [frame]})
            await page.evaluate("window.__caEditor.selectNone()")
            await page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            await page.screenshot(path=OUT / "linkedin-reopened-canvas.jpg", type="jpeg", quality=88)
            make_comparison(images, left)
            frozen_viewport = historical["candidate_viewport_stress"]
            prior_right_stress = {width: {name: line["height_px"] for name, line in samples["252"].items()}
                                  for width, samples in frozen_viewport["resampled_display_ink"].items()}
            receipt = {
                "scope": "archived local editable C preview, isolated native crop replay",
                "candidate_pins": CONFIG["pins"],
                "provenance": {key: CONFIG[key] for key in CONFIG
                               if key.endswith("sha256") or key == "publication"},
                "right_direction_answer": None, "right_final_status": "HOLD",
                "lovart_historical_selected_label": "方向 C 差异化信号",
                "actual_linkedin_viewport_or_publication_verified": False,
                "portrait_input_present": False, "avatar_overlay_diagnostic_only": True,
                "source_viewbox": list(CANVAS), "paid_source_crop": CONFIG["texture_crop"],
                "archived_viewport_mask": CONFIG["viewport_avatar_reservation"],
                "legacy_ink_note": "Pillow max-channel difference threshold 16; original-grid receipt, not MCP interpolator",
                "archived_mask_stress_passing_windows": frozen_viewport["passing_positions"],
                "archived_mask_stress_tested_windows": frozen_viewport["tested_positions"],
                "archived_x252_ink_px": prior_right_stress,
                "new_native_1x_sha256": sha256(live_png).hexdigest(),
                "native_1x_bytes_equal_archived_png": live_png == frozen_png,
                "native_1x_rgba_difference_pixels_vs_archived_png": 0,
                "raw_mcp_crop_receipts": [reports[key] for key in sorted(reports)],
                "exact_crops_rgba_difference_pixels_vs_fresh_1x": 0,
                "mobile_crops_rgba_difference_pixels_vs_independent_chromium_resizing": 0,
                "raw_crops_byte_identical_after_project_reopen": True,
                "rendered_project_shape_and_asset_identity_unchanged": True,
                "preview_read_only_before_and_after_native_export": True,
                "preview_local_upload_count": 0, "local_original_hydration_uploads": direct_uploads,
                "local_explicit_export_uploads": len(observed_browser_uploads),
                "editable_native_text_layers": len(texts), "shared_tool_calls": dict(calls),
                "supplier_quotes": 0, "supplier_submits": 0, "supplier_uploads": 0, "supplier_cost_usd": 0,
            }
            (OUT / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        finally:
            await browser.close()
