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

from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_turns, chat_store, providers, wavespeed
from ComfyArt.api.skill_size import provider_submit
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from server import PromptServer
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _cancel_asks, _reply, _wait, local_agent, ws_forward
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from derivative_price_fence import MODEL, DerivativePriceFence

DATA = json.loads(Path(__file__).with_name("cases.json").read_bytes())
MODE = os.environ["GAME_STAGE_TWO_PREFLIGHT_MODE"]
WIRE_ONLY = os.environ.get("GAME_STAGE_TWO_WIRE_ONLY") == "1"
PROOFS = {
    "anchor_cutout": "b74cbe7c67dd8cd3f445fe253c46daa7945307d946039b0ff360f9e66a6ace5e",
    "source_generation": "431fea04fc92402013d22c035483f62f66a2be04f7f673c8ff2981c01ee36f17",
    "splash_provider_hold": "dc7764db4f146b996b7c48b4d9b5c9854868769432e13766b1efd9a0c19804ed",
    "splash_native_layout": "62de9f55a9295447acde9817ece6a1a7abbc421a9e5e7e265fe95ac7facded33",
}


def verify_predecessors():
    records = {}
    for name, digest in PROOFS.items():
        raw = Path(os.environ[f"GAME_STAGE_TWO_PROOF_{name.upper()}"]).read_bytes()
        assert sha256(raw).hexdigest() == digest
        records[name] = json.loads(raw)
    alpha = records["anchor_cutout"]
    assert alpha["verified"] and alpha["delivered_alpha"]["alpha_screen_pass"]
    assert alpha["canvas_sha256"] == DATA["anchor"]["sha256"]
    assert alpha["task"] == DATA["anchor"]["provider_task"] and alpha["wallet_delta_usd"] == "0.004"
    assert alpha["new_derivative_submits"] == 0
    source = records["source_generation"]
    assert source["source"]["sha256"] == alpha["source_sha256"] and source["task"] == alpha["source_task"]
    assert source["verified"] and source["provider_billing"]["deducted_usd"] == "0.03"
    assert source["provider_billing"]["deductions"] == 1
    splash = records["splash_provider_hold"]
    assert splash["source_sha256"] == alpha["canvas_sha256"] and splash["observed_wallet_delta_usd"] == "0.04"
    assert splash["actual_pixels"] == [1088, 1920] and not splash["exact_pixels_verified"]
    assert splash["later_submits"] == 0 and splash["provider_submits"] == 1
    layout = records["splash_native_layout"]
    assert layout["verified"] and layout["background_sha256"] == splash["provider_png_sha256"]
    assert layout["source_sha256"] == alpha["canvas_sha256"] and layout["frame_pixels"] == [1080, 1920]
    assert layout["one_x_reopen_byte_parity"] and layout["reopened"]
    for phase in ("anchor", "banner"):
        raw = Path(os.environ[f"GAME_STAGE_TWO_LOVART_{phase.upper()}"]).read_bytes()
        assert sha256(raw).hexdigest() == DATA[f"lovart_{phase}_sha256"]
        if phase == "banner":
            with Image.open(BytesIO(raw)) as banner:
                assert list(banner.size) == DATA["case"]["target_pixels"]
    return {"source_task": source["task"], "source_usage_deduct_usd": "0.03",
            "cutout_task": alpha["task"], "cutout_wallet_delta_usd": "0.004",
            "prior_splash_task": splash["task"], "prior_splash_usd": "0.04",
            "prior_splash_provider_pixels": splash["actual_pixels"], "prior_splash_artboard_pixels": layout["frame_pixels"]}


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir, variant):
    models = {m["model_id"]: m for m in host.MODELS}
    saved = json.loads(Path(os.environ["GAME_STAGE_TWO_ARCHIVED_CATALOG"]).read_bytes())
    schema = saved["models"][MODEL]
    models[MODEL] = {"model_id": MODEL, "name": schema["name"], "type": "image-to-image",
                     "base_price": schema["base_price_usd"],
                     "api_schema": {"api_schemas": [{"request_schema": schema["request_schema"]}]}}
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"][MODEL] = schema["base_price_usd"]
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


@pytest.mark.parametrize("variant", [0], ids=["banner"])
@pytest.mark.parametrize("action", ["cancel"])
async def test_native_stage_two_quote(app_url, mock_ws, local_agent, ws_forward, monkeypatch, variant, action):
    out = Path(os.environ["GAME_STAGE_TWO_EVIDENCE"]) / f"{variant}-{action}"
    out.mkdir()
    assert MODE in {"official", "dry"} and os.environ["WAVESPEED_API_KEY"] == "mock-not-a-real-key"
    assert (os.environ.get("GATE") == "1") == (MODE == "dry")
    assert bool(os.environ.get("SONA_AUTH_FILE")) == (MODE == "official")
    assert not WIRE_ONLY or (MODE == "dry" and not os.environ.get("SONA_AUTH_FILE"))
    case = DATA["case"]
    width, height = case["target_pixels"]
    requested = case["continuation_brief"]
    exact_size = f"{width}*{height}"
    price_input = {"size":exact_size,"images":["ref-1"],"output_format":case["request_format"]}
    pins = subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"], text=True).splitlines()
    expected_pins = [DATA[key] for key in ("candidate","tree","dist")]
    assert pins == expected_pins
    predecessors = verify_predecessors()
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
    native_mcp = LocalLlmProvider._request_json.__get__(provider)
    fake_llm = provider._request_json
    native_confirm = provider._confirm_plan
    native_quote = provider._quote_steps
    native_events = bot_turns.broadcast
    transport = DerivativePriceFence(monkeypatch, out, Path(os.environ["GAME_STAGE_TWO_PRICE_MARKER"]),
                                 official=MODE == "official", case_sha=case_sha, source_sha=DATA["anchor"]["sha256"],
                                 target={"model_id":MODEL,"input":price_input})
    done_pricing = asyncio.Event()
    browser_answers = {"ask_id": None, "count": 0, "denied": []}
    expected_answer = "start" if WIRE_ONLY else "cancel"
    captured_wire = asyncio.Event()

    def planner(messages, phase):
        trace["phases"].append(phase)
        assert trace["source_id"]
        args={"skill":"game-art","stage":2,"ratio":case["ratio"],"width":width,"height":height,
              "count":1,"refs":[trace["source_id"]],"ref_modes":["content"],"prompt":case["background_prompt"],
              "output_format":"png","model":case["request_model"]}
        if phase == 0:
            return _calls(("update_plan",{"steps":[{"text":plan,"status":"active"}]}))
        if phase == 1:
            return _calls(("quote_plan",{"steps":[{"tool":"generate_image","text":plan,"arguments":args}]}))
        if WIRE_ONLY:
            if phase == 2:
                return _calls(("generate_image",args))
            return _reply("本地请求已被拦截。")
        raise AssertionError("No generation may follow Banner quote cancellation")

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
            assert provider_submit(schema, width, height, MODEL) == {"size": exact_size}
            assert "images" in schema.get("properties", {})
            assert "png" in schema["properties"]["output_format"]["enum"]
            trace["vendor_catalog_proof"] = {
                "exact_submit_size": exact_size, "catalog_model_id": MODEL,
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
            if req.method == "GET" and addr.path.endswith("/wavespeed/key"):
                return await route.fulfill(json={"configured":True,"source":"env","balance":None})
            if req.method == "GET" and addr.path.endswith("/wavespeed/models") and not done_pricing.is_set():
                await done_pricing.wait()
            if req.method == "POST" and addr.path.endswith("/wavespeed/run"):
                if WIRE_ONLY:
                    data = req.post_data_json["inputs"]
                    assert case["background_prompt"] in data["prompt"]
                    trace["submits"].append({key:data.get(key) for key in
                        ("feature","model","width","height","params","size_lock","images","png")})
                    trace["submits"][-1]["prompt_sha256"] = sha256(data["prompt"].encode()).hexdigest()
                    captured_wire.set()
                    return await route.fulfill(status=400,json={"error": "offline wire captured and blocked before submission"})
                trace["submits"].append({"attempted": True})
                browser_answers["denied"].append("native generation forbidden")
                return await route.abort()
            if req.method == "POST" and addr.path.endswith("/answer"):
                if (not browser_answers["ask_id"] or browser_answers["count"]
                        or not addr.path.endswith(f"/{browser_answers['ask_id']}/answer")
                        or req.post_data_json.get("selected") != [expected_answer]):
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
            assert trace["cold_quote_catalog_reads"] == 1 and trace["vendor_catalog_proof"]["exact_submit_size"] == exact_size
            await card.screenshot(path=out/"01-one-exact-quote.png")
            browser_answers["ask_id"] = quote["ask_id"]
            if WIRE_ONLY:
                async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith(f"/{quote['ask_id']}/answer")) as local_start:
                    await card.get_by_test_id("chat-inline-confirm-ok").click()
                assert (await local_start.value).status == 202
                await asyncio.wait_for(captured_wire.wait(),timeout=20)
                [wire] = trace["submits"]
                assert not mock_ws["submits"] and not transport.denied
                assert set(row["event"] for row in transport.events) == {"catalog_get","price"}
                proof = {"pins":pins,"fixture_mode":"credential_free_stop_before_api","transport":wire,
                         "provider_submits":0,"spend_usd":"0","source_sha256":DATA["anchor"]["sha256"]}
                (out / "offline-wire.json").write_text(json.dumps(proof,ensure_ascii=False,indent=2)+"\n")
                assert wire["model"] == MODEL and wire["feature"] == "image_edit"
                assert (wire["width"],wire["height"]) == (width,height) and wire["size_lock"] is True
                assert wire["images"] == ["comfyart/accepted-transparent-xingqiong.png [input]"] and not wire["png"]
                assert wire["params"] == {"output_format":case["request_format"]}
                assert not trace["terminal"] or trace["terminal"][-1]["run"]["stop"]["code"] != "done"
                return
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
            assert all(row["kind"] == "llm_tokens" for row in store.list_usage_events())
            await page.screenshot(path=out/"02-cancel-preserves-real-source.png", mask=[page.get_by_test_id("ws-balance")])
            receipt = {
                "verified": True, "pins": pins, "mode": MODE, "variant": case["role"], "step": "banner_only",
                "source_sha256": DATA["anchor"]["sha256"], "source_provider_task": DATA["anchor"]["provider_task"],
                "source_shape_id": anchor["id"], "same_original_retained": True,
                "predecessor_receipt_hashes": PROOFS, "predecessor_billing": predecessors,
                "copy": DATA["exact_editable_copy"], "copy_application": "editable typography after background approval",
                "brief_sha256": sha256(requested.encode()).hexdigest(),
                "frozen_brief_sha256": sha256(case["frozen_continuation_brief"].encode()).hexdigest(),
                "lovart_banner_sha256": DATA["lovart_banner_sha256"],
                "prompt_sha256": sha256(case["background_prompt"].encode()).hexdigest(), "scenario_sha256": case_sha,
                "target_pixels": [width,height], "actual_output_pixels": None, "price_attempts": 1,
                "native_quote": quote, "provider_price": price, "catalog": trace["vendor_catalog_proof"],
                "cold_quote_catalog_reads": trace["cold_quote_catalog_reads"], "external_media_uploads": 0,
                "external_media_submits": 0, "browser_generations": 0, "later_quotes": 0,
                "stop": terminal["run"]["stop"]["code"], "official_wallet_observed": False, "spend_usd": "0",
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
