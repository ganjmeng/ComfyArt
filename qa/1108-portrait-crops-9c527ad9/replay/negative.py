"""Native composer/MCP admission controls; never approve an unexpected quote in a negative case."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from playwright.async_api import async_playwright

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.portrait_studio import card_spec
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _attached

MODE = os.environ["STUDIO_QA_MODE"]
assert MODE in ("wrong-existing","half-only","missing-ref")
ROOT = Path(os.environ["STUDIO_QA_ARCHIVE_DIR"])
OUT = Path(os.environ["STUDIO_QA_OUT"])
PIN = json.loads(Path(os.environ["STUDIO_QA_PINS"]).read_text())
UPLOAD = ROOT / "person-input.png"
UNATTACHED = ROOT / "mock-closeup.png"
ORIGINAL_BYTES = UPLOAD.read_bytes()
ORIGINAL_HASH = "008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4"
assert sha256(ORIGINAL_BYTES).hexdigest() == ORIGINAL_HASH
BRIEF = "帮我用这张照片做一组专业形象照。"
ACK = "已停在参考图与景别核对，未提交生成。"
UPLOAD_STAGE = {"wrong-existing","half-only"}
CHOICE = "C" if MODE == "half-only" else "A"
PROPOSED = ["closeup"] if MODE in ("half-only","missing-ref") else ["closeup","half","three_quarter"]
SKILL = "portrait-studio"


class GateProbe:
    def __init__(self):
        self.phase = "skill"
        self.calls = []
        self.reply = []
        self.answer = None
        self.attached = []
        self.wrong = None

    def call(self,name,args):
        self.calls.append({"tool":name,"arguments":deepcopy(args)})
        result=shared._calls((name,args))
        result["choices"][0]["message"]["tool_calls"][0]["id"]=f"source-crop-gate-{len(self.calls)}"
        return result

    def args(self,role):
        target=[self.wrong] if MODE=="wrong-existing" else self.attached
        return {"skill":SKILL,"shot":role,"count":1,"refs":target,"ref_modes":["content"]*len(target),
                "ratio":"3:4","prompt":"保留原有休闲造型，采用纯色棚拍背景，交付专业形象照。"}

    def quote(self):
        self.phase="read-refusal"
        return self.call("quote_plan",{"steps":[
            {"text":role,"tool":"generate_image","arguments":self.args(role)} for role in PROPOSED
        ]})

    def capture_tool_reply(self,messages):
        tool=next((m.get("content") for m in reversed(messages) if m.get("role")=="tool"),None)
        assert tool is not None, "The quote/admission decision must be delivered to the model."
        self.reply.append(tool)

    def respond(self,messages):
        if self.phase=="skill":
            assert BRIEF in shared._messages_text(messages)
            self.phase="attachments"
            return self.call("skill",{"action":"read","name":SKILL})
        if self.phase=="attachments":
            self.attached=list(dict.fromkeys(row["id"] for row in _attached(messages)))
            assert len(self.attached)==(1 if MODE in UPLOAD_STAGE else 0)
            if MODE=="missing-ref":
                return self.quote()
            self.phase="answer"
            return self.call("ask_user",card_spec("zh"))
        if self.phase=="answer":
            got=shared._last_tool_json(messages,"answers")
            self.answer=got["answers"]
            assert {k:v["selected"] for k,v in self.answer.items()}=={"ps_shots":[CHOICE],"ps_outfit":["A"],"ps_scene":["A"]}
            if MODE=="wrong-existing":
                self.phase="choose-other"
                return self.call("get_canvas",{})
            return self.quote()
        if self.phase=="choose-other":
            seen=shared._last_tool_json(messages,"shapes")
            [self.wrong]=[s["id"] for s in seen["shapes"] if s.get("type")=="image" and s["id"] not in self.attached]
            return self.quote()
        if self.phase=="read-refusal":
            self.capture_tool_reply(messages)
            self.phase="terminal"
        return shared._reply(ACK)


shared.Script=GateProbe
shared.mounted_result=lambda model,body: None


async def hash_canvas_file(page,shape):
    reply=await page.request.get(urljoin(page.url,shape["src"]))
    assert reply.ok
    return sha256(await reply.body()).hexdigest()


async def test_portrait_native_admission(local_app,mock_ws,scripted_llm,ws_forward,monkeypatch):
    assert subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True).splitlines()==[
        PIN[s] for s in ("head","tree","dist")]
    script, model_calls, blocked=scripted_llm
    pricing, routed, terminal, answers=[],[],[],[]
    real_pricer, real_route, real_broadcast=LocalLlmProvider._price_one,canvas.quote_route,shared.bot_turns.broadcast

    async def see_price(self,model,inputs):
        pricing.append({"model":model,"inputs":deepcopy(inputs)})
        return await real_pricer(self,model,inputs)

    def see_route(action,args,*pos,**kw):
        result=real_route(action,args,*pos,**kw)
        if action=="generate_image" and args.get("skill")==SKILL:
            routed.append({"arguments":deepcopy(args),"position":kw.get("position"),"routed":deepcopy(result)})
        return result

    def see_terminal(event,payload):
        if event=="turn_done":
            terminal.append(payload.copy())
        return real_broadcast(event,payload)

    monkeypatch.setattr(LocalLlmProvider,"_price_one",see_price)
    monkeypatch.setattr(canvas,"quote_route",see_route)
    monkeypatch.setattr(shared.bot_turns,"broadcast",see_terminal)
    shared.write_settings(**{
        "bot-provider":"local-llm","enable-bot":True,"enable-mcp":True,"llm_mode":"official","llm_provider":"deepseek",
        "agent-credits-usd":2.0,"bot-max-steps":15,"agent-wall-time-min":3,"agent-budget-loop":True,"memory-enabled":False,
        "proactive-memory":False,"proactive-skills":False,"proactive-review":False,
    })
    data={"candidate":PIN,"mode":MODE,"brief":BRIEF,"answers":answers}
    chat=None
    async with async_playwright() as p:
        browser=await p.chromium.launch(executable_path="/usr/bin/chromium")
        ctx=await browser.new_context(viewport={"width":1440,"height":900},locale="zh-CN")
        await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"),lambda route:route.abort())
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"),lambda socket:ws_forward.append(socket))
        page=await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-skills").click()
            tile=page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands,"_open_pages",lambda:dict(shared.mcp_commands._pages))
            file_input=page.locator('.ca-composer__foot input[type="file"]')
            chips=page.locator('.ca-composer__chips [data-testid="user-ref-chip"]')
            other=None
            source=None
            if MODE=="wrong-existing":
                await file_input.set_input_files(str(UNATTACHED))
                await chips.wait_for(timeout=15000)
                [other]=await shared.canvas_images(page)
                other_hash=await hash_canvas_file(page,other)
                assert other_hash==sha256(UNATTACHED.read_bytes()).hexdigest()!=ORIGINAL_HASH
                data["unattached"]={**other,"sha256":other_hash}
                await page.locator("span.ca-chip--capsule").filter(
                    has=page.get_by_test_id("user-ref-chip")).get_by_role("button").click(timeout=5000)
                await chips.wait_for(state="hidden")
            if MODE in UPLOAD_STAGE:
                await file_input.set_input_files(str(UPLOAD))
                await chips.wait_for(timeout=15000)
                [source]=[s for s in await shared.canvas_images(page) if other is None or s["id"]!=other["id"]]
                assert await hash_canvas_file(page,source)==ORIGINAL_HASH and source["pixels"]==[1776,2368]
                data["upload"]={**source,"sha256":ORIGINAL_HASH}
            composer=page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/send")) as event:
                await composer.press("Enter")
            sent=await event.value
            chat=urlsplit(sent.url).path.split("/")[-2]
            data["send"]=sent.request.post_data_json
            assert sent.status==200 and [r["id"] for r in data["send"].get("refs",[])]==([source["id"]] if source else [])
            if MODE in UPLOAD_STAGE:
                dock=await shared.wait_dock(page,timeout=22000)
                snap=await shared.read_page(dock)
                assert snap["block_count"]==3 and snap["selected"]==[0,0,0]
                for index in range(3):
                    await shared.select_on_block(dock,index,2 if index==0 and CHOICE=="C" else 0)
                await dock.get_by_test_id("question-body").evaluate("el => { el.scrollTop = el.scrollHeight }")
                await dock.screenshot(path=str(OUT/"01-user-choice.png"))
                async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/answer")) as chosen:
                    await dock.get_by_role("button",name=re.compile("提交")).click()
                answer=await chosen.value
                answers.append({"status":answer.status,"body":answer.request.post_data_json})
                assert answer.status==202
            await shared._wait(lambda: terminal or shared.pending_quote(chat),timeout=25)
            quote=shared.pending_quote(chat)
            if quote:
                data["unexpected_quote"]=quote
                await page.get_by_test_id("chat-inline-planquote").screenshot(path=str(OUT/"02-unexpected-quote.png"))
            assert not quote, "The rejected proposal must not open a quote or Start card."
            await page.get_by_text(ACK,exact=False).last.wait_for(timeout=10000)
            await page.screenshot(path=str(OUT/"02-admission-stopped.png"))
            assert len(script.reply)==1 and script.phase=="terminal"
            assert [c["tool"] for c in script.calls].count("quote_plan")==1
            if MODE=="wrong-existing":
                assert script.wrong==other["id"] and script.attached==[source["id"]]
            if MODE=="half-only":
                assert script.answer["ps_shots"]["selected"]==["C"] and PROPOSED==["closeup"]
            if MODE=="missing-ref":
                assert not script.attached and [c["tool"] for c in script.calls]==["skill","quote_plan"]
                assert not await page.get_by_test_id("question-dock").count()
            assert not pricing and not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"] and not blocked
            data["observed"]=True
        finally:
            data.update(tool_calls=script.calls,decision=script.reply,materialized_answers=script.answer,
                        selected_source=script.wrong or script.attached,pricing_calls=pricing,quote_routes=routed,
                        terminal=terminal,external_request_attempts=blocked,local_mock=mock_ws,
                        scripted_model_requests=model_calls,transcript=shared.block_list(chat) if chat else [])
            shared.save("evidence.json",data)
            if not data.get("observed") and not (OUT/"02-unexpected-quote.png").exists():
                await page.screenshot(path=str(OUT/"diagnostic.png"),timeout=5000)
            await browser.close()
