"""Exercise the frozen two-image brief through the native UI and production WaveSpeed path."""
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
from test_e2e_comment_edit import app_url
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

from live_transport import LiveTransport
import replay as frozen

shared = frozen.shared
OUT = Path(os.environ["PACKAGING_QA_OUT"])
MODE = os.environ["PHOTO_SPLIT_LIVE_MODE"]
BUDGET = float(os.environ["PHOTO_SPLIT_QA_BUDGET_USD"])


@pytest.fixture
async def real_host(monkeypatch):
    from server import PromptServer

    async for url in app_url.__wrapped__(None, monkeypatch):
        monkeypatch.setattr(PromptServer.instance, "port", urlsplit(url).port)
        yield url


@asynccontextmanager
async def replay_planner(monkeypatch, script):
    app = web.Application()

    async def complete(request):
        body = await request.json()
        assert body["model"] == "deepseek-flash"
        return web.json_response(script.respond(body["messages"]))

    async def models(_request):
        return web.json_response({"data": [{"id": "deepseek-flash", "context_length": 65536}]})

    app.router.add_post("/chat/completions", complete)
    app.router.add_get("/models", models)
    server = TestServer(app)
    await server.start_server()
    request = aiohttp.ClientSession._request

    async def local_planner(session, method, url, *args, **kwargs):
        parsed = urlsplit(str(url))
        if parsed.hostname == "api.deepseek.com":
            assert (method.upper(), parsed.path) in {("POST", "/chat/completions"), ("GET", "/models")}
            url = server.make_url(parsed.path)
            kwargs["allow_redirects"] = False
        elif parsed.hostname == "llm.wavespeed.ai" and (method.upper(), parsed.path) == ("GET", "/v1/models"):
            url = server.make_url("/models")
            kwargs["allow_redirects"] = False
        return await request(session, method, url, *args, **kwargs)

    monkeypatch.setenv("DEEPSEEK_API_KEY", "loopback-photo-split-planner")
    monkeypatch.setattr(aiohttp.ClientSession, "_request", local_planner)
    try:
        yield
    finally:
        await server.close()


async def record_landing(page, script, audit, role):
    assert role in script.waited, script.delivery_errors
    [identifier] = script.waited[role]["shapes"]
    [item] = [shape for shape in await shared.canvas_images(page) if shape["id"] == identifier]
    result = await page.request.get(urljoin(page.url, item["src"]), max_redirects=0)
    assert result.ok
    raw = await result.body()
    with Image.open(BytesIO(raw)) as image:
        w, h = image.size
        image.load()
        assert image.format in {"PNG", "JPEG", "WEBP"}
        fmt = image.format.lower()
    measured = [w, h]
    assert measured == item["pixels"]
    ratio = (9 / 16) if role == "source" else (3 / 4)
    assert abs(w / h / ratio - 1) <= .01, measured
    asset = {"shape": identifier, "pixels": measured, "sha256": sha256(raw).hexdigest(),
             "bytes": len(raw), "filename": f"{role}-canvas.{fmt}"}
    assert audit.originals[role]["sha256"] == asset["sha256"]
    (OUT / asset["filename"]).write_bytes(raw)
    return asset


@pytest.mark.asyncio
async def test_native_photo_split_media(real_host, ws_forward, monkeypatch):
    assert MODE in {"quote", "live"}
    if MODE == "live":
        assert os.environ.get("PHOTO_SPLIT_MEDIA_AUTHORIZED") == "yes"
    actual_pin = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert actual_pin == [frozen.PIN[k] for k in ("head", "tree", "dist")]
    assert frozen.CASE["brief"] in (frozen.ARCHIVE / "notes.txt").read_text()
    assert frozen.COPY in (frozen.ARCHIVE / "turn2-notes.txt").read_text()
    script = frozen.PhotoSplit()
    audit = LiveTransport(monkeypatch, OUT, frozen.PROMPTS, budget_usd=BUDGET)
    terminal, quotes = [], []
    original_broadcast = shared.bot_turns.broadcast
    original_quote = LocalLlmProvider._quote_steps

    def capture(event, payload):
        if event == "turn_done":
            terminal.append(payload.copy())
        return original_broadcast(event, payload)

    async def capture_quote(self, steps, lang, **kwargs):
        quote = await original_quote(self, steps, lang, **kwargs)
        if quote is not None and len(quote.lines) == 1:
            line = quote.lines[0]
            args = json.loads(line.key[2])
            role = next((role for role, prompt in zip(frozen.ROLES, frozen.PROMPTS, strict=True)
                         if args.get("prompt") == prompt), None)
            if role is not None:
                quotes.append({"role": role, "price_usd": line.amount, "model": line.key[1],
                               "price_source": line.source, "units": line.units, "unpriced": line.unpriced})
        return quote

    monkeypatch.setattr(shared.bot_turns, "broadcast", capture)
    monkeypatch.setattr(LocalLlmProvider, "_quote_steps", capture_quote)
    shared.write_settings(**{"bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
                             "llm_mode": "official", "llm_provider": "deepseek", "agent-credits-usd": BUDGET,
                             "agent-budget-loop": True, "memory-enabled": False, "proactive-memory": False,
                             "proactive-skills": False, "proactive-review": False, "bot-max-steps": 35,
                             "agent-wall-time-min": 18})
    receipt = {"pin": frozen.PIN, "mode": MODE, "planner": "frozen_local", "confirmed": [],
               "skill": frozen.SKILL, "brief": script.brief, "canvas": {}, "quotes": quotes}
    async with replay_planner(monkeypatch, script), async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=os.environ["PHOTO_SPLIT_CHROMIUM"])
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        chat = None
        try:
            receipt["balance_before"] = await wavespeed.fetch_balance(os.environ["WAVESPEED_API_KEY"])
            await page.goto(real_host)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{frozen.SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            composer = page.locator(".ca-composer__input")
            await composer.fill(script.brief)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            send = await sent.value
            assert send.ok and send.request.post_data_json["text"] == script.brief and not send.request.post_data_json["refs"]
            chat = urlsplit(send.url).path.split("/")[-2]
            receipt["intake"] = await frozen.answer_intake(page, {"quotes": [], "submits": audit.submits,
                                                                 "uploads": audit.uploads}, True)

            seen_quotes = set()
            for role in frozen.ROLES:
                def next_quote():
                    return [block for block in shared.pending_quote(chat) if block["ask_id"] not in seen_quotes]

                assert await shared._wait(lambda: next_quote() or terminal, timeout=45 if MODE == "quote" else 330)
                [block] = next_quote()
                seen_quotes.add(block["ask_id"])
                [line] = block["lines"]
                assert line["source"] == "quote" and frozen.LABELS[frozen.ROLES.index(role)] in line["text"]
                quote = [row for row in quotes if row["role"] == role][-1]
                assert quote["price_source"] == "quote" and quote["units"] == 1 and not quote["unpriced"]
                assert quote["price_usd"] > 0
                expected_ratio = frozen.CASE["assets"][role]["ratio"]
                models = {row["model"] for row in audit.price_rows
                          if row["ratio"] == expected_ratio and row["resolution"] == "2k"
                          and row["refs"] == frozen.ROLES.index(role) and row["http"] == 200
                          and row["price_usd"] == quote["price_usd"]
                          and (not quote["model"] or quote["model"] == row["model"])}
                assert len(models) == 1, models
                quote["model"] = models.pop()
                card = page.get_by_test_id("chat-inline-planquote")
                await card.wait_for(state="visible", timeout=10000)
                await card.screenshot(path=str(OUT / f"{role}-quote.png"))
                if MODE == "quote":
                    assert role == "source" and not audit.submits and not audit.uploads
                    receipt["passed"] = True
                    return
                source_hash = None
                if role == "poster":
                    source = await record_landing(page, script, audit, "source")
                    receipt["canvas"]["source"] = source
                    [reference] = script.requests["poster"]["refs"]
                    assert reference == source["shape"] and script.requests["poster"]["ref_modes"] == ["content"]
                    assert not audit.uploads
                    source_hash = source["sha256"]
                    await page.screenshot(path=str(OUT / "source-and-poster-quote.png"))
                else:
                    assert not audit.submits and not audit.uploads
                ask = block["ask_id"]

                def start_confirmed():
                    return any(item.get("ask_id") == ask and item.get("status") == "answered"
                               for item in shared.block_list(chat))

                audit.authorize(role, quote, source_sha256=source_hash, start_confirmed=start_confirmed)
                confirmation = await shared.confirm(page, card, ask)
                receipt["confirmed"].append({"role": role, "ask_id": ask, "http": confirmation["status"]})
                shared.save("progress.json", receipt)
            assert await shared._wait(lambda: terminal, timeout=330)
            [ended] = terminal
            receipt["terminal"] = {"status": ended.get("status"), "self_check": ended.get("self_check")}
            assert ended["status"] == "done" and not script.delivery_errors, script.delivery_errors
            receipt["canvas"]["poster"] = await record_landing(page, script, audit, "poster")
            shape_ids = [shape["shape"] for shape in receipt["canvas"].values()]
            receipt["rendered_canvas"] = await frozen.visible_delivery(page, shape_ids)
            assert len(audit.submits) == 2 and len(audit.uploads) == 1
            receipt["usage"] = []
            for sent in audit.submits:
                task = sent["task_id"]
                run = gen_ledger.run(task)
                [event] = providers.ensure_run_store().list_usage_events(run_id=f"ws:{task}")
                assert run["status"] == "completed" and run["generation_succeeded"]
                assert event["amount_usd"] == run["quoted_usd"]
                receipt["usage"].append({"task": task, "model": run["model"], "amount_usd": event["amount_usd"]})
            receipt["balance_after"] = await wavespeed.fetch_balance(os.environ["WAVESPEED_API_KEY"])
            receipt["balance_delta_usd"] = round(receipt["balance_before"] - receipt["balance_after"], 8)
            receipt["usage_matches_balance_delta"] = abs(receipt["balance_delta_usd"] -
                                                            sum(row["amount_usd"] for row in receipt["usage"])) < 1e-5
            await page.screenshot(path=str(OUT / "comfyart-canvas.png"))
            receipt["passed"] = True
        finally:
            if not receipt.get("passed"):
                with suppress(Exception):
                    await page.screenshot(path=str(OUT / "diagnostic.png"), timeout=4000)
            receipt.update(submits=audit.submits, uploads=audit.uploads, originals=audit.originals,
                           price_rows=audit.price_rows, events=audit.events, delivery_errors=script.delivery_errors)
            shared.save("receipt.json", receipt)
            if chat and chat in shared.bot_turns.ACTIVE_TURNS:
                with suppress(Exception):
                    await page.request.post(urljoin(real_host, f"/api/comfyart/bot/chats/{chat}/stop"), timeout=4000)
            await browser.close()
