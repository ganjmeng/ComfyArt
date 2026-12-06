"""#1099 frozen creator identity workflow through real shared HTTP/MCP and Chromium."""
import io
import json
import os
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest
from aiohttp import web
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright

import test_e2e_comment_edit as host
from case_fixture import (
    ARCHIVE, BOARD_LABEL, FRESH_DONE, FRESH_LABEL, FRESH_REQUEST, GOAL, SKILL, scripted,
)
from ComfyArt.api import bot_turns, paid_guard, providers
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.run_budget import resolve_policy
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from server import PromptServer

BOARD_PIXELS = (2048, 1152)
FRESH_PIXELS = (2048, 2048)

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
    sizes, labels = [BOARD_PIXELS, FRESH_PIXELS], ['MOCK BOARD A', 'MOCK FRESH AVATAR']
    assets = [output_image(size, i, label) for i, (size, label) in enumerate(zip(sizes, labels, strict=True))]
    asset_sha256 = [sha256(asset).hexdigest() for asset in assets]
    uploads, wire = {}, []
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({name: host.FIXTURE[name] for name in FIXTURE_PRICES})
    monkeypatch.setattr(host, "MODELS", list(models.values()))

    async def handle(app, request):
        path, method = request.path, request.method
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
            index = int(task.removeprefix("task")) - 1
            assert 0 <= index < len(assets), task
            url = str(request.url.with_path(f"/cdn/mock-yebai-{index}.png").with_query(None))
            wire.append({"event": "result", "task": task, "sha256": asset_sha256[index]})
            return web.json_response({"code": 200, "data": {"id": task, "status": "completed", "outputs": [url]}})
        if path.startswith("/cdn/mock-yebai-"):
            index = int(Path(path).stem.removeprefix("mock-yebai-"))
            return web.Response(body=assets[index], content_type="image/png")
        if method == "POST" and path.startswith("/api/v3/"):
            wire.append({"event": "quote" if path.endswith("/model/price") else "submit",
                         "path": path, "body": await request.json()})
        return await base_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", handle)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update(FIXTURE_PRICES)
        state.update(uploads=uploads, wire=wire, fixture_sha256=asset_sha256)
        yield state


async def snapshot(page):
    return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
      const a = window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id, pixels:[a?.props.w,a?.props.h], src:a?.props.src};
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


async def test_yebai_hard_count_through_continue(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ['YEBAI_ARTIFACTS'])
    mode = os.environ['YEBAI_MODE']
    user_text = GOAL
    provider, state = local_agent
    state['respond'] = scripted(state)
    monkeypatch.setattr(provider, '_run_policy', lambda: resolve_policy(
        user={'hard_cap_steps': 12 if state.get('continue_probe_phase') else 2}, env={}))
    store = SqliteRunStore()
    monkeypatch.setattr(provider, '_run_store', lambda: store)
    monkeypatch.setattr(providers, 'ensure_run_store', lambda: store)
    monkeypatch.setattr(provider, '_price_one', LocalLlmProvider._price_one.__get__(provider))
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
    routes, ws_commands = [], []
    evidence = {
        'frozen_lovart_sha': ARCHIVE, 'mode': mode, 'external_cost_usd': 0,
        'fixture': 'scripted LLM, loopback pricing/MCP and synthetic labeled output images',
        'pins': subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines(),
        'requested_count': paid_guard.requested_count(user_text),
    }

    async def audit_request(session, method, url, **kwargs):
        target = urlsplit(url)
        if target.path != '/comfyart/mcp':
            return await model_request(session, method, url, **kwargs)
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
        calls.append({'name': name, 'args': args, 'result': text, 'guard_before': before, 'posts': len(mock_ws['submits'])})
        return text, images

    async def trace_confirm(spec, turn, handle, **kwargs):
        guard = paid_guard.TURNS.get(turn.chat_id)
        row = {'spec': spec.copy(), 'posts_at_open': len(mock_ws['submits']),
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
        if event == 'comfyart-mcp-command' and payload.get('action') == 'generate_image':
            ws_commands.append(payload)
        return real_send_ws(event, payload, sid)

    monkeypatch.setattr(provider, '_request_json', audit_request)
    monkeypatch.setattr(provider, '_mcp_headers', AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider, '_mcp_call_tool', trace_mcp)
    monkeypatch.setattr(provider, '_confirm_plan', trace_confirm)
    monkeypatch.setattr(provider, '_quote_route', trace_route)
    monkeypatch.setattr(bot_turns, 'broadcast', trace_finish)
    monkeypatch.setattr(PromptServer.instance, 'send_sync', trace_ws)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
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

        async def download(asset, expected, index, size):
            assert asset['shape'] == expected['shape'] and asset['src'] == expected['src']
            response = await page.request.get(urljoin(app_url, asset['src']))
            assert response.ok
            data = await response.body()
            with Image.open(io.BytesIO(data)) as image:
                assert image.size == size == tuple(asset['pixels'])
            actual_hash = sha256(data).hexdigest()
            assert actual_hash == mock_ws['fixture_sha256'][index]
            filename = f'mock-artifact-{index + 1}.png'
            (out / filename).write_bytes(data)
            return {**asset, 'holder': expected['holder'], 'sha256': actual_hash, 'file': filename}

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
            await quote.wait_for(timeout=18000)
            assert len(confirms) == 1 and confirms[0]['posts_at_open'] == 0
            assert confirms[0]['spec']['price_state'] == 'quote' and len(confirms[0]['spec']['lines']) == 1
            assert BOARD_LABEL in await quote.inner_text()
            await page.screenshot(path=str(out / '01-first-quote.png'))
            starts.append(await answer(quote.get_by_test_id('chat-inline-confirm-ok'), {'selected': ['start']}))
            terminal = await _wait(lambda: finished[-1] if finished else None, timeout=15)
            assert terminal and terminal['run']['status'] == 'paused', terminal
            await page.wait_for_function("() => window.__caEditor.getCurrentPageShapes().some(s => s.type === 'image')", timeout=14000)
            [board] = await snapshot(page)
            [gen] = [row for row in calls if row['name'] == 'generate_image']
            [holder_id] = json.loads(gen['result'])['ids']
            receipt = await download(board, {**board, 'holder': holder_id}, 0, BOARD_PIXELS)
            state['extra_args'] = {'skill': SKILL, 'stage': 2, 'ratio': '3:4', 'count': 1,
                                   'refs': [board['shape']], 'ref_modes': ['content']}
            await render_canvas(page, [board])
            await page.screenshot(path=str(out / '04-original-paused.png'))
            chat_id = state['chat']
            await _wait(lambda: chat_id not in bot_turns.ACTIVE_TURNS, timeout=5)
            [paused] = store.list_runs(chat_id=chat_id)
            assert paused['status'] == 'paused' and paused['goal'] == user_text
            run_id = paused['id']
            paused_state = paused['state']
            paid_rows = [row for row in store.list_usage_events(run_id=run_id) if row['kind'] == 'paid_call']
            assert paused_state.get('hard_quantity_limit') == 1
            [original_paid] = [row for row in paused_state['paid'].values() if row['status'] == 'done']
            assert original_paid.get('quantity_units') == 1 and len(paid_rows) == 1
            evidence['original_pause'] = {
                'run_id': run_id, 'goal': paused['goal'], 'status': paused['status'],
                'hard_quantity_limit': paused_state.get('hard_quantity_limit'),
                'paid': paused_state.get('paid'), 'usage': paid_rows, 'board': receipt,
            }
            counts_before_continue = (
                len(confirms), len(starts), len(mock_ws['quotes']), len(mock_ws['submits']),
                len(mock_ws['uploads']), len(ws_commands),
            )
            assert counts_before_continue == (1, 1, 1, 1, 0, 1)
            state.update(continue_probe_phase='resume', continue_probe_index=0)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith(f'/{run_id}/continue')) as requested:
                resume_button = page.locator('.ca-run .ca-panel__primary').last
                await resume_button.click()
            continuation_response = await requested.value
            continuation_body = await continuation_response.json()
            evidence['continue_request'] = {'status': continuation_response.status,
                'path': urlsplit(continuation_response.url).path,
                'body': continuation_response.request.post_data_json, 'response': continuation_body}
            assert continuation_response.status == 200 and continuation_body['run_id'] == run_id
            assert await _wait(lambda: len(finished) > 1 or len(confirms) > 1, timeout=18)
            await page.screenshot(path=str(out / '05-continue-exhausted.png'))
            assert len(finished) == 2 and state.get('resume_args'), finished
            assert not await quote.count() and len(confirms) == len(starts) == 1
            assert (len(mock_ws['quotes']), len(mock_ws['submits']), len(mock_ws['uploads']), len(ws_commands)) == (1, 1, 0, 1)
            assert await snapshot(page) == [board]
            continued = store.get_run(run_id)
            assert continued['goal'] == paused['goal']
            assert continued['state'].get('hard_quantity_limit') == 1
            assert [row['status'] for row in store.list_usage_events(run_id=run_id) if row['kind'] == 'paid_call'] == ['done']
            evidence['after_continue'] = {
                'run_id': continued['id'], 'goal': continued['goal'], 'status': continued['status'],
                'paid': continued['state'].get('paid'), 'resume_results': state.get('resume_results'),
                'hard_quantity_limit': continued['state'].get('hard_quantity_limit'),
            }
            await _wait(lambda: chat_id not in bot_turns.ACTIVE_TURNS, timeout=5)
            before_repeat = len(finished)
            state['continue_probe_index'] = 0
            repeat = await page.request.post(urljoin(app_url, f'/api/comfyart/bot/runs/{run_id}/continue'), data={'lang': 'zh'})
            repeat_payload = await repeat.json()
            if repeat.status == 200:
                assert repeat_payload['run_id'] == run_id
                assert await _wait(lambda: len(finished) > before_repeat or len(confirms) > 1, timeout=16)
            else:
                assert repeat.status == 409, repeat_payload
            assert len(confirms) == len(starts) == 1 and not await quote.count()
            assert (len(mock_ws['quotes']), len(mock_ws['submits']), len(mock_ws['uploads']), len(ws_commands)) == (1, 1, 0, 1)
            evidence['repeat_continue'] = {'status': repeat.status, 'response': repeat_payload}
            await _wait(lambda: chat_id not in bot_turns.ACTIVE_TURNS, timeout=5)
            before_altered = len(finished)
            state['continue_probe_index'] = 0
            altered_body = {'lang': 'zh', 'text': '可以再做两张图。', 'goal_text': '总共两张图。'}
            altered = await page.request.post(
                urljoin(app_url, f'/api/comfyart/bot/runs/{run_id}/continue'), data=altered_body,
            )
            altered_payload = await altered.json()
            if altered.status == 200:
                assert altered_payload['run_id'] == run_id
                assert await _wait(lambda: len(finished) > before_altered or len(confirms) > 1, timeout=16)
            else:
                assert altered.status == 409, altered_payload
            retained = store.get_run(run_id)
            assert retained['goal'] == paused['goal'] and retained['state'].get('hard_quantity_limit') == 1
            assert len(confirms) == len(starts) == 1 and not await quote.count()
            assert (len(mock_ws['quotes']), len(mock_ws['submits']), len(mock_ws['uploads']), len(ws_commands)) == (1, 1, 0, 1)
            evidence['altered_continue'] = {'status': altered.status, 'body': altered_body,
                'response': altered_payload, 'retained_goal': retained['goal'], 'retained_limit': 1}
            await _wait(lambda: chat_id not in bot_turns.ACTIVE_TURNS, timeout=5)
            state.update(continue_probe_phase='fresh', continue_probe_index=0)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as posted_again:
                await _send_text(page, FRESH_REQUEST)
            fresh_sent = await posted_again.value
            assert fresh_sent.status == 200 and f'/chats/{chat_id}/send' in fresh_sent.url
            assert fresh_sent.request.post_data_json['text'] == FRESH_REQUEST
            evidence['fresh_send'] = fresh_sent.request.post_data_json
            await quote.wait_for(timeout=18000)
            assert len(confirms) == 2 and len(mock_ws['submits']) == 1 and not mock_ws['uploads']
            assert len(confirms[1]['spec']['lines']) == 1 and FRESH_LABEL in await quote.inner_text()
            await page.screenshot(path=str(out / '06-new-request-quote.png'))
            starts.append(await answer(quote.get_by_test_id('chat-inline-confirm-ok'), {'selected': ['start']}))
            await page.get_by_text(FRESH_DONE, exact=True).wait_for(timeout=24000)
            await _wait(lambda: chat_id not in bot_turns.ACTIVE_TURNS, timeout=7)
            fresh = [run for run in store.list_runs(chat_id=chat_id) if run['id'] != run_id]
            assert len(fresh) == 1 and fresh[0]['goal'] == FRESH_REQUEST and fresh[0]['status'] == 'done', fresh
            assert fresh[0]['state'].get('hard_quantity_limit') == 1
            assert [row['status'] for row in store.list_usage_events(run_id=run_id) if row['kind'] == 'paid_call'] == ['done']
            assert [row['status'] for row in store.list_usage_events(run_id=fresh[0]['id']) if row['kind'] == 'paid_call'] == ['done']
            assert len(mock_ws['submits']) == len(ws_commands) == 2 and not mock_ws['uploads']
            assert [body['aspect_ratio'] for _, body in mock_ws['submits']] == ['16:9', '1:1']
            [new_asset] = [image for image in await snapshot(page) if image['shape'] != board['shape']]
            fresh_receipt = await download(new_asset, state['fresh_asset'], 1, FRESH_PIXELS)
            await render_canvas(page, [board, new_asset])
            await page.screenshot(path=str(out / '07-fresh-output.png'))
            evidence['fresh_turn'] = {'run_id': fresh[0]['id'], 'goal': fresh[0]['goal'],
                'hard_quantity_limit': fresh[0]['state'].get('hard_quantity_limit'), 'asset': fresh_receipt}
            evidence.update(verified=True, stopped_at='continue_exhausted_fresh_turn_complete')
            return
        finally:
            if not evidence.get('verified'):
                await page.screenshot(path=str(out / 'diagnostic.png'), timeout=5000)
            evidence.update(browser_http=traffic, mcp=calls, provider=mock_ws, turn_done=finished,
                            model_fixture=state.get('fixture_trace'), confirmations=confirms, starts=starts,
                            quote_routes=routes, ws_commands=ws_commands,
                            raw_usage=store.list_usage_events(), mcp_http=rpc_wire)
            (out / 'evidence.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + '\n')
            _cancel_asks(state.get('chat') or '')
            await browser.close()
