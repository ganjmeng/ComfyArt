"""Rebuild the approved copy as editable text over the archived Lovart no-text original."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
from urllib.parse import urljoin

import numpy as np
from PIL import Image, ImageColor
from playwright.async_api import async_playwright

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward


CONFIG = json.loads(Path(__file__).with_name("layout.json").read_text())
OUT = Path(os.environ["YTBANNER_OUT"])
ARCHIVE = Path(os.environ["YTBANNER_ARCHIVE"])
CANVAS = tuple(CONFIG["canvas"])
ALLOWED = {"add_text", "create_frame", "export_artboard", "focus", "place_image", "update_shapes"}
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


def active_pixels(before, after, threshold=16):
    delta = np.abs(np.asarray(before, dtype=np.int16) - np.asarray(after, dtype=np.int16))
    return delta.max(axis=2) >= threshold


def graphic_pixels(image):
    values = np.asarray(image, dtype=np.int32)
    luma = (values[:, :, 0] * 299 + values[:, :, 1] * 587 + values[:, :, 2] * 114) // 1000
    return (luma < 170) | (values.max(axis=2) - values.min(axis=2) > 70)


def contrast(color, backdrop):
    def luminance(values):
        values = np.asarray(values) / 255
        values = np.where(values <= .04045, values / 12.92, ((values + .055) / 1.055) ** 2.4)
        return values @ np.array([.2126, .7152, .0722])
    text_light = luminance(ImageColor.getrgb(color))
    behind = luminance(backdrop)
    return float(((np.maximum(text_light, behind) + .05) / (np.minimum(text_light, behind) + .05)).min())


def projected_preview(image, width):
    crop = image.crop(CONFIG["mobile_crop"])
    return crop.resize((width, round(crop.height * width / crop.width)), Image.Resampling.LANCZOS)


def review(before, after, bands, colors=None):
    full_ink = active_pixels(before, after)
    graphic = graphic_pixels(before)
    records = []
    for i, (low, high) in enumerate(bands):
        y, x = np.where(full_ink[low:high])
        assert len(x), (low, high)
        box = [int(x.min()), int(y.min()) + low, int(x.max()) + 1, int(y.max()) + low + 1]
        common = int(np.count_nonzero(full_ink[low:high] & graphic[low:high]))
        metrics = {"copy": CONFIG["lines"][i]["text"], "bounds": box,
                   "physical_ink_height_px": box[3] - box[1], "visible_ink_pixels": len(x),
                   "visible_ink_on_graphic_pixels": common}
        if colors:
            backdrop = np.asarray(before)[y+low, x]
            metrics["minimum_color_contrast"] = round(contrast(colors[i], backdrop), 3)
        for width in (320, 390):
            previous, current = (projected_preview(item, width) for item in (before, after))
            left, top, right, bottom = CONFIG["mobile_crop"]
            y0 = round((box[1] - top) * current.height / (bottom - top))
            y1 = round((box[3] - top) * current.height / (bottom - top))
            x0 = round((box[0] - left) * width / (right - left))
            x1 = round((box[2] - left) * width / (right - left))
            region = active_pixels(previous, current)[max(0, y0-2):y1+2, max(0, x0-2):x1+2]
            rows = np.flatnonzero(region.any(axis=1))
            assert len(rows)
            metrics[f"mobile_{width}_ink_height_px"] = int(rows[-1] - rows[0] + 1)
        records.append(metrics)
    return records


async def test_real_archived_banner_reopens_as_editable_three_line_artboard(app_url, mock_ws, ws_forward):
    assert os.environ["GATE"] == "1"
    assert check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == CONFIG["pins"]
    base = original("911/lovart-ai/youtube-channel-banner/step-2-original.png", "left_blank_sha256", (2048, 1152))
    original("911/lovart-ai/youtube-channel-banner/step-1-original.png", "left_board_sha256", (2048, 1152))
    original("qa/1110-youtube-paid-board-1d06dd0c/supplier-original.png", "right_board_sha256", CANVAS)
    legacy = original("qa/youtube-banner-833169d/lossless-rgb/06-final.png", "baseline_sha256", CANVAS)
    write_settings(**{"enable-mcp": True})
    calls = Counter()
    async with async_playwright() as runtime:
        browser = await runtime.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US",
                                            service_workers="block", accept_downloads=True)
        await context.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        try:
            await page.goto(app_url + "?project=yebai-youtube-editable-safe-banner&new=1")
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

            async def call(name, arguments):
                assert name in ALLOWED
                calls[name] += 1
                response = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": sum(calls.values()), "method": "tools/call",
                    "params": {"name": name, "arguments": arguments}}, timeout=35000)
                assert response.ok, (name, response.status)
                result = (await response.json())["result"]
                assert not result.get("isError"), (name, result)
                return json.loads(next(item["text"] for item in result["content"] if item["type"] == "text"))

            async def export(frame):
                report = await call("export_artboard", {"id": frame, "width": CANVAS[0], "height": CANVAS[1]})
                assert report["id"] == frame and report["status"] == "done"
                response = await page.request.get(urljoin(app_url, report["url"]))
                data = await response.body()
                assert response.ok and digest(data) == report["sha256"]
                with Image.open(BytesIO(data)) as image:
                    assert image.format == "PNG" and image.size == CANVAS
                    image.verify()
                return data

            old_source = (await page.evaluate(STATE, [source]))[source]
            asset_url = urljoin(app_url, old_source["asset"]["src"])
            assert await (await page.request.get(asset_url)).body() == base
            frame = (await call("create_frame", {"name": "Loomi Studio · editable review", "x": 1800, "y": 220,
                                                "width": CANVAS[0], "height": CANVAS[1]}))["id"]
            backing = (await call("place_image", {"id": source, "frame": frame, "x": 0, "y": 0,
                         "width": CANVAS[0], "height": CANVAS[1],
                         "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1}}))["id"]
            clean = await export(frame)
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

            initial = await export(frame)
            await call("update_shapes", {"updates": [{"id": ids[-1], "text": "每周二更新"}]})
            after_edit = await page.evaluate(STATE, tracked)
            assert after_edit[ids[-1]]["props"]["text"] == "每周二更新"
            assert all(after_edit[key] == finished[key] for key in tracked if key != ids[-1])
            edit_pixels = active_pixels(rgb(initial), rgb(await export(frame)), threshold=1)
            schedule_start, schedule_end = CONFIG["lines"][-1]["band"]
            assert edit_pixels.any() and not edit_pixels[:schedule_start].any() and not edit_pixels[schedule_end:].any()
            edit_change = int(edit_pixels.sum())
            await call("update_shapes", {"updates": [{"id": ids[-1], "text": CONFIG["lines"][-1]["text"]}]})
            assert await export(frame) == initial

            before, candidate, baseline = rgb(clean), rgb(initial), rgb(legacy)
            native_metrics = review(before, candidate, [line["band"] for line in CONFIG["lines"]],
                                    [line["color"] for line in CONFIG["lines"]])
            baseline_metrics = review(rgb(base).resize(CANVAS, Image.Resampling.LANCZOS),
                                      baseline, CONFIG["baseline_bands"])
            dx = active_pixels(before, candidate, threshold=1)
            l, t, r, b = CONFIG["strict_region"]
            in_core = np.zeros(dx.shape, dtype=bool)
            in_core[t:b, l:r] = True
            assert not np.any(dx & ~in_core)
            tested = {"native": native_metrics, "baseline": baseline_metrics,
                      "all_differences_inside_strict_region": True}
            (OUT / "pixels.json").write_text(json.dumps(tested, ensure_ascii=False, indent=2)+"\n")
            assert all(row["visible_ink_on_graphic_pixels"] == 0 for row in native_metrics), native_metrics
            assert all(row["minimum_color_contrast"] >= 4.5 for row in native_metrics), native_metrics
            for width in (320, 390):
                key = f"mobile_{width}_ink_height_px"
                assert all(after[key] > before_row[key] for after, before_row in zip(native_metrics, baseline_metrics)), tested
                for title, image in (("baseline", baseline), ("candidate", candidate)):
                    projected_preview(image, width).save(OUT / f"{width}-{title}.png")

            backend = urljoin(app_url, f"/api/comfyart/projects/{project}")
            for _ in range(80):
                current = await page.request.get(backend)
                assert current.ok
                records = (await current.json())["document"]["store"]
                if all(id in records for id in tracked) and records[ids[-1]]["props"]["text"] == CONFIG["lines"][-1]["text"]:
                    break
                await page.wait_for_timeout(150)
            else:
                raise AssertionError("Editable artboard did not persist")
            await page.close()
            ws_forward.clear()
            page = await context.new_page()
            await page.goto(f"{app_url}?project={project}")
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))", arg=tracked)
            await page.locator(".lm-loader").wait_for(state="hidden")
            await _bind_open_project(page)
            await page.evaluate("() => document.fonts.ready")
            assert await page.evaluate(STATE, tracked) == finished
            assert await (await page.request.get(asset_url)).body() == base
            await call("focus", {"ids": [frame]})
            await page.wait_for_function("""id=>{
                const node = document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`)
                return node?.complete && node.naturalWidth > 0
            }""", arg=backing)
            await page.screenshot(path=OUT / "reopened-native-artboard.jpg", type="jpeg", quality=90)
            await page.locator(".ca-top").get_by_role("button", name="Export", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="Export options")
            await dialog.get_by_role("button", name="1x", exact=True).click()
            async with page.expect_download() as next_download:
                await dialog.get_by_role("button", name="Export", exact=True).click()
            download = await next_download.value
            assert (await download.path()).read_bytes() == initial
            assert not mock_ws["quotes"] and not mock_ws["submits"]
            (OUT / "native-editable-banner.png").write_bytes(initial)
            receipt = {
                "scope": "editable ComfyArt review on archived Lovart A/A blank artwork",
                "source_pins": CONFIG["pins"], "size": CANVAS, "archive_sha256": {
                    key: CONFIG[key] for key in ("left_board_sha256", "left_blank_sha256", "right_board_sha256", "baseline_sha256")
                },
                "left_historical_answer": ["A", "A"], "right_historical_answer": None, "right_final_review": "HOLD",
                "editable_text_layers": 3, "updated_and_restored": True, "source_matches_after_reopen": True,
                "schedule_edit_changed_pixels": edit_change, "schedule_edit_outside_its_band_pixels": 0,
                "reopened_ui_1x_sha256": digest(initial), "supplier_quotes": 0, "supplier_submissions": 0,
                "supplier_spend_usd": 0, "shared_tool_calls": dict(calls), **tested,
            }
            (OUT / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+"\n")
        finally:
            await browser.close()
