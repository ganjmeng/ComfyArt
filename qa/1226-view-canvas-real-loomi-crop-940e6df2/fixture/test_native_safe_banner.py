"""Validate shared MCP artboard crop against 1x PNG on the archived real Loomi banner."""

from base64 import b64decode
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageChops, ImageDraw, ImageFont
from playwright.async_api import async_playwright

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward


CONFIG = json.loads(Path(__file__).with_name("layout.json").read_text())
OUT = Path(os.environ["YTBANNER_OUT"])
ARCHIVE = Path(os.environ["YTBANNER_ARCHIVE"])
CANVAS = tuple(CONFIG["canvas"])
ALLOWED = {"add_text", "create_frame", "export_artboard", "place_image", "view_canvas"}
LIMITS = {2048: (1546, 423), 320: (320, 88), 390: (390, 107)}
CROP_BOX = tuple(CONFIG["mobile_crop"])
CROP = dict(zip(("x", "y", "width", "height"), (*CROP_BOX[:2], 1546, 423), strict=True))
DELIVERY = "id => window.__caEditor.getShape(id).meta.exported ?? null"
STATE = """ids => {
    const editor = window.__caEditor
    return Object.fromEntries(ids.map(id => {
      const s = editor.getShape(id)
      const asset = s.props.assetId && editor.getAsset(s.props.assetId)
      const props = {...s.props}
      // Text height is measured by the mounted editor. Its rendered result is checked by the PNG.
      if (s.type === 'ca-text') delete props.h
      return [id, {id:s.id, type:s.type, x:s.x, y:s.y, parent:s.parentId, props,
        asset:asset ? {id:asset.id, src:asset.props.src, w:asset.props.w, h:asset.props.h} : null}]
    }))
}"""


def digest(data):
    return sha256(data).hexdigest()


def original(relative, key, dimensions):
    data = (ARCHIVE / relative).read_bytes()
    assert digest(data) == CONFIG[key]
    with Image.open(BytesIO(data)) as im:
        assert im.size == dimensions and im.format == "PNG"
        im.verify()
    return data


def rgb(data):
    return Image.open(BytesIO(data)).convert("RGB")


def compact_comparison(previews):
    sheet = Image.new("RGB", (831, 490), "#edf3f7")
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.truetype("DejaVuSans-Bold.ttf", 21)
    label = ImageFont.truetype("DejaVuSans.ttf", 15)
    draw.text((23, 13), "Loomi Studio · same-artboard export preview", fill="#183451", font=title)
    draw.text((23, 47), "MCP 1× crop · source region 1546 × 423 · displayed at 785 px wide",
              fill="#334e66", font=label)
    exact = rgb(previews[2048])
    exact.thumbnail((785, 220), Image.Resampling.LANCZOS)
    sheet.paste(exact, (23, 75))
    for limit, x in ((320, 23), (390, 407)):
        w, h = LIMITS[limit]
        draw.text((x, 308), f"MCP preview · {w} × {h} actual pixels", fill="#183451", font=label)
        sheet.paste(rgb(previews[limit]), (x, 337))
    draw.text((23, 464), "Archived Lovart blank plus editable ComfyArt copy. Platform publication still pending.",
              fill="#334e66", font=label)
    sheet.save(OUT / "loomi-mcp-crop-comparison.png", optimize=True)


async def test_real_banner_crop_matches_export_before_and_after_reopen(app_url, mock_ws, ws_forward, monkeypatch):
    from ComfyArt.api import wavespeed

    supplier_uploads = []
    async def reject_upload(*args, **kwargs):
        supplier_uploads.append(True)
        raise AssertionError("No supplier upload belongs to preview or export")

    monkeypatch.setattr(wavespeed, "_upload", reject_upload)
    assert os.environ["GATE"] == "1"
    assert check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == CONFIG["pins"]
    base = original("911/lovart-ai/youtube-channel-banner/step-2-original.png", "left_blank_sha256", (2048, 1152))
    original("911/lovart-ai/youtube-channel-banner/step-1-original.png", "left_board_sha256", (2048, 1152))
    original("qa/1110-youtube-paid-board-1d06dd0c/supplier-original.png", "right_board_sha256", CANVAS)
    original("qa/youtube-banner-833169d/lossless-rgb/06-final.png", "baseline_sha256", CANVAS)
    write_settings(**{"enable-mcp": True})
    calls = Counter()
    async with async_playwright() as runtime:
        browser = await runtime.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US",
                                                device_scale_factor=2,
                                            service_workers="block", accept_downloads=True)
        await context.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        try:
            await page.goto(app_url + "?project=loomi-export-review-real-crop&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            project, _ = await _bind_open_project(page)
            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({
                "name": "lovart-archived-no-text.png", "mimeType": "image/png", "buffer": base})
            placed_source = await page.wait_for_function("""() => {
                const editor = window.__caEditor;
                return editor.getCurrentPageShapes().find(s => s.type === 'image' &&
                    editor.getAsset(s.props.assetId)?.props.src)?.id;
            }""")
            source = await placed_source.json_value()
            endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
            uploads = []
            context.on("request", lambda req: uploads.append(urlsplit(req.url).path)
                       if req.method == "POST" and urlsplit(req.url).path == "/api/upload/image" else None)

            async def call(name, arguments):
                assert name in ALLOWED
                calls[name] += 1
                response = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": sum(calls.values()), "method": "tools/call",
                    "params": {"name": name, "arguments": arguments}}, timeout=35000)
                assert response.ok, (name, response.status)
                result = (await response.json())["result"]
                assert not result.get("isError"), (name, result)
                metadata = json.loads(next(item["text"] for item in result["content"] if item["type"] == "text"))
                if name != "view_canvas":
                    return metadata
                [image] = [item for item in result["content"] if item["type"] == "image"]
                assert image["mimeType"] == "image/png"
                return metadata, b64decode(image["data"], validate=True)

            async def export(frame):
                report = await call("export_artboard", {"id": frame, "width": CANVAS[0], "height": CANVAS[1]})
                assert report["id"] == frame and report["status"] == "done"
                response = await page.request.get(urljoin(app_url, report["url"]))
                data = await response.body()
                assert response.ok and digest(data) == report["sha256"]
                with Image.open(BytesIO(data)) as image:
                    assert image.format == "PNG" and image.size == CANVAS
                    image.verify()
                return data, urljoin(app_url, report["url"])

            old_source = (await page.evaluate(STATE, [source]))[source]
            asset_url = urljoin(app_url, old_source["asset"]["src"])
            assert await (await page.request.get(asset_url)).body() == base
            frame = (await call("create_frame", {"name": "Loomi Studio · editable review", "x": 1800, "y": 220,
                                                "width": CANVAS[0], "height": CANVAS[1]}))["id"]
            backing = (await call("place_image", {"id": source, "frame": frame, "x": 0, "y": 0,
                         "width": CANVAS[0], "height": CANVAS[1],
                         "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1}}))["id"]
            ids = []
            for line in CONFIG["lines"]:
                args = {k: v for k, v in line.items() if k != "band"}
                ids.append((await call("add_text", {**args, "frame": frame, "align": "left"}))["id"])
            await page.evaluate("() => document.fonts.ready")
            tracked = [source, frame, backing, *ids]
            finished = await page.evaluate(STATE, tracked)
            assert finished[source] == old_source and finished[backing]["asset"] == old_source["asset"]
            assert [finished[key]["props"]["text"] for key in ids] == [line["text"] for line in CONFIG["lines"]]
            assert all(finished[key]["type"] == "ca-text" and finished[key]["parent"] == frame for key in ids)
            assert [finished[key]["props"]["weight"] for key in ids] == [line["font_weight"] for line in CONFIG["lines"]]

            async def previews():
                before_delivery = await page.evaluate(DELIVERY, frame)
                before_scene = await page.evaluate(STATE, tracked)
                before_uploads = len(uploads)
                receipts, images = {}, {}
                for max_px, size in LIMITS.items():
                    meta, data = await call("view_canvas", {"ids": [frame], "crop": CROP, "max_px": max_px})
                    expected = {
                        "id": frame, "width": size[0], "height": size[1],
                        "source_width": 2560, "source_height": 1440, "crop": CROP,
                        "bounds": {"x": 2307, "y": 728, "width": 1546, "height": 423},
                    }
                    assert meta == expected, meta
                    with Image.open(BytesIO(data)) as im:
                        assert im.format == "PNG" and im.size == size
                        im.verify()
                    receipts[max_px] = {key: val for key, val in meta.items() if key != "id"}
                    receipts[max_px]["sha256"] = digest(data)
                    images[max_px] = data
                assert await page.evaluate(DELIVERY, frame) == before_delivery
                assert await page.evaluate(STATE, tracked) == before_scene
                assert len(uploads) == before_uploads
                return receipts, images

            assert await page.evaluate(DELIVERY, frame) is None
            initial_receipts, initial_images = await previews()
            assert await page.evaluate(DELIVERY, frame) is None

            final, export_url = await export(frame)
            full = rgb(final)
            crop_ref = full.crop(CROP_BOX)
            assert ImageChops.difference(crop_ref, rgb(initial_images[2048])).getbbox() is None
            # Build the small reference pixels independently from the freshly
            # exported PNG, using the documented browser resampling settings.
            for limit in (320, 390):
                ref = await page.evaluate("""async ({url, crop, dims}) => {
                    const direct = await createImageBitmap(await (await fetch(url)).blob());
                    try {
                        const canvas = document.createElement('canvas');
                        [canvas.width, canvas.height] = dims;
                        const context = canvas.getContext('2d');
                        context.imageSmoothingQuality = 'high';
                        context.drawImage(direct, crop.x, crop.y, crop.width, crop.height,
                                          0, 0, canvas.width, canvas.height);
                        return canvas.toDataURL('image/png').split(',', 2)[1];
                    } finally { direct.close(); }
                }""", {"url": export_url, "crop": CROP, "dims": LIMITS[limit]})
                assert ImageChops.difference(rgb(b64decode(ref)), rgb(initial_images[limit])).getbbox() is None
            delivery_state = await page.evaluate(DELIVERY, frame)
            assert delivery_state and delivery_state["width"] == CANVAS[0] and delivery_state["height"] == CANVAS[1]

            backend = urljoin(app_url, f"/api/comfyart/projects/{project}")
            for _ in range(80):
                saved = await page.request.get(backend)
                assert saved.ok
                stored = (await saved.json())["document"]["store"]
                if all(key in stored for key in tracked) and stored[frame]["meta"].get("exported") == delivery_state:
                    break
                await page.wait_for_timeout(150)
            else:
                raise AssertionError("Editable frame with intended delivery did not persist")
            await page.close()
            ws_forward.clear()
            page = await context.new_page()
            await page.goto(f"{app_url}?project={project}")
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))", arg=tracked)
            await page.locator(".lm-loader").wait_for(state="hidden")
            await _bind_open_project(page)
            await page.evaluate("() => document.fonts.ready")
            assert await page.evaluate(STATE, tracked) == finished
            assert await page.evaluate(DELIVERY, frame) == delivery_state
            assert await (await page.request.get(asset_url)).body() == base
            reopened_receipts, reopened_images = await previews()
            assert reopened_receipts == initial_receipts
            assert reopened_images == initial_images
            saved = await page.request.get(backend)
            assert (await saved.json())["document"]["store"][frame]["meta"]["exported"] == delivery_state
            assert not mock_ws["quotes"] and not mock_ws["submits"] and not supplier_uploads
            assert calls["view_canvas"] == 6 and calls["export_artboard"] == 1 and len(uploads) == 1
            for limit, data in initial_images.items():
                (OUT / f"mcp-crop-{LIMITS[limit][0]}.png").write_bytes(data)
            compact_comparison(initial_images)
            receipt = {
                "scope": "MCP artboard preview of editable ComfyArt copy on the archived left Lovart A/A blank",
                "source_pins": CONFIG["pins"],
                "source_asset_sha256": digest(base),
                "prior_editable_full_png_sha256": CONFIG["earlier_editable_export_sha256"],
                "new_export_1x_sha256": digest(final),
                "full_png_matches_prior_editable_archive": digest(final) == CONFIG["earlier_editable_export_sha256"],
                "source_size": list(CANVAS), "source_crop_half_open": list(CROP_BOX),
                "mcp_previews": initial_receipts,
                "rgb_difference_pixels_vs_fresh_1x_crop": 0,
                "mobile_rgb_difference_pixels_vs_browser_scaled_fresh_1x_crop": {"320": 0, "390": 0},
                "read_only_preview_before_any_export": True,
                "read_only_preview_after_reopen_with_existing_delivery": True,
                "all_preview_pngs_byte_identical_after_cold_reopen": True,
                "source_matches_after_reopen": True, "editable_text_layers": 3,
                "left_historical_direction_answer": ["A", "A"], "right_historical_direction_answer": None,
                "right_final_review": "HOLD", "actual_youtube_platform_crop_verified": False,
                "shared_tool_calls": dict(calls), "local_export_uploads": len(uploads),
                "supplier_quotes": 0, "supplier_submissions": 0, "supplier_uploads": 0, "supplier_spend_usd": 0,
                "comparison_png_sha256": digest((OUT / "loomi-mcp-crop-comparison.png").read_bytes()),
            }
            (OUT / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+"\n")
        finally:
            await browser.close()
