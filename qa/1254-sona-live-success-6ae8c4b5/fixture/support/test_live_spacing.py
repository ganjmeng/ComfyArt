"""Live SONA spacing repair, with the measured typography and original photo frozen."""
from hashlib import sha256
from io import BytesIO
import json
import os
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from PIL import Image, ImageChops, ImageDraw
from playwright.async_api import async_playwright

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing
from test_live_delivery import SOURCE, SOURCE_SHA, SIZE, canvas_fixture, traced_live_model
from test_live_revision import BASELINE, png_bytes


NAV = ("概览 Overview", "声学 Acoustics", "规格 Specs")
THIRD = ("24 小时续航", "24h battery life")
CTA = ("立即购买 Buy", "查看规格 View specs")
# These are the three approved areas in 1× export coordinates, with a raster edge margin.
VERTICAL_ONLY = os.getenv("SONA_SPACING_PHASE") == "vertical-fit"
CHANGE_REGIONS = ((74, 524, 312, 565),) if VERTICAL_ONLY else (
    (190, 42, 720, 88), (74, 490, 312, 568), (280, 594, 554, 674),
)

MEASURE = """async ({frame, ids}) => {
  const editor = window.__caEditor
  editor.zoomToSelection({animation: {duration: 0}})
  await document.fonts.ready
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  const base = editor.getShapePageBounds(frame)
  return Object.fromEntries(ids.map(id => {
    const node = editor.getContainer().querySelector(`[data-shape-id="${CSS.escape(id)}"] .ca-text__box`)
    if (!node) throw new Error(`unmounted text ${id}`)
    const range = document.createRange()
    range.selectNodeContents(node)
    const lines = Array.from(range.getClientRects()).filter(rect => rect.width > 0 && rect.height > 0)
      .map(rect => {
        const a = editor.screenToPage({x: rect.left, y: rect.top})
        const b = editor.screenToPage({x: rect.right, y: rect.bottom})
        return [a.x - base.x, a.y - base.y, b.x - base.x, b.y - base.y]
      })
    return [id, lines]
  }))
}"""


def verify_pixels(before, after):
    diff = ImageChops.difference(before.convert("RGBA"), after.convert("RGBA"))
    accepted = Image.new("L", before.size, 0)
    pen = ImageDraw.Draw(accepted)
    for x0, y0, x1, y1 in CHANGE_REGIONS:
        pen.rectangle((x0, y0, x1 - 1, y1 - 1), fill=255)
    remaining = Image.composite(Image.new("RGBA", before.size), diff, accepted)
    assert remaining.getbbox(alpha_only=False) is None, remaining.getbbox(alpha_only=False)
    bounds = diff.getbbox(alpha_only=False)
    assert bounds is not None
    return bounds


def authored_record(shape):
    if shape["type"] != "ca-text":
        return shape
    # The text renderer persists measured height, and measured width for auto-sized
    # labels. Mounting the canvas at a new zoom can fill these values without edits.
    props = {key: value for key, value in shape["props"].items()
             if key != "h" and (key != "w" or not shape["props"]["autoSize"])}
    return {**shape, "props": props}


async def test_real_spacing(local_app, mock_ws, ws_forward, traced_live_model, monkeypatch):
    original = json.loads((BASELINE / "delivery-proof.json").read_text())
    before_png = (BASELINE / "model-export.png").read_bytes()
    records = original["frame_and_children"]
    frame, = [key for key in records if records[key]["type"] == "frame"]
    photo, = [key for key in records if records[key]["type"] == "image"]
    text_ids = {shape["props"]["text"]: key for key, shape in records.items() if shape["type"] == "ca-text"}
    line_geometry = (288, 641, 214, 1) if VERTICAL_ONLY else (288, 622, 148, 1)
    underline, = [key for key, shape in records.items() if shape["type"] == "ca-shape" and
                  (shape["x"], shape["y"], shape["props"]["w"], shape["props"]["h"]) == line_geometry]
    assert sha256(before_png).hexdigest() == original["png_sha256"]
    assert sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA
    measured = (*NAV, *THIRD, *CTA)
    receipts, blocked, calls = traced_live_model

    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
        try:
            context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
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
              editor.select(frame)
            }""", {"records": records, "frame": frame, "photo": photo})
            project = parse_qs(urlsplit(page.url).query)["project"][0]
            endpoint = urljoin(page.url, f"/api/comfyart/mcp?project={project}")
            store_url = urljoin(page.url, f"/api/comfyart/projects/{project}")

            async def measure():
                await page.evaluate("id => { window.__caEditor.select(id) }", frame)
                lines = await page.evaluate(MEASURE, {"frame": frame, "ids": [text_ids[label] for label in measured]})
                return {label: lines[text_ids[label]] for label in measured}

            baseline_export, _ = await canvas_fixture.public_export(page, endpoint, {
                "id": frame, "width": SIZE[0], "height": SIZE[1],
            })
            assert await png_bytes(page, baseline_export, frame, monkeypatch) == before_png
            before = await canvas_fixture.wait_saved(
                page, store_url, [photo, frame], canvas_fixture.frame_delivery(baseline_export),
            )
            before_layout = await measure()
            shared.save("before-layout.json", before_layout)
            prompt = """请精修 SONA Mini 2 当前 1280×720 可编辑画板，只改六个已有图层的位置或框宽，所有文字、字号、颜色、主按钮和商品原图沿用。仅调用 get_canvas、update_shapes、export_artboard，不拍截图、不做图、不新建图层。
这是排版标注，以画板左上角为原点，必须先在 get_canvas 里查到画板位置和六个真实图层 ID。update_shapes 的 x/y 是页面坐标，给画板左上角加上标注偏移，width 是图层宽。一次 updates 数组完成。
三条双语导航保留当前 y=52，依次把「概览 Overview」「声学 Acoustics」「规格 Specs」设为局部 x=200、380、570。把「24h battery life」设为局部 y=530。把「查看规格 View specs」的原框宽改为 248 并保持原位置和文字。找到该文字下方现有的深色 148×1 横线，将它设为局部 y=641、宽度=214，x 保持 288。其他一切保持原状，完成后导出当前画板 1280×720 的 1× PNG。"""
            if VERTICAL_ONLY:
                prompt = """请在当前 SONA Mini 2 的 1280×720 可编辑画板完成最后一处间距修订。只把已有英文文字「24h battery life」下移 2 个画板像素，y 从画板局部 530 改成 532。保持它的 x、内容、字号、字重、颜色和原生文字 ID。其他图层、CTA 和原图完全原样。请先使用 get_canvas 确认真实图层 ID，update_shapes 的 y 是页面坐标，可直接在读取的当前 y 上加 2。仅调用 get_canvas、update_shapes、export_artboard。get_canvas 已包含位置与文字；不调用 view_canvas，不拍截图，不生成图像。完成后导出当前画板 1280×720 的 1× PNG。"""
            await page.locator(".ca-composer__input").fill(prompt)
            async with page.expect_response(lambda response: response.request.method == "POST" and
                                            response.url.endswith("/send")) as sent:
                await page.locator("button.ca-composer__slot[data-slot=send]").click()
            response = await sent.value
            assert response.ok
            chat = urlsplit(response.url).path.split("/")[-2]

            def ended():
                messages = [msg for msg in shared.chat_store.list_messages(chat) if msg["role"] == "assistant"]
                return messages[-1] if messages and messages[-1]["status"] != "streaming" else None

            def exports():
                return [call["result"] for call in calls if call["name"] == "export_artboard" and call["ok"]]

            await shared._wait(lambda: exports() or ended(), timeout=120)
            assert exports(), ended()
            result = exports()[-1]
            revised = await png_bytes(page, result, frame, monkeypatch)
            (shared.OUT / "model-export.png").write_bytes(revised)
            final = await shared._wait(ended, timeout=45)
            shared.save("revision-message.json", final or {})
            state = await canvas_fixture.wait_saved(page, store_url, [photo, frame], canvas_fixture.frame_delivery(result))
            after_layout = await measure()
            shared.save("after-layout.json", after_layout)
            with Image.open(BytesIO(before_png)) as old_pixels, Image.open(BytesIO(revised)) as new_pixels:
                new_pixels.resize((640, 360), Image.Resampling.LANCZOS).save(shared.OUT / "model-export-640.png")
                box = verify_pixels(old_pixels, new_pixels)
            changed = [key for key in records if key != frame and
                       authored_record(before[key]) != authored_record(state[key])]
            allowed = ({text_ids[THIRD[1]]} if VERTICAL_ONLY else
                       {text_ids[label] for label in (*NAV, THIRD[1], CTA[1])} | {underline})
            assert set(changed) <= allowed, changed
            for key in changed:
                if state[key]["type"] == "ca-text":
                    assert {k: v for k, v in before[key]["props"].items() if k not in {"w", "h"}} == {
                        k: v for k, v in state[key]["props"].items() if k not in {"w", "h"}
                    }
            assert state[photo] == before[photo]
            assert {key for key, shape in state.items() if shape.get("parentId") == frame} == set(records) - {frame}
            assert all(len(after_layout[label]) == 1 for label in (*NAV, CTA[1]))
            nav_gaps = [round(after_layout[next_label][0][0] - after_layout[label][0][2], 2)
                        for label, next_label in zip(NAV, NAV[1:])]
            assert min(nav_gaps) >= 24, nav_gaps
            assert abs(after_layout[CTA[1]][0][1] - after_layout[CTA[0]][0][1]) <= 4
            assert state[underline]["y"] >= after_layout[CTA[1]][0][3] - 1
            assert state[underline]["props"]["w"] == 214
            assert state[text_ids[THIRD[1]]]["y"] == (532 if VERTICAL_ONLY else 530)
            third_spacing = after_layout[THIRD[1]][0][1] - after_layout[THIRD[0]][0][3]
            if VERTICAL_ONLY:
                assert third_spacing >= 4
            await canvas_fixture.reopen_project(page, f"{local_app}?project={project}", ws_forward, list(records))
            ui, elapsed = await canvas_fixture.ui_png(page, frame, SIZE, "toolbar-reopen")
            assert ui == revised
            done_frames = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                .filter(shape => shape.type === 'frame').map(shape => shape.id)""")
            assert done_frames == [frame]
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked)
            shared.save("spacing-proof.json", {
                "source_sha256": SOURCE_SHA, "baseline_sha256": original["png_sha256"], "export_sha256": result["sha256"],
                "approved_change_regions_1x": CHANGE_REGIONS, "changed_box": box, "outside_regions_rgba_changes": 0,
                "same_photo_shape": True, "unchanged_text_ids_and_style": True, "changes": changed,
                "before_text_rects_1x": before_layout, "after_text_rects_1x": after_layout, "navigation_gaps_1x": nav_gaps,
                "third_text_gap_1x": round(third_spacing, 2), "underline_width_1x": state[underline]["props"]["w"],
                "same_bytes_after_reopen": True, "toolbar_download_ms": elapsed,
                "agent_final_status": final["status"] if final else None, "language_receipts": receipts, "local_media_tasks": 0,
            })
            assert final and final["status"] == "done"
        finally:
            await browser.close()
