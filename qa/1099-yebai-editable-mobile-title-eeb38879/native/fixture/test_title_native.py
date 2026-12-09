"""Editable native title, bounded retouch, and byte-stable cold reopen."""

import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import numpy as np
from PIL import Image
from playwright.async_api import async_playwright, expect

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project, ws_forward
from test_e2e_comment_edit import app_url, mock_ws
from patch import OLD_INK, PATCH, ROI, SIZE, SOURCE_SHA, box, image, layer


COPY = "城市微徒步 · 下班后的三公里"
TITLE = [
    {"text": "城市微徒步 ·", "x": 137, "y": 531, "width": 850, "font_size": 110,
     "font": "Noto Sans CJK SC", "font_weight": 650, "color": "#f2f1ef", "align": "left"},
    {"text": "下班后的三公里", "x": 137, "y": 645, "width": 850, "font_size": 110,
     "font": "Noto Sans CJK SC", "font_weight": 650, "color": "#f2f1ef", "align": "left"},
]


def digest(data):
    return sha256(data).hexdigest()


async def fetch(page, url):
    absolute = urljoin(page.url, url)
    assert urlsplit(absolute).hostname == "127.0.0.1"
    reply = await page.request.get(absolute, max_redirects=0)
    assert reply.ok
    return await reply.body()


async def upload(page, filename, content, x):
    before = await page.evaluate("() => window.__caEditor.getCurrentPageShapes().map(s => s.id)")
    await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({
        "name": filename, "mimeType": "image/png", "buffer": content})
    shape = await (await page.wait_for_function(r"""before => {
        const editor = window.__caEditor;
        return editor.getCurrentPageShapes().find(s => s.type === "image" && !before.includes(s.id)
            && /\/view[?]/.test(editor.getAsset(s.props.assetId)?.props.src || ""));
    }""", arg=before)).json_value()
    await page.evaluate("""({id, x}) => { window.__caEditor.updateShape({id, type:"image", x, y:0}); }""",
                        {"id": shape["id"], "x": x})
    rel = await page.evaluate("id => window.__caEditor.getAsset(id).props.src", shape["props"]["assetId"])
    assert await fetch(page, rel) == content
    return {"shape": shape["id"], "asset": shape["props"]["assetId"], "url": rel}


def changed(source, target, guard):
    diff = np.any(np.asarray(image(source)) != np.asarray(image(target)), axis=2)
    x, y, right, bottom = guard
    outside = int(diff.sum() - diff[y:bottom, x:right].sum())
    return {"changed_px": int(diff.sum()), "outside_px": outside, "bbox": box(diff)}


def native_phone(raw):
    return image(raw).resize((390, 520), Image.Resampling.LANCZOS).convert("RGB")


def mobile_rows(above, blank, native):
    before, cleared, after = [np.asarray(native_phone(png).convert("L"), dtype=np.int16) for png in (above, blank, native)]
    low = 33
    high = 292
    y0 = 139
    y1 = 200
    old_ink = (before[y0:y1, low:high] >= 168) & (before[y0:y1, low:high] - cleared[y0:y1, low:high] >= 52)
    text_ink = (after[y0:y1, low:high] >= 168) & (after[y0:y1, low:high] - cleared[y0:y1, low:high] >= 52)
    occupied = np.flatnonzero(np.any(text_ink, axis=1))
    spans = [(int(part[0]), int(part[-1] + 1)) for part in np.split(occupied, np.flatnonzero(np.diff(occupied) > 1) + 1) if len(part)]
    return {"phone_pixels": [390, 520], "old_height": box(old_ink)[3] - box(old_ink)[1],
            "lines": [{"top": a + y0, "bottom": b + y0, "ink_height": b - a,
                       "ink_left": low + box(text_ink[a:b])[0], "ink_right": low + box(text_ink[a:b])[2]}
                      for a, b in spans]}


async def test_native_local_title_reflow(app_url, mock_ws, ws_forward, monkeypatch):
    write_settings(**{"enable-mcp": True})
    monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))
    out = Path(os.environ["MANUAL_QUOTE_OUT"])
    source = Path(os.environ["YEB_TITLE_INPUT"]).read_bytes()
    assert digest(source) == SOURCE_SHA
    assert " ".join(row["text"] for row in TITLE) == COPY
    patch, recipe = layer(source)
    (out / "title-sky-patch.png").write_bytes(patch)
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins[0] == os.environ["YEB_PINNED_HEAD"]
    x, y, right, bottom = PATCH
    placement = {"x": x, "y": y, "width": right - x, "height": bottom - y,
                 "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1}}
    geometry = {"patch": {"size": [right - x, bottom - y], "sha256": digest(patch), "place_image": placement,
                          "source_read_bounds": [x, y, right, bottom], "rendering": recipe},
                "add_text": TITLE, "allowed_change_rect": ROI, "old_glyph_bbox": OLD_INK, "title": COPY,
                "pins": pins, "original_sha256": SOURCE_SHA, "frame_pixels": SIZE}
    (out / "locked-layout.json").write_text(json.dumps(geometry, ensure_ascii=False, indent=2) + "\n")
    async with async_playwright() as p:
        browser = await p.chromium.launch()

        async def open_project(url):
            context = await browser.new_context(viewport={"width": 1350, "height": 980}, locale="zh-CN",
                                                service_workers="block", accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light');localStorage.setItem('comfyart.e2e','1')")
            await page.goto(url)
            await page.locator(".ca-composer__input").wait_for(timeout=12000)
            return context, page

        context, page = await open_project(app_url + "?project=p1099editableTitle&new=1")
        try:
            project, _ = await _bind_open_project(page)
            project_url = app_url + f"?project={project}"
            endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
            backend = urljoin(app_url, f"/api/comfyart/projects/{project}")
            calls = []

            async def tool(name, args):
                calls.append(name)
                response = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": len(calls), "method": "tools/call",
                    "params": {"name": name, "arguments": args},
                }, timeout=35000)
                body = await response.json()
                assert response.ok and "error" not in body and not body["result"].get("isError"), body
                return json.loads(body["result"]["content"][0]["text"])

            base = await upload(page, "yebai-retained-original.png", source, -1920)
            overlay = await upload(page, "yebai-title-sky-patch.png", patch, -3350)
            frame = (await tool("create_frame", {"name": "野白电台 · 标题可编辑版",
                                               "width": SIZE[0], "height": SIZE[1], "x": 0, "y": 0}))["id"]
            original = (await tool("place_image", {"id": base["shape"], "frame": frame,
                "x": 0, "y": 0, "width": SIZE[0], "height": SIZE[1],
                "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1}}))["id"]

            async def render():
                await page.evaluate("() => document.fonts.ready")
                result = await tool("export_artboard", {"id": frame, "width": SIZE[0], "height": SIZE[1]})
                assert result["status"] == "done" and result["format"] == "png"
                raw = await fetch(page, result["url"])
                assert digest(raw) == result["sha256"]
                image(raw)
                return raw, result

            baseline, _ = await render()
            baseline_diff = changed(source, baseline, ROI)
            assert baseline_diff["changed_px"] == 0, baseline_diff
            patch_shape = (await tool("place_image", {**placement, "id": overlay["shape"], "frame": frame}))["id"]
            blank, _ = await render()
            cleared_diff = changed(baseline, blank, PATCH)
            assert cleared_diff["changed_px"] > 10_000 and cleared_diff["outside_px"] == 0, cleared_diff
            clear = np.asarray(image(blank).convert("L"))[y:bottom, x:right]
            assert int(np.count_nonzero(clear >= 150)) == 0

            text_ids = [(await tool("add_text", {**spec, "frame": frame}))["id"] for spec in TITLE]
            delivered, live = await render()
            final_diff = changed(baseline, delivered, ROI)
            live_phone = mobile_rows(baseline, blank, delivered)
            (out / "candidate-measure.json").write_text(json.dumps({"native_diff": final_diff, "phone": live_phone},
                                                                  ensure_ascii=False, indent=2) + "\n")
            (out / "right-editable-title-1x.png").write_bytes(delivered)
            pair = Image.new("RGB", (796, 520), "#ebebed")
            pair.paste(native_phone(baseline), (0, 0))
            pair.paste(native_phone(delivered), (406, 0))
            pair.save(out / "mobile-390px-before-after.png")
            strip = (ROI[0]-12, ROI[1]-16, ROI[2]+12, ROI[3]+10)
            comparison = Image.new("RGB", (strip[2] - strip[0], (strip[3] - strip[1]) * 3 + 20), "#101722")
            for i, raw in enumerate((baseline, blank, delivered)):
                comparison.paste(image(raw).crop(strip).convert("RGB"), (0, (strip[3] - strip[1] + 10) * i))
            comparison.save(out / "native-title-source-clear-edit.png")
            assert final_diff["changed_px"] > 15_000 and final_diff["outside_px"] == 0, final_diff
            assert len(live_phone["lines"]) == 2 and all(row["ink_height"] >= 24 for row in live_phone["lines"]), live_phone

            audit = [base["shape"], original, overlay["shape"], patch_shape, frame, *text_ids]
            saved = None
            async with asyncio.timeout(25):
                while saved is None:
                    response = await page.request.get(backend)
                    if response.ok:
                        candidate = (await response.json())["document"]
                        records = candidate["store"]
                        if all(id_ in records for id_ in audit) and (
                            records[frame]["meta"].get("exported", {}).get("content_revision") == live["content_revision"]
                        ):
                            saved = candidate
                    await asyncio.sleep(.10)
            (out / "project-document.json").write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n")
            assert all(saved["store"][id_]["type"] == "ca-text" for id_ in text_ids)
            assert [saved["store"][id_]["props"]["text"] for id_ in text_ids] == [row["text"] for row in TITLE]
            await page.evaluate("""id => {
                const editor = window.__caEditor;
                editor.select(id);
                editor.zoomToSelection({animation:{duration:0}});
                editor.selectNone();
            }""", frame)
            await expect(page.locator(".ca-text__box").filter(has_text="下班后的三公里")).to_be_visible()
            await page.screenshot(path=out / "native-editable-artboard.jpg", quality=91, animations="disabled",
                                  mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")
            await context.close()
            ws_forward.clear()
            mcp_commands._pages.clear()
            context, page = await open_project(project_url)
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))", arg=audit)
            await _bind_open_project(page)
            await page.evaluate("() => document.fonts.ready")
            assert await fetch(page, base["url"]) == source
            assert await fetch(page, overlay["url"]) == patch
            await page.evaluate("id => { window.__caEditor.select(id); }", frame)
            await page.get_by_title("导出画板", exact=True).click()
            modal = page.locator(".ca-modal__card").filter(has_text="导出选项")
            await modal.get_by_role("button", name="PNG", exact=True).click()
            await modal.get_by_role("button", name="1x", exact=True).click()
            await modal.get_by_role("checkbox").uncheck()
            await page.screenshot(path=out / "cold-toolbar-1x.jpg", quality=91, animations="disabled",
                                  mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")
            async with page.expect_download() as file:
                await modal.get_by_role("button", name="导出", exact=True).click()
            cold = Path(await (await file.value).path()).read_bytes()
            assert cold == delivered

            control = text_ids[-1]
            await tool("update_shapes", {"updates": [{"id": control, "text": "下班后的二公里"}]})
            await expect(page.locator(".ca-text__box").filter(has_text="下班后的二公里")).to_be_visible()
            changed_copy, _ = await render()
            assert digest(changed_copy) != digest(delivered) and changed(delivered, changed_copy, ROI)["outside_px"] == 0
            await tool("update_shapes", {"updates": [{"id": control, "text": TITLE[-1]["text"]}]})
            assert (await render())[0] == delivered

            assert not (mock_ws["quotes"] or mock_ws["submits"])
            receipt = {**geometry, "old_raster_baseline_diff": baseline_diff, "clear_old_title_diff": cleared_diff,
                       "native_diff": final_diff, "phone": live_phone, "title_layer_type": "ca-text",
                       "shared_tool_calls": calls, "true_edit_then_restore": True,
                       "native_export_sha256": digest(delivered), "cold_toolbar_sha256": digest(cold),
                       "content_revision": live["content_revision"], "source_and_patch_byte_equal_on_reopen": True,
                       "outside_supplier_requests": 0, "job_count": 0, "actual_spend_usd": "0"}
            (out / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        finally:
            await browser.close()
