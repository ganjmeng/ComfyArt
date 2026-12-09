"""A protected native top-light layer on the previously accepted SONA shadow board."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
from urllib.parse import parse_qs, urljoin, urlsplit

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing
import test_external_crop as canvas

PINS = [
    "eeb3887955d1370b2a067c03f43f5b38f7113c69",
    "5337dc4ef6b6a72abfe73065805bd2d7d178c17a",
    "d97f6dc535852a6912faa0757e69d7127f85ca72",
]
BASELINE_HASH = "daf15e911e4ca89c1691044e6e8122c0ed43e99e5ce7bfa3de5cde9b9a6b1dd8"
SOURCE_HASH = "9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5"
BASELINE = Path(os.environ["SONA_BASELINE"])
SOURCE = Path(os.environ["SONA_PAID"])
OUT = Path(os.environ["PACKAGING_QA_OUT"])
SIZE = [1280, 720]
MASK = (1168, 404, 1252, 516)
MARGIN = (1252, 404, 1280, 516)
PRODUCT = (808, 228, 1060, 522)
PAPER = [238, 240, 241, 255]
BASE_A = Path(os.environ["SONA_BASE_A"])
BASE_A_SHA = "0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6"
LOVART = Path(os.environ["SONA_LOVART"])
LOVART_SHA = "179fa49207df01220307e4260ef7dd30a6f2f19fbaa2a4b3a77a298b0b4d7afe"
LOVART_FRAME = (640, 360, 1920, 1080)
LIGHT = (616, 134, 1252, 212)
CTA = (72, 584, 552, 654)
COPY = (62, 38, 611, 655)
Y_WEIGHTS = [0.2126, 0.7152, 0.0722]
LIGHT_STOPS = [{"offset": offset, "color": color} for offset, color in
               ((0, "#B5BABF99"), (.25, "#B5BABF73"), (.60, "#B5BABF2E"), (1, "#B5BABF00"))]
STOPS = [{"offset": offset, "color": color} for offset, color in
         ((0, "#A6A8AEB3"), (.52, "#A6A8AE99"), (.82, "#A6A8AE26"), (1, "#A6A8AE00"))]


def digest(data):
    return sha256(data).hexdigest()


def pixels(data):
    with Image.open(BytesIO(data)) as image:
        assert list(image.size) == SIZE and image.format == "PNG"
        return np.array(image.convert("RGBA"))


def box(data, bounds):
    left, top, right, bottom = bounds
    return data[top:bottom, left:right]


def authored(shape):
    return {name: value for name, value in shape.items() if name != "meta"}


def delivery(result):
    return {**canvas.frame_delivery(result), "content_revision": result["content_revision"]}


def q90(values):
    return round(float(np.percentile(values, 90)), 3)


def board_phone(board):
    return board.convert("RGB").resize((390, 219), Image.Resampling.LANCZOS)


def edge_metrics(board, y):
    data = np.asarray(board.convert("RGB")) @ Y_WEIGHTS
    before, after = data[y - 1, 730:1130], data[y, 730:1130]
    p = np.asarray(board_phone(board)) @ Y_WEIGHTS
    x0, x1 = int(730 * 390 / 1280), int(1130 * 390 / 1280)
    row = round(y * 219 / 720)
    visible = np.abs(np.diff(p[row - 2:row + 3, x0:x1], axis=0)).max(axis=0)
    return {"row_1x": y, "row_390": row, "p90_y_prime_1x": q90(np.abs(before - after)),
            "p90_y_prime_390": q90(visible), "x_native_half_open": [730, 1130]}


def comparison_images(left, baseline, result):
    bg = "#eae9e5"
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
    sheet = Image.new("RGB", (1190, 252), bg)
    draw = ImageDraw.Draw(sheet)
    for i, (name, board) in enumerate((("Lovart · stage-matched export", left),
                                       ("ComfyArt A · accepted two-layer shadow", baseline),
                                       ("ComfyArt B · top-light gradient", result))):
        x = 4 + 396 * i
        draw.text((x + 4, 7), name, fill="#242429", font=font)
        sheet.paste(board_phone(board), (x, 30))
    sheet.save(OUT/"same-stage-390-comparison.jpg", quality=96, optimize=True)
    detail = Image.new("RGB", (620, 3 * 127), bg)
    draw = ImageDraw.Draw(detail)
    for i, (name, board, y) in enumerate((("Lovart · top boundary", left, 140),
                                          ("A · accepted shadow", baseline, 134),
                                          ("B · independent top light", result, 134))):
        draw.text((8, 127*i + 3), name, fill="#242429", font=font)
        detail.paste(board.crop((624, y - 12, 1244, y + 80)).convert("RGB"), (0, 127*i + 30))
    detail.save(OUT/"native-top-strip-comparison.jpg", quality=97, optimize=True)


@pytest.mark.asyncio
async def test_native_top_light(local_app, mock_ws, ws_forward, monkeypatch):
    assert check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"],
                        text=True, stderr=-3).splitlines() == PINS
    source = SOURCE.read_bytes()
    accepted = BASE_A.read_bytes()
    left_original = LOVART.read_bytes()
    assert digest(accepted) == BASE_A_SHA and digest(left_original) == LOVART_SHA
    with Image.open(BytesIO(left_original)) as board:
        assert board.size == (2560, 1440) and board.format == "PNG"
        left = board.crop(LOVART_FRAME).convert("RGBA")
    expected = (BASELINE / "model-export.png").read_bytes()
    saved = json.loads((BASELINE / "delivery-proof.json").read_text())
    assert digest(source) == SOURCE_HASH
    assert digest(expected) == saved["png_sha256"] == BASELINE_HASH
    old_pixels = pixels(expected)
    assert np.all(box(old_pixels, MARGIN) == PAPER)
    original = saved["frame_and_children"]
    frame, = [key for key, value in original.items() if value["type"] == "frame"]
    photo, = [key for key, value in original.items() if value["type"] == "image"]
    texts = sorted(key for key, value in original.items() if value["type"] == "ca-text")
    assert len(texts) == 17

    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")

        async def open_page(url):
            context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                                service_workers="block", accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
            await page.route("**/api/userdata?dir=*", _listing)
            await page.goto(url)
            return context, page

        async def fixture_capture(page, name):
            await page.evaluate("""async id => {
                await document.fonts.ready;
                const editor = window.__caEditor;
                editor.zoomToBounds(editor.getShapePageBounds(id), {animation:{duration:0}});
                editor.selectNone();
                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
            }""", frame)
            await page.screenshot(path=OUT / name, type="jpeg", quality=89, mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")

        try:
            shared.write_settings(**{"enable-mcp": True, "memory-enabled": False, "proactive-memory": False,
                                    "proactive-skills": False, "proactive-review": False})
            context, page = await open_page(local_app)
            await page.get_by_test_id("rail-new").click()
            await page.locator(".ca-composer__input").wait_for(timeout=20000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(str(SOURCE))
            await page.wait_for_function(r"""() => window.__caEditor.getCurrentPageShapes().some(s =>
                s.type === 'image' && /\/view[?]/.test(window.__caEditor.getAsset(s.props.assetId)?.props.src || ''))""")
            upload = await page.evaluate("""({original, frame, photo}) => {
                const editor = window.__caEditor;
                const source = editor.getCurrentPageShapes().find(s => s.type === 'image');
                original[frame].parentId = editor.getCurrentPageId();
                delete original[frame].meta.exported;
                original[photo].props.assetId = source.props.assetId;
                editor.store.put(Object.values(original));
                return {id:source.id, assetId:source.props.assetId,
                        src:editor.getAsset(source.props.assetId).props.src};
            }""", {"original": original, "frame": frame, "photo": photo})
            uploaded = await page.request.get(canvas.view_link(page.url, upload["src"]), max_redirects=0)
            assert uploaded.ok and await uploaded.body() == source
            project, = parse_qs(urlsplit(page.url).query)["project"]
            project_url = f"{local_app}?project={project}"
            endpoint = urljoin(page.url, f"/api/comfyart/mcp?project={project}")
            store_url = urljoin(page.url, f"/api/comfyart/projects/{project}")
            replay_tools = []

            async def native(page, name, args):
                response = await page.request.post(endpoint, data={"jsonrpc": "2.0", "id": len(replay_tools) + 1,
                                            "method":"tools/call","params":{"name":name,"arguments":args}}, timeout=35000)
                reply = await response.json()
                assert response.ok and "error" not in reply and not reply["result"].get("isError"), (name, reply)
                result = json.loads(reply["result"]["content"][0]["text"])
                replay_tools.append({"name": name, "arguments": args, "result": result})
                shared.save("native-tools.json", replay_tools)
                return result

            async def export(page, filename):
                result = await native(page, "export_artboard", {"id": frame, "width":SIZE[0], "height":SIZE[1]})
                assert result["status"]=="done" and result["format"]=="png"
                fetched=await page.request.get(canvas.view_link(page.url,result["url"]), max_redirects=0)
                assert fetched.ok
                data=await fetched.body()
                assert digest(data)==result["sha256"]
                pixels(data)
                if filename:
                    (OUT/filename).write_bytes(data)
                return data, result

            await fixture_capture(page, "before-canvas.jpg")
            neutral, neutral_result = await export(page, None)
            assert neutral == expected
            before = await canvas.wait_saved(page,store_url,[photo,frame,upload["id"]],
                                              delivery(neutral_result))
            assert before[photo]["props"]["assetId"] == before[upload["id"]]["props"]["assetId"] == upload["assetId"]
            shared.save("baseline.json", {"source": SOURCE_HASH, "native_export": digest(neutral),
                                           "margin_bounds":MARGIN,"margin_rgba":PAPER,"texts":len(texts)})

            gradient = await native(page,"add_gradient_shape",{
                "frame":frame,"kind":"ellipse","x":1168,"y":404,"width":112,"height":112,
                "gradient":{"type":"radial","stops":STOPS},
            })
            cover = await native(page,"add_shape",{
                "frame":frame,"kind":"rect","x":1252,"y":404,"width":28,"height":112,"fill":"#EEF0F1",
            })
            layers = [gradient["id"],cover["id"]]
            assert len(set(layers)) == 2 and not (set(layers) & original.keys())
            a, a_result = await export(page, None)
            assert a == accepted and digest(a) == BASE_A_SHA
            old_state = await canvas.wait_saved(page, store_url, [photo, frame, upload["id"], *layers], delivery(a_result))
            await fixture_capture(page, "A-accepted-shadow-canvas.jpg")

            x0, y0, x1, y1 = LIGHT
            light_args = {"frame": frame, "kind": "rect", "x": x0, "y": y0, "width": x1-x0, "height": y1-y0,
                          "gradient": {"type": "linear", "angle": 90, "stops": LIGHT_STOPS}}
            light = (await native(page, "add_gradient_shape", light_args))["id"]
            revised, revised_result = await export(page, "B-top-light-1x.png")
            after = await canvas.wait_saved(page, store_url, [photo, frame, upload["id"], *layers, light], delivery(revised_result))
            protected = [upload["id"], upload["assetId"], *layers, *texts, photo]
            assert all(after[key] == old_state[key] for key in protected)
            assert all(authored(after[key]) == authored(old_state[key]) for key in original)
            assert {key for key,value in after.items() if value.get("parentId")==frame} == (set(original)-{frame})|set(layers)|{light}
            row = after[light]
            props = row["props"]
            assert (row["type"],row["parentId"],row["x"],row["y"]) == ("ca-shape",frame,x0,y0)
            assert (props["w"],props["h"],props["fillType"],props["angle"],props["stops"]) == (x1-x0,y1-y0,"linear",90,LIGHT_STOPS)
            assert not props.get("stroke")

            before_rgba, after_rgba = pixels(a), pixels(revised)
            delta = np.any(before_rgba != after_rgba, axis=2)
            inside = np.zeros(delta.shape,dtype=bool)
            box(inside,LIGHT)[:]=True
            yy,xx=np.where(delta)
            difference = {"changed": int(delta.sum()), "outside_mask": int(np.count_nonzero(delta & ~inside)),
                          "active_bbox": [int(xx.min()), int(yy.min()), int(xx.max()+1), int(yy.max()+1)],
                          "product_changed": int(np.count_nonzero(box(delta,PRODUCT))),
                          "cta_changed": int(np.count_nonzero(box(delta,CTA))),
                          "copy_region_changed": int(np.count_nonzero(box(delta,COPY))),
                          "shadow_tail_changed": int(np.count_nonzero(box(delta,MASK))),
                          "paper_margin_changed": int(np.count_nonzero(box(delta,MARGIN)))}
            assert difference["changed"] and all(not value for key,value in difference.items()
                                                 if key not in ("changed","active_bbox"))
            lift=(after_rgba[:, :, :3].astype(float)-before_rgba[:, :, :3]) @ Y_WEIGHTS
            lower_cut=lift[y1-1:y1+1, x0:x1]
            signed_row_step = np.diff(lift[y0:y1, x0:x1], axis=0)
            interior = np.abs(signed_row_step)
            row_median_step = np.abs(np.median(signed_row_step, axis=1))
            photo_est=np.asarray(Image.fromarray(before_rgba).convert("RGB")) @ Y_WEIGHTS
            new_est=np.asarray(Image.fromarray(after_rgba).convert("RGB")) @ Y_WEIGHTS
            edge_step_before=q90(np.abs(np.diff(photo_est[y0+1:y1+1, 730:1130],axis=0)))
            edge_step_after=q90(np.abs(np.diff(new_est[y0+1:y1+1, 730:1130],axis=0)))
            edges={"baseline_A":edge_metrics(Image.fromarray(before_rgba),134),
                   "candidate_B":edge_metrics(Image.fromarray(after_rgba),134),
                   "lovart_same_stage":edge_metrics(left,140),
                   "p99_interior_added_step_per_pixel": round(float(np.percentile(interior,99)),3),
                   "p99_interior_added_step_row_median": round(float(np.percentile(row_median_step,99)),3),
                   "interior_A_actual_step_p99": round(float(np.percentile(np.abs(np.diff(photo_est[y0:y1+1, x0:x1],axis=0)),99)),3),
                   "interior_B_actual_step_p99": round(float(np.percentile(np.abs(np.diff(new_est[y0:y1+1, x0:x1],axis=0)),99)),3),
                   "p99_lower_cut_added_step": round(float(np.percentile(np.abs(np.diff(lower_cut,axis=0)),99)),3),
                   "interior_A_actual_step_p90":edge_step_before,
                   "interior_B_actual_step_p90":edge_step_after}
            assert edges["candidate_B"]["p90_y_prime_1x"] <= 95
            assert edges["candidate_B"]["p90_y_prime_390"] < edges["baseline_A"]["p90_y_prime_390"]
            # An added horizontal band spans a row, unlike the existing source's per-pixel grain.
            assert edges["p99_interior_added_step_row_median"] <= 2 and edges["p99_lower_cut_added_step"] <= 1, edges
            assert edges["interior_B_actual_step_p99"] <= edges["interior_A_actual_step_p99"], edges
            comparison_images(left,Image.fromarray(before_rgba),Image.fromarray(after_rgba))
            Image.fromarray(np.where(delta,255,0).astype("uint8")).save(OUT/"pixel-diff-mask.png")
            shared.save("pixel-difference.json",{"allowed_region": LIGHT,"product":PRODUCT,"cta":CTA,"shadow_tail":MASK,**difference})
            shared.save("edge-measurements.json",edges)
            await fixture_capture(page, "B-top-light-canvas.jpg")
            await context.close()
            ws_forward.clear()
            shared.mcp_commands._pages.clear()
            context, page = await open_page(project_url)
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))",
                                         arg=[frame,photo,upload["id"],*texts,*layers,light],timeout=20000)
            await page.locator(".lm-loader").wait_for(state="detached",timeout=12000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(canvas,"PUBLISHED_CROP_SHA",digest(revised))
            cold, elapsed = await canvas.ui_png(page, frame, SIZE, "cold-toolbar-1x", capture_options=True)
            assert cold == revised
            (OUT/"cold-toolbar-1x.png").unlink()
            cold_state = await canvas.wait_saved(page,store_url,[photo,frame,upload["id"],*layers,light],
                                                   delivery(revised_result))
            assert all(cold_state[key]==after[key] for key in [*protected, light])
            await native(page, "delete_shapes", {"ids": [light]})
            restored, _ = await export(page, None)
            assert restored == a
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"])
            shared.save("receipt.json",{"pins":PINS,"original_photo":SOURCE_HASH,"neutral_export":digest(neutral),
                                       "accepted_A":digest(a),"candidate_B":digest(revised),"cold_toolbar":digest(cold),
                                       "restore_after_deleting_light":digest(restored),"retained_editable_text_count":len(texts),
                                       "baseline_lovart_png":LOVART_SHA,"lovart_inner_bounds":LOVART_FRAME,
                                       "width":SIZE[0],"height":SIZE[1],"new_shape":props,"tool_args":light_args,
                                       "after_content_revision":revised_result["content_revision"],"edge":edges,"geometry":difference,
                                       "media_quotes_uploads_submits":[0,0,0],"external_provider_requests":0,"new_provider_cost_usd":0})
        finally:
            await browser.close()
