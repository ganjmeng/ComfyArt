"""#1099 frozen creator identity workflow through real shared HTTP/MCP and Chromium."""
import asyncio
from decimal import Decimal
import io
import json
import os
import re
import subprocess
import time
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest
import aiohttp
from aiohttp import web
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright

import test_e2e_comment_edit as host
import case_fixture
from case_fixture import (
    ALT_LABEL, ANSWERS, ARCHIVE, BOARD_ARGS, BRIEF, COVER_LABEL, COVER_PIXELS, INTAKES, LABELS,
    RATIO_SUFFIX, REQUOTE_RESULT, RESULT, SKILL, STAGES, STALE_RESULT, scripted,
)
from ComfyArt.api import bot_asks, bot_turns, chat_store, paid_guard, providers, wavespeed
from quote_transport import BALANCE, ORIGIN, PRICE, QuoteFence
from three_board_transport import ThreeBoardFence
from released_three_board_transport import ReleasedThreeBoardFence
from creator_prompt_overlay import load_corrected_plan
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.run_budget import resolve_policy
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from server import PromptServer

BOARD_PIXELS = (2048, 1152)
MODEL = "openai/gpt-image-2.6-flare/text-to-image"
TIER = {"aspect_ratio": "16:9", "resolution": "2k"}


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(wavespeed._base() + BALANCE) as response:
            response.raise_for_status()
            return Decimal(str((await response.json())["data"]["balance"]))


def quote_fence(monkeypatch, out, head, official):
    if official:
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
    original = aiohttp.ClientSession._request

    async def local_only(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        assert address.scheme == "http" and address.hostname == "127.0.0.1"
        kwargs["allow_redirects"] = False
        return await original(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", local_only)
    fence = QuoteFence(out, wavespeed._base(), official=official, model=MODEL, ratio="16:9", refs=False)
    fence.install(monkeypatch)
    fenced = aiohttp.ClientSession._request
    attempts = []

    async def exact_price(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if method.upper() == "POST" and (address.scheme, address.netloc, address.path) == (
            fence.origin.scheme, fence.origin.netloc, PRICE
        ):
            assert not address.query and not address.fragment and not attempts
            assert kwargs.get("json") == {"model_id": MODEL, "input": TIER}
            if official:
                Path(__file__).with_name(f"official-price-dispatched.{head}").touch(mode=0o600, exist_ok=False)
            attempts.append("price")
        return await fenced(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", exact_price)
    return fence, attempts
PROTECTED_PROMPT = '请选择要采用的方向'

PAID_ENDPOINT = re.compile(r"/(?:bot/(?:chats/[^/]+/)?send|bot/runs/[^/]+/continue|asks/[^/]+/answer|wavespeed/run|mcp_command_result)$")
FIXTURE_PRICES = {
    "openai/gpt-image-2.6-flare/text-to-image": 0.04,
    "openai/gpt-image-2.6-flare/edit": 0.07,
    "openai/gpt-image-2.6-sunburst/edit": 0.07,
    "google/nano-banana-pro/text-to-image": 0.04,
    "google/nano-banana-pro/edit": 0.07,
}


def output_image(size, index, label):
    image = Image.new("RGB", size, (242, 242, 235))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=75)
    color = [(39, 93, 118), (68, 55, 72), (110, 93, 61), (58, 74, 64), (81, 64, 99), (65, 65, 75)][index]
    draw.rectangle((65, 70, size[0] - 65, size[1] - 65), fill=color)
    draw.text((size[0] // 2, size[1] // 2), label, font=font, fill="white", anchor="mm")
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()

@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    base_handle = web.Application._handle
    sizes = [BOARD_PIXELS] * 3 + [COVER_PIXELS]
    labels = ['MOCK BOARD A', 'MOCK BOARD B', 'MOCK BOARD C', 'MOCK COVER']
    assets = [output_image(size, i, label) for i, (size, label) in enumerate(zip(sizes, labels, strict=True))]
    asset_sha256 = [sha256(asset).hexdigest() for asset in assets]
    uploads, wire, supplier = {}, [], {}
    partial = os.environ.get('YEBAI_MODE') == 'partial-price-drift'
    drift = []
    delay_s = 105 if os.environ.get('YEBAI_MODE') == 'frozen-delayed' else 0
    delayed = {"target_seconds": delay_s, "first_poll": None, "finished": {}, "processing_polls": 0}
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({name: host.FIXTURE[name] for name in FIXTURE_PRICES})
    monkeypatch.setattr(host, "MODELS", list(models.values()))

    async def handle(app, request):
        path, method = request.path, request.method
        if path == BALANCE and method == "GET":
            return web.json_response({"code": 200, "data": {"balance": 10}})
        if path == "/api/v3/media/upload/binary" and method == "POST":
            async for part in await request.multipart():
                if part.name == "file":
                    data = bytes(await part.read())
                    uri = str(request.url.with_path(f"/cdn/fixture-upload-{len(uploads) + 1}.png").with_query(None))
                    uploads[uri] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
                    wire.append({"event": "upload", "url": uri, **uploads[uri]})
                    return web.json_response({"code": 200, "data": {"download_url": uri}})
            raise web.HTTPBadRequest(text="expected upload")
        if path.startswith("/api/v3/predictions/") and path.endswith("/result"):
            task = path.split("/")[-2]
            if delay_s:
                now = time.monotonic()
                if delayed["first_poll"] is None:
                    delayed["first_poll"] = now
                if now - delayed["first_poll"] < delay_s:
                    delayed["processing_polls"] += 1
                    return web.json_response({"code": 200, "data": {"id": task, "status": "processing"}})
                delayed["finished"].setdefault(task, now)
            index = int(task.removeprefix("task")) - 1
            if partial:
                model, args = supplier['submits'][index]
                assert model.endswith('/text-to-image')
                [index] = [position for position, label in enumerate(LABELS) if label in args['prompt']]
            assert 0 <= index < len(assets), task
            url = str(request.url.with_path(f"/cdn/mock-yebai-{index}.png").with_query(None))
            wire.append({"event": "result", "task": task, "sha256": asset_sha256[index]})
            return web.json_response({"code": 200, "data": {"id": task, "status": "completed", "outputs": [url]}})
        if path.startswith("/cdn/mock-yebai-"):
            index = int(Path(path).stem.removeprefix("mock-yebai-"))
            return web.Response(body=assets[index], content_type="image/png")
        if method == "POST" and path.startswith("/api/v3/"):
            pricing = path.endswith("/model/price")
            body = await request.json()
            wire.append({"event": "quote" if pricing else "submit", "path": path, "body": body})
            if partial and pricing and not drift and len(supplier['submits']) == 1:
                model = body['model_id']
                assert model.endswith('/text-to-image') and body['input']['aspect_ratio'] == '16:9'
                drift.append({'price': 0.06, 'posts': len(supplier['submits']), 'input': body})
                supplier['quotes'].append(body)
                return web.json_response({'code': 200, 'data': {'model_id': model, 'price': 0.06,
                                                               'unit_price': 0.06, 'currency': 'USD'}})
        return await base_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", handle)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update(FIXTURE_PRICES)
        state.update(uploads=uploads, wire=wire, fixture_sha256=asset_sha256, simulated_price_drift=drift, delayed=delayed)
        supplier = state
        yield state


async def snapshot(page):
    return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
      const a = window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id, asset:a?.id, pixels:[a?.props.w,a?.props.h], src:a?.props.src};
    })""")


async def render_canvas(page, shapes):
    await page.evaluate("() => { const e=window.__caEditor; e.selectNone(); e.zoomToFit({animation:{duration:0}}); }")
    await page.wait_for_function("""ids => ids.every(id => {
      const image=document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`);
      return image?.complete && image.naturalWidth>0 && image.getBoundingClientRect().width>40;
    })""", arg=[item["shape"] for item in shapes], timeout=12000)
    return await page.evaluate("""async ids => {
      const imgs=ids.map(id=>document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`));
      await Promise.all(imgs.map(img=>img.decode()));
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      return imgs.map(img=>({src:img.currentSrc,pixels:[img.naturalWidth,img.naturalHeight],bounds:img.getBoundingClientRect().toJSON()}));
    }""", [item["shape"] for item in shapes])


async def test_yebai_generated_choice(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ['YEBAI_ARTIFACTS'])
    mode = os.environ['YEBAI_MODE']
    partial = mode == 'partial-price-drift'
    board_approvals = 2 if partial else 1
    assert mode == "frozen"
    quote_only = mode.startswith("quote-")
    official = mode == "quote-official"
    release_mode = os.environ.get("YEBAI_RELEASE_MODE", "none")
    assert release_mode in {"none", "synthetic", "live"}
    live = release_mode == "live"
    released = release_mode != "none"
    user_text = BRIEF
    provider, state = local_agent
    fixture = Path(__file__).resolve().parents[1]
    plan_sha, corrected_args, prompt_hashes = load_corrected_plan(
        fixture / "creator-corrected-plan.json", model=MODEL, tier=TIER, labels=LABELS, original=BOARD_ARGS,
    )
    corrected_args = [{**args, "model": MODEL} for args in corrected_args]
    monkeypatch.setattr(case_fixture, "BOARD_ARGS", corrected_args)
    state['respond'] = scripted(state, mode=mode)
    if mode in {'continue-B', 'continue-stale'}:
        monkeypatch.setattr(provider, '_run_policy', lambda: resolve_policy(
            user={'hard_cap_steps': 12 if state.get('resumed') else 9}, env={}))
    store = SqliteRunStore()
    renewals = []
    renew_lease = store.renew_lease

    def track_lease(run_id, lease_owner, ttl_s):
        renewed = renew_lease(run_id, lease_owner, ttl_s)
        renewals.append({"at": time.monotonic(), "ttl_seconds": ttl_s,
                         "renewed": renewed, "run_id": run_id})
        return renewed

    monkeypatch.setattr(store, "renew_lease", track_lease)
    monkeypatch.setattr(provider, '_run_store', lambda: store)
    monkeypatch.setattr(providers, 'ensure_run_store', lambda: store)
    real_price = LocalLlmProvider._price_one.__get__(provider)
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, 'port', origin.port)
    real_request = LocalLlmProvider._request_json.__get__(provider)
    model_request = provider._request_json
    real_mcp = LocalLlmProvider._mcp_call_tool.__get__(provider)
    real_confirm = provider._confirm_plan
    real_route = provider._quote_route
    real_broadcast = bot_turns.broadcast
    real_send_ws = PromptServer.instance.send_sync
    traffic, rpc_wire, calls, finished, confirms, starts = [], [], [], [], [], []
    routes, ws_commands, other_commands, price_calls = [], [], [], []
    allow_followup = asyncio.Event()
    evidence = {
        'frozen_lovart_sha': ARCHIVE, 'mode': mode, 'external_cost_usd': 0,
        'fixture': 'scripted LLM, loopback pricing/MCP and synthetic labeled output images',
        'pins': subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines(),
        'requested_count': paid_guard.requested_count(user_text),
        'corrected_plan_sha256': plan_sha,
        'prompt_sha256': prompt_hashes,
        'controlled_tool_model': MODEL,
    }

    pins = dict(zip(("head", "tree", "dist"), evidence["pins"], strict=True))
    assert pins == json.loads(Path(__file__).with_name("pin.json").read_text())
    assert [sha256(args["prompt"].encode()).hexdigest() for args in corrected_args] == prompt_hashes
    observed_quotes, browser_job_blocks = [], []
    actual_quote = provider._quote_steps

    async def capture_quote(steps, *args, **kwargs):
        price = await actual_quote(steps, *args, **kwargs)
        if price is not None:
            observed_quotes.append((steps, price))
        return price

    monkeypatch.setattr(provider, "_quote_steps", capture_quote)
    lock = json.loads((fixture / "frozen-native-plan.json").read_text())
    assert lock["pins"] == pins and lock["variant_sha256"] == plan_sha
    assert [row["prompt_sha256"] for row in lock["rows"]] == prompt_hashes

    def native_blocks():
        return [block for message in chat_store.list_messages(state["chat"]) for block in message["blocks"]]

    if released:
        if live:
            monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
        released_fence = ReleasedThreeBoardFence(
            out, frozen=lock, native_blocks=native_blocks, supplier_origin=wavespeed._base(),
            attempt_dir=os.environ["YEBAI_ATTEMPT_DIR"], official_receipt=os.environ["YEBAI_OFFICIAL_QUOTE"],
            official_sha256=os.environ["YEBAI_OFFICIAL_QUOTE_SHA256"], live=live,
        )
        transport = released_fence
        if not live:
            mock_ws["price"][MODEL] = float(transport.unit_usd)
    else:
        transport = ThreeBoardFence(out, pins=pins, rows=lock["rows"], expected_model=lock["model"],
                                    expected_inputs=lock["tier"], native_blocks=native_blocks,
                                    supplier_origin=wavespeed._base(), expected_unit_usd=mock_ws["price"][MODEL])
    transport.install(monkeypatch, wavespeed)
    evidence["fixture"] = ("Real WaveSpeed; frozen local planner; exact native stage one" if live
                           else "Loopback-only WaveSpeed; frozen local planner; exact native stage one")
    evidence["external_cost_usd"] = None if live else 0
    if quote_only:
        fence, price_attempts = quote_fence(monkeypatch, out, pins["head"], official)
        opening = await balance()
        evidence["fixture"] = "Scripted planner, native Chromium and MCP, strict provider quote-and-cancel"
        evidence["official_price"] = official

    async def audit_request(session, method, url, **kwargs):
        target = urlsplit(url)
        if target.path != '/comfyart/mcp':
            response = await model_request(session, method, url, **kwargs)
            if target.path.endswith('/chat/completions') and state.get('hold_followup_response'):
                await asyncio.wait_for(allow_followup.wait(), timeout=24)
                state.pop('hold_followup_response')
            return response
        assert target.hostname == '127.0.0.1' and target.port == origin.port
        result = await real_request(session, method, url, **kwargs)
        req = kwargs['json_body']
        rpc_wire.append({'method': req['method'], 'tool': req.get('params', {}).get('name'),
                         'is_error': (result.get('result') or {}).get('isError'), 'rpc_error': result.get('error')})
        return result

    async def trace_mcp(session, endpoint, name, args):
        guard = paid_guard.TURNS.get(state['chat'])
        before = {'cap': guard.cap, 'user_count': guard.user_count,
                  'active_item': guard.plan_item, 'used': dict(guard.used)} if guard else None
        text, images = await real_mcp(session, endpoint, name, args)
        calls.append({'name': name, 'args': args, 'result': text, 'guard_before': before, 'posts': transport.counts()[1]})
        return text, images

    async def trace_confirm(spec, turn, handle, **kwargs):
        guard = paid_guard.TURNS.get(turn.chat_id)
        row = {'spec': spec.copy(), 'posts_at_open': transport.counts()[1],
               'active_item': guard.plan_item if guard else None}
        confirms.append(row)
        decision = await real_confirm(spec, turn, handle, **kwargs)
        row.update(result=decision, confirmation_id=spec.get('confirmation_id'))
        return decision

    def trace_finish(event, payload):
        if event == 'turn_done':
            finished.append(dict(payload))
        return real_broadcast(event, payload)

    def trace_route(name, args, position=0):
        route = real_route(name, args, position)
        routes.append({'name': name, 'args': args, 'route': route})
        return route

    def trace_ws(event, payload, sid=None):
        if event == 'comfyart-mcp-command':
            commands = ws_commands if payload.get('action') == 'generate_image' else other_commands
            commands.append(payload)
        return real_send_ws(event, payload, sid)

    async def trace_price(model, args):
        price_calls.append({'model': model, 'args': args})
        return await real_price(model, args)

    def measurable_effects():
        price_count, attempts, uploads = transport.counts()
        return {'routes': len(routes), 'price_calls': len(price_calls), 'supplier_prices': price_count,
                'confirmation_cards': len(confirms), 'uploads': uploads,
                'supplier_submits': attempts, 'generation_commands': len(ws_commands)}

    monkeypatch.setattr(provider, '_price_one', trace_price)
    monkeypatch.setattr(provider, '_request_json', audit_request)
    monkeypatch.setattr(provider, '_mcp_headers', AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider, '_mcp_call_tool', trace_mcp)
    monkeypatch.setattr(provider, '_confirm_plan', trace_confirm)
    monkeypatch.setattr(provider, '_quote_route', trace_route)
    monkeypatch.setattr(bot_turns, 'broadcast', trace_finish)
    monkeypatch.setattr(PromptServer.instance, 'send_sync', trace_ws)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN',
                                            service_workers="block")

        async def browser_boundary(route):
            request = route.request
            target = urlsplit(request.url)
            if quote_only and request.method == "POST" and target.path.endswith("/wavespeed/run"):
                browser_job_blocks.append("wavespeed/run")
                await route.abort()
            elif target.scheme in {"http", "https"} and target.hostname not in {"127.0.0.1", "localhost"}:
                await route.abort()
            else:
                await route.continue_()

        await context.route("**/*", browser_boundary)
        await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def observe(response):
            path = urlsplit(response.url).path
            if response.request.method == 'POST' and PAID_ENDPOINT.search(path):
                traffic.append({'path': path, 'status': response.status, 'body': response.request.post_data_json})

        page.on('response', observe)
        question = page.locator('[data-testid="question-dock"] .ca-q')
        quote = page.get_by_test_id('chat-inline-planquote')

        async def answer(selector, expected):
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as posted:
                await selector.click()
            response = await posted.value
            assert response.status == 202
            payload = response.request.post_data_json
            assert all(payload.get(key) == value for key, value in expected.items()), payload
            return {'path': urlsplit(response.url).path, 'status': response.status, 'body': payload}

        async def intake(index):
            specs, expected = INTAKES[index], ANSWERS[index]
            for i, spec in enumerate(specs):
                block = question.locator('.ca-q__block').filter(has_text=spec['prompt'])
                if i and not await block.count():
                    await question.locator('.ca-q__submit').click()
                await block.wait_for(timeout=18000)
                assert await question.count() == 1
                if i == 0:
                    [pending] = [ask for ask in bot_asks.PENDING.values() if ask.chat_id == state['chat']]
                    assert pending.spec.get('kind') == 'question'
                await block.evaluate('(node) => node.scrollIntoView({block:"nearest", behavior:"instant"})')
                assert not await block.locator('.ca-q__opt[data-on], .ca-q__rec').count()
                assert await block.locator('button.ca-q__opt').count() == len(spec['options'])
                assert await block.locator('input').count() == 1
                await question.screenshot(path=str(out / f'01-intake-{index + 1}-{i + 1}.png'))
                letters = expected[spec['id']]['selected']
                for letter in letters:
                    position = ord(letter) - ord('A')
                    choice = block.locator('button.ca-q__opt').nth(position)
                    assert spec['options'][position]['label'] in await choice.inner_text()
                    await choice.click()
                assert await block.locator('.ca-q__opt[data-on] .ca-q__letter').all_inner_texts() == letters
                assert transport.counts() == [0, 0, 0] and not await quote.count()
            await question.screenshot(path=str(out / f'01-intake-{index + 1}-selected.png'))
            return await answer(question.locator('.ca-q__submit'), {'answers': expected})

        async def start(index, labels, prior, ratios):
            await quote.wait_for(timeout=18000)
            assert not await question.count() and await quote.count() == 1
            assert len(confirms) == index + 1 and transport.counts()[1:] == [prior, 0]
            row = confirms[index]
            spec = row['spec']
            assert row['posts_at_open'] == prior and spec['kind'] == 'plan_quote' and spec['price_state'] == 'quote', row
            is_cover = '3:4' in ratios
            assert row['active_item'] == STAGES[int(is_cover)], row
            assert len(spec['lines']) == len(labels) and all(label in line['text'] for label, line in zip(labels, spec['lines'], strict=True)), spec
            if quote_only:
                [(steps, priced)] = observed_quotes
                [supplier] = fence.prices
                unit = Decimal(supplier["amount_usd"])
                assert supplier["parameters"] == TIER and price_attempts == ["price"]
                assert [step["text"] for step in steps] == labels
                assert all(step["tool"] == "generate_image" and not step["arguments"].get("refs") for step in steps)
                assert [sha256(step["arguments"]["prompt"].encode()).hexdigest() for step in steps] == prompt_hashes
                assert len(priced.lines) == 3 and priced.ask
                assert all(line.source == "quote" and line.units == 1 and Decimal(str(line.amount)) == unit for line in priced.lines)
                total = sum((Decimal(str(line.amount)) for line in priced.lines), start=Decimal(0))
                assert total == unit * 3 and abs(Decimal(str(priced.total)) - total) <= Decimal("0.00000001")
                [pending] = [ask for ask in bot_asks.PENDING.values() if ask.chat_id == state["chat"]]
                assert pending.spec["kind"] == "plan_quote"
                await quote.screenshot(path=str(out / "02-native-quote.png"))
                cancelled = await answer(quote.get_by_test_id("chat-inline-confirm-cancel"), {"selected": ["cancel"]})
                assert cancelled["path"].endswith(f"/{pending.id}/answer")
                assert await _wait(lambda: finished, timeout=25)
                [terminal] = finished
                assert terminal["run"]["stop"]["code"] == "user_stop:quote_declined"
                assert not starts and not ws_commands and not mock_ws["submits"] and not mock_ws["uploads"]
                assert not browser_job_blocks and not fence.blocked and await snapshot(page) == []
                await quote.wait_for(state="hidden", timeout=10000)
                delta = opening - await balance()
                assert delta == 0
                await page.screenshot(path=str(out / "03-native-cancelled.png"),
                                      mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")
                evidence.update(verified=True, stopped_at="native_quote_cancelled", cancel=cancelled,
                                quote_total_usd=str(total), quote_unit_usd=str(unit), prompt_sha256=prompt_hashes,
                                canvas_images=0, wallet_delta_usd=str(delta.normalize()))
                return
            assert not is_cover and ratios == ["16:9"] * 3 and transport.counts() == [1, 0, 0]
            await quote.screenshot(path=str(out / f'02-quote-{index + 1}.png'))
            await page.screenshot(path=str(out / f'02-before-start-{index + 1}.png'), mask=[page.get_by_test_id('ws-balance')])
            before_start = measurable_effects()
            [pending_native] = [block for block in native_blocks()
                                if block.get("kind") == "plan_quote" and block.get("status") == "pending"]
            [(steps, priced)] = observed_quotes
            if released:
                await released_fence.authorize_release(pending_native, steps, priced)
            else:
                transport.arm(pending_native, steps, priced, await balance())
            starts.append(await answer(quote.get_by_test_id('chat-inline-confirm-ok'), {'selected': ['start']}))
            return before_start

        async def download(asset, expected, index, size):
            assert asset['shape'] == expected['shape'] and asset['src'] == expected['src']
            response = await page.request.get(urljoin(app_url, asset['src']))
            assert response.ok
            data = await response.body()
            source = transport.originals[LABELS[index]]
            with Image.open(io.BytesIO(data)) as image:
                assert image.size == tuple(asset['pixels']) == tuple(source['pixels'])
                if not live:
                    assert image.size == size
            actual_hash = sha256(data).hexdigest()
            assert actual_hash == source['sha256']
            filename = source['file']
            return {**asset, 'holder': expected['holder'], 'sha256': actual_hash, 'file': filename}

        async def examine_refusal(key, previous):
            before_cards = previous['confirmation_cards']
            assert await _wait(lambda: state.get(key) or len(confirms) > before_cards, timeout=18)
            reason = state.get(key)
            assert isinstance(reason, str) and reason.strip(), {'finished': finished, 'reason': reason}
            normalized = reason.lower()
            assert any(token in normalized for token in ('来源', '引用', '选', '方向', 'source', 'reference', 'board')), reason
            after = measurable_effects()
            evidence['refusal'] = {'tool_result': reason, 'before': previous, 'after': after}
            await page.screenshot(path=str(out / '04-selected-source-refusal.png'))
            assert after == previous and not await quote.count(), evidence['refusal']
            if key == 'after_submit_refusal':
                [run] = store.list_runs(chat_id=state['chat'])
                approved = run['state'].get('confirmed_image_rows') or []
                evidence['approved_rows_after_refusal'] = approved
                assert any(row.get('remaining') == 1 for row in approved), approved
            allow_followup.set()

        def saved_choice(run, boards):
            selection = run['state']['generated_choice']
            assert selection['status'] == 'selected' and selection['selected'] == 'B', selection
            assert [row['option_id'] for row in selection['rows']] == list('ABC')
            for row, board in zip(selection['rows'], boards, strict=True):
                placement = row['placement']
                assert (placement['shape_id'], placement['asset_id'], placement['src'],
                        placement['holder_id'], placement['digest']) == (
                    board['shape'], board['asset'], board['src'], board['holder'], board['sha256']
                ), placement
                tasks = {item['task'] for item in mock_ws['wire']
                         if item['event'] == 'result' and item['sha256'] == board['sha256']}
                assert tasks == {placement['task_id'].removeprefix('ws:')}, placement
            return selection

        try:
            await page.goto(app_url + '?view=skills')
            wall = page.get_by_test_id('skills-wall')
            await wall.wait_for(timeout=12000)
            tile = wall.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id('skills-card-try').click()
            await page.get_by_test_id('composer-skill-chip').wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
            assert not await page.locator('[data-testid="skill-run-dialog"]').count()
            await _bind_open_project(page)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as posted:
                await _send_text(page, user_text)
            sent = await posted.value
            request = sent.request.post_data_json
            assert sent.status == 200 and request['text'] == user_text and not request['refs']
            assert request.get('skill') and not request.get('preset')
            evidence['exact_send'] = request
            evidence['intake_answers'] = [await intake(0), await intake(1)]
            await start(0, LABELS, 0, ['16:9'] * 3)
            if quote_only:
                return
            if partial:
                assert await _wait(lambda: len(confirms) > 1 or finished, timeout=18)
                assert len(confirms) == 2, {'tool_results': calls, 'done': finished}
                assert [next(label for label in LABELS if label in body['prompt'])
                        for _, body in mock_ws['submits']] == [LABELS[0], LABELS[2]]
                assert len(mock_ws['simulated_price_drift']) == 1
                refused = [row for row in traffic if row['path'].endswith('/wavespeed/run') and row['status'] == 409]
                assert len(refused) == 1 and LABELS[1] in refused[0]['body']['inputs']['prompt']
                evidence['producer_refusal'] = state['producer_refusal']
                evidence['accepted_siblings_before_requote'] = state['accepted_siblings']
                evidence['before_partial_start'] = await start(1, [LABELS[1]], 2, ['16:9'])
            assert await _wait(lambda: state.get('boards') or finished, timeout=900 if live else 38), 'No direction or terminal receipt.'
            assert state.get('boards'), {'turn_done': finished, 'supplier_attempts': transport.counts()[1]}
            await question.locator('.ca-q__prompt').filter(has_text=PROTECTED_PROMPT).wait_for(timeout=12000)
            assert not await question.locator('.ca-q__opt[data-on], .ca-q__rec').count()
            assert await question.locator('.ca-q__submit').is_disabled()
            assert await question.locator('button.ca-q__opt').count() == 3
            images = await snapshot(page)
            by_shape = {shape['shape']: shape for shape in images}
            assert len(by_shape) == len(state['boards']) == 3
            boards = [await download(by_shape[row['shape']], row, i, BOARD_PIXELS) for i, row in enumerate(state['boards'])]
            assert len({board['sha256'] for board in boards}) == 3
            await render_canvas(page, images)
            thumbs = question.get_by_test_id('ask-option-thumb')
            assert await thumbs.count() == 3
            await page.wait_for_function('''() => [...document.querySelectorAll('[data-testid="ask-option-thumb"]')]
                .every(img => img.complete && img.naturalWidth > 0)''', timeout=10000)
            assert await thumbs.evaluate_all("els => els.map(e => e.getAttribute('src'))") == [board['src'] for board in boards]
            [pending_choice] = [ask for ask in bot_asks.PENDING.values() if ask.chat_id == state['chat']]
            assert pending_choice.spec.get('kind') == 'generated_choice', pending_choice.spec
            options = pending_choice.spec['options']
            evidence['protected_card'] = {'ask_id': pending_choice.id, 'spec': pending_choice.spec}
            assert [option['id'] for option in options] == list('ABC')
            assert [option['image_url'] for option in options] == [board['src'] for board in boards]
            await question.screenshot(path=str(out / '03-zero-preselect-direction.png'))
            await page.screenshot(path=str(out / '03-boards-direction-pending.png'), mask=[page.get_by_test_id('ws-balance')])
            actual_labels = await question.locator('button.ca-q__opt').all_inner_texts()
            assert all(label in actual for label, actual in zip(LABELS, actual_labels, strict=True)), actual_labels
            if mode == 'fallback-label':
                quote_steps = state['fixture_trace'][3]['arguments']['steps']
                assert [step['text'] for step in quote_steps] == [LABELS[0], ALT_LABEL, *LABELS[1:]]
                assert [step.get('fallback', False) for step in quote_steps] == [False, True, False, False]
                assert [option['label'] for option in options] == LABELS, options
                assert all(ALT_LABEL not in line['text'] for line in confirms[0]['spec']['lines'])
            await page.wait_for_timeout(1300)
            assert not finished and not await quote.count() and len(confirms) == board_approvals
            assert transport.counts() == [4, 3, 0] and not transport.blocked
            browser_generation_count = 4 if partial else 3
            assert len([row for row in traffic if row['path'].endswith('/wavespeed/run')]) == browser_generation_count
            if not live:
                assert len(mock_ws['submits']) == 3 and not mock_ws['uploads']
            calls_made = ws_commands
            assert len(calls_made) == browser_generation_count and all(
                (row['args']['width'], row['args']['height'], row['args']['count'], row['args']['stage']) == (*BOARD_PIXELS, 1, 1)
                for row in calls_made), calls_made
            evidence.update(boards=boards, pending_direction={'selected': [], 'labels': LABELS, 'submit_disabled': True})
            assert [transport.originals[label]["sha256"] for label in LABELS] == [board["sha256"] for board in boards]
            assert len(starts) == 1 and starts[0]["status"] == 202
            assert len(confirms) == 1 and len(routes) == 3
            rows = []
            for index, (submitted, board, command) in enumerate(zip(transport.submits, boards, ws_commands, strict=True)):
                assert not command["args"].get("refs") and not command["args"].get("images")
                assert submitted["prompt_sha256"] == prompt_hashes[index] and submitted["source_count"] == 0
                rows.append({"label": LABELS[index], "model": MODEL, "prompt_sha256": prompt_hashes[index],
                             "supplier_and_canvas_sha256": board["sha256"], "pixels": board["pixels"], "references": 0})
            ids = {f"ws:{task}" for task in transport.tasks.values()}
            usage = [item for item in store.list_usage_events() if item["call_id"] in ids]
            assert len(usage) == 3 and {item["call_id"] for item in usage} == ids
            assert all(item["status"] == "done" and item["tool"] == "text_to_image" and item["reason"] == MODEL for item in usage)
            assert sum(Decimal(str(item["amount_usd"])) for item in usage) == transport.total_usd
            summary = await released_fence.seal_usage(usage) if released else transport.finish()
            evidence["guarded_transport"] = summary
            evidence["external_cost_usd"] = summary["new_supplier_fees_usd"]
            evidence.update(verified=True, stopped_at="unselected_direction", rows=rows,
                            exact_model=MODEL, price_tier=TIER, effects=measurable_effects())
            return
        finally:
            allow_followup.set()
            if not evidence.get('verified'):
                await page.screenshot(path=str(out / 'diagnostic.png'), timeout=5000, mask=[page.get_by_test_id('ws-balance')])
            evidence.update(browser_http=traffic, mcp=calls, provider={"events": transport.events} if live else mock_ws, turn_done=finished,
                            model_fixture=state.get('fixture_trace'), confirmations=confirms, starts=starts,
                            quote_routes=routes, ws_commands=ws_commands, other_commands=other_commands, price_calls=price_calls,
                            raw_usage=store.list_usage_events(), mcp_http=rpc_wire)
            if quote_only:
                evidence.update(supplier_prices=fence.prices, price_attempts=len(price_attempts), supplier_blocked=fence.blocked,
                                browser_job_blocks=browser_job_blocks, effects=measurable_effects())
            (out / 'evidence.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + '\n')
            _cancel_asks(state.get('chat') or '')
            await browser.close()
