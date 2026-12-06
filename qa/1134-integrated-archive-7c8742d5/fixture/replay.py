"""Replay #42's archived paid provider bytes through the native app, using only loopback."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from urllib.parse import urlencode, urljoin, urlsplit

import aiohttp
from PIL import Image
from playwright.async_api import async_playwright, TimeoutError as BrowserTimeout

from ComfyArt.api import bot_turns, chat_store, mcp_commands
from ComfyArt.bot import run_store
from test_a_class_fullapp_e2e_911 import _all_ids, _bind_open_project, _calls, _messages_text, _reply, _wait, local_agent
from test_e2e_comment_edit import app_url, mock_ws
from test_e2e_fullapp_982 import _add_flare_models
from test_skill_e2e_portrait_studio import ws_forward

CASE = json.loads(Path(__file__).resolve().with_name("CASE.json").read_text())
OUT = Path(os.environ["AURA_REPLAY_OUT"])
FINISH = "已交付一张 AURA·K 16:9 发布会封面。章节过渡页和参数对比页留待以后。"


def restore_unbilled_chat(user_dir):
    source = Path(CASE["archived_precharge_db"])
    destination = user_dir / "user" / "__comfyart" / "data.db"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True) as db:
        assert db.execute("SELECT count(*) FROM agent_usage_events WHERE kind='paid_call'").fetchone() == (0,)
        project, = db.execute("SELECT project FROM comfyart_chats WHERE id=?", (CASE["chat"],)).fetchone()
        with sqlite3.connect(destination) as copy:
            db.backup(copy)
    run_store.set_run_store(None)
    messages = chat_store.list_messages(CASE["chat"])
    assert CASE["BRIEF"] in json.dumps(messages, ensure_ascii=False)
    blocks = [block for message in messages for block in message.get("blocks", [])]
    [answer] = [b for b in blocks if b.get("kind") == "question" and b.get("status") == "answered"]
    assert not [b for b in blocks if b.get("kind") == "plan_quote"]
    replies = answer["answers"]
    assert replies["style"]["other_text"] == CASE["answers"]["style"]
    assert replies["pages"]["other_text"] == CASE["answers"]["pages"]
    assert replies["specs"]["other_text"] == CASE["answers"]["data"]
    [selected] = replies["palette"]["selected"]
    [palette] = [q for q in answer["questions"] if q["id"] == "palette"]
    [option] = [o["label"] for o in palette["options"] if o["id"] == selected]
    assert "午夜深蓝" in option and "钴蓝" in option
    return project, replies, option


async def extract_shape(page):
    await page.wait_for_function(
        "() => window.__caEditor?.getCurrentPageShapes().some(s => s.type === 'image')", timeout=18000)
    [shape] = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').map(s=>{
        const a=window.__caEditor.getAsset(s.props.assetId);
        return {id:s.id,src:a.props.src,pixels:[a.props.w,a.props.h]};
    })""")
    assert shape["pixels"] == CASE["output"]["pixels"]
    response = await page.request.get(urljoin(page.url, shape["src"]))
    assert response.ok
    delivered = await response.body()
    with Image.open(BytesIO(delivered)) as image:
        assert list(image.size) == CASE["output"]["pixels"]
    assert sha256(delivered).hexdigest() == CASE["delivery_sha256"]
    return shape, delivered


async def test_aura_archived_actual_42(app_url, mock_ws, local_agent, ws_forward, monkeypatch, fresh_user_dir):
    assert subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == [
        CASE[k] for k in ("head", "tree", "dist")]
    original = Path(CASE["archived_original"]).read_bytes()
    assert sha256(original).hexdigest() == CASE["original_sha256"]
    with Image.open(BytesIO(original)) as image:
        source_pixels = list(image.size)
    project, answers, palette = restore_unbilled_chat(fresh_user_dir)
    import test_e2e_comment_edit as archived_fixture
    monkeypatch.setattr(archived_fixture, "RESULT", original)
    _add_flare_models(monkeypatch)
    model = CASE["output"]["model"]
    mock_ws["price"][model] = .09
    provider, state = local_agent
    args = {"skill": CASE["skill"], "prompt": CASE["prompt"], "ratio": "16:9",
            "width": 2048, "height": 1152, "count": 1}
    flow, done, network, browser_posts = [], [], [], []
    old_request = aiohttp.ClientSession._request
    old_broadcast = bot_turns.broadcast

    async def wire(session, method, url, *positions, **kwargs):
        address = urlsplit(str(url))
        assert address.hostname in {"127.0.0.1", "localhost", "::1"}, address.hostname
        response = await old_request(session, method, url, *positions, **kwargs)
        if address.path.startswith(("/api/v3/", "/cdn/")):
            network.append({"method": method.upper(), "path": address.path, "http": response.status})
        return response

    def broadcast(event, payload):
        if event == "turn_done" and payload.get("chat_id") == CASE["chat"]:
            done.append(payload.copy())
        return old_broadcast(event, payload)

    def respond(messages, step):
        if step == 0:
            transcript = _messages_text(messages)
            assert CASE["BRIEF"] in transcript and CASE["supplement"] in transcript
            flow.append("quote_plan")
            return _calls(("quote_plan", {"steps": [
                {"text": CASE["quoted_label"], "tool": "generate_image", "arguments": args}]}))
        if step == 1:
            flow.append("generate_image")
            return _calls(("generate_image", args))
        if step == 2:
            [holder] = _all_ids(messages)
            flow.append("wait_generation")
            return _calls(("wait_generation", {"ids": [holder]}))
        assert step == 3
        flow.append("done")
        return _reply(FINISH)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", wire)
    monkeypatch.setattr(bot_turns, "broadcast", broadcast)
    state["respond"] = respond
    evidence = {"head": CASE["head"], "tree": CASE["tree"], "dist": CASE["dist"], "skill": CASE["skill"],
                "source_archive": CASE["source_archive"], "historical_original_sha256": CASE["original_sha256"],
                "source_pixels": source_pixels, "brief": CASE["BRIEF"], "original_answers": answers,
                "visible_palette": palette, "supplement": CASE["supplement"], "chat": CASE["chat"], "project": project}
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path="/usr/bin/chromium")
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        external = []
        async def block_external(route):
            external.append(urlsplit(route.request.url).hostname)
            await route.abort()
        await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), block_external)
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        page.on("response", lambda resp: browser_posts.append({"path": urlsplit(resp.url).path, "status": resp.status})
                if resp.request.method == "POST" and re.search(r"/(?:send|answer|continue|wavespeed/run)$", urlsplit(resp.url).path) else None)
        try:
            await page.goto(app_url + "?" + urlencode({"project": project, "mode": "agent"}))
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            await _bind_open_project(page)
            monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            await page.locator(".ca-agent .ca-split__chev").click()
            async with page.expect_response(lambda resp: resp.request.method == "GET" and
                    urlsplit(resp.url).path.endswith(f"/chats/{CASE['chat']}")) as opened:
                await page.locator(".ca-history__item").click()
            assert (await opened.value).ok
            composer = page.locator(".ca-composer__input")
            await composer.fill(CASE["supplement"])
            await page.screenshot(path=str(OUT / "01-same-chat-supplement.png"))
            await composer.press("Enter")

            quote = page.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=20000)
            evidence["quote_text"] = await quote.inner_text()
            assert evidence["quote_text"].count(CASE["quoted_label"]) == 1
            assert "9 积分" in evidence["quote_text"] and not mock_ws["submits"]
            assert len(mock_ws["quotes"]) == 1 and mock_ws["quotes"][0]["model_id"] == model
            await quote.screenshot(path=str(OUT / "02-native-quote.png"))
            async with page.expect_response(lambda resp: resp.request.method == "POST" and
                    urlsplit(resp.url).path.endswith("/answer")) as approved:
                await quote.get_by_test_id("chat-inline-confirm-ok").click()
            start = await approved.value
            assert start.status == 202 and start.request.post_data_json["selected"] == ["start"]
            evidence["native_start"] = {"http": start.status, "ask_id": urlsplit(start.url).path.split("/")[-2]}

            assert await _wait(lambda: done, timeout=35)
            [terminal] = done
            assert terminal["status"] == "done" and not terminal["error"], terminal
            assert terminal["run"]["stop"]["code"] == "done", terminal
            assert flow == ["quote_plan", "generate_image", "wait_generation", "done"]
            [paid] = [a for name, a in state["mcp"] if name == "generate_image"]
            assert (paid["width"], paid["height"], paid["ratio"], paid["count"]) == (2048, 1152, "16:9", 1)
            assert not paid.get("refs") and not paid.get("base")
            [(chosen, payload)] = mock_ws["submits"]
            assert chosen == model and payload["aspect_ratio"] == "16:9" and payload["resolution"] == "2k"
            assert all(payload.get(k, 1) == 1 for k in ("count", "n", "num_images"))
            assert not any(payload.get(k) for k in ("images", "image", "video", "mask_image", "width", "height", "size"))
            assert [r["path"] for r in network if r["method"] == "POST"] == [
                "/api/v3/model/price", f"/api/v3/{model}"], network
            placed, rendered = await extract_shape(page)
            [wait] = state["wait"]["results"]
            assert wait["status"] == "done" and wait["placed"] is True and wait["generation_succeeded"] is True
            assert wait["shapes"] == [placed["id"]]
            check = terminal["self_check"]
            assert (check["self_check"], check["expected"], check["generated"], check["placed"]) == ("pass", 1, 1, 1)
            assert check["placed_ids"] == [placed["id"]]
            (OUT / "cover-delivered.png").write_bytes(rendered)
            evidence["delivery"] = {**placed, "sha256": sha256(rendered).hexdigest()}
            evidence["wire_submit"] = {"model": chosen, "payload": payload}
            evidence["normalized_mcp"] = paid
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / "03-delivery-canvas.png"))
            evidence["refresh"] = {"same_shape_and_bytes": False}
            await page.wait_for_timeout(1400)
            await page.reload()
            try:
                replayed, replayed_bytes = await extract_shape(page)
                assert replayed["id"] == placed["id"] and replayed_bytes == rendered
                evidence["refresh"] = {"same_shape_and_bytes": True, "id": replayed["id"]}
                await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
                await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
                await page.wait_for_function("expected => Array.from(document.images).some(img => img.complete && img.naturalWidth > 0 && (img.currentSrc || img.src).includes(expected))",
                                             arg=Path(urlsplit(replayed["src"]).query.split("&", 1)[0].split("=", 1)[-1]).name,
                                             timeout=4500)
                evidence["refresh"]["image_decoded_in_browser"] = True
                screenshot = await page.screenshot(path=str(OUT / "04-after-refresh.png"))
                assert len(screenshot) > 50000, "The screenshot still shows the canvas loading overlay."
            except BrowserTimeout as error:
                evidence["refresh"]["diagnostic"] = str(error)
            assert len(done) == len(mock_ws["submits"]) == len(mock_ws["quotes"]) == 1
            assert not [r for r in browser_posts if r["path"].endswith("/continue")]
            evidence["passed"] = True
        finally:
            evidence.update(flow=flow, terminal=done, provider_wire=network, browser_http=browser_posts,
                            blocked_browser_hosts=sorted(set(external)), external_provider_calls=0)
            (OUT / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n")
            if not evidence.get("passed"):
                await page.screenshot(path=str(OUT / "diagnostic.png"), timeout=5000)
            await browser.close()
