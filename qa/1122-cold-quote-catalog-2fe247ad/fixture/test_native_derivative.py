"""Offline Stage 2 exact file dimensions from the native shared image-edit tool."""
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import aiohttp
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_turns, chat_store, providers, wavespeed
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from server import PromptServer
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _cancel_asks, _last_tool_json, _reply, _wait, local_agent, ws_forward
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text

DATA = json.loads(Path(__file__).with_name("cases.json").read_bytes())
MODEL = "wavespeed-ai/qwen-image-2.0/edit"
PRICE = .03


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir, variant):
    width, height = DATA["outputs"][variant]["target_pixels"]
    bitmap = Image.new("RGB", (width, height), "#262239")
    draw = ImageDraw.Draw(bitmap)
    draw.rectangle((width//5, height//5, width*4//5, height*4//5), outline="#bdadd3", width=5)
    draw.text((width//2, height//2), "SYNTHETIC STAGE TWO FIXTURE", fill="white", anchor="mm", font_size=36)
    raw = BytesIO()
    bitmap.save(raw, format="PNG")
    models = {m["model_id"]: m for m in host.MODELS}
    models[MODEL] = host.FIXTURE[MODEL]
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    monkeypatch.setattr(host, "RESULT", raw.getvalue())
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"][MODEL] = PRICE
        state["fixture_sha"] = sha256(raw.getvalue()).hexdigest()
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


@pytest.mark.parametrize("variant", [0, 1], ids=["splash", "banner"])
@pytest.mark.parametrize("action", ["cancel", "start"])
async def test_native_stage_two_quote(app_url, mock_ws, local_agent, ws_forward, monkeypatch, variant, action):
    out = Path(os.environ["GAME_STAGE_TWO_EVIDENCE"]) / f"{variant}-{action}"
    out.mkdir()
    assert os.environ["GATE"] == "1" and os.environ["WAVESPEED_API_KEY"] == "mock-not-a-real-key"
    case = DATA["outputs"][variant]
    width, height = case["target_pixels"]
    requested = case["continuation_brief"]
    pins = subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"], text=True).splitlines()
    assert pins == [DATA[key] for key in ("candidate","tree","dist")]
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
    native_http = aiohttp.ClientSession._request
    native_events = bot_turns.broadcast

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
        assert action == "start"
        if phase == 2:
            return _calls(("generate_image",args))
        if phase == 3:
            received = _last_tool_json(messages,"ids")
            assert len(received["ids"]) == 1
            return _calls(("wait_generation",{"ids":received["ids"]}))
        if phase == 4:
            [state["landed"]] = _last_tool_json(messages,"results")["results"]
            assert state["landed"]["placed"]
            return _calls(("update_plan",{"steps":[{"text":plan,"status":"done"},{"text":other,"status":"pending"}]}))
        assert phase == 5
        return _reply("回放底图已落板，另一份派生图未生成。")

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
        catalog_reads_before = trace.get("catalog_reads", 0)
        quote = await native_quote(*args,**kwargs)
        trace["cold_quote_catalog_reads"] = trace.get("catalog_reads", 0) - catalog_reads_before
        assert trace["cold_quote_catalog_reads"] == 1 and MODEL in wavespeed.cached_models()
        if quote:
            trace["quote"].append({"usd":quote.total,"rows":len(quote.lines),"state":quote.price_state})
        return quote

    def broadcast(event, payload):
        if event == "turn_done":
            trace["terminal"].append(dict(payload))
        return native_events(event,payload)

    async def fenced_http(session, method, url, *args, **kwargs):
        addr = urlsplit(str(url))
        assert addr.scheme == "http" and addr.hostname == "127.0.0.1"
        kwargs["allow_redirects"] = False
        if addr.netloc == supplier.netloc and method.upper() == "GET" and addr.path.endswith("/models"):
            trace["catalog_reads"] = trace.get("catalog_reads", 0) + 1
        if addr.netloc == supplier.netloc and method.upper() == "POST":
            assert not addr.query and not addr.fragment
            if addr.path.endswith("/model/price"):
                payload={"model_id":MODEL,"input":{"size":f"{width}*{height}","images":["ref-1"]}}
                assert kwargs.get("json") == payload and not trace["wire"]
                trace["wire"].append({"kind":"quote",**payload})
            elif addr.path.endswith("/media/upload/binary"):
                assert action == "start" and trace["decisions"] == ["start"]
                [(field, headers, data)] = kwargs["data"]._fields
                assert field.get("name") == "file" and headers.get("Content-Type") == "image/png" and data == source
                assert [row["kind"] for row in trace["wire"]] == ["quote"]
                trace["wire"].append({"kind":"upload","source_sha256":sha256(data).hexdigest(),"bytes":len(data)})
            else:
                assert action == "start" and addr.path == "/api/v3/"+MODEL and trace["decisions"] == ["start"]
                payload = kwargs.get("json") or json.loads(kwargs["data"])
                assert payload == {"size":f"{width}*{height}","images":[f"http://{supplier.netloc}/cdn/up.png"],"prompt":case["background_prompt"]}
                assert [row["kind"] for row in trace["wire"]] == ["quote","upload"]
                trace["wire"].append({"kind":"submit","size":payload["size"],"model":MODEL,"image_count":1})
        return await native_http(session,method,url,*args,**kwargs)

    state["respond"] = planner
    monkeypatch.setattr(bot_turns,"broadcast",broadcast)
    monkeypatch.setattr(provider,"_request_json",mcp_request)
    monkeypatch.setattr(provider,"_mcp_call_tool",LocalLlmProvider._mcp_call_tool.__get__(provider))
    monkeypatch.setattr(provider,"_confirm_plan",confirm)
    monkeypatch.setattr(provider,"_quote_steps",priced)
    monkeypatch.setattr(aiohttp.ClientSession,"_request",fenced_http)
    assert not wavespeed.cached_models()

    async with async_playwright() as play:
        browser = await play.chromium.launch(executable_path=os.environ["GAME_CHROMIUM"])
        ctx = await browser.new_context(viewport={"width":1440,"height":930},locale="zh-CN",service_workers="block")
        async def browser_route(route):
            req = route.request
            addr = urlsplit(req.url)
            if addr.scheme in {"http","https"} and addr.hostname != "127.0.0.1":
                return await route.abort()
            if req.method == "POST" and addr.path.endswith("/wavespeed/run"):
                fields = req.post_data_json["inputs"]
                observed = {key:fields.get(key) for key in ("model","width","height")}
                trace["submits"].append(observed)
                if action != "start" or observed != {"model":MODEL,"width":width,"height":height} or len(trace["submits"]) != 1:
                    return await route.abort()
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
            assert trace["quote"] == [{"usd":PRICE,"rows":1,"state":"quote"}]
            assert [row["kind"] for row in trace["wire"]] == ["quote"]
            await card.screenshot(path=out/"01-one-exact-quote.png")
            key = "chat-inline-confirm-ok" if action=="start" else "chat-inline-confirm-cancel"
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith(f"/{quote['ask_id']}/answer")) as posted:
                await card.get_by_test_id(key).click()
            response = await posted.value
            assert response.status == 202 and response.request.post_data_json["selected"] == [action]
            terminal = await _wait(lambda:trace["terminal"][-1] if trace["terminal"] else None,timeout=25)
            assert terminal
            assets = await snapshot(page)
            assert next(asset for asset in assets if asset["id"]==anchor["id"]) == anchor
            assert await original(page,app_url,anchor) == source
            delivered = None
            if action=="cancel":
                assert terminal["run"]["stop"]["code"]=="user_stop:quote_declined"
                assert assets==[anchor] and not trace["submits"] and not mock_ws["submits"]
                assert [row["kind"] for row in trace["wire"]] == ["quote"]
                assert calls["generate_image"]==calls["wait_generation"]==0
            else:
                assert terminal["status"]=="done" and calls["generate_image"]==calls["wait_generation"]==1
                [image] = [asset for asset in assets if asset["id"]!=anchor["id"]]
                assert image["id"]==state["landed"]["shapes"][0] and image["pixels"]==[width,height]
                data = await original(page,app_url,image)
                assert sha256(data).hexdigest()==mock_ws["fixture_sha"]
                assert [row["kind"] for row in trace["wire"]]==["quote","upload","submit"] and len(mock_ws["submits"])==1
                delivered={"synthetic":True,"canvas_pixels":image["pixels"],"sha256":sha256(data).hexdigest()}
                await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
                await page.screenshot(path=out/"02-source-and-synthetic-output.png")
            receipt={"verified":True,"pins":pins,"variant":case["role"],"action":action,"source_sha256":DATA["anchor"]["sha256"],
                     "same_original_retained":True,"source_provider_task":DATA["anchor"]["provider_task"],
                     "target_pixels":[width,height],"native_quote":quote,"wire":trace["wire"],"browser_submits":trace["submits"],
                     "mcp":calls,"stop":terminal["run"]["stop"]["code"],"delivered":delivered,"external_cost_usd":0}
            (out/"receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n")
        finally:
            (out/"trace.json").write_text(json.dumps(trace,ensure_ascii=False,indent=2,default=str)+"\n")
            _cancel_asks(state.get("chat") or "")
            await browser.close()
