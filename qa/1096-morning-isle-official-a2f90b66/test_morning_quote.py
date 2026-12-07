"""Native Morning Isle first-board quote with a one-time, no-media transport."""
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web
from playwright.async_api import async_playwright
import pytest

from case_fixture import BOARD, BRIEF, SKILL, STAGE_TITLES, intake, scripted
from quote_transport import BALANCE, ORIGIN, PRICE, QuoteFence
from test_a_class_fullapp_e2e_911 import _bind_open_project, _wait, local_agent, ws_forward  # noqa: F401
from test_banner_replay import app_url, mock_ws as banner_mock_ws, quote_blocks, snapshot  # noqa: F401
from test_product_packaging_quote_e2e_959 import _send_text
from verify_candidate import load_pin
from verify_delay import verify_delay
from ComfyArt.api import bot_turns, wavespeed
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from server import PromptServer

MODEL = "openai/gpt-image-2.6-flare/text-to-image"
PRICE_INPUT = {"aspect_ratio": "2:3", "resolution": "2k"}
PROMPT_SHA = "cb983e22494d27c47600e673b217e3167fe92a9d0926c4fc34ca14080b7b0802"


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    handle = web.Application._handle

    async def synthetic_balance(app, request):
        if request.method == "GET" and request.path == BALANCE:
            return web.json_response({"code": 200, "data": {"balance": 10}})
        return await handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", synthetic_balance)
    async for state in banner_mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        yield state


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(wavespeed._base() + BALANCE) as response:
            assert response.ok
            payload = await response.json()
            return Decimal(str(payload["data"]["balance"]))


def install_fence(monkeypatch, out, official, head):
    dispatch_marker = Path(__file__).with_name(f"official-price-dispatched.{head}")
    if official:
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
    local_request = aiohttp.ClientSession._request
    fallback_blocks = []

    async def local_only(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if address.scheme != "http" or address.hostname != "127.0.0.1":
            fallback_blocks.append("non_loopback")
            raise AssertionError("Unexpected non-loopback client request")
        kwargs["allow_redirects"] = False
        return await local_request(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", local_only)
    fence = QuoteFence(out, wavespeed._base(), official=official, model=MODEL, ratio="2:3", refs=False)
    fence.install(monkeypatch)
    fenced = aiohttp.ClientSession._request
    price_attempts = []

    async def exact_once(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if method.upper() == "POST" and (address.scheme, address.netloc, address.path) == (
            fence.origin.scheme, fence.origin.netloc, PRICE
        ):
            assert kwargs.get("json") == {"model_id": MODEL, "input": PRICE_INPUT}, "Unexpected price wire"
            assert not address.query and not address.fragment and not price_attempts
            if official:
                dispatch_marker.touch(mode=0o600, exist_ok=False)
            price_attempts.append("price")
        return await fenced(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", exact_once)
    return fence, price_attempts, fallback_blocks


async def test_morning_one_quote_cancel(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["MORNING_OUT"])
    official = os.environ["MORNING_MODE"] == "official"
    pin = load_pin(Path(os.environ["MORNING_PIN_FILE"]))
    checkout = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert checkout == list(pin.values())
    delayed_proof = verify_delay(pin, Path(os.environ["MORNING_DELAY_FILE"])) if official else None
    fence, price_attempts, fallback_blocks = install_fence(monkeypatch, out, official, pin["head"])
    provider, state = local_agent
    questions, answers = intake()
    planner = scripted(state, mode="frozen")

    def quote_only(messages, index):
        assert index < 3, "The frozen planner is restricted to intake and the first quote"
        return planner(messages, index)

    state["respond"] = quote_only
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    real_request = LocalLlmProvider._request_json.__get__(provider)
    fixed_request = provider._request_json
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)

    async def agent_request(session, method, url, **kwargs):
        address = urlsplit(url)
        if address.path != "/comfyart/mcp":
            return await fixed_request(session, method, url, **kwargs)
        assert address.hostname == "127.0.0.1" and address.port == origin.port
        return await real_request(session, method, url, **kwargs)

    monkeypatch.setattr(provider, "_request_json", agent_request)
    monkeypatch.setattr(provider, "_mcp_call_tool", LocalLlmProvider._mcp_call_tool.__get__(provider))
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    observed, finished, browser_jobs = [], [], []
    real_quote, broadcast = provider._quote_steps, bot_turns.broadcast

    async def capture_quote(steps, *args, **kwargs):
        quote = await real_quote(steps, *args, **kwargs)
        if quote is not None:
            observed.append((steps, quote))
        return quote

    def capture_done(event, payload):
        if event == "turn_done" and payload.get("chat_id") == state["chat"]:
            finished.append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(provider, "_quote_steps", capture_quote)
    monkeypatch.setattr(bot_turns, "broadcast", capture_done)
    opening = await balance()
    receipt = {"pins": pin, "supplier_mode": os.environ["MORNING_MODE"], "planner": "frozen three-step A/C/A tool script",
               "stage": 1, "role": STAGE_TITLES[0], "brief_sha256": sha256(BRIEF.encode()).hexdigest(),
               "official_price": official, "expected_model": MODEL, "expected_price_input": PRICE_INPUT}
    if delayed_proof:
        receipt["native_delayed_proof"] = delayed_proof
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-background-networking"])
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")

        async def browser_boundary(route):
            request = route.request
            address = urlsplit(request.url)
            if request.method == "POST" and address.path.endswith("/wavespeed/run"):
                browser_jobs.append("wavespeed/run")
                await route.abort()
            elif address.scheme in {"http", "https"} and address.hostname != "127.0.0.1":
                await route.abort()
            else:
                await route.continue_()

        await context.route("**/*", browser_boundary)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        question = page.locator('[data-testid="question-dock"] .ca-q')
        card = page.get_by_test_id("chat-inline-planquote")
        try:
            await page.goto(app_url + "?view=skills")
            wall = page.get_by_test_id("skills-wall")
            await wall.wait_for(timeout=12000)
            tile = wall.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
            await _bind_open_project(page)
            assert await snapshot(page) == []
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as posted:
                await _send_text(page, BRIEF)
            sent = await posted.value
            post = sent.request.post_data_json
            assert sent.status == 200 and post["text"] == BRIEF and post["refs"] == []
            assert post.get("skill") and not post.get("preset")
            await question.wait_for(timeout=18000)
            for spec in questions:
                block = question.locator(".ca-q__block").filter(has_text=spec["prompt"])
                if not await block.count():
                    await question.locator(".ca-q__submit").click()
                await block.wait_for(timeout=8000)
                await block.evaluate("node => node.scrollIntoView({block:'nearest',behavior:'instant'})")
                assert not await block.locator(".ca-q__opt[data-on], .ca-q__rec").count()
                [letter] = answers[spec["id"]]["selected"]
                await block.locator("button.ca-q__opt").nth(ord(letter) - ord("A")).click()
                assert await block.locator(".ca-q__opt[data-on] .ca-q__letter").all_inner_texts() == [letter]
                assert not price_attempts and not browser_jobs
            await question.screenshot(path=str(out / "01-native-answers.png"), animations="disabled")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as answered:
                await question.locator(".ca-q__submit").click()
            intake_response = await answered.value
            assert intake_response.status == 202 and intake_response.request.post_data_json["answers"] == answers
            receipt.update(intake_answers=answers, uploaded_refs=len(post["refs"]))
            assert await _wait(lambda: quote_blocks(state["chat"]) or finished, timeout=55)
            assert not finished
            await card.wait_for(timeout=12000)
            [pending] = quote_blocks(state["chat"])
            [(steps, quote)] = observed
            [step], [line] = steps, quote.lines
            args = step["arguments"]
            assert step["tool"] == "generate_image" and step["text"] == STAGE_TITLES[0]
            assert all(args.get(k) == BOARD[k] for k in ("skill", "stage", "ratio", "count", "prompt")) and not args.get("refs")
            prompt_sha = sha256(args["prompt"].encode()).hexdigest()
            assert prompt_sha == PROMPT_SHA
            assert pending["price_state"] == "quote" and quote.ask and line.units == 1 and line.source == "quote"
            [supplier_quote] = fence.prices
            assert supplier_quote["amount_usd"] == str(quote.total) and quote.total == line.amount
            assert supplier_quote["parameters"] == PRICE_INPUT and not browser_jobs and not fence.blocked
            assert not await question.count() and await card.count() == 1
            receipt.update(native_quote=pending, quote_total_usd=quote.total, prompt_sha256=prompt_sha)
            await card.screenshot(path=str(out / "02-native-quote.png"), animations="disabled")
            async with page.expect_response(lambda r: r.request.method == "POST" and
                                            r.url.endswith(f"/{pending['ask_id']}/answer")) as cancelled:
                await card.get_by_test_id("chat-inline-confirm-cancel").click()
            response = await cancelled.value
            assert response.status == 202 and response.request.post_data_json["selected"] == ["cancel"]
            receipt["cancel"] = {"ask_id": pending["ask_id"], "http": response.status, "selected": ["cancel"]}
            assert await _wait(lambda: bool(finished), timeout=25)
            [terminal] = finished
            assert terminal["run"]["stop"]["code"] == "user_stop:quote_declined"
            assert not mock_ws["submits"] and not mock_ws["uploads"] and not browser_jobs and not fence.blocked
            assert not fallback_blocks and not await question.count() and await snapshot(page) == []
            assert len(price_attempts) == len(fence.prices) == 1 and (not mock_ws["quotes"]) == official
            delta = opening - await balance()
            assert delta == 0
            await page.screenshot(path=str(out / "03-native-cancelled.png"), animations="disabled",
                                  mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")
            receipt.update(verified=True, wallet_delta_usd=str(delta.normalize()), supplier_uploads=0,
                           supplier_submits=0, canvas_images=0, stage_two_quotes=0)
        finally:
            receipt.update(terminal=finished, prices=fence.prices, price_attempts=len(price_attempts),
                           supplier_blocked=fence.blocked, fallback_blocks=fallback_blocks, browser_jobs=browser_jobs)
            (out / "evidence.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
            await browser.close()
