"""Replay the verified SONA neutral board and two editable native shadow layers."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
from urllib.parse import parse_qs, urljoin, urlsplit

import numpy as np
from PIL import Image
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing
import test_external_crop as canvas

PINS = [
    "4979982438716ca0af63fd257061ecaa30d119e0",
    "b4918bd4a1617a19e22850bf54dacd48c2b7a636",
    "7351364bed6c46eb7be4e45ab30eed365c72a7c1",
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


@pytest.mark.asyncio
async def test_shadow_native(local_app, mock_ws, ws_forward, monkeypatch):
    assert check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"],
                        text=True, stderr=-3).splitlines() == PINS
    source = SOURCE.read_bytes()
    expected = (BASELINE / "before-1x.png").read_bytes()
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
            await page.screenshot(path=OUT / name, type="jpeg", quality=84)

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
                (OUT/filename).write_bytes(data)
                return data, result

            await fixture_capture(page, "before-canvas.jpg")
            neutral, neutral_result = await export(page, "before-1x.png")
            assert neutral == expected
            before = await canvas.wait_saved(page,store_url,[photo,frame,upload["id"]],
                                              canvas.frame_delivery(neutral_result))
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
            revised, revised_result = await export(page, "after-1x.png")
            after = await canvas.wait_saved(page,store_url,[photo,frame,upload["id"],*layers],
                                             canvas.frame_delivery(revised_result))
            assert after[upload["id"]] == before[upload["id"]]
            assert after[photo] == before[photo]
            assert after[upload["assetId"]] == before[upload["assetId"]]
            assert all(after[key] == before[key] for key in texts)
            assert all(authored(after[key]) == authored(before[key]) for key in original)
            assert {key for key,s in after.items() if s.get("parentId")==frame} == (set(original)-{frame})|set(layers)
            ellipse, rect = (after[key] for key in layers)
            assert (ellipse["type"],ellipse["parentId"],ellipse["x"],ellipse["y"])==("ca-shape",frame,1168,404)
            assert (ellipse["props"]["kind"],ellipse["props"]["w"],ellipse["props"]["h"],ellipse["props"]["fillType"])==("ellipse",112,112,"radial")
            assert ellipse["props"]["stops"] == STOPS and not ellipse["props"].get("stroke")
            assert (rect["type"],rect["parentId"],rect["x"],rect["y"])==("ca-shape",frame,1252,404)
            assert (rect["props"]["kind"],rect["props"]["w"],rect["props"]["h"],rect["props"]["fill"])==("rect",28,112,"#EEF0F1")
            assert rect["index"] > ellipse["index"]
            bitmap = pixels(revised)
            delta = np.any(old_pixels != bitmap,axis=2)
            inside = np.zeros(delta.shape,dtype=bool)
            box(inside,MASK)[:]=True
            y, x = np.where(delta)
            difference = {"changed": len(x), "outside_mask": int(np.count_nonzero(delta & ~inside)),
                          "active_bbox": [int(x.min()),int(y.min()),int(x.max()+1),int(y.max()+1)] if len(x) else None,
                          "product_changed": int(np.count_nonzero(box(delta,PRODUCT))),
                          "margin_changed": int(np.count_nonzero(box(delta,MARGIN)))}
            Image.fromarray(np.where(delta,255,0).astype("uint8")).save(OUT/"pixel-diff-mask.png")
            shared.save("pixel-difference.json",{"approved_bbox":MASK,"product_bbox":PRODUCT,"margin_bbox":MARGIN,**difference})
            assert difference["changed"] and not (difference["outside_mask"] or difference["product_changed"] or difference["margin_changed"])
            await fixture_capture(page, "after-canvas.jpg")
            await context.close()
            ws_forward.clear()
            shared.mcp_commands._pages.clear()
            context, page = await open_page(project_url)
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))",
                                         arg=[frame,photo,upload["id"],*texts,*layers],timeout=20000)
            await page.locator(".lm-loader").wait_for(state="detached",timeout=12000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(canvas,"PUBLISHED_CROP_SHA",digest(revised))
            cold, elapsed = await canvas.ui_png(page, frame, SIZE, "cold-toolbar-1x", capture_options=True)
            assert cold == revised
            cold_state = await canvas.wait_saved(page,store_url,[photo,frame,upload["id"],*layers],
                                                   canvas.frame_delivery(revised_result))
            assert all(cold_state[key]==after[key] for key in [photo,upload["id"],*texts,*layers])
            assert cold_state[upload["assetId"]] == after[upload["assetId"]]
            await native(page, "delete_shapes", {"ids": layers})
            restored, _ = await export(page, "restored-1x.png")
            assert restored == neutral
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"])
            shared.save("receipt.json",{"pins":PINS,"original_photo":SOURCE_HASH,"before_png":digest(neutral),
                                       "first_after_png":digest(revised),"cold_toolbar_png":digest(cold),
                                       "restore_png":digest(restored),"toolbar_elapsed_ms":elapsed,
                                       "layers":[ellipse,rect],"kept_text_count":len(texts),
                                       "unchanged_photo_shape_asset_source":True,"geometry":difference,
                                       "media_quotes_uploads_submits":[0,0,0],
                                       "provider_calls":0,"new_provider_cost_usd":0})
        finally:
            await browser.close()
