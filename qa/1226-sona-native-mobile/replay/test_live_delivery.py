"""Exercise the external Skill and real model through ComfyArt's standard Composer."""
from io import BytesIO
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
from urllib.parse import parse_qs, urljoin, urlsplit
from zipfile import ZipFile

import aiohttp
from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
import test_external_crop as canvas_fixture
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing


MODEL = "deepseek/deepseek-v4.1-flash-1017"
PROVIDER_ROOT = "https://llm.wavespeed.ai/v1"
SLUG = "editable-hero-directions"
NAME = "Editable Hero Directions"
SOURCE = Path(os.environ["SONA_PAID"])
SOURCE_SHA = "9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5"
SIZE = [1280, 720]


def external_package():
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        archive.writestr(f"{SLUG}/SKILL.md", """---
name: Editable Hero Directions
description: Compare two directions, then create a native editable hero from a canvas reference.
---

For the first stage, create exactly two visually distinct directions from the user's brief.
This stage is one question. Use the flat ask_user form, with prompt and options
at the top level. Do not use questions, and do not put the directions in prompt.
Example structure (replace both labels and descriptions with your original directions):
{"prompt":"请选择一个设计方向","options":[{"id":"A","label":"方向甲","description":"构图、产品图处理和文案层级"},{"id":"B","label":"方向乙","description":"另一组构图、产品图处理和文案层级"}],"allow_skip":false}
Wait for the user's selection before doing any canvas work. Do not generate or buy media.
Use get_canvas for ids and geometry. This run uses a text-only planner, so do not call view_canvas
or any screenshot or image-inspection tool. The photograph depicts a single centered metallic
speaker on a neutral gray surface, with the top knob and bottom wordmark already visible.

After ask_user returns an answered option, build that selected concept in one editable artboard.
1. Read the original image shape id with get_canvas. The supplied original is the only photo.
2. Create the exact requested frame next to the source. Use place_image with its id to create a
   native image copy inside the new frame. Preserve the original shape and bytes. Use the whole
   image or a native crop that keeps the complete speaker, top knob and lower wordmark.
3. Use add_shape and add_text with the frame id. Plan spacing, colors, typography, and visual
   hierarchy for the selected direction yourself. Build the headline, bilingual navigation, three
   verified benefits, and both CTA labels as real editable text. Use native shapes for the background,
   rules and buttons. Keep all elements within the artboard and the copy clear of the product.
   Use multiple add_text calls in one assistant response when the layout is ready.
4. Call export_artboard with the new frame id, width 1280, height 720. Deliver that PNG and confirm
   the editable artboard in Chinese after export succeeds. Do not claim a delivery before export.
Do not rasterize the layout, use HTML, or submit an image-generation task. This output is a new
native design artboard sourced from the existing photo.
""")
    return package.getvalue()


@pytest.fixture
def traced_live_model(monkeypatch):
    key_file = Path(os.environ["SONA_PROVIDER_BINDINGS"])
    key = next(shlex.split(row.partition("=")[2])[0] for row in key_file.read_text().splitlines()
               if row.removeprefix("export ").startswith("WAVESPEED_API_KEY="))
    shared.write_settings(**{
        "bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
        "llm_mode": "custom", "llm_provider": "wavespeed",
        "bot-local-llm-url": PROVIDER_ROOT, "bot-model-local-llm": MODEL,
        "bot-local-llm-key": "route-binding-for-local-test",
        "memory-enabled": False, "proactive-memory": False, "proactive-review": False,
        "proactive-skills": False, "agent-credits-usd": 2.0,
    })
    original = aiohttp.ClientSession._request
    cost_receipts, blocked, provider_http, canvas_calls = [], [], [], []
    shape_diagnostics = []
    posts = 0

    async def restricted(session, method, url, *args, **kwargs):
        nonlocal posts
        address = urlsplit(str(url))
        if address.hostname in {"127.0.0.1", "localhost", "::1"}:
            payload = kwargs.get("json")
            tracked = (address.path.endswith("/comfyart/mcp") and isinstance(payload, dict)
                       and payload.get("method") == "tools/call")
            response = await original(session, method, url, *args, **kwargs)
            if tracked:
                requested = payload.get("params", {})
                data = await response.json()
                result = data.get("result", {})
                content = result.get("content", [{}])
                raw = content[0].get("text", "") if content else ""
                try:
                    value = json.loads(raw)
                except ValueError:
                    value = raw
                canvas_calls.append({
                    "name": requested.get("name"), "args": requested.get("arguments"),
                    "ok": not result.get("isError") and "error" not in data,
                    "result": value,
                })
                shared.save("native-tool-timeline.json", canvas_calls)
            return response
        if address.scheme == "https" and address.netloc == "llm.wavespeed.ai" and not address.query:
            if method.upper() == "POST" and address.path == "/v1/chat/completions":
                posts += 1
                body = kwargs.get("json") or json.loads(kwargs["data"])
                assert body["model"] == MODEL and posts <= 40
                if "data:image" in json.dumps(body["messages"], ensure_ascii=False):
                    blocked.append("binary-image-payload")
                    shared.save("planning-timeline.json", {"receipts": cost_receipts, "blocked": blocked})
                    raise AssertionError("Text-only planner attempted to send a binary image")
            elif method.upper() != "GET" or address.path != "/v1/models":
                raise AssertionError("Unexpected model API path")
            headers = {name: value for name, value in kwargs.get("headers", {}).items()
                       if name.lower() != "authorization"}
            headers["Authorization"] = f"Bearer {key}"
            kwargs["headers"] = headers
            kwargs["allow_redirects"] = False
            if proxy := os.getenv("HTTPS_PROXY"):
                kwargs["proxy"] = proxy
            event = {"method": method, "path": address.path}
            provider_http.append(event)
            try:
                response = await original(session, method, url, *args, **kwargs)
                event["status"] = response.status
                if method.upper() == "POST" and response.status == 200:
                    reply = await response.json()
                    result = reply.get("choices", [{}])[0]
                    message = result.get("message", {})
                    tool_calls = message.get("tool_calls", [])
                    shape_tools = {'add_shape', 'add_gradient_shape'}
                    shape_specs = {item['function']['name']: item['function']['parameters']
                                   for item in body.get('tools', []) if item.get('function', {}).get('name') in shape_tools}
                    if shape_specs:
                        shape_calls = [tool['function'] for tool in tool_calls if tool['function']['name'] in shape_tools]
                        shape_diagnostics.append({'schemas': shape_specs, 'model_calls': shape_calls})
                        shared.save('add-shape-schema-and-arguments.json', shape_diagnostics)
                    options = []
                    for tool in tool_calls:
                        function = tool["function"]
                        if function["name"] == "ask_user":
                            arguments = function.get("arguments", {})
                            if isinstance(arguments, str):
                                arguments = json.loads(arguments)
                            spec = (arguments.get("questions") or [arguments])[0]
                            options = [option["id"] for option in spec.get("options", [])]
                    cost_receipts.append({
                        "usage": reply.get("usage"), "model": reply.get("model"), "id": reply.get("id"),
                        "finish_reason": result.get("finish_reason"),
                        "tools": [tool["function"]["name"] for tool in tool_calls], "option_ids": options,
                    })
                    shared.save("planning-timeline.json", {"receipts": cost_receipts, "blocked": blocked})
                return response
            except Exception as exc:
                event["error_type"] = type(exc).__name__
                raise
            finally:
                shared.save("provider-http.json", provider_http)
        blocked.append(address.hostname)
        raise AssertionError("Unexpected non-loopback request")

    monkeypatch.setattr(aiohttp.ClientSession, "_request", restricted)
    return cost_receipts, blocked, canvas_calls


async def test_live_planner_delivers_selected_native_hero(local_app, mock_ws, ws_forward, traced_live_model, monkeypatch):
    receipts, blocked, calls = traced_live_model
    assert sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA
    pinned_package = os.getenv("SONA_SKILL_ZIP", "")
    package = Path(pinned_package).read_bytes() if pinned_package else external_package()
    (shared.OUT / "editable-hero-directions.zip").write_bytes(package)
    try:
        async with async_playwright() as engine:
            browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
            try:
                ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                                service_workers="block", accept_downloads=True)
                await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
                await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
                page = await ctx.new_page()
                browser_events = []
                page.on("response", lambda res: browser_events.append(
                    [urlsplit(res.url).path, res.status]) if "/api/" in res.url else None)
                await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
                await page.route("**/api/userdata?dir=*", _listing)
                await page.goto(local_app)
                await page.get_by_test_id("rail-skills").click()
                await page.get_by_test_id("skills-create-menu").click()
                await page.get_by_test_id("skills-import").click()
                await page.get_by_test_id("skill-import-zip-input").set_input_files({
                    "name": f"{SLUG}.zip", "mimeType": "application/zip", "buffer": package,
                })
                await page.get_by_test_id("skill-import-dialog").wait_for(state="detached")
                await page.keyboard.press("Escape")
                card = page.get_by_test_id("skills-group-yours").locator(f'[data-testid="skills-wall-card"][data-skill="{SLUG}"]')
                await card.get_by_role("heading", name=NAME).click()
                await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(NAME)
                await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
                await shared._bind_open_project(page)
                monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
                await page.locator(".ca-dock input[type=file][accept*=image]").set_input_files(str(SOURCE))
                await page.wait_for_function(r"""() => window.__caEditor.getCurrentPageShapes().some(s =>
                  s.type === 'image' && /\/view[?]/.test(window.__caEditor.getAsset(s.props.assetId)?.props.src || ''))""")
                original = await page.evaluate("""() => {
                    const editor = window.__caEditor
                    const shape = editor.getCurrentPageShapes().find(s => s.type === 'image')
                    editor.selectNone()
                    return {shape, asset: editor.getAsset(shape.props.assetId)}
                }""")
                prompt = page.locator(".ca-composer__input")
                await prompt.fill("""为声屿 SONA Mini 2 做 1280×720 中英双语桌面产品网站首屏。先读所选外部技能，使用 ask_user 顶层 prompt 和 options 给两个明显不同的创意方向。等我点选后，在原商品图旁制作被选方案，交付一张可编辑画板和 1× PNG。使用画布上的唯一商品原图，保留旋钮、完整网罩和底部 SONA 字标。仅用 get_canvas 读取画布结构，不调用 view_canvas 或截图工具。
文案必须包含 SONA Mini 2、概览 Overview / 声学 Acoustics / 规格 Specs、铝镁合金声学腔体 Al-Mg enclosure、360° 全向声场 Omnidirectional sound、24 小时续航 24h battery life、立即购买 Buy / 查看规格 View specs。其余标题文案与版式由你决定，避免未证实尺寸。要有清楚主次、克制留白及中英均可读。用原生文字、形状和原图构成可编辑画板；不调用图片生成。""")
                try:
                    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                        await page.locator("button.ca-composer__slot[data-slot=send]").click()
                except Exception:
                    shared.save("browser-requests.json", browser_events)
                    await page.screenshot(path=shared.OUT / "send-diagnostic.jpg", type="jpeg", quality=80,
                                          mask=[page.get_by_test_id("ws-balance")])
                    raise
                sent_response = await sent.value
                assert sent_response.request.post_data_json["skill_id"] == SLUG
                shared.save("composer-send.json", {"http": sent_response.status, "skill_id": SLUG})
                assert sent_response.ok
                dock = page.get_by_test_id("question-dock")
                choices = dock.locator("button.ca-q__opt")
                try:
                    await expect(choices).to_have_count(2, timeout=120000)
                    selection_text = await dock.inner_text()
                except Exception:
                    shared.save("browser-requests.json", browser_events)
                    await page.screenshot(path=shared.OUT / "planning-diagnostic.jpg", type="jpeg", quality=85,
                                          mask=[page.get_by_test_id("ws-balance")])
                    raise
                assert len(selection_text.strip()) > 20
                assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked)
                assert not any(c["name"] in {"create_frame", "add_text", "add_shape", "place_image"} for c in calls)
                assert any("skill" in row["tools"] for row in receipts)
                assert any("ask_user" in row["tools"] for row in receipts)
                shared.save("planning-card.json", {"text": selection_text, "receipts": receipts,
                            "media_posts": 0, "real_external_skill": True})
                await page.screenshot(path=shared.OUT / "planning-card.jpg", type="jpeg", quality=90,
                                      mask=[page.get_by_test_id("ws-balance")])
                await choices.nth(1).click()
                async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as answered:
                    await dock.locator(".ca-q__submit").click()
                accepted = await answered.value
                assert accepted.ok
                sent_answer = accepted.request.post_data_json
                selected = sent_answer.get("selected") or [
                    value for answer in sent_answer.get("answers", {}).values() for value in answer.get("selected", [])
                ]
                option_ids = next(row["option_ids"] for row in reversed(receipts) if row.get("option_ids"))
                assert selected == [option_ids[1]]
                await page.locator('[data-testid="ask-answer-bubble"][data-ask="answer"]').wait_for(timeout=12000)
                shared.save("planning-answer.json", {"http": accepted.status, "selected": selected,
                            "media_posts": len(mock_ws["submits"])})
                chat_id = urlsplit(sent_response.url).path.split("/")[-2]
                def exports():
                    return [call["result"] for call in calls if call["name"] == "export_artboard" and call["ok"]]

                def ended():
                    answers = [m for m in shared.chat_store.list_messages(chat_id) if m["role"] == "assistant"]
                    return answers[-1] if answers and answers[-1]["status"] != "streaming" else None

                await shared._wait(lambda: exports() or ended(), timeout=230)
                assert exports(), {"messages": ended(), "tool_names": [c["name"] for c in calls]}
                delivery = exports()[-1]
                frame = delivery["id"]
                assert [delivery["width"], delivery["height"]] == SIZE
                pin = delivery["sha256"]
                monkeypatch.setattr(canvas_fixture, "PUBLISHED_CROP_SHA", pin)
                png = await canvas_fixture.mcp_png(page, delivery, frame, SIZE)
                (shared.OUT / "model-export.png").write_bytes(png)
                project = parse_qs(urlsplit(page.url).query)["project"][0]
                store_url = urljoin(page.url, f"/api/comfyart/projects/{project}")
                source_id = original["shape"]["id"]
                saved = await canvas_fixture.wait_saved(page, store_url, [source_id, frame], canvas_fixture.frame_delivery(delivery))
                children = {key: shape for key, shape in saved.items() if shape.get("parentId") == frame}
                image_ids = [key for key, shape in children.items() if shape.get("type") == "image"]
                texts = [shape["props"]["text"] for shape in children.values() if shape.get("type") == "ca-text"]
                assert len(image_ids) == 1 and len(texts) >= 7
                assert children[image_ids[0]]["props"]["assetId"] == original["asset"]["id"]
                assert saved[source_id] == original["shape"]
                source_url = canvas_fixture.view_link(page.url, original["asset"]["props"]["src"])
                asset_response = await page.request.get(source_url, max_redirects=0)
                assert asset_response.ok and sha256(await asset_response.body()).hexdigest() == SOURCE_SHA
                message = await shared._wait(ended, timeout=60)
                shared.save("delivery-message.json", message or {})
                await page.screenshot(path=shared.OUT / "native-delivery.jpg", type="jpeg", quality=90,
                                      mask=[page.get_by_test_id("ws-balance")])
                await canvas_fixture.reopen_project(page, f"{local_app}?project={project}", ws_forward,
                                                     [source_id, frame, *children])
                ui, elapsed = await canvas_fixture.ui_png(page, frame, SIZE, "toolbar-reopen")
                assert ui == png
                assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked)
                with Image.open(BytesIO(png)) as image:
                    image.resize((640, 360), Image.Resampling.LANCZOS).save(shared.OUT / "model-export-640.png")
                remaining_frames = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                    .filter(shape => shape.type === 'frame').map(shape => shape.id)""")
                shared.save("delivery-proof.json", {
                    "source_sha256": SOURCE_SHA, "png_sha256": pin, "width": 1280, "height": 720,
                    "same_bytes_after_reopen": True, "toolbar_download_ms": elapsed,
                    "selected_direction_ids": selected, "editable_text": texts, "local_media_tasks": 0,
                    "agent_final_status": message.get("status") if message else None, "receipts": receipts,
                    "frame_and_children": {frame: saved[frame], **children}, "original_source": original,
                    "root_artboards_after_reopen": remaining_frames, "skill_zip_sha256": sha256(package).hexdigest(),
                })
                if os.environ.get("SONA_REQUIRE_DONE") == "1":
                    assert message and message["status"] == "done"
                    assert remaining_frames == [frame]
            finally:
                await browser.close()
    finally:
        shared.save("planning-timeline.json", {"receipts": receipts, "blocked": blocked})
