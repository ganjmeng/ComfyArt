"""#1099 frozen creator identity workflow through real shared HTTP/MCP and Chromium."""
import asyncio
import io
import json
import os
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from aiohttp import web
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright

import test_e2e_comment_edit as host
from case_fixture import (
    ALT_LABEL, ANSWERS, ARCHIVE, BRIEF, COVER_LABEL, COVER_PIXELS, INTAKES, LABELS,
    PLACEMENT_MODES, RATIO_SUFFIX, RECOVERY_RESULT, REQUOTE_RESULT, RESULT, SKILL, STAGES, STALE_RESULT, scripted,
)
from ComfyArt.api import bot_asks, bot_turns, paid_guard, providers
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.run_budget import resolve_policy
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from server import PromptServer

BOARD_PIXELS = (2048, 1152)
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
    mode = os.environ.get('YEBAI_MODE')
    partial = mode == 'partial-price-drift'
    delayed = mode in PLACEMENT_MODES
    drift, pending_results = [], set()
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
            if delayed and not supplier.get('output_released'):
                if task not in pending_results:
                    wire.append({'event': 'result_pending', 'task': task})
                    pending_results.add(task)
                if not await _wait(lambda: supplier.get('output_released'), timeout=7):
                    return web.json_response({'code': 200, 'data': {'id': task, 'status': 'processing', 'outputs': []}})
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
        state.update(uploads=uploads, wire=wire, fixture_sha256=asset_sha256, simulated_price_drift=drift)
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
    resume_accepted = mode in PLACEMENT_MODES
    user_text = BRIEF + RATIO_SUFFIX
    provider, state = local_agent
    state['respond'] = scripted(state, mode=mode)
    if mode in {'continue-B', 'continue-stale'} or resume_accepted:
        initial_cap = 7 if resume_accepted else 9
        monkeypatch.setattr(provider, '_run_policy', lambda: resolve_policy(
            user={'hard_cap_steps': 12 if state.get('resumed') else initial_cap}, env={}))
    store = SqliteRunStore()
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
    routes, ws_commands, other_commands, price_calls, command_pages = [], [], [], [], []
    allow_followup = asyncio.Event()
    sockets_by_client = {}
    evidence = {
        'frozen_lovart_sha': ARCHIVE, 'mode': mode, 'external_cost_usd': 0,
        'fixture': 'scripted LLM, loopback pricing/MCP and synthetic labeled output images',
        'pins': subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines(),
        'requested_count': paid_guard.requested_count(user_text),
    }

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
        if event == 'comfyart-mcp-command':
            commands = ws_commands if payload.get('action') == 'generate_image' else other_commands
            commands.append(payload)
            if resume_accepted:
                command_pages.append({'action': payload.get('action'), 'client_id': sid, 'command_id': payload.get('id'),
                                      'args': payload.get('args')})
        if resume_accepted:
            sockets = [sockets_by_client[sid]] if sid in sockets_by_client else list(sockets_by_client.values()) if not sid else []
            for socket in sockets:
                socket.send(json.dumps({'type': event, 'data': payload}, default=str))
        return real_send_ws(event, payload, sid)

    async def trace_price(model, args):
        price_calls.append({'model': model, 'args': args})
        return await real_price(model, args)

    def measurable_effects():
        return {'routes': len(routes), 'price_calls': len(price_calls), 'supplier_prices': len(mock_ws['quotes']),
                'confirmation_cards': len(confirms), 'uploads': len(mock_ws['uploads']),
                'supplier_submits': len(mock_ws['submits']), 'generation_commands': len(ws_commands)}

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
        context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        def register_socket(socket):
            if resume_accepted:
                [client] = parse_qs(urlsplit(socket.url).query)['clientId']
                sockets_by_client[client] = socket
            else:
                ws_forward.append(socket)

        await context.route_web_socket(re.compile(r'/ws(\?|$)'), register_socket)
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
                assert not mock_ws['quotes'] and not mock_ws['submits'] and not mock_ws['uploads'] and not await quote.count()
            await question.screenshot(path=str(out / f'01-intake-{index + 1}-selected.png'))
            return await answer(question.locator('.ca-q__submit'), {'answers': expected})

        async def start(index, labels, prior, ratios):
            await quote.wait_for(timeout=18000)
            assert not await question.count() and await quote.count() == 1
            assert len(confirms) == index + 1 and len(mock_ws['submits']) == prior and not mock_ws['uploads']
            row = confirms[index]
            spec = row['spec']
            assert row['posts_at_open'] == prior and spec['kind'] == 'plan_quote' and spec['price_state'] == 'quote', row
            is_cover = '3:4' in ratios
            assert row['active_item'] == STAGES[int(is_cover)], row
            assert len(spec['lines']) == len(labels) and all(label in line['text'] for label, line in zip(labels, spec['lines'], strict=True)), spec
            scoped_quotes = [item for item in mock_ws['quotes'] if bool(item['input'].get('images')) == is_cover]
            assert {item['input']['aspect_ratio'] for item in scoped_quotes} == set(ratios), scoped_quotes
            await quote.screenshot(path=str(out / f'02-quote-{index + 1}.png'))
            await page.screenshot(path=str(out / f'02-before-start-{index + 1}.png'))
            before_start = measurable_effects()
            starts.append(await answer(quote.get_by_test_id('chat-inline-confirm-ok'), {'selected': ['start']}))
            return before_start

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
            if resume_accepted:
                assert await _wait(lambda: finished, timeout=18), 'Accepted generation never paused.'
                [paused] = store.list_runs(chat_id=state['chat'])
                assert paused['status'] == 'paused' and len(mock_ws['submits']) == 3, paused['status']
                assert finished[-1]['run']['stop']['reason'] == 'hard_cap', finished
                saved = paused['state']
                rows = saved['confirmed_image_rows']
                assert len(rows) == 3 and all(row['choice_status'] == 'accepted' and row['remaining'] == 0 for row in rows)
                assert saved['generated_choice']['status'] == 'collecting'
                assert all('placement' not in candidate for candidate in saved['generated_choice']['rows'])
                assert not await snapshot(page) and not mock_ws['uploads']
                assert {row['choice_task'] for row in rows} == {'ws:task1', 'ws:task2', 'ws:task3'}
                [original_client] = {row['choice_client'] for row in rows}
                assert original_client and all(row['client_id'] == original_client for row in command_pages if row['action'] == 'generate_image')
                for row in rows:
                    paid = saved['paid'][row['choice_paid_key']]
                    assert paid['status'] == 'done' and paid['ids'] == [row['choice_holder']]
                state['paused_holders'] = [row['choice_holder'] for row in rows]
                evidence['paused_before_placement'] = {'id': paused['id'], 'status': paused['status'], 'goal': paused['goal'],
                    'accepted': [{'holder': row['choice_holder'], 'task_id': row['choice_task'], 'client_id': row['choice_client']}
                                 for row in rows], 'canvas_images': 0}
                before_recovery = measurable_effects()
                await page.screenshot(path=str(out / '03-paused-before-placement.png'))
                peer = await context.new_page()
                peer.on('response', observe)
                async with peer.expect_response(
                    lambda r: r.request.method == 'POST' and r.url.endswith('/mcp_page')
                ) as registered:
                    await peer.goto(page.url)
                registration = await registered.value
                assert registration.status == 200
                posted_peer = registration.request.post_data_json
                assert posted_peer['project'] == state['turn'].project_id
                peer_client = posted_peer['client_id']
                assert peer_client != original_client
                await _bind_open_project(peer)
                assert peer_client in sockets_by_client and original_client in sockets_by_client
                assert not await snapshot(peer)
                await peer.screenshot(path=str(out / '03-peer-empty-canvas.png'))
                evidence['newer_same_project_tab'] = {'client_id': peer_client, 'project': posted_peer['project'], 'canvas_images': 0}
                await page.bring_to_front()
                state.update(resumed=True, resumed_steps=0)
                async with page.expect_response(
                    lambda r: r.request.method == 'POST' and r.url.endswith(f"/{paused['id']}/continue")
                ) as posted:
                    await page.locator('.ca-run .ca-panel__primary').last.click()
                continued = await posted.value
                response = await continued.json()
                assert continued.status == 200 and response['run_id'] == paused['id']
                evidence['resume_http'] = {'path': urlsplit(continued.url).path, 'status': continued.status,
                                           'body': continued.request.post_data_json, 'response': response}
                mock_ws['output_released'] = True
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
            prior_terminal_count = 1 if resume_accepted else 0
            assert await _wait(lambda: state.get('boards') or len(finished) > prior_terminal_count, timeout=18), 'No direction or terminal receipt.'
            assert state.get('boards'), {'turn_done': finished, 'mock_submissions': len(mock_ws['submits'])}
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
            await page.screenshot(path=str(out / '03-boards-direction-pending.png'))
            actual_labels = await question.locator('button.ca-q__opt').all_inner_texts()
            assert all(label in actual for label, actual in zip(LABELS, actual_labels, strict=True)), actual_labels
            if mode == 'fallback-label':
                quote_steps = state['fixture_trace'][3]['arguments']['steps']
                assert [step['text'] for step in quote_steps] == [LABELS[0], ALT_LABEL, *LABELS[1:]]
                assert [step.get('fallback', False) for step in quote_steps] == [False, True, False, False]
                assert [option['label'] for option in options] == LABELS, options
                assert all(ALT_LABEL not in line['text'] for line in confirms[0]['spec']['lines'])
            await page.wait_for_timeout(1300)
            assert len(finished) == prior_terminal_count and not await quote.count() and len(confirms) == board_approvals
            assert len(mock_ws['submits']) == 3 and not mock_ws['uploads'], mock_ws['submits']
            browser_generation_count = 4 if partial else 3
            assert len([row for row in traffic if row['path'].endswith('/wavespeed/run')]) == browser_generation_count
            provider_labels = [LABELS[index] for index in ([0, 2, 1] if partial else [0, 1, 2])]
            for label, (_, body) in zip(provider_labels, mock_ws['submits'], strict=True):
                assert body['aspect_ratio'] == '16:9' and label in body['prompt'] and not body.get('images'), body
            calls_made = ws_commands
            assert len(calls_made) == browser_generation_count and all(
                (row['args']['width'], row['args']['height'], row['args']['count'], row['args']['stage']) == (*BOARD_PIXELS, 1, 1)
                for row in calls_made), calls_made
            evidence.update(boards=boards, pending_direction={'selected': [], 'labels': LABELS, 'submit_disabled': True})
            before_choice = measurable_effects()
            await question.locator('button.ca-q__opt').nth(1).click()
            evidence['direction_answer'] = await answer(question.locator('.ca-q__submit'), {'selected': ['B']})
            if resume_accepted:
                assert await _wait(lambda: state.get('hold_followup_response'), timeout=8)
                [run] = store.list_runs(chat_id=state['chat'])
                assert run['id'] == paused['id'] and run['goal'] == paused['goal']
                evidence['durable_source'] = saved_choice(run, boards)
                assert [board['holder'] for board in boards] == state['paused_holders']
                waits = [row for row in command_pages if row['action'] == 'wait_generation']
                assert waits and all(row['client_id'] == original_client and row['args']['ids'] == state['paused_holders']
                                     and row['args']['_approved_receipt'] for row in waits), waits
                assert len(starts) == 1 and measurable_effects() == before_recovery
                evidence['peer_images_before_clear'] = await snapshot(peer)
                await peer.evaluate('''() => {
                    const editor = window.__caEditor;
                    editor.deleteShapes(editor.getCurrentPageShapes().map(shape => shape.id));
                }''')
                assert not await snapshot(peer)
                assert len(await snapshot(page)) == len(boards) == 3
                await peer.screenshot(path=str(out / '06-peer-empty-before-cover.png'))
                await page.screenshot(path=str(out / '06-resumed-original-placements.png'))
                evidence['recovery_effects'] = {'before': before_recovery, 'after': measurable_effects()}
                allow_followup.set()
            if partial:
                await page.get_by_text(REQUOTE_RESULT, exact=True).wait_for(timeout=20000)
                terminal = await _wait(lambda: finished[-1] if finished else None, timeout=8)
                assert terminal and terminal['status'] == 'done', finished
                assert len(confirms) == len(starts) == 2 and len(mock_ws['submits']) == 3 and not mock_ws['uploads']
                [run] = store.list_runs(chat_id=state['chat'])
                evidence['durable_source'] = saved_choice(run, boards)
                recorded = state['selected_result']['source']
                assert recorded['shape_id'] == boards[1]['shape'] and recorded['asset_id'] == boards[1]['asset']
                evidence['selected_result'] = state['selected_result']
                evidence.update(verified=True, stopped_at='partial_producer_price_drift_recovered',
                                provider_labels=provider_labels, approved_source_sha256=boards[1]['sha256'])
                return
            if mode in {'continue-B', 'continue-stale'}:
                assert await _wait(lambda: finished or len(confirms) > 1, timeout=18)
                [paused] = store.list_runs(chat_id=state['chat'])
                assert len(confirms) == 1 and paused['status'] == 'paused' and paused['goal'] == user_text
                assert measurable_effects() == before_choice
                evidence['paused_run'] = {'id': paused['id'], 'goal': paused['goal'], 'status': paused['status'],
                    'selected_source': saved_choice(paused, boards)}
                await page.screenshot(path=str(out / '04-choice-paused.png'))
                if mode == 'continue-stale':
                    await page.evaluate("id=>{window.__caEditor.deleteShape(id)}", boards[1]['shape'])
                    assert boards[1]['shape'] not in {image['shape'] for image in await snapshot(page)}
                state.update(resumed=True, resumed_steps=0)
                async with page.expect_response(
                    lambda r: r.request.method == 'POST' and r.url.endswith(f"/{paused['id']}/continue")
                ) as posted:
                    await page.locator('.ca-run .ca-panel__primary').last.click()
                continued = await posted.value
                response = await continued.json()
                assert continued.status == 200 and response['run_id'] == paused['id']
                evidence['resume_http'] = {'path': urlsplit(continued.url).path, 'status': continued.status,
                    'body': continued.request.post_data_json, 'response': response}
                await examine_refusal('after_resume_refusal', before_choice)
                if mode == 'continue-stale':
                    await page.get_by_text(STALE_RESULT, exact=True).wait_for(timeout=16000)
                    terminal = await _wait(lambda: finished[-1] if len(finished) >= 2 else None, timeout=10)
                    assert terminal and terminal['status'] == 'error', finished
                    assert terminal['run']['stop']['code'] == 'stuck:self_check_failed', terminal
                    report = terminal['self_check']
                    assert (report['expected'], report['generated'], report['placed'], report['missing']) == (3, 3, 2, 1), report
                    notice = '要 3 张图，已生成 3 张，画布上 2 张，缺 1 张'
                    assert notice in terminal['error'], terminal
                    await page.get_by_text(notice, exact=False).last.wait_for(timeout=8000)
                    await page.screenshot(path=str(out / '05-terminal-self-check.png'))
                    assert measurable_effects() == before_choice
                    evidence['terminal_self_check'] = report
                    assert len(await snapshot(page)) == 2
                    checks = [row for row in other_commands if row['action'] == 'verify_approved_image_source']
                    assert checks and checks[-1]['args']['shape_id'] == boards[1]['shape'], checks
                    evidence.update(verified=True, stopped_at='stale_selected_asset_refused')
                    return
            if mode == 'wrong-quote':
                await examine_refusal('after_quote_refusal', before_choice)
            before_final_start = await start(1, [COVER_LABEL], 3, ['3:4'])
            checks = [row['args'] for row in other_commands if row['action'] == 'verify_approved_image_source']
            assert checks and all(check == {'shape_id': boards[1]['shape'], 'asset_id': boards[1]['asset'],
                                           'src': boards[1]['src']} for check in checks), checks
            if mode == 'wrong-after-start':
                await examine_refusal('after_submit_refusal', before_final_start)
            if 'selected_result' in state:
                receipt = state['selected_result']['source']
                assert (receipt['shape_id'], receipt['asset_id'], receipt['src']) == (
                    boards[1]['shape'], boards[1]['asset'], boards[1]['src']
                ), receipt
                if receipt.get('digest'):
                    assert receipt['digest'] == boards[1]['sha256']
                evidence['selected_result'] = state['selected_result']
            if resume_accepted:
                cover_wait = await _wait(lambda: next((row for row in command_pages
                    if row['action'] == 'wait_generation' and row['args']['ids'] == [state.get('final_holder')]), None), timeout=12)
                assert cover_wait and state.get('final_holder'), command_pages
                assert len(mock_ws['submits']) == 4 and len(starts) == 2
                evidence['consumer_wait'] = cover_wait
                assert cover_wait['client_id'] == original_client and cover_wait['args']['_approved_receipt'], cover_wait
                assert await _wait(lambda: state.get('final_asset'), timeout=14), command_pages
                ordered = await snapshot(page)
                [native_cover] = [asset for asset in ordered if asset['shape'] == state['final_asset']['shape']]
                evidence['original_page_cover'] = await download(native_cover, state['final_asset'], 3, COVER_PIXELS)
                await render_canvas(page, ordered)
                await page.screenshot(path=str(out / '06-original-cover-before-terminal.png'))
            await page.get_by_text(RECOVERY_RESULT if resume_accepted else RESULT, exact=True).wait_for(timeout=25000)
            expected_events = 2 if mode == 'continue-B' or resume_accepted else 1
            terminal = await _wait(lambda: finished[-1] if len(finished) >= expected_events else None,
                                   timeout=40 if resume_accepted else 8)
            assert terminal and terminal['status'] == 'done', finished
            images = await snapshot(page)
            by_shape = {image['shape']: image for image in images}
            total = 4
            assert len(by_shape) == total
            assert len(mock_ws['submits']) == total and not await quote.count() and not await question.count()
            layouts = [('16:9', BOARD_PIXELS, [])] * 3 + [('3:4', COVER_PIXELS, [boards[1]['shape']])]
            browser_runs = [row for row in traffic if row['path'].endswith('/wavespeed/run')]
            assert len(routes) == len(ws_commands) == len(browser_runs) == len(layouts)
            checked_rows = []
            for i, (expected, route, command, browser_row, submission) in enumerate(
                zip(layouts, routes, ws_commands, browser_runs, mock_ws['submits'], strict=True)
            ):
                ratio, size, refs = expected
                model, body = submission
                priced_model = route['route'][0]
                assert model == priced_model and body['aspect_ratio'] == ratio and body['resolution'] == '2k'
                for args in (route['args'], command['args']):
                    assert (args['ratio'], args['width'], args['height']) == (ratio, *size), args
                browser_input = browser_row['body']['inputs']
                assert (browser_input['width'], browser_input['height']) == size and browser_input['model'] == model
                prices = [item['input'] for item in mock_ws['quotes']
                          if item['model_id'] == model and item['input']['aspect_ratio'] == ratio]
                assert prices and all(price_input == prices[0] for price_input in prices), prices
                assert prices[0]['resolution'] == body['resolution']
                assert (route['args'].get('refs') or []) == (command['args'].get('refs') or []) == refs
                if refs:
                    assert route['args']['ref_modes'] == command['args']['ref_modes'] == ['content']
                    assert model.endswith('/edit')
                    [url] = body['images']
                    assert mock_ws['uploads'][url]['sha256'] == boards[1]['sha256']
                else:
                    assert not body.get('images')
                checked_rows.append({'n': i + 1, 'ratio': ratio, 'pixels': size, 'model': model, 'refs': refs})
            placed = state['final_asset']
            cover = await download(by_shape[placed['shape']], placed, 3, COVER_PIXELS)
            assert len({asset['sha256'] for asset in boards + [cover]}) == total
            [run] = store.list_runs(chat_id=state['chat'])
            evidence['durable_source'] = saved_choice(run, boards)
            if mode == 'continue-B' or resume_accepted:
                previous = evidence['paused_before_placement' if resume_accepted else 'paused_run']
                assert run['id'] == previous['id'] and run['goal'] == user_text
                evidence['resumed_run'] = {'id': run['id'], 'goal': run['goal'], 'status': run['status']}
            if resume_accepted:
                assert not await snapshot(peer)
                protected = [row for row in command_pages if row['action'] in (
                    'wait_generation', 'verify_approved_image_source', 'generate_image')]
                assert all(row['client_id'] == original_client for row in protected), protected
                if mode == 'continue-with-source-audit':
                    audits = [row for row in command_pages if row['action'] == 'get_canvas']
                    assert audits and all(row['client_id'] == original_client for row in audits), audits
                    outputs = []
                    for audit in audits:
                        replies = [row for row in traffic if row['path'].endswith('/mcp_command_result') and
                                   row['body'].get('command_id') == audit['command_id']]
                        [reply] = replies
                        assert reply['status'] == 200 and reply['body']['ok']
                        assert reply['body']['client_id'] == original_client
                        output_ids = {shape['id'] for shape in reply['body']['result']['shapes']}
                        assert set(by_shape).issubset(output_ids)
                        outputs.append({'audit': audit, 'http_status': reply['status'], 'placed_image_ids': sorted(by_shape)})
                    evidence['original_page_audit'] = outputs
                    assert terminal['self_check']['placed'] == 4 and terminal['self_check']['missing'] == 0
            await render_canvas(page, images)
            await page.screenshot(path=str(out / '06-synthetic-cover.png'))
            evidence.update(verified=True, stopped_at='selected_source_cover_complete', assets=[cover],
                            approved_source_sha256=boards[1]['sha256'], agreement=checked_rows)
        finally:
            allow_followup.set()
            if not evidence.get('verified'):
                await page.screenshot(path=str(out / 'diagnostic.png'), timeout=5000)
            evidence.update(browser_http=traffic, mcp=calls, provider=mock_ws, turn_done=finished,
                            model_fixture=state.get('fixture_trace'), confirmations=confirms, starts=starts,
                            quote_routes=routes, ws_commands=ws_commands, other_commands=other_commands, price_calls=price_calls,
                            raw_usage=store.list_usage_events(), mcp_http=rpc_wire)
            if resume_accepted:
                evidence['command_pages'] = command_pages
            (out / 'evidence.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + '\n')
            _cancel_asks(state.get('chat') or '')
            await browser.close()
