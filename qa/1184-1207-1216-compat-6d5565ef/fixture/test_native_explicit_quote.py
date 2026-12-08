"""The #1213 physical Chromium report with a deterministic, loopback-only price."""
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from aiohttp import web
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import bot_turns
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _cancel_asks, _last_tool_json, _reply, _wait, local_agent, ws_forward
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url

ROOT = Path(__file__).parent
BRIEF = (ROOT / "brief.zh.txt").read_text().strip()
PROMPT = BRIEF.split("从描述直接出一张。", 1)[0]
SKILL = "naive-illustration"
MODEL = "midjourney/text-to-image"


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {item["model_id"]: item for item in host.MODELS}
    models[MODEL] = host.FIXTURE[MODEL]
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    handle = web.Application._handle
    refused = []

    async def supplier(app, request):
        if request.method == "POST" and request.path.startswith("/api/v3/") and request.path != "/api/v3/model/price":
            refused.append(request.path)
            return web.Response(status=403)
        return await handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", supplier)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"][MODEL] = 0.10
        state["refused"] = refused
        yield state


async def test_native_single_quote_at_stock_threshold(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["EXPLICIT_QUOTE_OUT"])
    provider, state = local_agent
    requests = []
    terminal = []
    original_request = provider._request_json
    original_broadcast = bot_turns.broadcast
    store = SqliteRunStore()

    async def capture_request(session, method, url, **kwargs):
        if url.endswith("/chat/completions"):
            [tool] = [item["function"] for item in kwargs["json_body"]["tools"] if item.get("function", {}).get("name") == "quote_plan"]
            assert tool["parameters"]["properties"]["require_confirmation"]["type"] == "boolean"
        return await original_request(session, method, url, **kwargs)

    def trace_finish(event, payload):
        if event == "turn_done":
            terminal.append(payload)
        return original_broadcast(event, payload)

    def respond(messages, index):
        if index == 0:
            name, args = "skill", {"action": "read", "name": SKILL}
        else:
            assert index == 1 and _last_tool_json(messages, "instructions")["id"] == SKILL
            name = "quote_plan"
            args = {"require_confirmation": True, "steps": [{"tool": "generate_image", "text": "单张方形稚拙线稿",
                    "arguments": {"skill": SKILL, "prompt": PROMPT, "count": 1, "ratio": "1:1", "refs": []}}]}
        requests.append(name)
        result = _calls((name, args))
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"quote-1213-{index}"
        return result

    state["respond"] = respond
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_threshold", LocalLlmProvider._threshold.__get__(provider))
    monkeypatch.setattr(provider, "_request_json", capture_request)
    monkeypatch.setattr(bot_turns, "broadcast", trace_finish)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        try:
            await page.goto(app_url)
            settings = await page.request.get(urljoin(app_url, "/comfyart/wavespeed/confirm"))
            assert settings.ok and (await settings.json())["confirm_credits"] == 50
            assert provider._threshold() == 0.50
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            dialog = page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]')
            await dialog.locator('input[data-key="note"][data-type="text"]').fill(BRIEF)
            await dialog.get_by_test_id("skill-run-go").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
            await _bind_open_project(page)
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            send = await sent.value
            assert send.status == 200 and send.request.post_data_json["text"] == BRIEF
            assert send.request.post_data_json["preset"]["id"] == "line" and not send.request.post_data_json.get("refs")
            card = page.get_by_test_id("chat-inline-planquote")
            await card.wait_for(timeout=15000)
            text = await card.inner_text()
            assert await card.count() == 1 and "10 积分" in text and "Midjourney" in text and "确认线" not in text
            assert requests == ["skill", "quote_plan"] and not mock_ws["submits"]
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            await card.screenshot(path=out / "01-explicit-10-credit-card.png", animations="disabled")
            await page.screenshot(path=out / "02-stock-50-credit-native-canvas.png", animations="disabled")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as replied:
                await card.get_by_test_id("chat-inline-confirm-cancel").click()
            cancel = await replied.value
            assert cancel.status == 202 and cancel.request.post_data_json["selected"] == ["cancel"]
            assert await _wait(lambda: terminal, timeout=10)
            assert terminal[-1]["run"]["stop"]["code"] == "user_stop:quote_declined"
            assert not mock_ws["submits"] and not mock_ws["refused"] and len(mock_ws["quotes"]) == 1
            assert await page.evaluate("() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').length") == 0
            await page.screenshot(path=out / "03-cancelled-with-empty-canvas.png")
            pin = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
            proof = {"passed": True, "pins": pin, "threshold_credits": 50, "quote_credits": 10, "provider_model": MODEL,
                     "driver": "scripted planner with loopback-only price", "card_text": text, "explicit_confirmation": True,
                     "cancel_http": 202, "cancel_turn_code": "user_stop:quote_declined", "supplier_submits": 0,
                     "provider_price_requests": len(mock_ws["quotes"]), "supplier_uploads": 0, "external_spend_usd": 0}
            (out / "evidence.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")
        finally:
            _cancel_asks(state.get("chat") or "")
            await browser.close()
