"""Official text-only DeepSeek for the actual SONA browser entry, never image media."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
from urllib.parse import urlsplit

import aiohttp
import pytest
from playwright.async_api import async_playwright

from ComfyArt.api import wavespeed
from ComfyArt.bot.local_llm import LocalLlmProvider
import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward  # noqa: F401

OUT = Path(os.environ["SONA_OUT"])
PINS = json.loads(Path(os.environ["SONA_PINS"]).read_bytes())
BRIEF = json.loads(Path(os.environ["SONA_FROZEN"]).read_bytes())["brief"]
TOTAL_LIMIT = 5
PREVIOUS_PATH = os.environ.get("SONA_PREVIOUS_PLANNER_RECEIPT")
PREVIOUS = json.loads(Path(PREVIOUS_PATH).read_bytes()) if PREVIOUS_PATH else {}
USED = PREVIOUS.get("planner_calls", 0)
assert type(USED) is int and 0 <= USED < TOTAL_LIMIT
if PREVIOUS:
    assert PREVIOUS["pins"] == PINS and PREVIOUS["brief"] == BRIEF and PREVIOUS["verified_no_image_media"]
    assert not PREVIOUS.get("native_quote")
LIMIT = TOTAL_LIMIT - USED
MAX_OUTPUT = 3072
MODEL = "deepseek-flash"
MODELS = ("/models", "/v1/models")
CHAT = ("/chat/completions", "/v1/chat/completions")
DEEPSEEK = "api.deepseek.com"
MEDIA = {"image_url", "input_image", "audio_url", "input_audio", "file", "input_file"}
USAGE = ("prompt_tokens", "completion_tokens", "total_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens")


def auth_key():
    path = Path(os.environ["SONA_PLANNER_AUTH"])
    stat = path.stat()
    assert stat.st_uid == os.getuid() and stat.st_mode & 0o077 == 0
    for line in path.read_text().splitlines():
        key, matched, value = line.strip().removeprefix("export ").partition("=")
        if matched and key.strip() == "DEEPSEEK_API_KEY":
            [secret] = shlex.split(value, comments=True)
            assert secret
            return secret
    raise ValueError("Official DeepSeek key is unavailable in the protected store")


def text_only(value):
    if isinstance(value, dict):
        return value.get("type") not in MEDIA and all(text_only(item) for item in value.values())
    if isinstance(value, list):
        return all(text_only(item) for item in value)
    return not isinstance(value, str) or not re.search(r"data:(?:image|audio|video|application)/", value, re.I)


class PlannerFence:
    def __init__(self, out, supplier_base, secret):
        self.out, self.secret = out, secret
        self.mock = urlsplit(supplier_base)
        assert self.mock.hostname == "127.0.0.1"
        self.requests, self.results, self.blocked = [], [], []
        self.posts, self.closed = 0, False

    def record(self, kind, **data):
        with (self.out / "network-ledger.jsonl").open("a") as stream:
            stream.write(json.dumps({"kind": kind, **data}, ensure_ascii=False) + "\n")

    async def route(self, forward, session, method, url, *args, **kwargs):
        dest = urlsplit(str(url))
        verb, path = method.upper(), dest.path
        kwargs["allow_redirects"] = False
        if dest.hostname in ("127.0.0.1", "localhost", "::1"):
            if dest.netloc == self.mock.netloc:
                price = (verb, path) == ("POST", "/api/v3/model/price")
                metadata = verb == "GET" and path in ("/api/v3/models", "/api/v3/balance")
                if not (price or metadata):
                    self.blocked.append({"method": verb, "path": path, "target": "loopback_image_provider"})
                    raise RuntimeError("Media requests are disabled for planner audit")
            return await forward(session, method, url, *args, **kwargs)
        if (dest.scheme, dest.netloc) != ("https", DEEPSEEK) or dest.query or dest.fragment or dest.username:
            self.blocked.append({"method": verb, "target": "unapproved_external_destination"})
            raise RuntimeError("Only official DeepSeek planning is enabled")
        if verb == "POST" and path in CHAT:
            if self.closed or self.posts >= LIMIT:
                self.blocked.append({"method": verb, "path": path, "target": "planner_limit_or_done"})
                raise RuntimeError("The scoped planner allowance is finished")
            body = kwargs.get("json")
            assert isinstance(body, dict) and body.get("model") == MODEL
            assert isinstance(body.get("messages"), list) and text_only(body["messages"])
            assert not body.get("stream") and len(json.dumps(body, ensure_ascii=False).encode()) <= 200_000
            if not self.posts:
                assert BRIEF in json.dumps(body["messages"], ensure_ascii=False)
            body = dict(body)
            native_cap = body.get("max_tokens")
            body["max_tokens"] = min(native_cap, MAX_OUTPUT) if isinstance(native_cap, int) and native_cap > 0 else MAX_OUTPUT
            kwargs["json"] = body
            self.posts += 1
            request = {"ordinal": self.posts, "model": MODEL, "path": path, "max_tokens": body["max_tokens"],
                       "payload_sha256": sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()}
            self.requests.append(request)
            self.record("deepseek_completion_request", **request)
        elif verb == "GET" and path in MODELS:
            assert kwargs.get("data") is None and kwargs.get("json") is None
            request = {"path": path}
            self.record("deepseek_model_list", **request)
        else:
            self.blocked.append({"method": verb, "path": path, "target": "unapproved_planner_endpoint"})
            raise RuntimeError("Unexpected planner endpoint")
        kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": f"Bearer {self.secret}"}
        kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
        response = await forward(session, method, url, *args, **kwargs)
        result = {"path": path, "status": response.status}
        if verb == "POST":
            result["ordinal"] = request["ordinal"]
            if response.ok:
                data = await response.json(content_type=None)
                usage = data.get("usage") or {}
                result["usage"] = {name: usage[name] for name in USAGE if type(usage.get(name)) is int}
                choices = data.get("choices") or []
                result["finish"] = [choice.get("finish_reason") for choice in choices]
                result["tool_calls"] = [
                    {"name": call["function"]["name"], "arguments": call["function"]["arguments"]}
                    for choice in choices for call in choice.get("message", {}).get("tool_calls") or []
                ]
        self.results.append(result)
        self.record("deepseek_response", **{key: value for key, value in result.items() if key != "tool_calls"})
        return response

    def install(self, monkeypatch):
        sender = aiohttp.ClientSession._request

        async def request(session, method, url, *args, **kwargs):
            return await self.route(sender, session, method, url, *args, **kwargs)

        monkeypatch.setattr(aiohttp.ClientSession, "_request", request)


@pytest.mark.asyncio
async def test_fence_limits_paid_planning_and_refuses_image_wire(tmp_path):
    class Response:
        ok, status = True, 200

        async def json(self, **kwargs):
            return {"choices": [], "usage": {"total_tokens": 1}}

    async def fake(*args, **kwargs):
        return Response()

    fence = PlannerFence(tmp_path, "http://127.0.0.1:12345", "dry-example")
    body = {"model": MODEL, "messages": [{"role": "user", "content": BRIEF}]}
    base = "https://" + DEEPSEEK
    bad = {**body, "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}}]}]}
    with pytest.raises(AssertionError):
        await fence.route(fake, None, "POST", base + CHAT[0], json=bad)
    for _ in range(LIMIT):
        await fence.route(fake, None, "POST", base + CHAT[0], json=body)
    with pytest.raises(RuntimeError, match="allowance"):
        await fence.route(fake, None, "POST", base + CHAT[0], json=body)
    with pytest.raises(RuntimeError, match="Media"):
        await fence.route(fake, None, "POST", "http://127.0.0.1:12345/api/v3/media/upload/binary")
    with pytest.raises(RuntimeError, match="Only official"):
        await fence.route(fake, None, "POST", "https://api.wavespeed.ai/api/v3/model/price", json={})
    assert fence.posts == LIMIT and len(fence.results) == LIMIT


def select_frozen(questions):
    """Map actual rendered choices to the frozen meanings, never hardcode answer indices."""
    patterns = {
        "scope": re.compile(r"(?:分区|分模块|模块化).*(?:三|3)|(?:三|3).*(?:分区|模块)|分区.*(?:独立|分开)|(?:独立|单独).*分区", re.I),
        "copy": re.compile(r"中英|双语|Chinese and English|bilingual", re.I),
        "comparison": re.compile(r"上一代|上代|第[一1]代|前代|初代", re.I),
    }
    selected = []
    used = set()
    for block, labels in enumerate(questions["labels"]):
        descriptions = questions["descs"][block]
        options = [f"{label} {descriptions[index] if index < len(descriptions) else ''}"
                   for index, label in enumerate(labels)]
        matches = [(key, index) for key, pattern in patterns.items()
                   for index, option in enumerate(options) if pattern.search(option)]
        if len(matches) != 1 or matches[0][0] in used:
            return None
        key, index = matches[0]
        used.add(key)
        selected.append({"question": questions["prompts"][block], "block": block, "index": index, "meaning": key,
                         "label": labels[index]})
    return selected if used == set(patterns) else None


async def test_real_sona_planner(local_app, mock_ws, ws_forward, monkeypatch):
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins == [PINS[key] for key in ("head", "tree", "dist")]
    shared._add_flare_models(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-uses-scoped-deepseek-proxy")
    shared.write_settings(**{
        "bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
        "llm_mode": "official", "llm_provider": "deepseek", "llm_model": MODEL,
        "agent-credits-usd": 2.0, "bot-max-steps": 20, "agent-wall-time-min": 5, "agent-budget-loop": True,
        "memory-enabled": False, "proactive-memory": False, "proactive-skills": False, "proactive-review": False,
    })
    fence = PlannerFence(OUT, wavespeed._base(), auth_key())
    fence.install(monkeypatch)
    captured_quotes, terminal, browser_media = [], [], []
    receipt = {"pins": PINS, "model": MODEL, "case": "original no-reference SONA brief", "brief": BRIEF,
               "planner_request_limit": LIMIT, "previous_planner_calls": USED,
               "per_request_max_output_tokens": MAX_OUTPUT,
               "image_provider": "loopback quote only"}
    chat_id = None
    quote_method, broadcast = LocalLlmProvider._quote_steps, shared.bot_turns.broadcast

    async def observe_quote(provider, steps, *args, **kwargs):
        quote = await quote_method(provider, steps, *args, **kwargs)
        if quote is not None:
            captured_quotes.append((steps, quote))
        return quote

    def observe_done(event, payload):
        if event == "turn_done" and payload.get("chat_id") == chat_id:
            terminal.append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(LocalLlmProvider, "_quote_steps", observe_quote)
    monkeypatch.setattr(shared.bot_turns, "broadcast", observe_done)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))

        async def block_run(route):
            browser_media.append(urlsplit(route.request.url).path)
            await route.abort()

        await context.route(re.compile(r"/(?:wavespeed/run|upload/image)(?:\?|$)"), block_run)
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator('[data-testid="skills-wall-card"][data-skill="product-website"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            response = await sent.value
            chat_id = urlsplit(response.url).path.split("/")[-2]
            assert response.status == 200 and not response.request.post_data_json.get("refs")
            dock = page.locator('[data-testid="question-dock"] .ca-q')
            card = page.get_by_test_id("chat-inline-planquote")
            deadline = asyncio.get_running_loop().time() + 145
            first_answer = False
            while asyncio.get_running_loop().time() < deadline:
                if await card.is_visible():
                    fence.closed = True
                    [pending] = shared.pending_quote(chat_id)
                    receipt["native_quote"] = pending
                    assert len(captured_quotes) == 1
                    steps, priced = captured_quotes[0]
                    receipt["prepared_quote_steps"] = [
                        {"tool": row["tool"], "title": row["text"], "model": row["arguments"].get("model"),
                         "stage": row["arguments"].get("stage"), "ratio": row["arguments"].get("ratio"),
                         "refs": row["arguments"].get("refs") or [], "count": row["arguments"].get("count"),
                         "prompt": row["arguments"].get("prompt"), "price_source": line.source, "units": line.units}
                        for row, line in zip(steps, priced.lines, strict=True)
                    ]
                    await card.screenshot(path=str(OUT / "02-native-quote.png"))
                    async with page.expect_response(lambda r: r.request.method == "POST" and
                                                    r.url.endswith(f"/{pending['ask_id']}/answer")) as cancelled:
                        await card.get_by_test_id("chat-inline-confirm-cancel").click()
                    reply = await cancelled.value
                    assert reply.status == 202 and reply.request.post_data_json["selected"] == ["cancel"]
                    assert await shared._wait(lambda: bool(terminal), timeout=12)
                    receipt["outcome"] = "native_quote_cancelled"
                    break
                if await dock.is_visible():
                    profile = await shared.read_page(dock)
                    if first_answer and all(profile[key] == receipt["first_card"][key] for key in ("prompts", "labels")):
                        await asyncio.sleep(0.25)
                        continue
                    if first_answer:
                        fence.closed = True
                        receipt["subsequent_card"] = profile
                        receipt["outcome"] = "second_clarification_card"
                        await dock.screenshot(path=str(OUT / "03-stop-question.png"))
                        break
                    receipt["first_card"] = profile
                    await dock.screenshot(path=str(OUT / "01-intake.png"))
                    selections = select_frozen(profile)
                    if selections is None or any(profile["selected"]):
                        fence.closed = True
                        receipt["outcome"] = "question_options_do_not_map_to_frozen_answers"
                        break
                    receipt["semantic_selections"] = selections
                    for selection in selections:
                        await shared.select_on_block(dock, selection["block"], selection["index"])
                    body = dock.get_by_test_id("question-body")
                    if await body.count():
                        await body.evaluate("el => { el.scrollTop = el.scrollHeight }")
                    button = dock.locator(".ca-q__submit")
                    for _ in range(4):
                        if "提交" in (await button.text_content() or ""):
                            break
                        assert "下一步" in (await button.text_content() or "") and await button.is_enabled()
                        await button.click()
                        if await body.count():
                            await body.evaluate("el => { el.scrollTop = el.scrollHeight }")
                        await asyncio.sleep(0.2)
                    assert "提交" in (await button.text_content() or "")
                    async with page.expect_response(lambda r: r.request.method == "POST" and
                                                    r.url.endswith("/answer")) as answered:
                        await button.click()
                    answer = await answered.value
                    assert answer.status == 202
                    receipt["answer_wire"] = answer.request.post_data_json
                    first_answer = True
                if terminal:
                    receipt["outcome"] = "terminal_before_native_quote"
                    break
                await asyncio.sleep(0.2)
            else:
                receipt["outcome"] = "deadline_without_native_quote"
            fence.closed = True
            assert fence.posts <= LIMIT
            assert not mock_ws["submits"] and not mock_ws["uploads"] and not browser_media
            receipt["verified_no_image_media"] = True
        finally:
            fence.closed = True
            receipt.update(planner_calls=fence.posts, aggregate_planner_calls=USED + fence.posts,
                           planner_requests=fence.requests, planner_results=fence.results,
                           blocked=fence.blocked, terminal=terminal, browser_media_attempts=browser_media,
                           image_price_preview=mock_ws["quotes"], supplier_submits=len(mock_ws["submits"]),
                           supplier_uploads=len(mock_ws["uploads"]))
            if "outcome" not in receipt:
                receipt["outcome"] = "fixture_stopped"
            await page.screenshot(path=str(OUT / "03-audit-stop.png"), mask=[page.get_by_test_id("ws-balance")])
            shared.save("evidence.json", receipt)
            await browser.close()
