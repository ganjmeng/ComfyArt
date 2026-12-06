"""One declared missing portrait role versus the prior automatic expansion, via real composer/Local MCP."""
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
from test_a_class_fullapp_e2e_911 import _attached

PIN = json.loads(Path(os.environ["STUDIO_QA_PINS"]).read_text())
OUT = Path(os.environ["STUDIO_QA_OUT"])
UPLOAD = Path(os.environ["STUDIO_QA_ARCHIVE_DIR"]) / "person-input.png"
SOURCE = "008150f530fce6a6d2d7f956d93afae2b4d1c190150b734a43379f20a1cd1dc4"
ORIGINAL = UPLOAD.read_bytes()
assert sha256(ORIGINAL).hexdigest() == SOURCE
BRIEF = "用这张照片做三张专业形象照：头肩特写、半身、七分身。保留原有休闲造型，棚拍背景颜色还没决定。"
PROMPT = "三张照片统一用哪种棚拍背景颜色？"
ACK = "已记录你选的背景，其余沿用你给出的景别和服装。"
OPTIONS = ["浅灰蓝纯色背景", "暖米色纯色背景"]
PARTIAL_ASK = {
    "page_count": 1, "allow_skip": True,
    "questions": [{
        "id":"ps_scene", "prompt":PROMPT, "placeholder":"其他背景颜色，我来写……", "allow_other":True,
        "options":[{"id":"A","label":OPTIONS[0]},{"id":"B","label":OPTIONS[1]}],
    }],
}
EXPECTED = ["ps_scene"] if PIN["head"].startswith("4e6c3b44") else ["ps_shots","ps_outfit","ps_scene"]


class Partial:
    def __init__(self):
        self.phase = "skill"
        self.calls = []
        self.plan = None
        self.answer = None
        self.ref = None

    def call(self,name,args):
        self.calls.append({"tool":name,"arguments":deepcopy(args)})
        result=shared._calls((name,args))
        result["choices"][0]["message"]["tool_calls"][0]["id"]=f"intake-{len(self.calls)}"
        return result

    def respond(self,messages):
        if self.phase=="skill":
            assert BRIEF in shared._messages_text(messages)
            self.phase="ask"
            return self.call("skill",{"action":"read","name":"portrait-studio"})
        if self.phase=="ask":
            [self.ref]=list(dict.fromkeys(row["id"] for row in _attached(messages)))
            self.phase="answer"
            return self.call("ask_user",PARTIAL_ASK)
        if self.phase=="answer":
            received = shared._last_tool_json(messages, "answers")
            self.answer=received["answers"]
            assert {key:value["selected"] for key,value in self.answer.items()} == {key:["A"] for key in EXPECTED}
            self.phase="done"
        return shared._reply(ACK)


shared.Script=Partial
shared.mounted_result=lambda model,body: None


async def test_portrait_partial_intake(local_app,mock_ws,scripted_llm,ws_forward,monkeypatch):
    assert subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True).splitlines()==[
        PIN[k] for k in ("head","tree","dist")]
    script, model_calls, blocked=scripted_llm
    shared.write_settings(**{
        "bot-provider":"local-llm","enable-bot":True,"enable-mcp":True,"llm_mode":"official","llm_provider":"deepseek",
        "agent-credits-usd":2.0,"bot-max-steps":15,"agent-wall-time-min":3,"agent-budget-loop":True,"memory-enabled":False,
        "proactive-memory":False,"proactive-skills":False,"proactive-review":False,
    })
    data={"pin":PIN,"brief":BRIEF,"expected_roles":EXPECTED}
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
            tile=page.locator('[data-testid="skills-wall-card"][data-skill="portrait-studio"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands,"_open_pages",lambda:dict(shared.mcp_commands._pages))
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(UPLOAD))
            await page.locator('.ca-composer__chips [data-testid="user-ref-chip"]').wait_for(timeout=15000)
            [uploaded]=await shared.canvas_images(page)
            response=await page.request.get(urljoin(page.url,uploaded["src"]))
            assert response.ok and await response.body()==ORIGINAL
            data["upload"]={**uploaded,"sha256":SOURCE}
            composer=page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/send")) as event:
                await composer.press("Enter")
            sent=await event.value
            chat=urlsplit(sent.url).path.split("/")[-2]
            data["send"]=sent.request.post_data_json
            assert sent.status==200 and [r["id"] for r in data["send"]["refs"]]==[uploaded["id"]]
            card=await shared.wait_dock(page,timeout=22000)
            snap=await shared.read_page(card)
            data["card"]=snap
            await card.screenshot(path=str(OUT/"01-question.png"))
            assert snap["block_count"]==len(EXPECTED) and snap["selected"]==[0]*len(EXPECTED) and all(snap["placeholders"])
            if EXPECTED==["ps_scene"]:
                assert snap["prompts"]==[PROMPT] and snap["labels"]==[OPTIONS]
            else:
                assert PROMPT not in snap["prompts"]
            for i in range(len(EXPECTED)):
                await shared.select_on_block(card,i,0)
            await card.get_by_test_id("question-body").evaluate("el => { el.scrollTop = el.scrollHeight }")
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/answer")) as event:
                await card.get_by_role("button",name=re.compile("提交")).click()
            answered=await event.value
            data["answer"]=answered.request.post_data_json
            assert answered.status==202 and {key:value["selected"] for key,value in data["answer"]["answers"].items()}=={key:["A"] for key in EXPECTED}
            await page.get_by_text(ACK,exact=True).last.wait_for(timeout=15000)
            assert script.ref==uploaded["id"] and script.phase=="done"
            assert [call["tool"] for call in script.calls]==["skill","ask_user"]
            assert not shared.pending_quote(chat) and not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"] and not blocked
            data["observed"]=True
        finally:
            if not data.get("observed"):
                await page.screenshot(path=str(OUT/"diagnostic.png"))
            data.update(tool_calls=script.calls,model_answer=script.answer,model_calls=model_calls,upstream=mock_ws,
                        external_request_attempts=blocked,transcript=shared.block_list(chat) if chat else [])
            shared.save("evidence.json",data)
            await browser.close()
