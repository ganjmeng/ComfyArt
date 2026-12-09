"""Replay the exact native hero, then let the real model revise its existing text."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from PIL import Image, ImageChops
from playwright.async_api import async_playwright

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing
from test_live_delivery import SOURCE, SOURCE_SHA, SIZE, canvas_fixture, traced_live_model


BASELINE = Path(os.environ["SONA_REVISION_BASELINE"])
TYPE_TARGETS = {
    "概览 Overview": 22, "声学 Acoustics": 22, "规格 Specs": 22,
    "铝镁合金声学腔体": 24, "360° 全向声场": 24, "24 小时续航": 24,
    "Al-Mg enclosure": 20, "Omnidirectional sound": 20, "24h battery life": 20,
    "立即购买 Buy": 22, "查看规格 View specs": 22,
}


async def png_bytes(page, receipt, frame, monkeypatch):
    monkeypatch.setattr(canvas_fixture, "PUBLISHED_CROP_SHA", receipt["sha256"])
    return await canvas_fixture.mcp_png(page, receipt, frame, SIZE)


async def test_model_revises_native_hero_while_protecting_the_photo(local_app, mock_ws, ws_forward,
                                                                   traced_live_model, monkeypatch):
    saved_proof = json.loads((BASELINE / "delivery-proof.json").read_text())
    before_png = (BASELINE / "model-export.png").read_bytes()
    reference = saved_proof["frame_and_children"]
    frame, = [key for key, record in reference.items() if record["type"] == "frame"]
    photo, = [key for key, record in reference.items() if record["type"] == "image"]
    assert sha256(before_png).hexdigest() == saved_proof["png_sha256"]
    assert sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA
    receipts, blocked, calls = traced_live_model
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
        try:
            context = await browser.new_context(viewport={"width":1440,"height":900}, locale="zh-CN",
                                                service_workers="block", accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
            await page.route("**/api/userdata?dir=*", _listing)
            await page.goto(local_app)
            await page.get_by_test_id("rail-new").click()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            await page.locator(".ca-dock input[type=file][accept*=image]").set_input_files(str(SOURCE))
            await page.wait_for_function(r"""() => window.__caEditor.getCurrentPageShapes().some(s =>
                s.type === 'image' && /\/view[?]/.test(window.__caEditor.getAsset(s.props.assetId)?.props.src || ''))""")
            await page.evaluate("""({records, frame, photo}) => {
              const editor = window.__caEditor
              const source = editor.getCurrentPageShapes().find(s => s.type === 'image')
              records[frame].parentId = editor.getCurrentPageId()
              delete records[frame].meta.exported
              records[photo].props.assetId = source.props.assetId
              editor.store.put(Object.values(records))
              editor.selectNone()
            }""", {"records":reference, "frame":frame, "photo":photo})
            project = parse_qs(urlsplit(page.url).query)["project"][0]
            endpoint = urljoin(page.url, f"/api/comfyart/mcp?project={project}")
            store_url = urljoin(page.url, f"/api/comfyart/projects/{project}")
            baseline_export, _ = await canvas_fixture.public_export(
                page, endpoint, {"id":frame, "width":SIZE[0], "height":SIZE[1]},
            )
            restored = await png_bytes(page, baseline_export, frame, monkeypatch)
            assert restored == before_png, "the reopened fixture must be byte-identical before edits"
            baseline_state = await canvas_fixture.wait_saved(
                page, store_url, [photo, frame], canvas_fixture.frame_delivery(baseline_export),
            )
            name = reference[frame]["props"]["name"]
            await page.locator(".ca-composer__input").fill(f"""精修当前画板「{name}」，保留唯一原图和画板，尺寸 1280×720。
本轮只调现有文字的字号和字重，不改其他内容。使用 get_canvas 读原生文字图层与当前字号，不调用 view_canvas、截图工具或任何新建、删除工具。不调用图片生成。
使用专用的 style_text 修改已有文字，每次提供画布返回的真实文字 id 和必须的 font_size，可在同一答复并列调用。更新三条导航至至少 22px，三条中文卖点至至少 24px、对应英文至至少 20px，两条 CTA 至至少 22px。文字内容、主标题、现有按钮形状和原图不变。必要时用 update_shapes 只移动相邻英文说明，留出中文的高度。完成后导出此画板同尺寸 1× PNG，然后直接汇报。""")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as submitted:
                await page.locator("button.ca-composer__slot[data-slot=send]").click()
            response = await submitted.value
            assert response.ok
            chat_id = urlsplit(response.url).path.split("/")[-2]

            def ended():
                messages = [m for m in shared.chat_store.list_messages(chat_id) if m["role"] == "assistant"]
                return messages[-1] if messages and messages[-1]["status"] != "streaming" else None

            def exports():
                return [call["result"] for call in calls if call["name"] == "export_artboard" and call["ok"]]

            await shared._wait(lambda: exports() or ended(), timeout=225)
            assert exports(), ended()
            result = exports()[-1]
            revised = await png_bytes(page, result, frame, monkeypatch)
            assert revised != before_png
            (shared.OUT / "model-export.png").write_bytes(revised)
            final = await shared._wait(ended, timeout=75)
            shared.save("revision-message.json", final or {})
            state = await canvas_fixture.wait_saved(page, store_url, [photo, frame], canvas_fixture.frame_delivery(result))
            assert state[photo] == baseline_state[photo]
            with Image.open(BytesIO(before_png)) as before, Image.open(BytesIO(revised)) as after:
                box = ImageChops.difference(before.convert("RGBA"), after.convert("RGBA")).getbbox(alpha_only=False)
                after.resize((640,360), Image.Resampling.LANCZOS).save(shared.OUT / "model-export-640.png")
            ids = [key for key, shape in state.items() if shape.get("parentId") == frame]
            await canvas_fixture.reopen_project(page, f"{local_app}?project={project}", ws_forward, [frame, *ids])
            ui, elapsed = await canvas_fixture.ui_png(page, frame, SIZE, "toolbar-reopen")
            assert ui == revised
            done_frames = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                .filter(shape => shape.type === 'frame').map(shape => shape.id)""")
            assert done_frames == [frame]
            texts = {state[key]["props"]["text"]: state[key]["props"]["size"] for key in ids if state[key]["type"] == "ca-text"}
            old_text_ids = {key for key, shape in reference.items() if shape["type"] == "ca-text"}
            new_text_ids = {key for key in ids if state[key]["type"] == "ca-text"}
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked)
            shared.save("revision-proof.json", {
                "source_sha256": SOURCE_SHA, "baseline_sha256": saved_proof["png_sha256"],
                "export_sha256": result["sha256"], "all_pixel_changes_bounds_at_1280": box,
                "same_photo_shape": True, "right_half_pixels_unchanged": box is not None and box[2] <= 640,
                "same_bytes_after_reopen": True, "toolbar_download_ms":elapsed, "agent_final_status":final["status"] if final else None,
                "font_sizes": texts, "unchanged_text_ids": old_text_ids == new_text_ids,
                "language_receipts": receipts, "local_media_tasks": 0,
            })
            assert box is not None and box[2] <= 640, box
            assert old_text_ids == new_text_ids
            assert all(texts.get(label, 0) >= size for label, size in TYPE_TARGETS.items()), texts
            assert final and final["status"] == "done"
        finally:
            await browser.close()
