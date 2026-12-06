"""#1093 frozen-source regression through real shared HTTP/MCP."""
import io
import json
import os
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest
from aiohttp import web
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright

import test_e2e_comment_edit as host
from case_fixture import ASK, BASELINE, BRIEF, RESULT, SKILL, TITLE, scripted
from ComfyArt.api import bot_turns, chat_store, paid_guard
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from server import PromptServer

PIXELS = (2048, 2048)
USER_RATIO = "4:5"
USER_PIXELS = (1638, 2048)

PAID_ENDPOINT = re.compile(r"/(?:bot/(?:chats/[^/]+/)?send|asks/[^/]+/answer|wavespeed/run|mcp_command_result)$")
FIXTURE_PRICES = {
    "openai/gpt-image-2.6-flare/text-to-image": 0.04,
    "openai/gpt-image-2.6-flare/edit": 0.07,
    "openai/gpt-image-2.6-sunburst/edit": 0.07,
    "google/nano-banana-pro/text-to-image": 0.04,
    "google/nano-banana-pro/edit": 0.07,
}


def output_image(size):
    image = Image.new("RGB", size, (240, 240, 240))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=95)
    draw.text((size[0] // 2, size[1] // 2), "MOCK LOGO OUTPUT", fill=(30, 30, 30), font=font, anchor="mm")
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()

@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    base_handle = web.Application._handle
    size = USER_PIXELS if os.environ.get("LOGO_MODE") == "ratio" else PIXELS
    asset = output_image(size)
    asset_sha256 = sha256(asset).hexdigest()
    uploads, wire = {}, []
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({name: host.FIXTURE[name] for name in FIXTURE_PRICES})
    monkeypatch.setattr(host, "MODELS", list(models.values()))

    async def handle(app, request):
        path, method = request.path, request.method
        if path == "/api/v3/media/upload/binary" and method == "POST":
            async for part in await request.multipart():
                if part.name == "file":
                    data = bytes(await part.read())
                    uri = str(request.url.with_path(f"/cdn/fixture-upload-{len(uploads) + 1}.png").with_query(None))
                    uploads[uri] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
                    wire.append({"event": "upload", "url": uri, **uploads[uri]})
                    return web.json_response({"code": 200, "data": {"download_url": uri}})
            raise web.HTTPBadRequest(text="expected upload")
        if path.startswith("/api/v3/predictions/") and path.endswith("/result"):
            task = path.split("/")[-2]
            assert task == "task1", task
            url = str(request.url.with_path("/cdn/mock-logo.png").with_query(None))
            wire.append({"event": "result", "task": task, "sha256": asset_sha256})
            return web.json_response({"code": 200, "data": {"id": task, "status": "completed", "outputs": [url]}})
        if path == "/cdn/mock-logo.png":
            return web.Response(body=asset, content_type="image/png")
        if method == "POST" and path.startswith("/api/v3/"):
            wire.append({"event": "quote" if path.endswith("/model/price") else "submit",
                         "path": path, "body": await request.json()})
        return await base_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", handle)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update(FIXTURE_PRICES)
        state.update(uploads=uploads, wire=wire, fixture_sha256=asset_sha256)
        yield state


def quote_blocks(chat_id):
    return [block for msg in chat_store.list_messages(chat_id) for block in msg.get("blocks", [])
            if block.get("kind") == "plan_quote"]


async def snapshot(page):
    return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
      const a = window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id, pixels:[a?.props.w,a?.props.h], src:a?.props.src};
    })""")


async def render_canvas(page, shapes):
    await page.evaluate("() => { const e=window.__caEditor; e.selectNone(); e.zoomToFit({animation:{duration:0}}); }")
    await page.wait_for_function("""ids => ids.every(id => {
      const image=document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`);
      return image?.complete && image.naturalWidth>0 && image.getBoundingClientRect().width>40;
    })""", arg=[item["shape"] for item in shapes], timeout=12000)
    return await page.evaluate("""async ids => {
      const imgs=ids.map(id=>document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`));
      await Promise.all(imgs.map(img=>img.decode()));
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      return imgs.map(img=>({src:img.currentSrc,pixels:[img.naturalWidth,img.naturalHeight],bounds:img.getBoundingClientRect().toJSON()}));
    }""", [item["shape"] for item in shapes])


async def test_logo_abstract_frozen_brief(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["LOGO_ARTIFACTS"])
    mode = os.environ.get("LOGO_MODE", "source")
    has_source = mode != "missing"
    typed_ratio = mode == "ratio"
    user_brief = BRIEF + (" 成品画幅请用 4:5。" if typed_ratio else "")
    output_pixels = USER_PIXELS if typed_ratio else PIXELS
    output_ratio = USER_RATIO if typed_ratio else "1:1"
    provider, state = local_agent
    state["respond"] = scripted(state, has_source=has_source)
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    real_request = LocalLlmProvider._request_json.__get__(provider)
    fake_model_request = provider._request_json
    real_mcp = LocalLlmProvider._mcp_call_tool.__get__(provider)
    traffic, rpc_wire, tool_trace, finished, confirms = [], [], [], [], []
    real_confirm = provider._confirm_plan

    async def record_confirm(spec, turn, handle, **kwargs):
        confirms.append({"spec": spec.copy(), "chat_id": turn.chat_id})
        result = await real_confirm(spec, turn, handle, **kwargs)
        confirms[-1]["result"] = result
        confirms[-1]["confirmation_id"] = spec.get("confirmation_id")
        return result

    monkeypatch.setattr(provider, "_confirm_plan", record_confirm)
    evidence = {
        "baseline": BASELINE, "source_attached": has_source, "mode": mode,
        "typed_ratio": USER_RATIO if typed_ratio else None, "expected_output_pixels": output_pixels,
        "external_cost_usd": 0, "fixture": "scripted LLM and synthetic local output",
        "pins": subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines(),
    }

    async def loopback_request(session, method, url, **kwargs):
        target = urlsplit(url)
        if target.path != "/comfyart/mcp":
            return await fake_model_request(session, method, url, **kwargs)
        assert target.hostname == "127.0.0.1" and target.port == origin.port
        result = await real_request(session, method, url, **kwargs)
        request = kwargs["json_body"]
        rpc_wire.append({"method": request["method"], "tool": request.get("params", {}).get("name"),
                         "is_error": (result.get("result") or {}).get("isError"), "rpc_error": result.get("error")})
        return result

    async def trace_mcp(session, endpoint, name, args):
        guard = paid_guard.TURNS.get(state["chat"])
        prior_guard = {"cap": guard.cap, "user_count": guard.user_count, "used": dict(guard.used)} if guard else None
        text, images = await real_mcp(session, endpoint, name, args)
        tool_trace.append({"name": name, "args": args, "result": text, "prior_guard": prior_guard,
                           "provider_posts": len(mock_ws["submits"])})
        return text, images

    original_broadcast = bot_turns.broadcast

    def track_event(event, payload):
        if event == "turn_done":
            finished.append(dict(payload))
        return original_broadcast(event, payload)

    monkeypatch.setattr(provider, "_request_json", loopback_request)
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider, "_mcp_call_tool", trace_mcp)
    monkeypatch.setattr(bot_turns, "broadcast", track_event)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def audit(response):
            path = urlsplit(response.url).path
            if response.request.method == "POST" and PAID_ENDPOINT.search(path):
                traffic.append({"path": path, "status": response.status, "body": response.request.post_data_json})

        page.on("response", audit)
        try:
            await page.goto(app_url + "?view=skills")
            wall = page.get_by_test_id("skills-wall")
            await wall.wait_for(timeout=12000)
            tile = wall.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=10000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
            assert not await page.locator('[data-testid="skill-run-dialog"]').count()
            await _bind_open_project(page)
            anchor = None
            if has_source:
                source = Path(os.environ["LOGO_SOURCE"])
                source_bytes = source.read_bytes()
                assert sha256(source_bytes).hexdigest() == BASELINE["source_sha256"]
                with Image.open(io.BytesIO(source_bytes)) as image:
                    assert image.mode == "RGB" and image.size == PIXELS
                await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(source))
                await page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip").wait_for(timeout=12000)
                [anchor] = await snapshot(page)
                assert tuple(anchor["pixels"]) == PIXELS
                state["source"] = anchor
                evidence["source"] = {**anchor, "filename": source.name, "sha256": BASELINE["source_sha256"]}

            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as posted:
                await _send_text(page, user_brief)
            sent = await posted.value
            request = sent.request.post_data_json
            assert sent.status == 200 and request["text"] == user_brief and request.get("skill")
            assert not request.get("preset")
            evidence["exact_send"] = request
            question = page.locator('[data-testid="question-dock"] .ca-q')
            quote = page.get_by_test_id("chat-inline-planquote")

            if not has_source:
                assert request["refs"] == []
                await question.wait_for(timeout=16000)
                assert await question.count() == 1
                assert await question.locator(".ca-q__prompt").all_inner_texts() == [ASK["prompt"]]
                assert not await question.locator(".ca-q__opt[data-on], .ca-q__rec").count()
                await page.wait_for_timeout(1100)
                assert await question.count() == 1 and not await quote.count()
                assert await snapshot(page) == [] and state["n"] == 1
                assert not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"]
                assert not any(row["path"].endswith("/wavespeed/run") for row in traffic)
                assert not finished and not quote_blocks(state["chat"])
                await question.screenshot(path=str(out / "01-missing-source-question.png"))
                await page.screenshot(path=str(out / "02-missing-source-canvas.png"))
                evidence.update(verified=True, question_card_count=1, selected_questions=[], quote_cards=0)
                return

            [ref] = request["refs"]
            assert ref["id"] == anchor["shape"] and ref["src"] == anchor["src"]
            await quote.wait_for(timeout=16000)
            [observed] = confirms
            pending, card = observed["spec"], quote
            assert pending["kind"] == "plan_quote" and len(pending["lines"]) == 1 and pending["price_state"] == "quote"
            assert await quote.count() == 1 and not await question.count()
            assert TITLE in await card.inner_text()
            assert len(mock_ws["quotes"]) == 1 and not mock_ws["submits"]
            assert not mock_ws["uploads"]
            assert len(await snapshot(page)) == 1
            proposed = state["fixture_trace"][0]["arguments"]["steps"][0]["arguments"]
            assert proposed["refs"] == [anchor["shape"]] and proposed["ratio"] == "1:1"
            [provider_price] = mock_ws["quotes"]
            assert provider_price["input"]["aspect_ratio"] == output_ratio
            assert provider_price["input"]["resolution"] == "2k"
            evidence["model_proposed_ratio"] = proposed["ratio"]
            evidence.update(quote=pending, pre_start_provider_posts=0, question_card_count=0)
            await render_canvas(page, [anchor])
            await card.screenshot(path=str(out / "01-one-quote.png"))
            await page.screenshot(path=str(out / "02-source-before-start.png"))
            async with page.expect_response(
                lambda reply: reply.request.method == "POST" and "/asks/" in urlsplit(reply.url).path and reply.url.endswith("/answer")
            ) as posted:
                await card.get_by_test_id("chat-inline-confirm-ok").click()
            started = await posted.value
            assert started.status == 202 and started.request.post_data_json["selected"] == ["start"]
            evidence["start"] = started.request.post_data_json

            await page.get_by_text(RESULT, exact=True).wait_for(timeout=26000)
            terminal = await _wait(lambda: finished[-1] if finished else None, timeout=8)
            assert terminal and terminal["status"] == "done", terminal
            shapes = await snapshot(page)
            assert [item["shape"] for item in shapes] == [anchor["shape"], state["placed"]["shape"]]
            assert [tuple(item["pixels"]) for item in shapes] == [PIXELS, output_pixels]
            decoded = await render_canvas(page, shapes)
            originals = []
            for item, size in zip(shapes, (PIXELS, output_pixels), strict=True):
                response = await page.request.get(urljoin(app_url, item["src"]))
                assert response.ok, await response.text()
                data = await response.body()
                with Image.open(io.BytesIO(data)) as image:
                    assert image.size == size, image.size
                originals.append({"src": item["src"], "pixels": size, "sha256": sha256(data).hexdigest()})
            assert [item["sha256"] for item in originals] == [BASELINE["source_sha256"], mock_ws["fixture_sha256"]]
            [(model, body)] = mock_ws["submits"]
            assert model.endswith("/edit") and body["aspect_ratio"] == output_ratio and body["resolution"] == "2k", body
            [provider_ref] = body["images"]
            assert mock_ws["uploads"][provider_ref]["sha256"] == BASELINE["source_sha256"]
            [generate] = [record for record in tool_trace if record["name"] == "generate_image"]
            assert generate["args"]["refs"] == [anchor["shape"]] and generate["args"]["ref_modes"] == ["content"]
            assert (generate["args"]["width"], generate["args"]["height"]) == output_pixels
            [browser_submit] = [row for row in traffic if row["path"].endswith("/wavespeed/run")]
            inputs = browser_submit["body"]["inputs"]
            assert (inputs["width"], inputs["height"]) == output_pixels and browser_submit["status"] == 200
            assert len(confirms) == 1 and confirms[0]["result"] == "start"
            assert urlsplit(started.url).path.endswith(f"/{confirms[0]['confirmation_id']}/answer")
            assert not await quote.count() and not await question.count()
            await page.screenshot(path=str(out / "03-final-canvas.png"))
            evidence.update(verified=True, canvas=shapes, decoded_canvas=decoded, downloaded_originals=originals)
        finally:
            if not evidence.get("verified"):
                await page.screenshot(path=str(out / "diagnostic.png"), timeout=5000)
            evidence.update(browser_http=traffic, mcp=tool_trace, provider=mock_ws, turn_done=finished,
                            model_fixture=state.get("fixture_trace"), placed=state.get("placed"),
                            raw_usage=store.list_usage_events(), mcp_http=rpc_wire, confirmations=confirms)
            (out / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n")
            _cancel_asks(state.get("chat") or "")
            await browser.close()
