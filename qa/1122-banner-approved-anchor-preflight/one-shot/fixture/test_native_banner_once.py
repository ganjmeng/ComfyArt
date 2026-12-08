"""One evidence-bound native Banner background, with no derivatives."""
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
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_turns, chat_store, gen_ledger, providers, wavespeed
from ComfyArt.api.skill_size import provider_submit
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from server import PromptServer
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _cancel_asks, _last_tool_json, _reply, _wait, local_agent, ws_forward
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from derivative_price_fence import write_once
from banner_live_fence import CONTRACT, EXPECTED_USD, MODEL, TARGET, BannerLiveFence, prior_quote
from test_native_derivative import verify_predecessors

DATA = json.loads(Path(__file__).with_name("cases.json").read_bytes())
MODE = os.environ["GAME_BANNER_MODE"]


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir, variant):
    models = {m["model_id"]: m for m in host.MODELS}
    catalog_bytes=Path(os.environ["GAME_STAGE_TWO_ARCHIVED_CATALOG"]).read_bytes()
    assert sha256(catalog_bytes).hexdigest()==CONTRACT["official_catalog_sha256"]
    picked=json.loads(catalog_bytes)["models"][MODEL]
    models[MODEL]={"model_id":MODEL,"name":picked["name"],"type":"image-to-image","base_price":picked["base_price_usd"],
                   "api_schema":{"api_schemas":[{"request_schema":picked["request_schema"]}]}}
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    width,height=DATA["case"]["target_pixels"]
    fixture=Image.new("RGB",(width,height),"#332750")
    draw=ImageDraw.Draw(fixture)
    draw.rectangle((width//5,height*2//5,width*4//5,height*4//5),outline="#dcbeff",width=6)
    draw.text((width//2,height*3//5),"SYNTHETIC BANNER FIXTURE",fill="white",anchor="mm",font_size=32)
    pixels=BytesIO()
    fixture.save(pixels,format="PNG")
    monkeypatch.setattr(host,"RESULT",pixels.getvalue())
    handle = web.Application._handle
    state_ref={}

    async def with_loopback_balance(application,request):
        if MODE=="dry" and request.path=="/api/v3/balance" and request.method=="GET":
            balance=9.96 if state_ref.get("mock",{}).get("submits") else 10
            return web.json_response({"code":200,"data":{"balance":balance}})
        return await handle(application,request)

    monkeypatch.setattr(web.Application,"_handle",with_loopback_balance)
    async for state in host.mock_ws.__wrapped__(monkeypatch,fresh_user_dir):
        state["price"][MODEL]=float(EXPECTED_USD)
        state["fixture_sha256"]=sha256(pixels.getvalue()).hexdigest()
        state_ref["mock"]=state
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
@pytest.mark.parametrize("action", ["start"])
async def test_native_stage_two_quote(app_url, mock_ws, local_agent, ws_forward, monkeypatch, variant, action):
    out = Path(os.environ["GAME_STAGE_TWO_EVIDENCE"]) / f"{variant}-{action}"
    out.mkdir()
    assert MODE in {"live", "dry"} and os.environ["WAVESPEED_API_KEY"] == "mock-not-a-real-key"
    assert (os.environ.get("GATE") == "1") == (MODE == "dry")
    assert bool(os.environ.get("SONA_AUTH_FILE")) == (MODE == "live")
    case = DATA["case"]
    width, height = case["target_pixels"]
    requested = case["continuation_brief"]
    pins = subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"], text=True).splitlines()
    assert pins == [DATA[key] for key in ("candidate","tree","dist")]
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
    native_quote = provider._quote_steps
    native_events = bot_turns.broadcast
    prior = prior_quote(Path(os.environ["GAME_BANNER_CANCEL_RECEIPT"]),case_sha)
    scen={"pins":dict(zip(("head","tree","dist"),pins,strict=True)),"scenario":case_sha,
          "role":plan,"stage":2,"model":MODEL,"tier":TARGET["input"],"pixels":[width,height],
          "prompt_sha256":CONTRACT["prompt_sha256"]}
    assert CONTRACT["pins"]==pins and CONTRACT["source_sha256"]==DATA["anchor"]["sha256"]
    assert sha256(requested.encode()).hexdigest()==CONTRACT["brief_sha256"]
    assert sha256(case["background_prompt"].encode()).hexdigest()==CONTRACT["prompt_sha256"]
    trace["prior_cancel_sha256"]=prior["sha256"]
    transport = BannerLiveFence(monkeypatch,out,scen,prior,mock_ws,live=MODE=="live",
                                marker=Path(os.environ["GAME_BANNER_MEDIA_MARKER"]),proxy=os.environ.get("HTTPS_PROXY"))
    opening=transport.opening=await transport.balance()
    expected_opening=Decimal(os.environ["GAME_BANNER_EXPECTED_OPENING"])
    assert opening==expected_opening and opening>=transport.amount, "Current wallet does not match the confirmed opening"
    write_once(out/"opening-wallet-verified.json",{"matches_reconciled_opening":True,"mode":MODE,
                                                        "prior_quote_sha256":prior["sha256"],"price_usd":str(transport.amount)})
    native_confirm=provider._confirm_plan
    done_pricing = asyncio.Event()
    browser_answers = {"ask_id": None, "count": 0, "denied": []}
    receipt = {"verified": False, "pins": pins, "mode": MODE, "role": case["role"], "source_sha256": CONTRACT["source_sha256"],
               "source_provider_task":CONTRACT["source_provider_task"],"predecessor_billing":predecessors,
               "scope":"banner_only","mock_composition_used_only_in_local_runner":MODE=="dry",
               "expected_pixels":[width,height],"expect_copy":CONTRACT["expected_editable_copy"],
               "official_cancel_receipt_sha256":prior["sha256"],"later_submits":0,
               "opening_matches_reconciled_wallet":True}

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
        assert action=="start"
        if phase==2:
            return _calls(("generate_image",args))
        if phase==3:
            received=_last_tool_json(messages,"ids")
            assert received and len(received["ids"])==1
            return _calls(("wait_generation",{"ids":received["ids"],"timeout_s":170}))
        if phase==4:
            [state["landed"]]=_last_tool_json(messages,"results")["results"]
            assert state["landed"]["placed"] and len(state["landed"]["shapes"])==1
            return _calls(("update_plan",{"steps":[{"text":plan,"status":"done"},
                {"text":"核验横幅底图后添加可编辑标题和副标","status":"pending"}]}))
        assert phase==5
        return _reply("已放置横幅底图。先审角色、尺寸、构图与文案留位。审核通过后添加可编辑标题与副标。")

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
        catalog_reads_before = transport.catalog_gets
        try:
            quote = await native_quote(*args,**kwargs)
            reads = transport.catalog_gets - catalog_reads_before
            trace["cold_quote_catalog_reads"] = reads
            assert reads == 1 and MODEL in wavespeed.cached_models()
            schema = wavespeed._schema(wavespeed.cached_models()[MODEL])
            assert provider_submit(schema, width, height, MODEL) == {"size": "2048*1152"}
            assert "images" in schema.get("properties", {}) and "png" in schema["properties"]["output_format"]["enum"]
            assert not schema["properties"]["size"].get("x-hidden")
            trace["vendor_catalog_proof"] = {
                "exact_submit_size": "2048*1152", "catalog_model_id": MODEL,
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
                inputs=req.post_data_json.get("inputs") or {}
                observed={key:inputs.get(key) for key in ("model","feature","width","height")}
                expected={"model":MODEL,"feature":"image_edit","width":width,"height":height}
                if (not transport.release or trace["submits"] or browser_answers["count"]!=1 or observed!=expected
                        or inputs.get("confirmed") is not True or not isinstance(inputs.get("images"),list)
                        or inputs["images"]!=["comfyart/accepted-transparent-xingqiong.png [input]"] or any(inputs.get(k) for k in ("refs","image","base","mask"))
                        or inputs.get("params")!={"output_format":"png"} or inputs.get("png") is not False
                        or inputs.get("size_lock") is not True
                        or sha256(str(inputs.get("prompt") or "").encode()).hexdigest()!=CONTRACT["prompt_sha256"]):
                    browser_answers["denied"].append("unexpected native generation object")
                    return await route.abort()
                trace["submits"].append(observed)
            if req.method == "POST" and addr.path.endswith("/answer"):
                if (not browser_answers["ask_id"] or browser_answers["count"]
                        or not addr.path.endswith(f"/{browser_answers['ask_id']}/answer")
                        or req.post_data_json.get("selected") != ["start"] or not transport.release):
                    browser_answers["denied"].append("unexpected quote answer")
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
            trace["source_id"] = transport.source_shape = anchor["id"]
            receipt["source_shape_id"] = anchor["id"]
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
            [initial]=[event for event in transport.audit if event["event"]=="initial_native_price"]
            [loop_quote]=trace["quote"]
            amount=Decimal(initial["amount_usd"])
            assert amount==transport.amount==Decimal(str(loop_quote["usd"]))==EXPECTED_USD
            assert loop_quote["rows"]==1 and loop_quote["state"]=="quote" and transport.price_count==1
            assert trace["cold_quote_catalog_reads"]==1 and not trace["submits"] and not transport.upload_attempt.exists()
            assert initial["model"]==MODEL and initial["tier"]==TARGET["input"]
            receipt.update(native_quote=quote, new_native_quote_usd=str(amount), exact_quote_input=initial["tier"],
                           catalog=trace["vendor_catalog_proof"])
            await card.screenshot(path=out/"01-one-exact-banner-quote.png")
            browser_answers["ask_id"]=quote["ask_id"]
            await transport.await_release(quote)
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith(f"/{quote['ask_id']}/answer")) as posted:
                await card.get_by_test_id("chat-inline-confirm-ok").click()
            response=await posted.value
            assert response.status==202 and response.request.post_data_json["selected"]==["start"]
            receipt["native_answer"]={"ask_id":quote["ask_id"],"selected":["start"],"http":response.status}
            terminal=await _wait(lambda:trace["terminal"][-1] if trace["terminal"] else None,timeout=210)
            assert terminal and terminal["status"]=="done" and terminal["run"]["stop"]["code"]=="done"
            receipt.update(terminal_status=terminal["status"], terminal_stop=terminal["run"]["stop"]["code"],
                           self_check=terminal["self_check"])
            assert calls["generate_image"]==calls["wait_generation"]==1 and trace["phases"]==list(range(6))
            if terminal["self_check"].get("self_check")!="skip":
                assert terminal["self_check"]["placed"]==1 and terminal["self_check"]["missing"]==0
            assert browser_answers["count"]==1 and not browser_answers["denied"] and len(trace["submits"])==1
            assert len(mock_ws["submits"])==1 and transport.upload_accepted.exists() and transport.submit_accepted.exists()
            assert transport.original and transport.task and transport.price_count==2
            assert len([b for msg in chat_store.list_messages(state["chat"]) for b in msg.get("blocks",[])
                        if b.get("kind")=="plan_quote"])==1
            assets=await snapshot(page)
            assert next(asset for asset in assets if asset["id"]==anchor["id"])==anchor
            assert await original(page,app_url,anchor)==source
            [placed]=[asset for asset in assets if asset["id"]!=anchor["id"]]
            assert placed["id"]==state["landed"]["shapes"][0] and placed["pixels"]==transport.original["pixels"]
            landed=await original(page,app_url,placed)
            assert sha256(landed).hexdigest()==transport.original["sha256"] and len(landed)==transport.original["bytes"]
            extension=Path(transport.original["filename"]).suffix
            (out/f"canvas-original{extension}").write_bytes(landed)
            dimensions_ok=placed["pixels"]==[width,height]
            format_ok=transport.original["format"]=="PNG"
            receipt.update(task=transport.task, source_still_unchanged=True, synthetic=MODE=="dry",
                           actual_pixels=placed["pixels"], exact_pixels_verified=dimensions_ok, exact_png_verified=format_ok,
                           provider_original=transport.original,canvas_sha256=sha256(landed).hexdigest(),
                           review_status="source_fidelity_and_composition_pending" if dimensions_ok and format_ok else "hold_wrong_physical_output")
            await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
            await page.locator("img.tl-image").first.evaluate("image => image.decode()")
            await page.screenshot(path=out/"02-banner-background-and-accepted-source.png",mask=[page.get_by_test_id("ws-balance")])
            if MODE=="dry":
                waited=transport.delay_released-transport.wait_started
                renewals=[row for row in transport.audit if row["event"]=="lease_renewal"]
                assert waited>=CONTRACT["long_wait_seconds"] and len(renewals)>=4
                assert all(row["held"] and row["ttl_seconds"]>0 for row in renewals)
                receipt.update(long_wait_seconds=round(waited,3), successful_lease_renewals=len(renewals))
            receipt["native_flow_complete"]=True
        finally:
            done_pricing.set()
            observed={}
            if transport.task:
                paid=[row for row in store.list_usage_events(run_id=f"ws:{transport.task}") if row["kind"]=="paid_call"]
                ledger=gen_ledger.run(transport.task) or {}
                observed={"task":transport.task,
                          "usage_usd":[str(row["amount_usd"]) for row in paid],"usage_status":[row["status"] for row in paid],
                          "ledger_quoted_usd":str(ledger.get("quoted_usd")),"ledger_status":ledger.get("status")}
            try:
                delta=opening-await transport.balance()
                receipt["observed_wallet_delta_usd"]=str(delta.normalize())
                receipt["opening_wallet_usd"]=str(opening.normalize())
                receipt["closing_wallet_usd"]=str((opening-delta).normalize())
                receipt["external_cost_usd"]=str(delta.normalize()) if MODE=="live" else "0"
            finally:
                receipt.update(observed, provider_uploads=int(transport.upload_accepted.exists()),
                               provider_submits=int(transport.submit_accepted.exists()),browser_submits=trace["submits"],
                               transport=transport.audit,browser_answers=browser_answers,tools=calls)
                (out/"receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n")
                _cancel_asks(state.get("chat") or "")
                await browser.close()
        assert receipt["native_flow_complete"] and Decimal(receipt["observed_wallet_delta_usd"])==transport.amount
        assert receipt["ledger_status"]=="completed" and Decimal(receipt["ledger_quoted_usd"])==transport.amount
        assert receipt["usage_status"]==["done"] and [Decimal(cost) for cost in receipt["usage_usd"]]==[transport.amount]
        assert receipt["provider_uploads"]==receipt["provider_submits"]==1
        receipt["verified"]=True
        (out/"receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n")
