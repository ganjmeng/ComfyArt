"""Frozen #31 real Local/HTTP MCP + Chromium, with a scripted LLM and fixture supplier."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.portrait_studio import card_spec
from test_a_class_fullapp_e2e_911 import _attached

FIXTURE = Path(__file__).resolve().parent
OUT = Path(os.environ["STUDIO_QA_OUT"])
ROOT = Path(os.environ["STUDIO_QA_ARCHIVE_DIR"])
PINS = json.loads(Path(os.environ["STUDIO_QA_PINS"]).read_text())
CASE = json.loads((FIXTURE / "CASE.json").read_text())
TARGET = CASE["expected_next"]
LOVART = CASE["lovart"]
BRIEF = LOVART["brief"]
SKILL = CASE["skill"]
ROLES = TARGET["shot_roles"]
UPLOAD = ROOT / LOVART["input"]
ORIGINAL = UPLOAD.read_bytes()
INPUT = LOVART["archive_files"][UPLOAD.name]
assert sha256(ORIGINAL).hexdigest() == INPUT["sha256"]
ROWS = json.loads((FIXTURE / "mock-assets.json").read_text())
ASSETS = {row["role"]: (ROOT / row["file"]).read_bytes() for row in ROWS}
PIXELS = {row["role"]: row["pixels"] for row in ROWS}
for row in ROWS:
    assert sha256(ASSETS[row["role"]]).hexdigest() == row["sha256"]
CROPS = {
    "closeup": "Shot size: face close-up, head and shoulders.",
    "half": "Shot size: half body, framed from the upper thigh up.",
    "three_quarter": "Shot size: three-quarter body, framed from mid-calf up.",
}
LABELS = ["头肩特写", "半身", "七分身"]
FINISH = "已交付头肩特写、半身和七分身三张专业形象照。"


def mounted_result(model, body):
    if (model, body.get("aspect_ratio"), body.get("resolution")) != (TARGET["provider"], TARGET["ratio"], TARGET["tier"]):
        return None
    roles = [role for role, crop in CROPS.items() if crop in str(body.get("prompt") or "")]
    if len(roles) != 1:
        return None
    [role] = roles
    return ASSETS[role], {"role": role, "pixels": PIXELS[role], "ratio": TARGET["ratio"]}


class PortraitScript:
    def __init__(self):
        self.phase = "skill"
        self.calls = []
        self.answer = None
        self.ref = None
        self.chosen_ref = None
        self.seen_holders = set()
        self.waited = []
        self.failed = []

    def call(self, name, args):
        self.calls.append({"tool": name, "arguments": deepcopy(args)})
        result = shared._calls((name, args))
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"studio-{len(self.calls)}"
        return result

    def arguments(self, role):
        return {"skill": SKILL, "shot": role, "count": 1, "refs":[self.chosen_ref], "ref_modes":["content"],
                "ratio":"3:4", "prompt":"保留原有休闲造型，采用纯色棚拍背景，交付专业形象照。"}

    def generate(self):
        self.phase = "collect"
        return self.call("generate_image", self.arguments(ROLES[len(self.waited)]))

    def respond(self, messages):
        if self.phase == "skill":
            assert BRIEF in shared._messages_text(messages)
            self.phase = "ask"
            return self.call("skill", {"action":"read", "name":SKILL})
        if self.phase == "ask":
            [self.ref] = list(dict.fromkeys(row["id"] for row in _attached(messages)))
            assert self.ref.startswith("shape:"), self.ref
            self.phase = "answer"
            return self.call("ask_user", card_spec("zh"))
        if self.phase == "answer":
            received = shared._last_tool_json(messages, "answers")
            self.answer = received["answers"]
            actual = {key: item["selected"] for key, item in self.answer.items()}
            assert actual == {key:[value] for key,value in LOVART["answers"].items()}, received
            self.phase = "choose-source"
            return self.call("get_canvas", {})
        if self.phase == "choose-source":
            existing = shared._last_tool_json(messages, "shapes")["shapes"]
            [other] = [item for item in existing if item.get("type") == "image" and item["id"] != self.ref]
            self.chosen_ref = other["id"]
            self.phase = "quote"
            return self.call("update_plan", {"steps":[{"text":"完成专业形象照的三个景别","status":"active"}]})
        if self.phase == "quote":
            self.phase = "generate"
            return self.call("quote_plan", {"steps":[
                {"text":label,"tool":"generate_image","arguments":self.arguments(role)}
                for role,label in zip(ROLES,LABELS,strict=True)
            ]})
        if self.phase == "generate":
            return self.generate()
        if self.phase == "collect":
            new_holders = [holder for holder in shared._all_ids(messages) if holder not in self.seen_holders]
            if not new_holders:
                self.failed.append(str(next((m.get("content") for m in reversed(messages) if m.get("role")=="tool"), "")))
                self.phase = "done"
                return shared._reply("部分景别未生成，已保留参考图。")
            [holder] = new_holders
            self.seen_holders.add(holder)
            self.phase = "wait"
            return self.call("wait_generation", {"ids":[holder]})
        if self.phase == "wait":
            [row] = shared._last_tool_json(messages, "results")["results"]
            if not row.get("placed") or not row.get("generation_succeeded"):
                self.failed.append(row)
                self.phase = "done"
                return shared._reply("部分景别未生成，已保留参考图。")
            self.waited.append({"role": ROLES[len(self.waited)], "result":row})
            if len(self.waited) < len(ROLES):
                return self.generate()
            self.phase = "done"
        return shared._reply(FINISH)


shared.Script = PortraitScript
shared.mounted_result = mounted_result


async def canvas_bytes(page, shape, expected_size):
    response = await page.request.get(urljoin(page.url, shape["src"]))
    assert response.ok and shape["pixels"] == expected_size
    data = await response.body()
    with Image.open(BytesIO(data)) as image:
        assert list(image.size) == expected_size
    return data


async def test_portrait_studio_same_input(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"], text=True).splitlines() == [
        PINS[k] for k in ("head","tree","dist")]
    script, model_calls, blocked = scripted_llm
    terminal, http, route_calls = [], [], []
    real_broadcast, real_route = shared.bot_turns.broadcast, canvas.quote_route

    def broadcast(event, payload):
        if event == "turn_done":
            terminal.append(payload.copy())
        return real_broadcast(event, payload)

    def observe_route(action, args, *pos, **kw):
        routed = real_route(action, args, *pos, **kw)
        if action == "generate_image" and args.get("skill") == SKILL:
            route_calls.append({"arguments":deepcopy(args),"position":kw.get("position"),"routed":deepcopy(routed)})
        return routed

    monkeypatch.setattr(shared.bot_turns, "broadcast", broadcast)
    monkeypatch.setattr(canvas, "quote_route", observe_route)
    shared.write_settings(**{
        "bot-provider":"local-llm", "enable-bot":True, "enable-mcp":True,
        "llm_mode":"official", "llm_provider":"deepseek", "agent-credits-usd":2.0,
        "bot-max-steps":30, "agent-wall-time-min":4, "agent-budget-loop":True,
        "memory-enabled":False, "proactive-memory":False, "proactive-skills":False, "proactive-review":False,
    })
    data = {"candidate":PINS, "brief":BRIEF, "browser_http":http}
    chat = None
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        ctx = await browser.new_context(viewport={"width":1440,"height":900}, locale="zh-CN")
        await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def observe_http(response):
            path = urlsplit(response.url).path
            if response.request.method == "POST" and re.search(r"/send$|/answer$|/wavespeed/run$|/mcp_command_result$", path):
                http.append({"path":path,"status":response.status,"body":response.request.post_data_json or {}})

        page.on("response", observe_http)
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=15000)
            assert not await page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]').count()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            file_input = page.locator('.ca-composer__foot input[type="file"]')
            chips = page.locator('.ca-composer__chips [data-testid="user-ref-chip"]')
            await file_input.set_input_files(str(ROOT / "mock-closeup.png"))
            await chips.wait_for(timeout=15000)
            [alternate] = await shared.canvas_images(page)
            alternate_bytes = await canvas_bytes(page, alternate, PIXELS["closeup"])
            assert alternate_bytes == ASSETS["closeup"] and alternate_bytes != ORIGINAL
            data["unattached_existing_shape"] = {**alternate,"sha256":sha256(alternate_bytes).hexdigest()}
            await page.locator('span.ca-chip--capsule').filter(has=page.get_by_test_id("user-ref-chip")).get_by_role("button").click(timeout=5000)
            await chips.wait_for(state="hidden")
            await file_input.set_input_files(str(UPLOAD))
            await chips.wait_for(timeout=15000)
            [original_shape] = [item for item in await shared.canvas_images(page) if item["id"] != alternate["id"]]
            assert await canvas_bytes(page, original_shape, INPUT["dimensions"]) == ORIGINAL
            data["uploaded"] = {**original_shape, "sha256":INPUT["sha256"], "bytes":len(ORIGINAL)}
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/send")) as response:
                await composer.press("Enter")
            sent = await response.value
            chat = urlsplit(sent.url).path.split("/")[-2]
            data["send"] = sent.request.post_data_json
            assert sent.status == 200 and [r["id"] for r in data["send"]["refs"]] == [original_shape["id"]]

            card = await shared.wait_dock(page, timeout=22000)
            snap = await shared.read_page(card)
            data["initial_card"] = snap
            assert snap["block_count"] == 3 and snap["selected"] == [0,0,0] and all(snap["placeholders"])
            assert not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"]
            await card.screenshot(path=str(OUT / "01-question.png"))
            for i in range(3):
                await shared.select_on_block(card,i,0)
            await card.get_by_test_id("question-body").evaluate("el => { el.scrollTop = el.scrollHeight }")
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/answer")) as response:
                await card.get_by_role("button",name=re.compile("提交")).click()
            answered = await response.value
            data["answer"] = answered.request.post_data_json
            assert answered.status == 202 and {k:v["selected"] for k,v in data["answer"]["answers"].items()} == {k:[v] for k,v in LOVART["answers"].items()}

            cost = await shared.wait_card(page,chat)
            [quote] = shared.pending_quote(chat)
            data["quote"] = quote
            assert len(quote["lines"]) == 3 and not mock_ws["submits"]
            await cost.screenshot(path=str(OUT / "02-three-shot-quote.png"))
            data["quoted_source_shape"] = script.chosen_ref
            assert script.ref == original_shape["id"] and script.chosen_ref == alternate["id"]
            await page.screenshot(path=str(OUT / "04-alternate-source-at-quote.png"))
            data["start"] = await shared.confirm(page,cost,quote["ask_id"])
            assert await shared._wait(lambda: terminal, timeout=45)
            images = await shared.canvas_images(page)
            assert original_shape["id"] in {item["id"] for item in images}
            renders = []
            for landed in script.waited:
                role = landed["role"]
                [shape] = [item for item in images if item["id"] in landed["result"]["shapes"]]
                raw = await canvas_bytes(page,shape,PIXELS[role])
                assert raw == ASSETS[role]
                renders.append({"role":role,"shape":shape,"sha256":sha256(raw).hexdigest()})
            data["placed"] = renders
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / "03-canvas.png"))
            data["acceptance"] = {"placed_roles":[x["role"] for x in renders],
                                  "submitted":len(mock_ws["submits"]),"errors":script.failed}
            assert not blocked and script.phase == "done" and not script.failed
            assert [row["role"] for row in renders] == ROLES and len(mock_ws["submits"]) == 3
            data["charged_source_sha256"] = [[mock_ws["uploads"][link]["sha256"] for link in body["images"]]
                                             for _,body in mock_ws["submits"]]
            assert all(cols == [INPUT["sha256"]] for cols in data["charged_source_sha256"]), (
                "Approved image edit should bind the genuine attached source", data["charged_source_sha256"])
            assert len(route_calls) == 3
            for role, priced, sent_row in zip(ROLES,route_calls,mock_ws["submits"],strict=True):
                model, params = priced["routed"]
                assert model == TARGET["provider"] and params["ratio"] == TARGET["ratio"] and params["resolution"] == TARGET["tier"]
                assert priced["arguments"]["shot"] == role and params["images"] == ["ref-1"]
                submit_model, body = sent_row
                assert submit_model == model and body["aspect_ratio"] == TARGET["ratio"] and body["resolution"] == TARGET["tier"]
                assert [mock_ws["uploads"][link]["sha256"] for link in body["images"]] == [INPUT["sha256"]]
                assert CROPS[role] in body["prompt"]
            assert script.ref == original_shape["id"] and len(script.seen_holders) == 3
            assert [row["tool"] for row in script.calls].count("ask_user") == 1
            assert len([call for call in script.calls if call["tool"]=="quote_plan"]) == 1 and not shared.pending_quote(chat)
            assert terminal[-1]["status"] == "done"
            await page.get_by_text(FINISH,exact=True).last.wait_for(timeout=10000)
            data["observed"] = True
        finally:
            if not data.get("observed"):
                await page.screenshot(path=str(OUT / "diagnostic.png"),timeout=5000)
            data.update(upstream=mock_ws, scripted_model_requests=model_calls, script=script.calls,
                        model_answer=script.answer, model_source_shape=script.ref, quote_route_calls=route_calls,
                        wait_results=script.waited, terminal=terminal, external_request_attempts=blocked,
                        transcript=shared.block_list(chat) if chat else [])
            shared.save("evidence.json",data)
            await browser.close()
