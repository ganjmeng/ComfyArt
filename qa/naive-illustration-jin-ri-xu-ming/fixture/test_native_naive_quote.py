"""Native skill dialog, exact note, stock quote decision, and guarded Cancel on exact main."""
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from ComfyArt.api import gen_ledger
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.plan_quote import credits_label
from test_a_class_fullapp_e2e_911 import _attached, _cancel_asks
from transport import MODEL, PRICE_BODY, balance, install

ROOT = Path(__file__).resolve().parent.parent
CASE = json.loads((ROOT / "candidate.json").read_bytes())
BRIEF = CASE["brief"]["text"]
SKILL = CASE["skill"]
PINS = {k: CASE["currentComfyArt"][n] for k, n in (("head","commit"),("tree","tree"),("dist","dist"))}
OUT = Path(os.environ["NAIVE_NATIVE_OUT"])
MODE = os.environ["NAIVE_NATIVE_MODE"]
assert MODE in {"stock-dry","guarded-dry","official"}
OFFICIAL = MODE == "official"
STOCK = MODE == "stock-dry"
LABEL = "单张方形稚拙线稿"
PROMPT = BRIEF.split("从描述直接出一张。", maxsplit=1)[0]
assert sha256(BRIEF.encode()).hexdigest() == CASE["brief"]["textSha256NoTerminalNewline"]
assert BRIEF == (ROOT / "brief.zh.txt").read_text().rstrip("\n")


class PlanOnly:
    def __init__(self):
        self.phase = 0
        self.issued = []
        self.skill_id_correct = False
        self.stock_auto_start_reply = None

    def call(self, name, arguments):
        self.issued.append({"tool": name, "arguments": arguments})
        reply = shared._calls((name, arguments))
        reply["choices"][0]["message"]["tool_calls"][0]["id"] = f"naive-{len(self.issued)}"
        return reply

    def respond(self, messages):
        phase = self.phase
        self.phase += 1
        if phase == 0:
            user_messages = [item for item in messages if item.get("role") == "user"]
            assert len(user_messages) == 1 and BRIEF in shared._messages_text(user_messages) and not _attached(messages)
            return self.call("skill", {"action":"read", "name":SKILL})
        if phase == 1:
            skill = shared._last_tool_json(messages, "instructions")
            self.skill_id_correct = bool(skill and skill["id"] == SKILL and "giant-object" in skill["instructions"])
            assert self.skill_id_correct
            arguments = {"skill": SKILL, "prompt": PROMPT, "count": 1, "ratio": "1:1", "refs": []}
            if STOCK:
                return self.call("quote_plan", {"steps":[{"text": LABEL, "tool":"generate_image", "arguments":arguments}]})
            return self.call("generate_image", arguments)
        if STOCK:
            result = shared._last_tool_json(messages, "start")
            assert result and result["start"] is True
            self.stock_auto_start_reply = result
        return shared._reply("已查看这张方形插画的报价。")


@pytest.fixture(autouse=True)
def setup_native_fixture(monkeypatch):
    monkeypatch.setattr(shared, "Script", PlanOnly, raising=False)
    monkeypatch.setattr(shared, "STILL", MODEL)


async def test_naive_native_quote(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    actual = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert actual == [PINS[k] for k in ("head", "tree", "dist")]
    assert OFFICIAL != (os.environ.get("GATE") == "1")
    assert not mock_ws["submits"]
    mock_ws["price"][MODEL] = 0.10
    script, attempts, blocked = scripted_llm
    fence, supplier_requests, supplier_rejected = install(monkeypatch, OUT, PINS, OFFICIAL)
    opening = await balance()
    terminal, computed_quotes, prepared_rows = [], [], []
    broadcast = shared.bot_turns.broadcast
    original_quote_steps = LocalLlmProvider._quote_steps

    def observe(event, payload):
        if event == "turn_done":
            terminal.append(payload.copy())
        return broadcast(event, payload)

    async def compute(provider, steps, *args, **kwargs):
        prepared_rows.extend(steps)
        quote = await original_quote_steps(provider, steps, *args, **kwargs)
        computed_quotes.append(None if quote is None else {"ask":quote.ask, "units":quote.units, "total_usd":quote.total,
                                                        "source":quote.price_state, "line_count":len(quote.lines)})
        return quote

    monkeypatch.setattr(shared.bot_turns, "broadcast", observe)
    monkeypatch.setattr(LocalLlmProvider, "_quote_steps", compute)
    shared.write_settings(**{"bot-provider":"local-llm", "enable-bot":True, "enable-mcp":True,
                             "llm_mode":"official", "llm_provider":"deepseek", "bot-max-steps":12,
                             "agent-wall-time-min":3, "agent-budget-loop":True, "agent-credits-usd":2.0,
                             "memory-enabled":False, "proactive-memory":False, "proactive-skills":False, "proactive-review":False})
    data = {"verified":False, "pins":PINS, "mode":MODE, "brief":BRIEF, "brief_sha256":CASE["brief"]["textSha256NoTerminalNewline"],
            "asset_refs":[], "source_count":0, "requested_count":1, "requested_ratio":"1:1", "official_price":OFFICIAL,
            "external_llm_requests":0, "external_llm_cost_usd":"0", "native_generated":False, "native_starts":0}
    chat = None
    authorized = {"cancel_ask_id":None}
    browser_assets, browser_write_rejected = [], []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width":1440,"height":900}, locale="zh-CN", service_workers="block")
        browser_host = urlsplit(local_app).netloc

        async def browser_guard(route):
            request = route.request
            address = urlsplit(request.url)
            if address.netloc != browser_host:
                browser_assets.append(request.resource_type)
                await route.abort()
                return
            verb, path = request.method, address.path
            if verb in {"POST","PUT","PATCH"} and (
                    "/upload" in path or re.search(r"/wavespeed/(run|submit|generate)(?:/|$)", path)):
                browser_write_rejected.append(path)
                await route.abort()
                return
            if verb == "POST" and path.endswith("/answer"):
                ask = authorized["cancel_ask_id"]
                if not ask or not path.endswith(f"/{ask}/answer") or request.post_data_json.get("selected") != ["cancel"]:
                    browser_write_rejected.append(path)
                    await route.abort()
                    return
            await route.fallback()

        await context.route(re.compile(r"^https?://"), browser_guard)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        settings_url = urljoin(local_app, "/comfyart/wavespeed/confirm")
        try:
            await page.goto(local_app)
            getter = await page.request.get(settings_url)
            assert getter.ok and (await getter.json())["confirm_credits"] == 50
            data["stock_setting_credits"] = 50
            if not STOCK:
                setting = await page.request.put(settings_url, data={"confirm_credits":0})
                assert setting.ok and (await setting.json())["confirm_credits"] == 0
                data["safe_setting_credits"] = 0
            await page.get_by_test_id("rail-skills").click()
            tile=page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            dialog=page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]')
            await dialog.wait_for(timeout=12000)
            assert "稚拙手绘插画" in await dialog.get_by_test_id("skill-run-title").inner_text()
            assert await dialog.locator('input[type="file"]').count() == 1
            assert await dialog.get_by_test_id("skill-run-current").count() == 0
            field=dialog.locator('input[data-key="note"][data-type="text"]')
            await field.fill(BRIEF)
            assert await field.input_value() == BRIEF
            await dialog.screenshot(path=str(OUT/"01-original-skill-dialog.png"))
            await dialog.get_by_test_id("skill-run-go").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda:dict(shared.mcp_commands._pages))
            assert not await shared.canvas_images(page)
            assert not supplier_requests and not attempts and not script.issued
            composer=page.locator(".ca-composer__input")
            draft = await composer.input_value()
            assert draft == "补充描述: "+BRIEF
            data["draft_prefix"] = "补充描述: "
            await composer.fill(BRIEF)
            assert await composer.input_value() == BRIEF
            assert await page.get_by_test_id("composer-skill-chip").count() == 1
            await page.screenshot(path=str(OUT/"02-same-physical-composer.png"))
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/send")) as sent_event:
                await composer.press("Enter")
            sent=await sent_event.value
            body=sent.request.post_data_json
            chat=urlsplit(sent.url).path.split("/")[-2]
            data.update(native_send_http=sent.status, native_send=body)
            assert sent.status==200 and not body.get("refs")
            assert body["text"] == BRIEF and body["skill"] == "稚拙手绘插画", body
            assert body["preset"]["id"] == "line" and "B/W line illustration" in body["preset"]["prompt"], body
            data["exact_brief"] = True
            if STOCK:
                assert await shared._wait(lambda:terminal, timeout=25)
                assert computed_quotes == [None] and not shared.pending_quote(chat)
                assert not await page.get_by_test_id("chat-inline-planquote").count()
                data.update(stock_native_cancel_available=False, stop_before_native_live_send=True,
                            stock_quote_result=script.stock_auto_start_reply)
                await page.screenshot(path=str(OUT/"03-stock-no-confirm-card.png"))
            else:
                card=await shared.wait_card(page,chat)
                [quote]=shared.pending_quote(chat)
                [computed]=computed_quotes
                assert len(quote["lines"]) == 1 and await card.count() == 1 and computed["units"] == 1
                assert quote["price_state"] == computed["source"] == "quote" and "Midjourney" in await card.inner_text()
                [price]=fence.prices
                assert quote["total"] == credits_label(float(price["amount_usd"]),"zh")
                assert Decimal(str(computed["total_usd"])) == Decimal(price["amount_usd"])
                assert not mock_ws["submits"] and not await shared.canvas_images(page)
                data["native_quote"] = quote
                await card.screenshot(path=str(OUT/"03-actual-native-quote-card.png"))
                await page.screenshot(path=str(OUT/"04-native-quote-and-clear-canvas.png"))
                authorized["cancel_ask_id"]=quote["ask_id"]
                async with page.expect_response(lambda r:r.request.method=="POST" and
                                     r.url.endswith(f"/{quote['ask_id']}/answer")) as answered:
                    await card.get_by_test_id("chat-inline-confirm-cancel").click()
                result=await answered.value
                assert result.status==202 and result.request.post_data_json["selected"]==["cancel"]
                assert await shared._wait(lambda:terminal, timeout=25)
                assert terminal[-1]["run"]["stop"]["code"]=="user_stop:quote_declined"
                await page.get_by_text("已取消",exact=True).last.wait_for(timeout=8000)
                data.update(native_cancel_http=result.status, cancel_answer=result.request.post_data_json,
                            cancel_stop=terminal[-1]["run"]["stop"]["code"])
                await page.screenshot(path=str(OUT/"05-native-cancel-empty-canvas.png"))
            closing=await balance()
            assert opening==closing and not await shared.canvas_images(page)
            assert supplier_requests==[PRICE_BODY] and len(fence.prices)==1
            assert not any((supplier_rejected, browser_write_rejected, blocked, fence.blocked, mock_ws["denied"],
                            mock_ws["submits"], mock_ws["uploads"], mock_ws["outputs"], gen_ledger.pending()))
            assert script.skill_id_correct and [x["tool"] for x in script.issued] == ["skill","quote_plan" if STOCK else "generate_image"]
            [prepared] = prepared_rows
            arguments=prepared["arguments"]
            assert [arguments[k] for k in ("width","height","ratio","count","refs")]==[1024,1024,"1:1",1,[]]
            data.update(verified=True, wallet_delta_usd=str(closing-opening), supplier_submits=0, supplier_uploads=0,
                        price_request=PRICE_BODY, empty_canvas=True)
        finally:
            data.update(computed_quotes=computed_quotes, prepared_rows=prepared_rows, planner_trace=script.issued,
                        local_llm_script_requests=attempts, external_request_attempts=blocked,
                        supplier_price_attempts=supplier_requests, supplier_price_receipts=fence.prices,
                        supplier_rejected=supplier_rejected, browser_write_rejected=browser_write_rejected,
                        blocked_external_assets=len(browser_assets), terminal=terminal)
            (OUT/"evidence.json").write_text(json.dumps(shared.compact(data),ensure_ascii=False,indent=2,default=str)+"\n")
            if not data["verified"]:
                await page.screenshot(path=str(OUT/"diagnostic.png"),timeout=5000)
            if chat:
                _cancel_asks(chat)
            await browser.close()
