"""Native white-wall pose fission with a single approved quote for the case's shot slots."""
from contextlib import asynccontextmanager, suppress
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
from aiohttp.test_utils import TestServer
from PIL import Image
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import gen_ledger, providers, wavespeed
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _all_ids, _attached, _refs, _last_tool_json, _catalog_with_pins
from test_e2e_comment_edit import app_url
from test_skill_e2e_portrait_studio import ws_forward
import loopback_fixture as shared

ROOT = Path(__file__).parent
CASE = json.loads((ROOT / "CASE.json").read_text())
PIN = json.loads((ROOT / "PIN.json").read_text())
SOURCE = Path(os.environ["POSE_FROZEN_SOURCE"])
OUT = Path(os.environ["PACKAGING_QA_OUT"])
MODE = os.environ["POSE_QA_MODE"]
OFFLINE = MODE in {"dry", "replay"}
SHOTS = CASE["shots"]
SLOTS = tuple(shot["slot"] for shot in SHOTS)
COUNT = len(SLOTS)
assert 1 <= COUNT == len(set(SLOTS)) <= 4
ARGS = {shot["slot"]: shot["prompt"] + " " + CASE["shared_prompt"] for shot in SHOTS}
START_PLAN = "开始生图"
REQUEST_SOURCE = "请上传这张模特原照，我会用它保持同一个人、服装和白墙场景。"


class FrozenPlan:
    def __init__(self):
        self.phase = "source_request"
        self.calls = []
        self.ref = None
        self.steps = []
        self.holders = []
        self.results = []

    def call(self, name, args, next_phase):
        self.calls.append(name)
        self.phase = next_phase
        result = shared._calls((name, args))
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"frozen-pose-{len(self.calls)}"
        return result

    def respond(self, messages):
        phase = self.phase
        if phase == "source_request":
            assert CASE["brief"] in shared._messages_text(messages)
            assert not _attached(messages)
            self.phase = "skill_read"
            return shared._reply(REQUEST_SOURCE)
        if phase == "skill_read":
            references = _refs(_attached(messages))
            assert len(set(references)) == 1, references
            self.ref = references[0]
            assert CASE["continue"] in shared._messages_text(messages)
            return self.call("skill", {"action": "read", "id": CASE["skill"]}, "plan")
        if phase == "plan":
            tool = json.loads(messages[-1]["content"])
            assert tool["id"] == CASE["skill"]
            if tool.get("has_more"):
                return self.call("skill", {"action": "read", "id": CASE["skill"],
                                          "offset": tool["next_offset"]}, "plan")
            heading = CASE["plan_heading"] + "\n" + "\n".join(f"{s['slot']} {s['plan']}" for s in SHOTS)
            questions = [{"id": "pose_group", "prompt": heading, "options": [
                {"id": "A", "label": START_PLAN}, {"id": "B", "label": "换一组"}],
                "page": 1, "allow_other": True, "placeholder": "其它（请输入）", "preselect": False}]
            return self.call("ask_user", {"questions":questions, "page_count":1,"preselect":False}, "approve")
        if phase == "approve":
            answer = shared._last_tool_json(messages, "answers")["answers"]["pose_group"]
            assert answer.get("selected") == ["A"], answer
            self.steps = [{"text": shot["label"], "tool": "generate_image", "arguments": {
                "skill": CASE["skill"], "ratio": CASE["ratio"], "count": 1,
                "refs": [self.ref], "ref_modes": ["content"], "prompt": ARGS[shot["slot"]],
            }} for shot in SHOTS]
            return self.call("quote_plan", {"steps": self.steps}, "submit1")
        if phase.startswith("submit"):
            index = int(phase.removeprefix("submit")) - 1
            return self.call("generate_image", self.steps[index]["arguments"],
                             f"submit{index + 2}" if index + 1 < COUNT else "collect")
        if phase == "collect":
            self.holders = list(dict.fromkeys(_all_ids(messages)))
            assert len(self.holders) == COUNT, self.holders
            return self.call("wait_generation", {"ids": self.holders[:2]}, "wait")
        assert phase == "wait", phase
        call_id = f"frozen-pose-{len(self.calls)}"
        [raw] = [message["content"] for message in messages if message.get("tool_call_id") == call_id]
        try:
            waited = json.loads(raw)
        except ValueError:
            raise AssertionError(f"Wait response is not complete JSON ({len(raw)} chars): {raw[-210:]}") from None
        self.results.extend(waited["results"])
        remaining = self.holders[len(self.results):]
        if remaining:
            return self.call("wait_generation", {"ids": remaining[:2]}, "wait")
        assert {row["id"] for row in self.results} == set(self.holders)
        assert all(row.get("status") == "done" and row.get("placed") for row in self.results)
        self.phase = "closed"
        return shared._reply(CASE["done"])


if OFFLINE:
    from loopback_fixture import local_app, mock_ws  # noqa: F401

    @pytest.fixture
    def host(local_app, mock_ws):
        return local_app, mock_ws
else:
    @pytest.fixture
    async def host(monkeypatch):
        from server import PromptServer

        async for url in app_url.__wrapped__(None, monkeypatch):
            monkeypatch.setattr(PromptServer.instance, "port", urlsplit(url).port)
            yield url, None


@asynccontextmanager
async def planner_fixture(monkeypatch, plan):
    app = web.Application()

    async def complete(request):
        body = await request.json()
        assert body["model"] == "deepseek-flash"
        messages = body["messages"]
        if not body.get("tools"):
            return web.json_response(shared._reply("已收到保持白墙场景并使用同一张模特原照的要求。"))
        if plan.phase == "skill_read" and not _attached(messages):
            assert CASE["continue"] not in shared._messages_text(messages)
            return web.json_response(shared._reply(REQUEST_SOURCE))
        return web.json_response(plan.respond(messages))

    async def models(_request):
        return web.json_response({"data":[{"id":"deepseek-flash","context_length":65536}]})

    app.router.add_post("/chat/completions", complete)
    app.router.add_get("/models", models)
    server = TestServer(app)
    await server.start_server()
    base = aiohttp.ClientSession._request

    async def local_only(session, method, url, *args, **kwargs):
        p = urlsplit(str(url))
        if p.hostname == "api.deepseek.com":
            assert (method.upper(), p.path) in {("POST","/chat/completions"),("GET","/models")}
            url = server.make_url(p.path)
            kwargs["allow_redirects"] = False
        elif p.hostname == "llm.wavespeed.ai" and (method.upper(),p.path)==("GET","/v1/models"):
            url = server.make_url("/models")
            kwargs["allow_redirects"] = False
        elif OFFLINE and p.hostname not in {"127.0.0.1","localhost","::1"}:
            raise RuntimeError(f"Native replay blocked external host {p.hostname}")
        return await base(session, method, url, *args, **kwargs)

    monkeypatch.setenv("DEEPSEEK_API_KEY","loopback-frozen-pose-planner")
    monkeypatch.setattr(aiohttp.ClientSession, "_request", local_only)
    try:
        yield
    finally:
        await server.close()


def sha(data):
    return sha256(data).hexdigest()


def set_dry_supplier(monkeypatch):
    monkeypatch.setattr(shared, "STILL", "google/nano-banana-pro/text-to-image")
    monkeypatch.setattr(shared, "EDIT", CASE["model"])
    outputs = {}
    colors = [(175,121,85), (132,94,143), (105,133,166), (78,148,122)]
    if MODE == "replay":
        originals_dir = Path(os.environ["POSE_QA_REPLAY"])
        paid = json.loads((originals_dir/"receipt.json").read_text())
        assert paid["passed"] and paid["mode"]=="live" and paid["pin"]==CASE.get("paid_original_pin", PIN)
        assert paid["source_sha256"]==CASE["source_sha256"]
        assert paid["prompt_revision"] == CASE["prompt_revision"]
        [approved] = paid["quotes"]
        assert [(row["slot"], row["prompt"]) for row in approved] == list(ARGS.items())
    for ordinal, ((slot,prompt), color) in enumerate(zip(ARGS.items(), colors[:COUNT], strict=True), start=1):
        if MODE == "replay":
            row = paid["originals"][slot]
            assert row["file"] == f"shot-{ordinal}-original.png"
            raw = (originals_dir/row["file"]).read_bytes()
            assert sha(raw) == row["sha256"] == row["canvas_sha256"]
            pixels = row["pixels"]
        else:
            buffer = BytesIO()
            pixels = [1536,2048]
            Image.new("RGB", tuple(pixels), color).save(buffer, "PNG")
            raw = buffer.getvalue()
        outputs[prompt] = (raw, {"slot":slot, "pixels":pixels})

    def result(model, body):
        if model == CASE["model"]:
            return outputs.get(body.get("prompt"))
        return None

    monkeypatch.setattr(shared, "mounted_result", result, raising=False)
    return {slot: sha(outputs[prompt][0]) for slot,prompt in ARGS.items()}


async def send(page, text):
    field = page.locator(".ca-composer__input")
    await field.fill(text)
    async with page.expect_response(lambda r: r.request.method=="POST" and r.url.endswith("/send")) as sent:
        await field.press("Enter")
    result = await sent.value
    assert result.ok and result.request.post_data_json["text"] == text
    return urlsplit(result.url).path.split("/")[-2], result.request.post_data_json


async def choose_plan(page):
    card = await shared.wait_dock(page, timeout=22000)
    before = await shared.read_page(card)
    assert before["block_count"] == 1 and before["selected"] == [0] and all(before["placeholders"]), before
    plan_text = await card.inner_text()
    for shot in SHOTS:
        assert shot["plan"] in plan_text, plan_text
    await card.get_by_role("button", name=START_PLAN, exact=False).click()
    await card.get_by_test_id("question-body").evaluate("el => { el.scrollTop=el.scrollHeight }")
    submit = card.locator(".ca-q__submit")
    assert await submit.is_enabled()
    async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/answer")) as posted:
        await submit.click()
    result = await posted.value
    reply = result.request.post_data_json["answers"]["pose_group"]
    assert result.status == 202 and reply["selected"] == ["A"]
    return {"initial_selection_counts":before["selected"], "answer":reply, "http":result.status}


async def bytes_on_canvas(page, by_id, shape_id):
    item = by_id[shape_id]
    res = await page.request.get(urljoin(page.url,item["src"]), max_redirects=0)
    assert res.ok
    raw = await res.body()
    with Image.open(BytesIO(raw)) as im:
        im.load()
        pixels = list(im.size)
        assert pixels == item["pixels"] and im.format in {"PNG","JPEG","WEBP"}
    return raw, pixels


@pytest.mark.asyncio
async def test_pose_fission_native(host, ws_forward, monkeypatch):
    actual_pin = subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"], text=True).splitlines()
    assert actual_pin == [PIN[k] for k in ("head","tree","dist")]
    assert sha(SOURCE.read_bytes()) == CASE["source_sha256"]
    web_url, mock = host
    if OFFLINE:
        dry_hashes = set_dry_supplier(monkeypatch)
        monkeypatch.setattr(wavespeed, "catalog", _catalog_with_pins())
        mock["price"][CASE["model"]] = 0.126
        shots_audit = None
    else:
        assert MODE in {"quote","live"}
        if MODE=="live":
            assert os.environ.get("POSE_MEDIA_AUTHORIZED")=="yes"
        from live_transport import LiveTransport
        shots_audit = LiveTransport(monkeypatch, OUT, budget_usd=CASE["media_budget_usd"], expected_slots=SLOTS)
        dry_hashes = {}
    supplier = mock if mock is not None else {"submits":shots_audit.submits,"uploads":shots_audit.uploads}
    plan = FrozenPlan()
    done, quotes, relay_calls = [], [], []
    original_broadcast = shared.bot_turns.broadcast
    original_quote = LocalLlmProvider._quote_steps
    original_price = LocalLlmProvider._price_one
    routed_prices = []
    chat, quote_ask = None, None

    def start_confirmed():
        return chat is not None and quote_ask is not None and any(
            row.get("ask_id") == quote_ask and row.get("status") == "answered" and row.get("selected") == ["start"]
            for row in shared.block_list(chat)
        )

    async def capture_price(self, model, inputs):
        routed_prices.append({"model":model, "resolution":inputs.get("resolution"),
                              "ratio":inputs.get("aspect_ratio") or inputs.get("ratio"),
                              "refs":len(inputs.get("images") or [])})
        return await original_price(self, model, inputs)

    def broadcast(event,payload):
        if event=="turn_done":
            done.append(payload.copy())
        return original_broadcast(event,payload)

    async def capture(self,steps,lang,**kwargs):
        first = len(routed_prices)
        quote = await original_quote(self,steps,lang,**kwargs)
        if quote and len(quote.lines) == COUNT:
            payload=[]
            priced = routed_prices[first:]
            assert len(priced) == COUNT, priced
            for line, route in zip(quote.lines, priced, strict=True):
                args=json.loads(line.key[2])
                prompt=args["prompt"]
                [slot]=[key for key,value in ARGS.items() if value==prompt]
                assert line.units==1 and line.source=="quote" and not line.unpriced
                payload.append({"slot":slot,"prompt":prompt,**route,
                                "price_usd":line.amount,"source":line.source,"units":line.units})
            quotes.append(payload)
        return quote

    from ComfyArt.api.mcp_tools import canvas as canvas_tools
    original_relay = canvas_tools.submit_command

    async def capture_relay(action, args, *rest, **kwargs):
        if action == "generate_image":
            assert start_confirmed() and len(relay_calls) < COUNT
            relay_calls.append({key:args[key] for key in ("model","edit_model","edit_resolution","ratio","refs","model_choice") if key in args})
        return await original_relay(action,args,*rest,**kwargs)

    monkeypatch.setattr(canvas_tools,"submit_command",capture_relay)
    monkeypatch.setattr(shared.bot_turns,"broadcast",broadcast)
    monkeypatch.setattr(LocalLlmProvider,"_quote_steps",capture)
    monkeypatch.setattr(LocalLlmProvider,"_price_one",capture_price)
    shared.write_settings(**{"bot-provider":"local-llm","enable-bot":True,"enable-mcp":True,
                            "llm_mode":"official","llm_provider":"deepseek","agent-budget-loop":True,
                            "agent-credits-usd":2,"bot-max-steps":32,"agent-wall-time-min":18,
                            "memory-enabled":False,"proactive-memory":False,
                            "proactive-skills":False,"proactive-review":False})
    receipt={"pin":PIN,"mode":MODE,"planner":"frozen_local","brief":CASE["brief"],
             "source_sha256":CASE["source_sha256"],"quotes":quotes,"relay_calls":relay_calls,"routed_prices":routed_prices,
             "prompt_revision":CASE["prompt_revision"], "slots":SLOTS, "paid_original_pin":CASE.get("paid_original_pin")}
    async with planner_fixture(monkeypatch,plan), async_playwright() as p:
        browser = await p.chromium.launch(executable_path=os.environ["POSE_CHROMIUM"])
        ctx = await browser.new_context(viewport={"width":1440,"height":900},locale="zh-CN")
        await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"),lambda route:route.abort())
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"),lambda socket:ws_forward.append(socket))
        page=await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            if not OFFLINE:
                receipt["balance_before"]=await wavespeed.fetch_balance(os.environ["WAVESPEED_API_KEY"])
            await page.goto(web_url)
            await page.get_by_test_id("rail-skills").click()
            tile=page.locator('[data-testid="skills-wall-card"][data-skill="pose-fission"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands,"_open_pages",lambda:dict(shared.mcp_commands._pages))
            chat,initial=await send(page,CASE["brief"])
            assert not initial["refs"]
            assert await shared._wait(lambda: done,timeout=18)
            await page.get_by_text(REQUEST_SOURCE,exact=False).last.wait_for()
            assert not supplier["submits"] and not supplier["uploads"]
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(SOURCE))
            await page.get_by_test_id("user-ref-chip").wait_for()
            [image]=await shared.canvas_images(page)
            payload,pixels=await bytes_on_canvas(page,{image["id"]:image},image["id"])
            assert sha(payload)==CASE["source_sha256"] and pixels==CASE["source_pixels"]
            same,attached=await send(page,CASE["continue"])
            assert same==chat and len(attached["refs"])==1
            receipt["plan_answer"]=await choose_plan(page)
            assert plan.ref==image["id"]
            assert not supplier["submits"] and not supplier["uploads"]

            card=await shared.wait_card(page,chat)
            [block]=shared.pending_quote(chat)
            quote_ask = block["ask_id"]
            assert len(block["lines"]) == COUNT and len(quotes) == 1
            assert all(line["source"]=="quote" and shot["label"] in line["text"]
                       for line,shot in zip(block["lines"],SHOTS,strict=True)), block
            assert not supplier["uploads"] and not supplier["submits"]
            [approved]=quotes
            assert tuple(row["slot"] for row in approved) == SLOTS
            assert all(row["model"]==CASE["model"] and row["ratio"]==CASE["ratio"]
                       and row["resolution"]==CASE["resolution"] and row["refs"]==1
                       for row in approved), approved
            await card.screenshot(path=str(OUT/"02-quote.png"))
            if MODE=="quote":
                receipt["passed"]=True
                return
            if MODE=="live":
                shots_audit.authorize(approved,CASE["source_sha256"],start_confirmed)
            native=await shared.confirm(page,card,quote_ask)
            receipt["paid_start"]={"http":native["status"],"answer":native["body"]["selected"]}
            assert await shared._wait(lambda:len(done)>=2,timeout=45 if OFFLINE else 360)
            assert plan.phase=="closed" and done[-1]["status"]=="done", (plan.phase,done[-1])
            assert not shared.pending_quote(chat)
            quote_blocks=[b for b in shared.block_list(chat) if b.get("kind")=="plan_quote"]
            assert len(quote_blocks)==1 and quote_blocks[0]["status"]=="answered"
            assert start_confirmed() and len(relay_calls) == len(supplier["submits"]) == COUNT
            assert len(supplier["uploads"]) in range(1, COUNT + 1)
            uploads=supplier["uploads"]
            if OFFLINE:
                assert all(u["sha256"]==CASE["source_sha256"] for u in uploads.values()), uploads
                assert [body["prompt"] for _model, body in supplier["submits"]] == list(ARGS.values())
                for model, body in supplier["submits"]:
                    assert model==CASE["model"] and body["aspect_ratio"]==CASE["ratio"] and body["resolution"]=="2k"
                    [uri]=body.get("images") or [body["image"]]
                    assert uploads[uri]["sha256"]==CASE["source_sha256"]
            else:
                assert all(u["sha256"]==CASE["source_sha256"] for u in uploads)
            assert len(plan.results) == COUNT and all(result.get("placed") and result.get("status")=="done" for result in plan.results)
            by_shape={item["id"]:item for item in await shared.canvas_images(page)}
            assert set(by_shape) == {image["id"], *(shape for row in plan.results for shape in row["shapes"])}
            receipt["placements"]=[]
            rows={row["id"]:row for row in plan.results}
            for shot,holder in zip(SHOTS,plan.holders,strict=True):
                [shape]=rows[holder]["shapes"]
                raw,pixels=await bytes_on_canvas(page,by_shape,shape)
                digest=sha(raw)
                slot=shot["slot"]
                if OFFLINE:
                    assert digest==dry_hashes[slot]
                else:
                    shots_audit.verify_placed(slot,raw)
                assert abs(pixels[0] / pixels[1] / .75 - 1)<=.01,pixels
                receipt["placements"].append({"slot":slot,"shape":shape,"sha256":digest,"pixels":pixels,
                                              "bytes":len(raw)})
            assert len({item["shape"] for item in receipt["placements"]}) == COUNT
            assert len({item["sha256"] for item in receipt["placements"]}) == COUNT
            receipt["terminal"]={"status":done[-1]["status"],"self_check":done[-1].get("self_check")}
            check = receipt["terminal"]["self_check"]
            assert check["self_check"] == "pass" and check["expected"] == check["generated"] == check["placed"] == COUNT
            receipt["tool_calls"]=plan.calls
            if MODE=="live":
                receipt["usage"]=[]
                for item in shots_audit.submits:
                    task=item["task_id"]
                    run=gen_ledger.run(task)
                    [event]=providers.ensure_run_store().list_usage_events(run_id=f"ws:{task}")
                    assert run["generation_succeeded"] and run["status"]=="completed"
                    assert event["amount_usd"]==run["quoted_usd"]
                    receipt["usage"].append({"slot":item["slot"],"task":task,"amount_usd":event["amount_usd"],"model":run["model"]})
                after=await wavespeed.fetch_balance(os.environ["WAVESPEED_API_KEY"])
                receipt["balance_delta_usd"]=round(receipt.pop("balance_before")-after,8)
                receipt["usage_matches_balance_delta"]=abs(receipt["balance_delta_usd"]-
                                                            sum(item["amount_usd"] for item in receipt["usage"]))<1e-5
            await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
            await page.screenshot(path=str(OUT/"03-canvas.jpg"), quality=78)
            receipt["passed"]=True
        finally:
            receipt.pop("balance_before",None)
            if not receipt.get("passed"):
                with suppress(Exception):
                    await page.screenshot(path=str(OUT/"diagnostic.png"),timeout=4000)
            if shots_audit is not None:
                receipt.update(submits=shots_audit.submits,uploads=shots_audit.uploads,
                               originals=shots_audit.originals,price_rows=shots_audit.price_rows,
                               events=shots_audit.events)
            else:
                receipt.update(submits=supplier["submits"],uploads=list(supplier["uploads"].values()),
                               price_requests=supplier["quotes"],provider_spend_usd=0)
            shared.save("receipt.json",receipt)
            if chat and chat in shared.bot_turns.ACTIVE_TURNS:
                with suppress(Exception):
                    await page.request.post(urljoin(web_url,f"/api/comfyart/bot/chats/{chat}/stop"),timeout=3000)
            await browser.close()
