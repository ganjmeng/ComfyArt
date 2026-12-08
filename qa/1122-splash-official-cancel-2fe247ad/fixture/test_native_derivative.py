"""Offline Stage 2 exact file dimensions from the native shared image-edit tool."""
import asyncio
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import aiohttp
from aiohttp import web
from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_turns, chat_store, providers, wavespeed
from ComfyArt.api.skill_size import provider_submit
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from server import PromptServer
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _cancel_asks, _wait, local_agent, ws_forward
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from splash_price_fence import MODEL, TARGET, SplashPriceFence

DATA = json.loads(Path(__file__).with_name("cases.json").read_bytes())
MODE = os.environ["GAME_STAGE_TWO_PREFLIGHT_MODE"]
PROOFS = {
    "anchor_cutout": "bf5cea50c317d7f7f5b14991398f46e46f34497a218163e6e15540bdffb520e1",
    "source_generation": "431fea04fc92402013d22c035483f62f66a2be04f7f673c8ff2981c01ee36f17",
    "splash_start": "b1b693042f9dd3efa1674b6356d559ebb8c3d62475b36809b135033df32444ce",
    "splash_cancel": "4a29b2b90f041173aa1ec5783107c482fcc3f947f804de7ec9e1a62e4ebd2ed4",
}


def verify_predecessors(pins):
    records = {}
    for name, digest in PROOFS.items():
        raw = Path(os.environ[f"GAME_STAGE_TWO_PROOF_{name.upper()}"]).read_bytes()
        assert sha256(raw).hexdigest() == digest
        records[name] = json.loads(raw)
    rgba = records["anchor_cutout"]
    assert rgba["verified"] and rgba["action"] == "start" and rgba["delivered_alpha"]["alpha_screen_pass"]
    assert rgba["canvas_sha256"] == DATA["anchor"]["sha256"] and rgba["task"] == DATA["anchor"]["provider_task"]
    assert rgba["new_derivative_submits"] == 0 and rgba["usage_usd"] == [.004] and rgba["wallet_delta_usd"] == "0.004"
    source = records["source_generation"]
    assert source["source"]["sha256"] == rgba["source_sha256"] and source["task"] == rgba["source_task"]
    assert source["verified"] and source["provider_billing"]["deducted_usd"] == "0.03"
    assert source["provider_billing"]["deductions"] == 1 and source["later_stage_submits"] == 0
    for action in ("start", "cancel"):
        row = records["splash_" + action]
        assert row["action"] == action and row["verified"] and row["pins"] == pins
        assert row["source_sha256"] == rgba["canvas_sha256"] and row["target_pixels"] == [1080, 1920]
        assert row["wire"][0] == {"kind": "quote", **TARGET} and row["external_cost_usd"] == 0
        assert len(row["browser_submits"]) == int(action == "start")
    return {"source_task": source["task"], "source_usage_deduct_usd": "0.03",
            "cutout_task": rgba["task"], "cutout_wallet_delta_usd": "0.004"}


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir, variant):
    models = {m["model_id"]: m for m in host.MODELS}
    models[MODEL] = host.FIXTURE[MODEL]
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    handle = web.Application._handle

    async def with_loopback_balance(application, request):
        if MODE == "dry" and request.path == "/api/v3/balance" and request.method == "GET":
            return web.json_response({"code": 200, "data": {"balance": 10.0}})
        return await handle(application, request)

    monkeypatch.setattr(web.Application, "_handle", with_loopback_balance)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"][MODEL] = .03
        yield state


async def snapshot(page):
    return await page.evaluate("""() => {
      const e=window.__caEditor;
      return e.getCurrentPageShapes().filter(s=>s.type==='image').map(s=>{
        const a=e.getAsset(s.props.assetId);
        return {id:s.id,src:a.props.src,pixels:[a.props.w,a.props.h]};
      });
    }""")


async def original(page, app_url, shape):
    response = await page.request.get(urljoin(app_url, shape["src"]), max_redirects=0)
    assert response.ok
    return await response.body()


@pytest.mark.parametrize("variant", [0], ids=["splash"])
@pytest.mark.parametrize("action", ["cancel"])
async def test_native_stage_two_quote(app_url, mock_ws, local_agent, ws_forward, monkeypatch, variant, action):
    out = Path(os.environ["GAME_STAGE_TWO_EVIDENCE"]) / f"{variant}-{action}"
    out.mkdir()
    assert MODE in {"official", "dry"} and os.environ["WAVESPEED_API_KEY"] == "mock-not-a-real-key"
    assert (os.environ.get("GATE") == "1") == (MODE == "dry")
    assert bool(os.environ.get("SONA_AUTH_FILE")) == (MODE == "official")
    case = DATA["outputs"][variant]
    width, height = case["target_pixels"]
    requested = case["continuation_brief"]
    pins = subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"], text=True).splitlines()
    assert pins == [DATA[key] for key in ("candidate","tree","dist")]
    predecessors = verify_predecessors(pins)
    case_sha = sha256(Path(__file__).with_name("cases.json").read_bytes()).hexdigest()
    source = Path(os.environ["GAME_STAGE_TWO_ALPHA"]).read_bytes()
    assert sha256(source).hexdigest() == DATA["anchor"]["sha256"]
    with Image.open(BytesIO(source)) as rgba:
        assert rgba.mode == "RGBA" and list(rgba.size) == DATA["anchor"]["dimensions"]
    supplier = urlsplit(os.environ["WAVESPEED_BASE_URL"])
    origin = urlsplit(app_url)
    assert supplier.hostname == origin.hostname == "127.0.0.1" and supplier.port != origin.port
    provider, state = local_agent
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    trace = {"source_id":None,"decisions":[],"wire":[],"submits":[],"terminal":[],"quote":[],"phases":[]}
    calls = Counter()
    plan = case["role"] + f" {width}×{height}"
    other = "另一份派生图待确认"
    native_mcp = LocalLlmProvider._request_json.__get__(provider)
    fake_llm = provider._request_json
    native_confirm = provider._confirm_plan
    native_quote = provider._quote_steps
    native_events = bot_turns.broadcast
    transport = SplashPriceFence(monkeypatch, out, Path(os.environ["GAME_STAGE_TWO_PRICE_MARKER"]),
                                 official=MODE == "official", case_sha=case_sha, source_sha=DATA["anchor"]["sha256"])
    opening = await transport.balance()
    assert opening > 0
    done_pricing = asyncio.Event()
    browser_answers = {"ask_id": None, "count": 0, "denied": []}

    def planner(messages, phase):
        trace["phases"].append(phase)
        assert trace["source_id"]
        args={"skill":"game-art","stage":2,"ratio":case["ratio"],"width":width,"height":height,
              "count":1,"refs":[trace["source_id"]],"ref_modes":["content"],"prompt":case["background_prompt"],
              "output_format":"png"}
        if phase == 0:
            return _calls(("update_plan",{"steps":[{"text":plan,"status":"active"},{"text":other,"status":"pending"}]}))
        if phase == 1:
            return _calls(("quote_plan",{"steps":[{"tool":"generate_image","text":plan,"arguments":args}]}))
        raise AssertionError("No generation may follow Splash quote cancellation")

    async def mcp_request(session, method, url, **kwargs):
        address = urlsplit(url)
        if address.path != "/comfyart/mcp":
            return await fake_llm(session,method,url,**kwargs)
        assert address.scheme == "http" and address.netloc == origin.netloc
        wire = kwargs["json_body"]
        if wire["method"] == "tools/call":
            calls[wire["params"]["name"]] += 1
        return await native_mcp(session,method,url,**kwargs)

    async def confirm(spec, turn, handle, **kwargs):
        decision = await native_confirm(spec,turn,handle,**kwargs)
        trace["decisions"].append(decision)
        return decision

    async def priced(*args, **kwargs):
        wavespeed._catalog.update(models={}, at=0)
        assert not wavespeed.cached_models()
        catalog_reads_before = sum(row["event"] == "catalog_get" for row in transport.events)
        try:
            quote = await native_quote(*args,**kwargs)
            reads = sum(row["event"] == "catalog_get" for row in transport.events) - catalog_reads_before
            trace["cold_quote_catalog_reads"] = reads
            assert reads == 1 and MODEL in wavespeed.cached_models()
            schema = wavespeed._schema(wavespeed.cached_models()[MODEL])
            assert provider_submit(schema, width, height, MODEL) == {"size": "1080*1920"}
            assert "images" in schema.get("properties", {})
            trace["vendor_catalog_proof"] = {
                "exact_submit_size": "1080*1920", "catalog_model_id": MODEL,
                "reference_field": "images", "property_names": sorted(schema["properties"]),
            }
            if quote:
                trace["quote"].append({"usd":quote.total,"rows":len(quote.lines),"state":quote.price_state})
            return quote
        finally:
            done_pricing.set()

    def broadcast(event, payload):
        if event == "turn_done":
            trace["terminal"].append(dict(payload))
        return native_events(event,payload)

    state["respond"] = planner
    monkeypatch.setattr(bot_turns,"broadcast",broadcast)
    monkeypatch.setattr(provider,"_request_json",mcp_request)
    monkeypatch.setattr(provider,"_mcp_call_tool",LocalLlmProvider._mcp_call_tool.__get__(provider))
    monkeypatch.setattr(provider,"_confirm_plan",confirm)
    monkeypatch.setattr(provider,"_quote_steps",priced)
    assert not wavespeed.cached_models()

    async with async_playwright() as play:
        browser = await play.chromium.launch(executable_path=os.environ["GAME_CHROMIUM"])
        ctx = await browser.new_context(viewport={"width":1440,"height":930},locale="zh-CN",service_workers="block")
        async def browser_route(route):
            req = route.request
            addr = urlsplit(req.url)
            if addr.scheme in {"http","https"} and addr.hostname != "127.0.0.1":
                return await route.abort()
            if req.method == "GET" and addr.path.endswith("/wavespeed/models") and not done_pricing.is_set():
                await done_pricing.wait()
            if req.method == "POST" and addr.path.endswith("/wavespeed/run"):
                trace["submits"].append({"attempted": True})
                browser_answers["denied"].append("native generation forbidden")
                return await route.abort()
            if req.method == "POST" and addr.path.endswith("/answer"):
                if (not browser_answers["ask_id"] or browser_answers["count"]
                        or not addr.path.endswith(f"/{browser_answers['ask_id']}/answer")
                        or req.post_data_json.get("selected") != ["cancel"]):
                    browser_answers["denied"].append("non-cancel or unexpected quote answer")
                    return await route.abort()
                browser_answers["count"] += 1
            return await route.continue_()
        await ctx.route("**/*",browser_route)
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"),lambda socket:ws_forward.append(socket))
        page=await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url+"?view=skills")
            tile=page.locator('[data-testid="skills-wall-card"][data-skill="game-art"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await expect(page.get_by_test_id("composer-skill-chip")).to_be_visible(timeout=15000)
            await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files({
                "name":"accepted-transparent-xingqiong.png","mimeType":"image/png","buffer":source})
            await page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip").first.wait_for(timeout=12000)
            [anchor] = await snapshot(page)
            assert await original(page,app_url,anchor) == source
            trace["source_id"] = anchor["id"]
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/send")) as posted:
                await _send_text(page,requested)
            response = await posted.value
            assert response.ok and response.request.post_data_json["text"] == requested
            assert [ref["id"] for ref in response.request.post_data_json["refs"]] == [anchor["id"]]
            card = page.get_by_test_id("chat-inline-planquote")
            await card.wait_for(timeout=18000)
            [quote] = [b for msg in chat_store.list_messages(state["chat"]) for b in msg.get("blocks",[])
                       if b.get("kind")=="plan_quote" and b.get("status")=="pending"]
            assert quote["price_state"] == "quote" and len(quote["lines"]) == 1 and plan in quote["lines"][0]["text"]
            [price] = transport.prices
            [loop_quote] = trace["quote"]
            amount = Decimal(price["amount_usd"])
            assert loop_quote["rows"] == 1 and loop_quote["state"] == "quote"
            assert Decimal(str(loop_quote["usd"])) == amount and amount > 0
            assert transport.attempts == ["price"] and not transport.denied and not trace["submits"]
            assert trace["cold_quote_catalog_reads"] == 1 and trace["vendor_catalog_proof"]["exact_submit_size"] == "1080*1920"
            assert amount <= opening
            await card.screenshot(path=out/"01-one-exact-quote.png")
            browser_answers["ask_id"] = quote["ask_id"]
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith(f"/{quote['ask_id']}/answer")) as posted:
                await card.get_by_test_id("chat-inline-confirm-cancel").click()
            response = await posted.value
            assert response.status == 202 and response.request.post_data_json["selected"] == ["cancel"]
            terminal = await _wait(lambda:trace["terminal"][-1] if trace["terminal"] else None,timeout=25)
            assert terminal and terminal["run"]["stop"]["code"]=="user_stop:quote_declined"
            assert browser_answers["count"] == 1 and not browser_answers["denied"]
            assert not trace["submits"] and not mock_ws["submits"] and not transport.denied
            assert not calls["generate_image"] and not calls["wait_generation"]
            assert [b for msg in chat_store.list_messages(state["chat"]) for b in msg.get("blocks",[])
                    if b.get("kind")=="plan_quote"] and trace["decisions"] == ["cancel"]
            assert await snapshot(page) == [anchor] and await original(page,app_url,anchor) == source
            closing = await transport.balance()
            delta = opening - closing
            assert delta == 0 and all(row["kind"] == "llm_tokens" for row in store.list_usage_events())
            await page.screenshot(path=out/"02-cancel-preserves-real-source.png", mask=[page.get_by_test_id("ws-balance")])
            receipt = {
                "verified": True, "pins": pins, "mode": MODE, "variant": case["role"], "step": "splash_only",
                "source_sha256": DATA["anchor"]["sha256"], "source_provider_task": DATA["anchor"]["provider_task"],
                "source_shape_id": anchor["id"], "same_original_retained": True,
                "predecessor_receipt_hashes": PROOFS, "predecessor_billing": predecessors,
                "copy": DATA["exact_editable_copy"], "copy_application": "editable typography after background approval",
                "brief_sha256": sha256(requested.encode()).hexdigest(),
                "prompt_sha256": sha256(case["background_prompt"].encode()).hexdigest(), "scenario_sha256": case_sha,
                "target_pixels": [width,height], "actual_output_pixels": None, "price_attempts": 1,
                "native_quote": quote, "provider_price": price, "catalog": trace["vendor_catalog_proof"],
                "cold_quote_catalog_reads": trace["cold_quote_catalog_reads"], "external_media_uploads": 0,
                "external_media_submits": 0, "browser_generations": 0, "later_quotes": 0,
                "stop": terminal["run"]["stop"]["code"], "wallet_delta_usd": str(delta.normalize()), "spend_usd": "0",
                "cancel": {"ask_id": browser_answers["ask_id"], "selected": ["cancel"], "http": response.status},
            }
            (out/"receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n")
        finally:
            done_pricing.set()
            trace.update(transport=transport.events, provider_rejected=transport.denied, browser_answers=browser_answers,
                         provider_price_attempts=transport.attempts)
            (out/"trace.json").write_text(json.dumps(trace,ensure_ascii=False,indent=2,default=str)+"\n")
            _cancel_asks(state.get("chat") or "")
            await browser.close()
