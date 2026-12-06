"""Playwright drives the real main build; only planner and hosted supplier are fixtures."""
import asyncio
import hashlib
import io
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from aiohttp import web
from PIL import Image, ImageDraw
from playwright.async_api import BrowserContext, async_playwright

from ComfyArt.api import chat_store, multi_angle as ma
from ComfyArt.bot.local_llm import LocalLlmProvider
from multi_angle_plan_fixture import HEADPHONES_PLAN
import test_e2e_comment_edit as app_fixture
import test_a_class_fullapp_e2e_911 as full_app_fixture
from test_a_class_fullapp_e2e_911 import (
    _all_ids, _asks_in_chat, _calls, _cancel_asks,
    _last_tool_json, _open_skill, _reply, local_agent,
)
from test_product_packaging_quote_e2e_959 import _send_text
from test_multi_angle_quote_card_1003 import ZH_SOURCE, ZH_ASPECT

EXPECT_REATTACH = os.environ.get("RELOAD_QA_EXPECT_REATTACH") == "1"
ROOT = Path(__file__).resolve().parent / ("candidate" if EXPECT_REATTACH else "main")
REF = Path.cwd() / "tests/fixtures/ma_subject_691.png"
REF_SHA = "f92f6c3eb265a1421003a4682d21c3e472450eb084ef027ab0290b6e2d550b5e"
DESC = "商品详情页，纯白无缝背景"
ARCHIVE = Path("/workspace/scratch/comfyart-1003-offline-preview/preview-9x16.archive.png")
ARCHIVE_SHA = "bbfb2c13705ea811eee65d15e6cf9b64bb23bef731a471891c36d15cadac9115"
DONE = "三张独立成品都已放到画布。"
SEND = re.compile(r"/bot/chats/[^/?]+/send(?:\?|$)")
FINAL_HISTORY = re.compile(r"/wavespeed/history/task2(?:\?|$)")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def redacted(value):
    if isinstance(value, list):
        return [redacted(item) for item in value]
    if isinstance(value, dict):
        return {key: {"present": True} if key == "resume" else redacted(item) for key, item in value.items()}
    return value


def finish_png(number):
    output = io.BytesIO()
    image = Image.new("RGB", (2048, 2048), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((384, 384, 1664, 1664), fill=((128, 149, 174), (156, 131, 165), (123, 163, 144))[number - 1])
    draw.text((980, 980), f"MOCK {number}", fill="black", font_size=48)
    image.save(output, format="PNG")
    return output.getvalue()


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    real_handle = web.Application._handle
    uploads = {}
    outputs = {"1": ARCHIVE.read_bytes(), **{str(i + 1): finish_png(i) for i in range(1, 4)}}
    assert digest(outputs["1"]) == ARCHIVE_SHA
    assert digest(REF.read_bytes()) == REF_SHA
    release = asyncio.Event()
    held_polls = []

    async def handle(app, request):
        if request.method == "GET" and request.path == "/api/v3/predictions/task2/result" and not release.is_set():
            held_polls.append({"task": "task2", "status": "processing"})
            return web.json_response({"code": 200, "data": {"id": "task2", "status": "processing", "outputs": [], "error": ""}})
        if request.method == "POST" and request.path == "/api/v3/media/upload/binary":
            async for part in await request.multipart():
                if part.name == "file":
                    body = bytes(await part.read())
                    with Image.open(io.BytesIO(body)) as image:
                        size = image.size
                    url = str(request.url.with_path(f"/fixture-upload/{len(uploads) + 1}.png"))
                    uploads[url] = {"filename": part.filename, "sha256": digest(body), "pixels": size}
                    return web.json_response({"code": 200, "data": {"download_url": url}})
            raise web.HTTPBadRequest(text="expected file")
        if request.method in {"GET", "HEAD"} and request.path.startswith("/fixture-output/"):
            idx = request.path.rsplit("/", 1)[1].removesuffix(".png")
            return web.Response(body=outputs[idx], content_type="image/png")
        return await real_handle(app, request)

    real_json = web.json_response

    def result(data, *args, **kwargs):
        content = data.get("data") if isinstance(data, dict) else None
        if isinstance(content, dict) and content.get("status") == "completed" and content.get("outputs"):
            task = content.get("id", "")
            if task.startswith("task"):
                original = content["outputs"][0].split("/cdn/", 1)[0]
                data = {**data, "data": {**content, "outputs": [f"{original}/fixture-output/{task[4:]}.png"]}}
        return real_json(data, *args, **kwargs)

    monkeypatch.setattr(web.Application, "_handle", handle)
    monkeypatch.setattr(web, "json_response", result)
    async for state in app_fixture.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["uploads"] = uploads
        state["release"] = release
        state["held_polls"] = held_polls
        yield state


@pytest.fixture
def ws_forward(monkeypatch, mock_ws):
    """Use a physical Chromium websocket and the stub host's socket registry."""
    from ComfyArt.api import mcp_commands
    from server import PromptServer

    server = PromptServer.instance
    send_sync = server.send_sync
    lifecycle = []
    emissions = []
    browser_frames = []
    real_handle = web.Application._handle
    new_page = BrowserContext.new_page

    async def handle(app, request):
        if request.path != "/ws":
            return await real_handle(app, request)
        sid = request.query["clientId"]
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        try:
            server.sockets[sid] = ws
            lifecycle.append({"action": "open", "sid": sid})
            async for _ in ws:
                pass
        finally:
            server.sockets.pop(sid, None)
            lifecycle.append({"action": "close", "sid": sid})
        return ws

    def forward(event, data, sid=None):
        send_sync(event, data, sid)
        if event == mcp_commands.COMMAND_EVENT:
            emissions.append({"sid": sid, "data": data})
        for target, ws in list(server.sockets.items()):
            if (sid is None or sid == target) and not ws.closed:
                asyncio.create_task(ws.send_str(json.dumps({"type": event, "data": data}, default=str)))

    async def bind(pg):
        project = parse_qs(urlsplit(pg.url).query)["project"][0]
        for _ in range(80):
            bound = {c: p for c, p in mcp_commands._pages.items() if p == project and c in server.sockets}
            if bound:
                return project, bound
            await asyncio.sleep(0.1)
        raise AssertionError(f"real websocket did not bind the project {project}")

    async def already_connected(_context, _url, _handler):
        return None

    async def observe_page(context, *args, **kwargs):
        page = await new_page(context, *args, **kwargs)
        await page.add_init_script("""(() => {
          const NativeWebSocket = window.WebSocket
          window.__qaReceivedWait = []
          window.WebSocket = class extends NativeWebSocket {
            constructor(...args) {
              super(...args)
              this.addEventListener('message', event => {
                let message
                try { message = JSON.parse(event.data) } catch { return }
                if (message.type !== 'comfyart-mcp-command' || message.data.action !== 'wait_generation') return
                window.__qaReceivedWait.push({
                  id: message.data.id,
                  holders: message.data.args.ids,
                  sid: new URL(this.url).searchParams.get('clientId'),
                })
              })
            }
          }
        })()""")

        def open_browser_socket(ws):
            sid = parse_qs(urlsplit(ws.url).query).get("clientId", [""])[0]
            if not sid:
                return

            def received(frame):
                try:
                    message = json.loads(frame)
                except (ValueError, TypeError):
                    return
                if message.get("type") == mcp_commands.COMMAND_EVENT:
                    browser_frames.append({"sid": sid, "data": message["data"]})

            ws.on("framereceived", received)

        page.on("websocket", open_browser_socket)
        return page

    monkeypatch.setattr(web.Application, "_handle", handle)
    monkeypatch.setattr(server, "send_sync", forward)
    monkeypatch.setattr(BrowserContext, "route_web_socket", already_connected)
    monkeypatch.setattr(BrowserContext, "new_page", observe_page)
    monkeypatch.setattr(full_app_fixture, "_bind_open_project", bind)
    return {"bind": bind, "lifecycle": lifecycle, "commands": emissions, "browser_frames": browser_frames}


@pytest.fixture
async def app_url(ws_forward, mock_ws, monkeypatch):
    # aiohttp binds the request handler as it starts the server.
    async for url in app_fixture.app_url.__wrapped__(mock_ws, monkeypatch):
        yield url


def answer_script(state, mode):
    preview = {"skill": ma.SKILL, "ratio": "9:16", "count": 1, "multi_angle_stage": "preview",
               "composition_plan": HEADPHONES_PLAN, "prompt": "Numbered headphone lineart planning sheet."}
    finals = [
        {"skill": ma.SKILL, "ratio": "1:1", "count": 1, "multi_angle_stage": "final",
         "composition_id": str(i), "prompt": f"Produce the selected headphone composition {i}."}
        for i in range(1, 4)
    ]

    def calls(index, *items):
        result = _calls(*items)
        for choice in result["choices"]:
            for call in choice["message"]["tool_calls"]:
                call["id"] = f"step-{index}-{call['id']}"
        return result

    def respond(messages, index):
        tail = str(messages[-1].get("content"))[:190] if index else ""
        print("LLM", index, tail, flush=True)
        if index == 0:
            assert DESC in str(messages)
            return calls(index, ("skill", {"action": "read", "name": ma.SKILL}))
        if index == 1:
            return calls(index, ("ask_user", {"prompt": "确认产品参考图的提供方式和详情页画幅。"}))
        if index == 2:
            answer = json.loads(messages[-1]["content"])
            assert answer["answers"] == {ma.SOURCE: {"selected": ["single_front"]}, ma.ASPECT: {"selected": ["1:1"]}}, answer
            return calls(index, ("quote_plan", {"steps": [{"tool": "generate_image", "arguments": preview}]}))
        if index == 3:
            return calls(index, ("generate_image", preview))
        if index == 4:
            return calls(index, ("wait_generation", {"ids": _all_ids(messages)[-1:]}))
        if index == 5:
            placed = _last_tool_json(messages, "results")
            assert placed and len(placed["results"]) == 1 and placed["results"][0]["placed"], placed
            state["preview_receipt"] = placed
            return calls(index, ("ask_user", {"prompt": "九格线稿已上画布，请选择要完成的构图。"}))
        if index == 6:
            answer = json.loads(messages[-1]["content"])
            assert answer["answers"][ma.COMPOSITIONS]["selected"] == ["1", "2", "3"], answer
            return calls(index, ("quote_plan", {"steps": [{"tool": "generate_image", "arguments": args} for args in finals]}))
        if index in (7, 9, 11):
            if index != 7:
                placed = _last_tool_json(messages, "results")
                assert placed and len(placed["results"]) == 1 and placed["results"][0]["placed"], placed
            return calls(index, ("generate_image", finals[(index - 7) // 2]))
        if index in (8, 10, 12):
            return calls(index, ("wait_generation", {"ids": _all_ids(messages)[-1:],
                          **({"timeout_s": 7} if mode == "in-flight" and index == 8 else {})}))
        return _reply(DONE)

    return respond


@pytest.mark.parametrize("mode", ["before-wait", "in-flight"])
async def test_1002_staged_chromium(app_url, mock_ws, local_agent, ws_forward, monkeypatch, mode):
    provider, state = local_agent
    # The generic comment fixture lacks Flare Edit, which current Auto can pick.
    # Feed its exact checked-in provider schema to the mock catalog, keeping Auto.
    ids = ("openai/gpt-image-2.6-flare/edit", "openai/gpt-image-2.6-sunburst/edit",
           "google/nano-banana-2.1/edit", "google/nano-banana-pro/edit")
    monkeypatch.setattr(app_fixture, "MODELS", [*app_fixture.MODELS, *(app_fixture.FIXTURE[mid] for mid in ids)])
    mock_ws["price"].update({mid: 0.09 for mid in ids})
    state["respond"] = answer_script(state, mode)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_threshold", lambda: 0.05)
    tools = []
    call_mcp = provider._mcp_call_tool
    first_final_wait = asyncio.Event()
    allow_wait = asyncio.Event()
    holder_id = None
    before_reload = None
    after_reload = None
    old_wait_frame = None
    new_wait_frame = None
    old_document_receipt = None
    new_document_receipt = None
    stale_reply = None
    original_approvals = None
    output = ROOT / mode
    output.mkdir(parents=True, exist_ok=True)

    async def observe(session, endpoint, name, args):
        if name == "wait_generation" and state["n"] == 9:
            first_final_wait.set()
            if mode == "before-wait":
                await allow_wait.wait()
        text, images = await call_mcp(session, endpoint, name, args)
        tools.append({"name": name, "arguments": args, "result": text})
        return text, images

    monkeypatch.setattr(provider, "_mcp_call_tool", observe)
    requests = []

    def save(name, **extra):
        evidence = {
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "dist": subprocess.check_output(["git", "rev-parse", "HEAD:dist"], text=True).strip(),
            "served_dist_index_sha256": digest((Path.cwd() / "dist/index.html").read_bytes()),
            "fixture": {"brief": DESC, "input_sha256": REF_SHA, "hosted_preview_sha256": ARCHIVE_SHA},
            "browser_http": requests, "supplier_submits": mock_ws["submits"],
            "supplier_quotes": mock_ws["quotes"], "supplier_uploads": mock_ws["uploads"],
            "supplier_held_polls": mock_ws["held_polls"], "ws_lifecycle": ws_forward["lifecycle"],
            "ws_commands": ws_forward["commands"],
            "browser_ws_frames": ws_forward["browser_frames"],
            "original_client_wait": old_wait_frame, "reattached_client_wait": new_wait_frame,
            "original_document_wait": old_document_receipt, "reattached_document_wait": new_document_receipt,
            "stale_reply_probe": stale_reply, "original_start_approvals": original_approvals,
            "tools": tools, "reload_mode": mode, "holder_id": holder_id,
            "before_reload": before_reload, "after_reload": after_reload,
            "actual_external_spend_usd": 0, **extra,
        }
        (output / name).write_text(json.dumps(redacted(evidence), ensure_ascii=False, indent=2, default=str) + "\n")

    async def submit_question(question):
        body = question.get_by_test_id("question-body")
        await body.evaluate("el => el.scrollTop = el.scrollHeight")
        await question.get_by_role("button", name=re.compile("提交")).click(timeout=5000)

    async def received_wait(holder, *, excluding=None, timeout=6):
        for _ in range(int(timeout * 20)):
            for frame in ws_forward["browser_frames"]:
                if (frame["sid"] != excluding
                        and frame["data"]["action"] == "wait_generation"
                        and frame["data"]["args"].get("ids") == [holder]):
                    return frame
            await asyncio.sleep(0.05)
        raise AssertionError(f"Chromium did not receive a wait frame for {holder} away from {excluding}")

    def approvals():
        return [entry for entry in requests if "/asks/" in entry["path"]
                and entry["body"].get("selected") == ["start"]]

    def received_reply(command_id):
        return any("/mcp_command_result" in entry["path"] and entry["body"].get("command_id") == command_id
                   for entry in requests)

    async def document_received(page, frame):
        expected = {"id": frame["data"]["id"], "sid": frame["sid"], "holders": [holder_id]}
        await page.wait_for_function(
            """expected => window.__qaReceivedWait?.some(x =>
                x.id === expected.id && x.sid === expected.sid &&
                JSON.stringify(x.holders) === JSON.stringify(expected.holders))""",
            arg=expected, timeout=5000,
        )
        return expected

    async with async_playwright() as p:
        browser, page = await _open_skill(p, app_url, "zh", ma.SKILL, ws_forward, dialog_ref=REF, dialog_text=DESC)
        try:
            def capture(response):
                url = response.url
                if FINAL_HISTORY.search(url):
                    requests.append({"path": url, "status": response.status, "stage": "reloaded" if after_reload else "initial"})
                elif response.request.method == "POST" and (SEND.search(url) or any(
                    part in url for part in ("/asks/", "/wavespeed/run", "/mcp_command_result", "/continue")
                )):
                    requests.append({"path": url, "status": response.status, "body": response.request.post_data_json})

            page.on("response", capture)
            page.on("pageerror", lambda error: print("PAGE ERROR", error, flush=True))
            await page.screenshot(path=str(output / "01-attached-composer.png"))
            await _send_text(page, DESC)
            question = page.locator('[data-testid="question-dock"] .ca-q')
            await question.wait_for(timeout=15000)
            assert await question.count() == 1
            assert await question.locator(".ca-q__opt[data-on]").count() == 0
            source = question.locator(".ca-q__block").filter(has_text=ZH_SOURCE)
            aspect = question.locator(".ca-q__block").filter(has_text=ZH_ASPECT)
            assert await source.locator("button.ca-q__opt").count() == 3
            assert await source.locator('input[placeholder="其他情况"]').is_enabled()
            assert await aspect.locator("button.ca-q__opt").count() == 3
            assert await aspect.locator("input").count() == 0
            await page.screenshot(path=str(output / "02-zero-preselect-questions.png"))
            await source.locator("button.ca-q__opt").nth(1).click()
            await aspect.locator("button.ca-q__opt").first.click()
            assert not mock_ws["quotes"] and not mock_ws["submits"]
            await submit_question(question)
            quote = page.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=16000)
            quote_text = await quote.inner_text()
            print("FIRST QUOTE", quote_text, flush=True)
            assert "线稿预览" in quote_text and "1152" in quote_text and "2048" in quote_text and "9:16" in quote_text
            assert not mock_ws["submits"]
            sends = [event for event in requests if SEND.search(event["path"])]
            assert len(sends) == 1 and sends[0]["status"] == 200 and sends[0]["body"]["text"] == DESC
            assert len(sends[0]["body"]["refs"]) == 1, sends
            await quote.screenshot(path=str(output / "03-preview-unconfirmed-quote.png"))
            save("first-unconfirmed-quote.json", first_quote=quote_text, persisted_asks=await _asks_in_chat(state["chat"]))
            print("FIRST QUOTE VERIFIED", flush=True)
            await quote.get_by_test_id("chat-inline-confirm-ok").click()
            await question.get_by_text(re.compile("构图")).first.wait_for(timeout=20000)
            assert len(mock_ws["submits"]) == 1
            assert await question.locator(".ca-q__opt[data-on]").count() == 0
            assert await question.locator("button.ca-q__opt").count() == 9
            await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
            await page.screenshot(path=str(output / "04-preview-and-compositions.png"))
            for i in range(3):
                await question.locator("button.ca-q__opt").nth(i).click()
            body = question.get_by_test_id("question-body")
            await body.evaluate("el => el.scrollTop = el.scrollHeight")
            assert len(mock_ws["submits"]) == 1
            await submit_question(question)
            next_quote = quote.filter(has=page.get_by_test_id("chat-inline-confirm-ok"))
            await next_quote.wait_for(timeout=16000)
            second = await next_quote.inner_text()
            print("FINAL QUOTE", second, flush=True)
            final_prices = await next_quote.locator(".ca-keys__row .ca-panel__val").all_inner_texts()
            assert [re.sub(r"\D", "", value) for value in final_prices] == ["9", "9", "9", "27"], second
            assert len(mock_ws["submits"]) == 1, second
            await next_quote.screenshot(path=str(output / "05-selected-finals-unconfirmed-quote.png"))
            save("second-unconfirmed-quote.json", second_quote=second, persisted_asks=await _asks_in_chat(state["chat"]))
            await next_quote.get_by_test_id("chat-inline-confirm-ok").click()
            await asyncio.wait_for(first_final_wait.wait(), timeout=18)
            first_final = next(row for row in reversed(tools) if row["name"] == "generate_image")
            holder_id, = json.loads(first_final["result"])["ids"]
            assert len(mock_ws["submits"]) == 2
            project = parse_qs(urlsplit(page.url).query)["project"][0]
            origin = urlsplit(page.url)
            endpoint = f"{origin.scheme}://{origin.netloc}/api/comfyart/projects/{project}"
            for _ in range(45):
                saved = await page.request.get(endpoint)
                assert saved.ok, saved.status
                doc = (await saved.json())["document"]["store"]
                if doc.get(holder_id, {}).get("meta", {}).get("job", {}).get("id") == "ws:task2":
                    break
                await asyncio.sleep(0.1)
            else:
                raise AssertionError(f"first final holder was not autosaved: {holder_id}")
            before_reload = await page.evaluate("id => window.__caEditor.getShape(id).meta.job", holder_id)
            assert before_reload["id"] == "ws:task2"
            original_approvals = approvals()
            assert len(original_approvals) == 2 and all(a["status"] in (200, 202) for a in original_approvals)
            if mode == "in-flight":
                old_wait_frame = await received_wait(holder_id)
                assert old_wait_frame in ws_forward["commands"]
                old_document_receipt = await document_received(page, old_wait_frame)
                assert not received_reply(old_wait_frame["data"]["id"])
                assert old_wait_frame["data"]["project"] == project
                print("CHROMIUM OLD DOCUMENT RECEIVED WAIT", old_document_receipt, flush=True)
            await page.screenshot(path=str(output / "06-before-physical-reload.png"))
            if old_wait_frame:
                assert not received_reply(old_wait_frame["data"]["id"])
            await page.reload(wait_until="domcontentloaded")
            await page.wait_for_function(
                "id => window.__caEditor?.getShape(id)?.meta?.job?.id === 'ws:task2'",
                arg=holder_id, timeout=15000,
            )
            _, rebound_sockets = await ws_forward["bind"](page)
            await page.get_by_title("历史对话", exact=True).wait_for(timeout=10000)
            after_reload = await page.evaluate("id => window.__caEditor.getShape(id).meta.job", holder_id)
            assert after_reload["id"] == before_reload["id"]
            assert len(mock_ws["submits"]) == 2
            await page.get_by_title("历史对话", exact=True).click()
            history = page.locator(".ca-history__item").filter(has_text=chat_store.get_chat(state["chat"])["title"])
            await history.first.click(timeout=10000)
            await page.get_by_text(DESC, exact=True).first.wait_for(timeout=10000)
            await page.screenshot(path=str(output / "07-after-physical-reload.png"))
            if mode == "in-flight":
                assert {"action": "close", "sid": old_wait_frame["sid"]} in ws_forward["lifecycle"]
                assert old_wait_frame["sid"] not in rebound_sockets
                if EXPECT_REATTACH:
                    new_wait_frame = await received_wait(holder_id, excluding=old_wait_frame["sid"])
                    new_document_receipt = await document_received(page, new_wait_frame)
                    assert new_wait_frame["sid"] in rebound_sockets
                    assert new_wait_frame in ws_forward["commands"]
                    assert new_wait_frame["data"]["project"] == project
                    assert new_wait_frame["data"]["chat"] == old_wait_frame["data"]["chat"]
                    assert new_wait_frame["data"]["id"] != old_wait_frame["data"]["id"]
                    print("CHROMIUM NEW DOCUMENT RECEIVED WAIT", new_document_receipt, flush=True)
                    stale = {
                        "command_id": old_wait_frame["data"]["id"], "client_id": old_wait_frame["sid"],
                        "ok": False, "error": "QA: late response from the old browser document",
                    }
                    reply_url = f"{origin.scheme}://{origin.netloc}/api/comfyart/mcp_command_result"
                    response = await page.request.post(reply_url, data=stale)
                    stale_reply = {"status": response.status, "body": await response.json(), "request": stale}
                    assert stale_reply["status"] == 200 and stale_reply["body"] == {
                        "ok": False, "reason": "unknown or expired command",
                    }, stale_reply
                    assert state.get("result") is None and len(mock_ws["submits"]) == 2
                    print("STALE BROWSER REPLY REJECTED", stale_reply, flush=True)
            save("held-reload-wire.json", persisted_asks=await _asks_in_chat(state["chat"]))
            allow_wait.set()
            mock_ws["release"].set()
            await page.wait_for_function(
                """() => window.__caEditor?.getCurrentPageShapes().some(s =>
                  s.type === 'image' && window.__caEditor.getAsset(s.props.assetId)?.props.src.includes('ws_task2_0'))""",
                timeout=15000,
            )
            await page.screenshot(path=str(output / "08-recovered-first-final.png"))
            if mode == "in-flight":
                for _ in range(245):
                    if state.get("result") is not None:
                        break
                    await asyncio.sleep(0.1)
                save("post-recovery-wire.json", provider_result=state["result"], persisted_asks=await _asks_in_chat(state["chat"]))
            else:
                await page.get_by_text(DONE, exact=True).wait_for(timeout=25000)
            await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
            assets = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
                const a = window.__caEditor.getAsset(s.props.assetId);
                return {shape:s.id, asset:a.id, src:a.props.src, pixels:[a.props.w,a.props.h]};
              })""")
            save("settled-wire.json", canvas=assets, provider_result=state["result"], persisted_asks=await _asks_in_chat(state["chat"]))
            await page.screenshot(path=str(output / "09-settled-canvas.png"))
            assert len(assets) == 4 and [a["pixels"] for a in assets] == [[1440, 2560], *([[2048, 2048]] * 3)]
            assert len(mock_ws["submits"]) == 4
            assert approvals() == original_approvals, approvals()
            assert len([entry for entry in requests if SEND.search(entry["path"])]) == 1
            assert not any("/continue" in entry["path"] for entry in requests)
            if EXPECT_REATTACH and mode == "in-flight":
                assert new_wait_frame is not None and received_reply(new_wait_frame["data"]["id"])
                assert stale_reply and stale_reply["body"].get("ok") is False
                wait_frames = [frame for frame in ws_forward["browser_frames"]
                               if frame["data"]["action"] == "wait_generation"
                               and frame["data"]["args"].get("ids") == [holder_id]]
                assert wait_frames == [old_wait_frame, new_wait_frame], wait_frames
                waits = [json.loads(row["result"]) for row in tools
                         if row["name"] == "wait_generation" and row["arguments"].get("ids") == [holder_id]]
                assert len(waits) == 1
                result, = waits[0]["results"]
                assert result["id"] == holder_id and result["placed"]
                assert result["urls"] == [assets[1]["src"]]
            uploads = mock_ws["uploads"]
            image_urls = [body["images"] for _, body in mock_ws["submits"]]
            assert len(image_urls[0]) == 1 and uploads[image_urls[0][0]]["sha256"] == REF_SHA
            assert all(len(refs) == 2 and uploads[refs[0]]["sha256"] == REF_SHA for refs in image_urls[1:])
            crop_hashes = [uploads[refs[1]]["sha256"] for refs in image_urls[1:]]
            assert len(set(crop_hashes)) == 3 and ARCHIVE_SHA not in crop_hashes
            asks = await _asks_in_chat(state["chat"])
            assert [a["kind"] for a in asks] == ["question", "plan_quote", "question", "plan_quote"]
            assert [a["ask_id"] for a in asks if a["kind"] == "plan_quote"] == [
                e["path"].split("/asks/", 1)[1].split("/", 1)[0] for e in original_approvals
            ]
            ledger = asks[0][ma.LEDGER]
            assert all(ledger[key]["delivered"] for key in ("preview", "final:1", "final:2", "final:3"))
            await page.screenshot(path=str(output / "09-preview-and-three-mock-finals.png"))
            save("full-wire.json", second_quote=second, canvas=assets, persisted_asks=asks, crop_hashes=crop_hashes)
        except Exception:
            await page.screenshot(path=str(output / "failure-canvas.png"))
            save("last-diagnostic.json", persisted_asks=await _asks_in_chat(state.get("chat") or ""))
            raise
        finally:
            allow_wait.set()
            mock_ws["release"].set()
            _cancel_asks(state.get("chat") or "")
            await browser.close()
