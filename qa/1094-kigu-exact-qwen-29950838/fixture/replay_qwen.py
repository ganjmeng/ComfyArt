"""Replay a schema-backed exact square with the frozen KIGU prompt and photo."""
import asyncio
import io
import json
import os
import re
import subprocess
from types import SimpleNamespace
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import aiohttp
import pytest
from aiohttp import web
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright

import test_e2e_comment_edit as host
from case_fixture import BASELINE, BRIEF, PROMPT, RESULT, SKILL, TITLE, scripted
from ComfyArt.api import bot_turns, chat_store, gen_ledger, paid_guard, wavespeed
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from server import PromptServer
import qwen_transport
from qwen_transport import MODEL, PIXELS, SIZE, SupplierFence, exact_quote, exact_submit, live_credential, usd

MODE = os.environ["KIGU_QWEN_MODE"]
assert MODE in ("adapter", "dry", "quote", "live")
PRODUCT_PIN = json.loads(Path(os.environ["KIGU_QWEN_PIN"]).read_text())
PIN = tuple(PRODUCT_PIN[name] for name in ("head", "tree", "dist"))
EXPECTED_MODEL = MODEL
OFFICIAL = MODE in ("quote", "live")
PRICE_ONLY = MODE == "quote"
MOCK_PIXELS = PIXELS


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{wavespeed._base()}/api/v3/balance") as response:
            assert response.ok
            return (await response.json())["data"]["balance"]

PAID_ENDPOINT = re.compile(r"/(?:bot/(?:chats/[^/]+/)?send|asks/[^/]+/answer|wavespeed/run|mcp_command_result)$")
FIXTURE_PRICES = {MODEL: 0.03}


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
    asset = output_image(MOCK_PIXELS)
    asset_sha256 = sha256(asset).hexdigest()
    uploads, wire = {}, []
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({name: host.FIXTURE[name] for name in FIXTURE_PRICES})
    monkeypatch.setattr(host, "MODELS", list(models.values()))

    async def handle(app, request):
        path, method = request.path, request.method
        if path == "/api/v3/balance" and method == "GET":
            return web.json_response({"code": 200, "data": {"balance": 2.0}})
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



async def test_qwen_adapter_keeps_exact_payload_and_skips_quote_media(monkeypatch):
    schema = wavespeed._schema(host.FIXTURE[MODEL])
    assert schema["properties"]["size"]["x-hidden"] is True
    assert schema["properties"]["size"].get("enum") is None
    assert not {"aspect_ratio", "resolution"} & schema["properties"].keys()

    async def catalog():
        return {MODEL: host.FIXTURE[MODEL]}

    media_calls = []
    media_uri = "http://127.0.0.1/fixture/original.png"

    async def media(_session, ref):
        media_calls.append(ref)
        return media_uri

    monkeypatch.setattr(wavespeed, "catalog", catalog)
    monkeypatch.setattr(wavespeed, "_media", media)
    inputs = {"width": 2048, "height": 2048, "ratio": "1:1", "images": ["fixture-ref"], "prompt": PROMPT}
    priced = await wavespeed.priced_inputs(MODEL, inputs)
    exact_quote({"model_id": MODEL, "input": priced})
    assert not media_calls

    submitted = await wavespeed.build_payload(object(), schema, inputs, MODEL)
    exact_submit(submitted, media_uri, sha256(PROMPT.encode()).hexdigest())
    assert media_calls == ["fixture-ref"]
    with pytest.raises(AssertionError):
        exact_submit(dict(submitted, size="1920*1920"), media_uri, sha256(PROMPT.encode()).hexdigest())
    with pytest.raises(AssertionError):
        exact_quote({"model_id": EXPECTED_MODEL, "input": {"size": SIZE, "images": [media_uri]}})


async def test_qwen_official_price_only_fence_blocks_all_media(tmp_path, monkeypatch):
    requests = []

    class Price:
        status = 200
        ok = True

        async def json(self, *, content_type=None):
            return {"code": 200, "data": {"price": 0.03}}

    async def fake_provider(session, method, url, *args, **kwargs):
        requests.append((method, str(url), kwargs.get("json")))
        return Price()

    monkeypatch.setattr(qwen_transport, "RAW_REQUEST", fake_provider)
    origin = "https://api.wavespeed.ai"
    # Even a fabricated native Start cannot unlock media in the official quote mode.
    fence = SupplierFence(tmp_path, origin, MODEL, ("1:1",), BASELINE["source_sha256"], "fixture",
                          lambda: [{"ask_id": "x", "kind": "plan_quote", "status": "answered",
                                    "selected": ["start"]}], price_only=True, skill=SKILL)
    fence.ask, fence.released = "x", True
    fence.install(monkeypatch)
    body = {"model_id": MODEL, "input": {"size": SIZE, "images": ["ref-1"]}}
    async with aiohttp.ClientSession() as session:
        assert (await session.get(origin + qwen_transport.MODELS)).ok
        assert (await session.get(origin + qwen_transport.BALANCE)).ok
        with pytest.raises(AssertionError):
            await session.get(origin + qwen_transport.MODELS + "?variant=alt")
        with pytest.raises(AssertionError):
            await session.get(origin + qwen_transport.MODELS, json={"unexpected": "body"})
        assert (await session.post(origin + qwen_transport.PRICE, json=body)).ok
        for endpoint in (qwen_transport.UPLOAD, "/api/v3/" + MODEL,
                         "/api/v3/openai/gpt-image-2.6-flare/edit"):
            with pytest.raises(AssertionError, match="exact native Start"):
                await session.post(origin + endpoint, json={})
        wrong_model = {**body, "model_id": "openai/gpt-image-2.6-flare/edit"}
        with pytest.raises(AssertionError, match="Expected Qwen exact-square price"):
            await session.post(origin + qwen_transport.PRICE, json=wrong_model)
    assert requests == [
        ("GET", origin + qwen_transport.MODELS, None),
        ("GET", origin + qwen_transport.BALANCE, None),
        ("POST", origin + qwen_transport.PRICE, body),
    ]
    assert fence.catalog_reads == [200]
    assert not fence.attempts and not fence.uploads


async def test_qwen_live_gate_binds_review_amount_prompt_and_start(tmp_path, monkeypatch):
    from qwen_live_transport import LiveSupplierFence

    prompt = "approved fixture only"
    prompt_sha = sha256(prompt.encode()).hexdigest()
    common = {
        "pins": list(PIN), "verified": True, "source": {"sha256": BASELINE["source_sha256"]},
        "supplier_model": MODEL, "expected_supplier_size": SIZE, "wallet_delta_usd": 0,
        "quote": {"price_state": "quote", "lines": [{"source": "quote"}]},
        "effective_prompt_sha256": prompt_sha,
    }
    dry = {**common, "mode": "dry", "start": {"selected": ["start"]}, "actual_output_pixels": list(PIXELS),
           "output_size_matches_requested": True, "supplier_uploads": 1, "supplier_attempts": ["1:1"]}
    official = {**common, "mode": "quote", "disposition": "cancelled_native_quote", "supplier_uploads": 0,
                "supplier_attempts": [], "supplier_tasks": {}, "supplier_quote_usd": 0.03}
    for role, proof in (("DRY", dry), ("OFFICIAL", official)):
        receipt = tmp_path / (role.lower() + ".json")
        receipt.write_text(json.dumps(proof))
        monkeypatch.setenv(f"KIGU_QWEN_{role}_RECEIPT", str(receipt))
    monkeypatch.setenv("KIGU_QWEN_LIVE_APPROVED", "yes")
    monkeypatch.setenv("KIGU_QWEN_LIVE_MAX_USD", "0.04")
    monkeypatch.setenv("KIGU_QWEN_LIVE_ATTEMPT_DIR", str(tmp_path))
    blocks = []
    fence = LiveSupplierFence(tmp_path, "https://api.wavespeed.ai", MODEL, ("1:1",),
                              BASELINE["source_sha256"], "fixture-only", lambda: blocks,
                              price_only=False, skill=SKILL, pins=PIN)
    fence.prices["1:1"] = usd("0.03")
    args = {"skill": SKILL, "count": 1, "ratio": "1:1", "width": 2048, "height": 2048,
            "refs": ["shape:exact"], "ref_modes": ["content"], "prompt": prompt}
    step = {"tool": "generate_image", "text": TITLE, "arguments": args}
    with pytest.raises(AssertionError, match="Live price changed"):
        fence.stage("ask-exact", [step], [SimpleNamespace(amount=0.031)], "shape:exact")
    modified = {**step, "arguments": {**args, "prompt": "unreviewed prompt"}}
    with pytest.raises(AssertionError):
        fence.stage("ask-exact", [modified], [SimpleNamespace(amount=0.03)], "shape:exact")
    fence.stage("ask-exact", [step], [SimpleNamespace(amount=0.03)], "shape:exact")
    approval = tmp_path / "release.json"
    approval.write_text(json.dumps({"ask": "wrong-ask"}))
    with pytest.raises(AssertionError, match="Release did not match"):
        await fence.release(4)
    approval.write_text(json.dumps(fence.challenge()))
    await fence.release(4)
    with pytest.raises(AssertionError, match="exact native Start"):
        fence.check_start()
    blocks.append({"ask_id": "ask-exact", "kind": "plan_quote", "status": "answered", "selected": ["start"]})
    fence.check_start()
    assert not fence.attempts and not list(tmp_path.glob("attempt-*.json"))


async def test_logo_abstract_frozen_brief(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    assert MODE != "adapter"
    out = Path(os.environ["LOGO_ARTIFACTS"])
    mode = os.environ.get("LOGO_MODE", "source")
    assert mode == "source"
    user_brief, output_pixels, output_ratio = BRIEF, PIXELS, "1:1"
    provider, state = local_agent
    state["respond"] = scripted(state, has_source=True)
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
    pins = tuple(subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines())
    assert pins == PIN
    evidence = {"baseline": BASELINE, "source_attached": True, "mode": MODE, "pins": pins,
                "expected_output_pixels": output_pixels, "expected_supplier_size": SIZE,
                "planner": "scripted frozen planner; model route resolved in product"}
    if OFFICIAL:
        monkeypatch.setenv("WAVESPEED_BASE_URL", "https://api.wavespeed.ai")
    original_aiohttp = aiohttp.ClientSession._request

    async def local_fallback(session, method, url, *args, **kwargs):
        assert urlsplit(str(url)).hostname in ("127.0.0.1", "localhost", "::1"), "Unexpected external request"
        return await original_aiohttp(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", local_fallback)
    if MODE == "live":
        from qwen_live_transport import LiveSupplierFence
        fence_type, approval = LiveSupplierFence, {"pins": PIN}
    else:
        fence_type, approval = SupplierFence, {}
    fence = fence_type(
        out, wavespeed._base(), EXPECTED_MODEL, (output_ratio,), BASELINE["source_sha256"],
        live_credential() if OFFICIAL else None, lambda: quote_blocks(state["chat"]),
        price_only=PRICE_ONLY, skill=SKILL, **approval,
    )
    fence.install(monkeypatch)
    original_quote = provider._quote_steps
    quotes = []
    allow_browser_catalog = asyncio.Event()
    catalog_probe = evidence["catalog_probe"] = {"browser_requests_delayed": 0}

    async def record_quote(steps, *args, **kwargs):
        catalog_probe["cached_models_at_quote_entry"] = len(wavespeed.cached_models())
        fence.record("native_quote_entered", cached_models=catalog_probe["cached_models_at_quote_entry"])
        try:
            quote = await original_quote(steps, *args, **kwargs)
            catalog_probe["backend_model_get_statuses"] = fence.catalog_reads.copy()
            catalog_probe["qwen_available_before_card"] = MODEL in wavespeed.cached_models()
            assert catalog_probe["qwen_available_before_card"]
            assert 200 in catalog_probe["backend_model_get_statuses"]
            if quote is not None:
                quotes.append((steps, quote))
            return quote
        finally:
            allow_browser_catalog.set()

    monkeypatch.setattr(provider, "_quote_steps", record_quote)
    opening_wallet = evidence["wallet_before_usd"] = await balance()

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
        async def defer_browser_catalog(route):
            if not allow_browser_catalog.is_set():
                catalog_probe["browser_requests_delayed"] += 1
                await allow_browser_catalog.wait()
            await route.continue_()

        app_origin = f"{origin.scheme}://{origin.netloc}"
        model_url = re.compile(rf"^{re.escape(app_origin)}/(?:api/)?comfyart/wavespeed/models(?:\?|$)")
        await context.route(model_url, defer_browser_catalog)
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
            source = Path(os.environ["LOGO_SOURCE"])
            source_bytes = source.read_bytes()
            assert sha256(source_bytes).hexdigest() == BASELINE["source_sha256"]
            with Image.open(io.BytesIO(source_bytes)) as image:
                assert image.mode == "RGB" and image.size == PIXELS
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(source))
            await page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip").wait_for(timeout=12000)
            [anchor] = await snapshot(page)
            assert tuple(anchor["pixels"]) == PIXELS
            original = await page.request.get(urljoin(app_url, anchor["src"]))
            assert original.ok and await original.body() == source_bytes
            state["source"] = anchor
            evidence["source"] = {**anchor, "filename": source.name, "sha256": BASELINE["source_sha256"]}

            catalog_probe["cached_models_at_send"] = len(wavespeed.cached_models())
            assert catalog_probe["cached_models_at_send"] == 0 and not fence.catalog_reads
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as posted:
                await _send_text(page, user_brief)
            sent = await posted.value
            request = sent.request.post_data_json
            assert sent.status == 200 and request["text"] == user_brief and request.get("skill")
            assert not request.get("preset")
            evidence["exact_send"] = request
            question = page.locator('[data-testid="question-dock"] .ca-q')
            quote = page.get_by_test_id("chat-inline-planquote")

            [ref] = request["refs"]
            assert ref["id"] == anchor["shape"] and ref["src"] == anchor["src"]
            await quote.wait_for(timeout=45000 if OFFICIAL else 16000)
            [observed] = confirms
            pending, card = observed["spec"], quote
            assert pending["kind"] == "plan_quote" and len(pending["lines"]) == 1 and pending["price_state"] == "quote"
            assert await quote.count() == 1 and not await question.count()
            assert TITLE in await card.inner_text()
            assert not fence.attempts and not fence.uploads and not fence.tasks
            assert not mock_ws["submits"] and not mock_ws["uploads"]
            assert len(await snapshot(page)) == 1
            [(prepared, app_quote)] = quotes
            [line] = app_quote.lines
            assert line.source == "quote" and line.units == 1
            proposed = state["fixture_trace"][0]["arguments"]["steps"][0]["arguments"]
            assert proposed["refs"] == [anchor["shape"]] and proposed["ratio"] == output_ratio
            assert "edit_model" not in proposed and "model" not in proposed
            [native_quote] = quote_blocks(state["chat"])
            ask = native_quote["ask_id"]
            evidence["quote_ask_id"] = ask
            [prepared_step] = prepared
            effective_prompt = prepared_step["arguments"]["prompt"].strip()
            assert effective_prompt != PROMPT and PROMPT in effective_prompt, "Shared guidance missing from prepared quote args"
            clauses = PRODUCT_PIN.get("prompt_clauses")
            assert isinstance(clauses, list) and clauses and all(effective_prompt.count(clause) == 1 for clause in clauses)
            evidence["effective_prompt_sha256"] = sha256(effective_prompt.encode()).hexdigest()
            fence.stage(ask, prepared, app_quote.lines, anchor["shape"])
            if not OFFICIAL:
                [provider_price] = mock_ws["quotes"]
                exact_quote(provider_price)
            evidence.update(quote=pending, pre_start_provider_posts=0, question_card_count=0)
            await render_canvas(page, [anchor])
            await card.screenshot(path=str(out / "01-one-quote.png"))
            await page.screenshot(path=str(out / "02-source-before-start.png"), mask=[page.get_by_test_id("ws-balance")])
            if PRICE_ONLY:
                async with page.expect_response(
                    lambda r: r.request.method == "POST" and r.url.endswith(f"/{ask}/answer")
                ) as cancelled:
                    await card.get_by_test_id("chat-inline-confirm-cancel").click()
                response = await cancelled.value
                assert response.status == 202 and response.request.post_data_json.get("selected") == ["cancel"]
                assert await _wait(lambda: finished[-1] if finished else None, timeout=12)
                assert len(await snapshot(page)) == 1
                assert not fence.attempts and not fence.uploads and not fence.tasks
                assert not any(row["path"].endswith("/wavespeed/run") for row in traffic)
                assert not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"]
                evidence["wallet_after_usd"] = await balance()
                evidence["wallet_delta_usd"] = round(opening_wallet - evidence["wallet_after_usd"], 8)
                assert evidence["wallet_delta_usd"] == 0
                evidence.update(verified=True, disposition="cancelled_native_quote")
                return

            await fence.release(opening_wallet)
            async with page.expect_response(
                lambda reply: reply.request.method == "POST" and "/asks/" in urlsplit(reply.url).path and reply.url.endswith("/answer")
            ) as posted:
                await card.get_by_test_id("chat-inline-confirm-ok").click()
            started = await posted.value
            assert started.status == 202 and started.request.post_data_json["selected"] == ["start"]
            evidence["start"] = started.request.post_data_json

            await page.get_by_text(RESULT, exact=True).wait_for(timeout=890000 if MODE == "live" else 26000)
            terminal = await _wait(lambda: finished[-1] if finished else None, timeout=8)
            assert terminal and terminal["status"] == "done", terminal
            shapes = await snapshot(page)
            assert [item["shape"] for item in shapes] == [anchor["shape"], state["placed"]["shape"]]
            assert tuple(shapes[0]["pixels"]) == PIXELS
            assert abs(shapes[1]["pixels"][0] / shapes[1]["pixels"][1] - 1) <= 0.015
            decoded = await render_canvas(page, shapes)
            originals = []
            [task] = fence.tasks.values()
            assert fence.attempts == [output_ratio] and len(fence.uploads) == 1
            for index, item in enumerate(shapes):
                response = await page.request.get(urljoin(app_url, item["src"]))
                assert response.ok
                data = await response.body()
                with Image.open(io.BytesIO(data)) as image:
                    pixels = image.size
                    ext = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[image.format]
                digest = sha256(data).hexdigest()
                expected = BASELINE["source_sha256"] if index == 0 else fence.originals[task]["sha256"]
                assert digest == expected
                if index == 1:
                    file_path = out / f"04-kigu-logo.{ext}"
                    with file_path.open("xb") as file:
                        file.write(data)
                    original = fence.originals[task]
                    assert tuple(original["supplier_pixels"]) == pixels
                    assert abs(pixels[0] / pixels[1] - 1) <= 0.015
                    original.update(native_file=file_path.name, canvas_metadata_pixels=item["pixels"])
                originals.append({"pixels": pixels, "sha256": digest})
            actual_pixels = originals[1]["pixels"]
            evidence["actual_output_pixels"] = actual_pixels
            evidence["output_size_matches_requested"] = actual_pixels == output_pixels
            if MODE == "dry":
                assert actual_pixels == MOCK_PIXELS
                [(model, body)] = mock_ws["submits"]
                assert model == EXPECTED_MODEL
                [upload] = fence.uploads
                exact_submit(body, upload, evidence["effective_prompt_sha256"])
                assert originals[1]["sha256"] == mock_ws["fixture_sha256"]
            else:
                assert not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"]
            generation = gen_ledger.run(task)
            assert generation["model"] == EXPECTED_MODEL and generation["status"] == "completed"
            assert generation["quoted_usd"] == fence.total
            [generate] = [record for record in tool_trace if record["name"] == "generate_image"]
            assert generate["args"]["refs"] == [anchor["shape"]] and generate["args"]["ref_modes"] == ["content"]
            assert (generate["args"]["width"], generate["args"]["height"]) == output_pixels
            assert sha256(generate["args"]["prompt"].strip().encode()).hexdigest() == evidence["effective_prompt_sha256"]
            [browser_submit] = [row for row in traffic if row["path"].endswith("/wavespeed/run")]
            inputs = browser_submit["body"]["inputs"]
            assert (inputs["width"], inputs["height"]) == output_pixels and browser_submit["status"] == 200
            assert len(confirms) == 1 and confirms[0]["result"] == "start"
            assert urlsplit(started.url).path.endswith(f"/{confirms[0]['confirmation_id']}/answer")
            assert not await quote.count() and not await question.count()
            evidence["wallet_after_usd"] = await balance()
            evidence["wallet_delta_usd"] = round(opening_wallet - evidence["wallet_after_usd"], 8)
            expected_debit = fence.total if MODE == "live" else 0
            assert abs(evidence["wallet_delta_usd"] - expected_debit) <= 0.0001
            await page.screenshot(path=str(out / "03-final-canvas.png"), mask=[page.get_by_test_id("ws-balance")])
            evidence.update(canvas=shapes, decoded_canvas=decoded, downloaded_originals=originals)
            assert evidence["output_size_matches_requested"], "Decoded original did not match the exact 2048×2048 contract"
            evidence["verified"] = True
        finally:
            allow_browser_catalog.set()
            if not evidence.get("verified"):
                await page.screenshot(path=str(out / "diagnostic.png"), timeout=5000, mask=[page.get_by_test_id("ws-balance")])
            if len(fence.originals) == 1:
                [original] = fence.originals.values()
                pixels = original["supplier_pixels"]
                evidence.setdefault("actual_output_pixels", pixels)
                evidence.setdefault("output_size_matches_requested", tuple(pixels) == output_pixels)
            evidence.update(supplier_model=EXPECTED_MODEL, supplier_quote_usd=fence.total,
                            supplier_uploads=len(fence.uploads), supplier_attempts=fence.attempts,
                            supplier_tasks=fence.tasks, supplier_originals=fence.originals,
                            browser_http=traffic, mcp=tool_trace, provider=mock_ws, turn_done=finished,
                            model_fixture=state.get("fixture_trace"), placed=state.get("placed"),
                            raw_usage=store.list_usage_events(), mcp_http=rpc_wire, confirmations=confirms)
            (out / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n")
            _cancel_asks(state.get("chat") or "")
            await browser.close()
