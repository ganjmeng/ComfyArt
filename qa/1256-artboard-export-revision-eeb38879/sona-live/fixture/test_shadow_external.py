"""Deliver two reversible SONA finishing layers through an imported Skill and live text-only Composer."""
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
from urllib.parse import parse_qs, urljoin, urlsplit
from zipfile import ZipFile, ZipInfo

import aiohttp

import numpy as np
from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing
import test_external_crop as canvas
from test_live_delivery import MODEL, traced_live_model
from test_live_product import run_composer

PIN_OBJECT = json.loads(Path(os.environ["SONA_CANDIDATE_PINS"]).read_text())
PINS = [PIN_OBJECT[key] for key in ("head", "tree", "dist")]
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


AFTER_HASH = "0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6"
FIXTURE_ARGS = Path(__file__).with_name("shadow-actions.json")
SLUG = "editable-photo-shadow-finishing"
TITLE = "Editable Photo Shadow Finishing"
SKILL = """---
name: Editable Photo Shadow Finishing
description: Make a localized, reversible photo-shadow correction with editable canvas layers.
---

Read frame and layer geometry before editing. Preserve the original photo asset,
its authored placement, and existing editable layers. Use the approved local
coordinates and colors in the brief. Use native editable gradient or flat
shapes, in the requested stacking order, to balance the shadow and paper margin.
Do not paint into the asset, generate media, or request images from the canvas.
When the requested layers are complete, use the shared artboard export and
deliver the resulting PNG.
"""


async def import_skill(page):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(ZipInfo(f"{SLUG}/SKILL.md"), SKILL)
    package = buffer.getvalue()
    (OUT/"editable-photo-shadow-finishing.zip").write_bytes(package)
    await page.get_by_test_id("rail-skills").click()
    await page.get_by_test_id("skills-create-menu").click()
    await page.get_by_test_id("skills-import").click()
    await page.get_by_test_id("skill-import-zip-input").set_input_files({
        "name": f"{SLUG}.zip", "mimeType": "application/zip", "buffer": package,
    })
    await page.get_by_test_id("skill-import-dialog").wait_for(state="detached")
    await page.keyboard.press("Escape")
    owned = page.get_by_test_id("skills-group-yours")
    await owned.locator(f'[data-testid="skills-wall-card"][data-skill="{SLUG}"]').get_by_role(
        "heading", name=TITLE).click()
    await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(TITLE)
    return digest(package)


def limit_live_requests(monkeypatch, calls, record, model_replies):
    """Inside the prior isolated transport, further limit text and allowed native actions."""
    original = aiohttp.ClientSession._request
    posts = 0
    provider_failed = False
    allowed = {"skill", "get_canvas", "add_gradient_shape", "add_shape", "export_artboard", "update_plan"}

    async def request(session, method, url, *args, **kwargs):
        nonlocal posts, provider_failed
        location = urlsplit(str(url))
        body = kwargs.get("json")
        if method.upper() == "POST" and location.hostname == "llm.wavespeed.ai":
            if provider_failed:
                raise ValueError("A real provider response already failed; the one authorized run is closed")
            posts += 1
            if posts > 10:
                raise ValueError("One Compose turn exceeded the ten language request cap")
            body = body or json.loads(kwargs.get("data", "{}"))
            if body.get("model") != MODEL:
                raise ValueError("Unexpected language model")
            messages = body.get("messages", [])
            text = json.dumps(messages, ensure_ascii=False)
            image = any(part.get("type") in {"image_url", "image"}
                        for msg in messages if isinstance(msg.get("content"), list)
                        for part in msg["content"] if isinstance(part, dict))
            if image or re.search(r"data:image|/workspace/|/home/|https?://127\.0\.0\.1", text):
                raise ValueError("Only isolated synthetic prompt and text tool results may leave")
        elif method.upper() == "POST" and isinstance(body, dict) and body.get("method") == "tools/call":
            name = (body.get("params") or {}).get("name")
            if name not in allowed:
                raise ValueError("This run permits only approved text, planning and native canvas tools")
        elif method.upper() == "POST" and location.path.startswith("/api/v3"):
            raise ValueError("Media supplier operations are outside this test")
        language_post = method.upper() == "POST" and location.hostname == "llm.wavespeed.ai"
        if language_post and posts == 1:
            guard = Path(os.environ["SONA_ONE_LIVE_ATTEMPT"])
            with guard.open("x") as reserved:
                reserved.write(json.dumps({"head":PINS[0], "scope":"one text-only Composer run", "model":MODEL}) + "\n")
        try:
            response = await original(session, method, url, *args, **kwargs)
        except Exception:
            if language_post:
                provider_failed = True
                record("language_response_failed", request=posts)
            raise
        if language_post:
            if response.status != 200:
                provider_failed = True
                record("language_response_failed", request=posts, http=response.status)
                raise ValueError(f"Language request returned HTTP {response.status}")
            reply = await response.json()
            choice = reply["choices"][0]
            message = choice["message"]
            tool_names = [item["function"]["name"] for item in (message.get("tool_calls") or [])]
            content = str(message.get("content") or "")
            record("language_response", request=posts, http=response.status, tools=tool_names,
                   response_id=reply.get("id"), finish_reason=choice.get("finish_reason"),
                   content_sha256=digest(content.encode()) if content else None)
            if not tool_names and content:
                model_replies.append(content)
        elif method.upper() == "POST" and isinstance(body, dict) and body.get("method") == "tools/call":
            last = calls[-1]
            details = {}
            if last["ok"] and last["name"] == "export_artboard":
                details = {"frame":last["result"]["id"], "content_revision":last["result"]["content_revision"],
                           "png_sha256":last["result"]["sha256"]}
            elif last["ok"] and last["name"] == "get_canvas" and (last["args"] or {}).get("export_revisions_for"):
                details = {"revision_query":last["args"]["export_revisions_for"],
                           "export_revisions":last["result"]["export_revisions"],
                           "response_characters":len(json.dumps(last["result"], ensure_ascii=False))}
            record("native_tool_result", tool=last["name"], ok=last["ok"], **details)
        return response

    monkeypatch.setattr(aiohttp.ClientSession, "_request", request)


def brief(frame, steps):
    sequence = "\n".join(f"{step['name']} {json.dumps(step['arguments'], separators=(',', ':'))}" for step in steps)
    return (
        f"精修已有 SONA Mini 2 的 1280×720 中性灰画板 {frame}。只减淡照片最右侧投影尾部，"
        "主体、原图位置、主投影、纸底和全部已存在图层都保留。"
        "先使用 skill(action=read) 读取已选外部技能，再用 get_canvas 核实画板。"
        "以下是审核批准的局部参数，坐标相对画板，按顺序用两个共享工具各一次。"
        "椭圆淡化投影尾部，后加浅雾灰矩形恢复右边距。把参数原样传给对应工具。\n"
        f"{sequence}\n"
        f"使用 export_artboard 导出此画板 {frame} 的 1280×720 1× PNG。"
        "禁止执行截图或 view_canvas，禁止生成媒体。导出成功后用一句话汇报并结束。"
    )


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


def versioned_delivery(receipt):
    assert re.fullmatch(r"[0-9a-f]{64}", receipt["content_revision"])
    return {**canvas.frame_delivery(receipt), "content_revision":receipt["content_revision"]}


@pytest.mark.asyncio
async def test_shadow_external(local_app, mock_ws, ws_forward, traced_live_model, monkeypatch):
    receipts, blocked, calls = traced_live_model
    from ComfyArt.api import bot_turns

    terminals, ordered_events, model_replies, visible_deltas = [], [], [], []

    def record(event, **fields):
        ordered_events.append({"ordinal": len(ordered_events) + 1, "event": event, **fields})
        shared.save("verified-event-order.json", ordered_events)

    limit_live_requests(monkeypatch, calls, record, model_replies)
    broadcast = bot_turns.broadcast

    def record_terminal(event, payload):
        if event == "turn_delta":
            text = str(payload.get("text") or "")
            record("turn_delta", text_sha256=digest(text.encode()))
            visible_deltas.append((len(ordered_events), text))
        if event == "turn_done":
            run = payload.get("run") or {}
            done = {key: payload.get(key) for key in ("status", "error", "self_check")}
            done["run"] = {key: run.get(key) for key in ("status", "stop")}
            terminals.append(done)
            record("turn_done", status=done["status"], self_check=(done.get("self_check") or {}).get("self_check"))
            shared.save("terminal-self-check.json", terminals)
        return broadcast(event, payload)

    monkeypatch.setattr(bot_turns, "broadcast", record_terminal)
    assert check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"],
                        text=True, stderr=-3).splitlines() == PINS
    source = SOURCE.read_bytes()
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
            await page.screenshot(path=OUT / name, type="jpeg", quality=84)

        try:
            context, page = await open_page(local_app)
            skill_sha = await import_skill(page)
            assert skill_sha == "e269f1457fd608b84c07ff20dc65ef1f16b1dc204cf33432fcf233753a5af853"
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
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
                                              versioned_delivery(neutral_result))
            assert before[photo]["props"]["assetId"] == before[upload["id"]]["props"]["assetId"] == upload["assetId"]
            shared.save("baseline.json", {"source": SOURCE_HASH, "native_export": digest(neutral),
                                           "margin_bounds":MARGIN,"margin_rgba":PAPER,"texts":len(texts)})

            steps = json.loads(FIXTURE_ARGS.read_text())
            assert [step["name"] for step in steps] == ["add_gradient_shape", "add_shape"]
            assert all(step["arguments"]["frame"] == frame for step in steps)
            try:
                revised_result, final = await run_composer(page, brief(frame, steps), calls, skill_id=SLUG)
            finally:
                try:
                    await fixture_capture(page, "last-canvas.jpg")
                except Exception as exc:
                    shared.save("last-canvas-capture.json", {"error_type":type(exc).__name__})
            assert final and final["status"] == "done"
            terminal, = terminals
            assert terminal["status"] == terminal["run"]["status"] == "done"
            assert not terminal["error"]
            assert terminal["run"]["stop"]["code"] == "done"
            check = terminal["self_check"]
            assert check["self_check"] == "pass"
            assert check["exported_artboards"] == check["placed"] == check["expected"] == 1
            assert check["generated"] == check["missing"] == 0 and check["placed_ids"] == [frame]
            names = [call["name"] for call in calls]
            assert names.count("export_artboard") == 1
            export_idx = names.index("export_artboard")
            assert names[:1] == ["skill"]
            assert all(name in {"get_canvas", "update_plan"} for name in names[export_idx + 1:])
            assert "get_canvas" in names[export_idx + 1:], "Completion must verify the live frame"
            model_answer = model_replies[-1]
            assert re.search(r"导出.{0,42}(PNG|png)|PNG.{0,42}导出", model_answer, re.S), model_answer
            post_export_proof = [entry["ordinal"] for entry in ordered_events if entry["event"] == "native_tool_result"
                                 and entry["tool"] == "get_canvas" and entry["ok"] and entry.get("revision_query") == [frame]]
            last_live_check = post_export_proof[-1]
            assert last_live_check > next(entry["ordinal"] for entry in ordered_events if entry["event"] == "native_tool_result" and entry["tool"] == "export_artboard")
            final_delta_parts = [(ordinal, text) for ordinal, text in visible_deltas if ordinal > last_live_check]
            assert "".join(text for _, text in final_delta_parts).strip() == model_answer.strip(), ordered_events
            assert final_delta_parts[-1][0] < ordered_events[-1]["ordinal"] and ordered_events[-1]["event"] == "turn_done"
            assert final["blocks"][-2]["type"] == "text" and final["blocks"][-2]["text"].strip() == model_answer.strip()
            shared.save("verified-final-reply.json", {"text":model_answer, "text_sha256":digest(model_answer.encode()),
                "last_live_check_ordinal":last_live_check,"visible_delta_ordinals":[ordinal for ordinal, _ in final_delta_parts],
                "terminal_ordinal":ordered_events[-1]["ordinal"],"persisted_final_matches_model":True})
            ordered = [call for call in calls[:export_idx + 1] if call["name"] not in {"get_canvas", "update_plan"}]
            assert [call["name"] for call in ordered] == ["skill", "add_gradient_shape", "add_shape", "export_artboard"]
            assert all(call["ok"] for call in calls)
            assert ordered[0]["args"] == {"action": "read", "id": SLUG}
            assert "localized, reversible photo-shadow correction" in json.dumps(ordered[0]["result"])
            edits = ordered[1:3]
            assert [call["args"] for call in edits] == [step["arguments"] for step in steps]
            layers = [call["result"]["id"] for call in edits]
            assert len(set(layers)) == 2 and not (set(layers) & original.keys())
            assert revised_result["sha256"] == AFTER_HASH
            assert revised_result["id"] == frame
            delivery = versioned_delivery(revised_result)
            revision = delivery["content_revision"]
            assert revision != neutral_result["content_revision"]
            expected_revision = {frame:{"width":SIZE[0], "height":SIZE[1], "content_revision":revision}}
            target = {"export_revisions_for":[frame]}
            live_checks = [call for call in calls[export_idx + 1:] if call["name"] == "get_canvas" and call["args"] == target]
            assert len(live_checks) >= 2
            for call in live_checks:
                result = call["result"]
                assert result["export_revisions"] == expected_revision
                assert [shape["id"] for shape in result["shapes"]] == [frame]
                assert len(json.dumps(result, ensure_ascii=False)) < 4000
            model_target_ids = {block["id"] for block in final["blocks"] if block.get("type")=="tool_use"
                                and block.get("name")=="get_canvas" and block.get("input")==target}
            for block in final["blocks"]:
                if block.get("type")=="tool_result" and block.get("id") in model_target_ids:
                    assert "truncated" not in block["text"] and frame in json.loads(block["text"])["export_revisions"]
            stored_tool_result, = [block for block in final["blocks"] if block.get("type")=="tool_result"
                                   and block.get("name")=="export_artboard"]
            stored_receipt = json.loads(stored_tool_result["text"])
            assert stored_receipt == revised_result
            fetched = await page.request.get(canvas.view_link(page.url, revised_result["url"]), max_redirects=0)
            assert fetched.ok
            revised = await fetched.body()
            assert digest(revised) == AFTER_HASH
            (OUT/"after-1x.png").write_bytes(revised)
            after = await canvas.wait_saved(page,store_url,[photo,frame,upload["id"],*layers],
                                             versioned_delivery(revised_result))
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
                                                   versioned_delivery(revised_result))
            assert all(cold_state[key]==after[key] for key in [photo,upload["id"],*texts,*layers])
            assert cold_state[upload["assetId"]] == after[upload["assetId"]]
            cold_revision = await native(page, "get_canvas", target)
            assert cold_revision["export_revisions"] == expected_revision
            assert cold_state[frame]["meta"]["exported"] == after[frame]["meta"]["exported"] == delivery
            shared.save("content-revision-pairing.json", {"frame":frame, "dimensions":SIZE,
                        "baseline_content_revision":neutral_result["content_revision"],
                        "fresh_export_content_revision":revision,
                        "first_export_receipt":revised_result,
                        "persisted_assistant_receipt_matches":stored_receipt == revised_result,
                        "targeted_live_get_canvas":[{"arguments":call["args"],
                            "export_revisions":call["result"]["export_revisions"],
                            "response_characters":len(json.dumps(call["result"], ensure_ascii=False))} for call in live_checks],
                        "saved_frame_delivery":after[frame]["meta"]["exported"],
                        "cold_frame_delivery":cold_state[frame]["meta"]["exported"],
                        "cold_targeted_get_canvas":cold_revision["export_revisions"],
                        "png_sha256":digest(revised), "cold_toolbar_png_sha256":digest(cold)})
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked)
            assert difference["changed"] == 6760
            assert difference["active_bbox"] == [1169, 408, 1252, 513]
            costs = [Decimal(str(receipt["usage"]["cost"])) for receipt in receipts
                     if (receipt.get("usage") or {}).get("cost") is not None]
            shared.save("receipt.json", {"pins": PINS, "original_photo": SOURCE_HASH, "before_png": digest(neutral),
                                        "first_after_png": digest(revised), "cold_toolbar_png": digest(cold),
                                        "content_revision":revision, "cold_content_revision":cold_revision["export_revisions"][frame]["content_revision"],
                                        "toolbar_elapsed_ms": elapsed, "skill_id": SLUG, "skill_zip_sha256": skill_sha,
                                        "layers": [ellipse, rect], "kept_text_count": len(texts),
                                        "unchanged_photo_shape_asset_source": True, "geometry": difference,
                                        "terminal": terminal, "verified_live_get_canvas_reads": len(live_checks),
                                        "media_quotes_uploads_submits": [0,0,0], "outbound_images": 0,
                                        "provider_success_calls": len(receipts), "priced_responses": len(costs),
                                        "reported_language_cost_usd": str(sum(costs, Decimal(0))) if costs else None})
        finally:
            await browser.close()
