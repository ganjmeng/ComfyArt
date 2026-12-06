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
    ANSWERS, ARCHIVE, BRIEF, DIRECTION, HARD_CAP_MODES, INTAKES, LABELS, SKILL, STAGES, continuation, scripted,
)
from ComfyArt.api import bot_turns, paid_guard
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from server import PromptServer

BOARD_PIXELS = (2048, 1152)

PAID_ENDPOINT = re.compile(r"/(?:bot/(?:chats/[^/]+/)?send|asks/[^/]+/answer|wavespeed/run|mcp_command_result)$")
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
    _, final_specs, _ = continuation(os.environ['YEBAI_MODE'])
    board_count = 1 if os.environ['YEBAI_MODE'] == 'hard-global' else 3
    sizes = [BOARD_PIXELS] * board_count + [size for _, _, size in final_specs]
    label_by_ratio = {'1:1': 'MOCK AVATAR', '16:9': 'MOCK BANNER', '3:4': 'MOCK COVER'}
    labels = ['MOCK BOARD A', 'MOCK BOARD B', 'MOCK BOARD C'][:board_count] + [label_by_ratio[ratio] for _, ratio, _ in final_specs]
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


async def test_frozen_yebai_lab(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ['YEBAI_ARTIFACTS'])
    mode = os.environ['YEBAI_MODE']
    suffix, final_specs, result = continuation(mode)
    user_text = BRIEF + suffix
    provider, state = local_agent
    state['respond'] = scripted(state, mode=mode)
    store = SqliteRunStore()
    monkeypatch.setattr(provider, '_run_store', lambda: store)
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

        async def intake(index):
            specs, expected = INTAKES[index], ANSWERS[index]
            for i, spec in enumerate(specs):
                block = question.locator('.ca-q__block').filter(has_text=spec['prompt'])
                if i and not await block.count():
                    await question.locator('.ca-q__submit').click()
                await block.wait_for(timeout=18000)
                assert await question.count() == 1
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
            assert row['active_item'] == STAGES[index], row
            assert len(spec['lines']) == len(labels) and all(label in line['text'] for label, line in zip(labels, spec['lines'], strict=True)), spec
            scoped_quotes = [item for item in mock_ws['quotes'] if bool(item['input'].get('images')) == bool(index)]
            assert {item['input']['aspect_ratio'] for item in scoped_quotes} == set(ratios), scoped_quotes
            await quote.screenshot(path=str(out / f'02-quote-{index + 1}.png'))
            await page.screenshot(path=str(out / f'02-before-start-{index + 1}.png'))
            starts.append(await answer(quote.get_by_test_id('chat-inline-confirm-ok'), {'selected': ['start']}))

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
            evidence['intake_answers'] = [await intake(0), await intake(1)]
            if mode == 'hard-global':
                await start(0, LABELS[:1], 0, ['16:9'])
                await start(1, [final_specs[0][0]], 1, ['3:4'])
                terminal = await _wait(lambda: finished[-1] if finished else None, timeout=17)
                assert terminal and terminal['status'] == 'error' and terminal['run']['status'] == 'paused'
                assert evidence['requested_count'] == 1 and len(starts) == len(confirms) == 2
                assert [row['active_item'] for row in confirms] == STAGES
                assert len(mock_ws['submits']) == len(ws_commands) == 1 and not mock_ws['uploads']
                assert len([row for row in traffic if row['path'].endswith('/wavespeed/run')]) == 1
                attempts = [row['arguments'] for row in state['fixture_trace'] if row['tool'] == 'generate_image']
                assert len(attempts) == 2 and [args['stage'] for args in attempts] == [1, 2]
                [board] = await snapshot(page)
                [actual] = state['boards']
                receipt = await download(board, actual, 0, BOARD_PIXELS)
                assert attempts[1]['refs'] == [receipt['shape']]
                await render_canvas(page, [board])
                await page.screenshot(path=str(out / '04-global-cap-across-items.png'))
                evidence.update(verified=True, stopped_at='global_cap_across_items', boards=[receipt],
                                attempted_second_stage=attempts[1], terminal_reason=terminal['error'])
                return

            await start(0, LABELS, 0, ['16:9'] * 3)
            assert await _wait(lambda: state.get('boards') or finished, timeout=18), 'No direction or terminal receipt.'
            if mode in HARD_CAP_MODES:
                [terminal] = finished
                assert evidence['requested_count'] == 1
                assert terminal['status'] == 'error' and terminal['run']['status'] == 'paused'
                assert '已生成 1 张仍未完成' in terminal['error']
                generate_calls = [row for row in calls if row['name'] == 'generate_image']
                assert len(generate_calls) == 2, generate_calls
                last_guard = generate_calls[-1]['guard_before']
                assert last_guard['cap'] == last_guard['user_count'] == 1
                assert last_guard['active_item'] == STAGES[0] and last_guard['used'] == {STAGES[0]: 1}
                assert len(mock_ws['submits']) == len(ws_commands) == 1 and not mock_ws['uploads']
                assert len([row for row in traffic if row['path'].endswith('/wavespeed/run')]) == 1
                assert len(confirms) == 1 and not await question.count() and not await quote.count()
                notice = page.get_by_text('已生成 1 张仍未完成', exact=False).first
                await notice.wait_for(timeout=7000)
                await page.screenshot(path=str(out / '04-global-cap-stop.png'))
                evidence.update(verified=True, stopped_at='global_hard_cap', cap_receipt=last_guard)
                return
            assert state.get('boards'), {'turn_done': finished, 'mock_submissions': len(mock_ws['submits'])}
            await question.locator('.ca-q__prompt').filter(has_text=DIRECTION).wait_for(timeout=12000)
            assert not await question.locator('.ca-q__opt[data-on], .ca-q__rec').count()
            assert await question.locator('.ca-q__submit').is_disabled()
            assert await question.locator('button.ca-q__opt').count() == 3
            for i, label in enumerate(LABELS):
                assert label in await question.locator('button.ca-q__opt').nth(i).inner_text()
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
            await question.screenshot(path=str(out / '03-zero-preselect-direction.png'))
            await page.screenshot(path=str(out / '03-boards-direction-pending.png'))
            await page.wait_for_timeout(1300)
            assert not finished and not await quote.count() and len(confirms) == 1
            assert len(mock_ws['submits']) == 3 and not mock_ws['uploads'], mock_ws['submits']
            assert len([row for row in traffic if row['path'].endswith('/wavespeed/run')]) == 3
            for i, (_, body) in enumerate(mock_ws['submits']):
                assert body['aspect_ratio'] == '16:9' and LABELS[i] in body['prompt'] and not body.get('images'), body
            calls_made = [item for item in calls if item['name'] == 'generate_image']
            assert len(calls_made) == 3 and all(
                (row['args']['width'], row['args']['height'], row['args']['count'], row['args']['stage']) == (*BOARD_PIXELS, 1, 1)
                for row in calls_made), calls_made
            evidence.update(boards=boards, pending_direction={'selected': [], 'labels': LABELS, 'submit_disabled': True})
            await question.locator('button.ca-q__opt').nth(1).click()
            evidence['direction_answer'] = await answer(question.locator('.ca-q__submit'), {'selected': ['B']})
            await start(1, [label for label, _, _ in final_specs], 3, [ratio for _, ratio, _ in final_specs])
            if mode != 'duplicate-cover':
                await page.get_by_text(result, exact=True).wait_for(timeout=25000)
            terminal = await _wait(lambda: finished[-1] if finished else None, timeout=20)
            assert terminal and terminal['status'] == 'done', finished
            images = await snapshot(page)
            by_shape = {image['shape']: image for image in images}
            total = 3 + len(final_specs)
            assert len(by_shape) == total and len(state['final_assets']) == len(final_specs)
            assert len(mock_ws['submits']) == total and not await quote.count() and not await question.count()
            layouts = [(ratio, BOARD_PIXELS, []) for ratio in ['16:9'] * 3] + [
                (ratio, size, [boards[1]['shape']]) for _, ratio, size in final_specs]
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
                [price_input] = prices
                assert price_input['resolution'] == body['resolution']
                assert (route['args'].get('refs') or []) == (command['args'].get('refs') or []) == refs
                if refs:
                    assert route['args']['ref_modes'] == command['args']['ref_modes'] == ['content']
                    assert model.endswith('/edit')
                    [url] = body['images']
                    assert mock_ws['uploads'][url]['sha256'] == boards[1]['sha256']
                else:
                    assert not body.get('images')
                checked_rows.append({'n': i + 1, 'ratio': ratio, 'pixels': size, 'model': model, 'refs': refs})
            final_assets = [await download(by_shape[placed['shape']], placed, i + 3, spec[2])
                            for i, (placed, spec) in enumerate(zip(state['final_assets'], final_specs, strict=True))]
            assert len({asset['sha256'] for asset in boards + final_assets}) == total
            await render_canvas(page, images)
            if mode == 'duplicate-cover':
                first, duplicate = [step for step in state['fixture_trace']
                                    if step['tool'] == 'generate_image' and step['arguments']['stage'] == 2]
                assert first['arguments'] == duplicate['arguments'] and first['step'] != duplicate['step']
                assert len(confirms) == len(starts) == 2 and len(mock_ws['uploads']) == 1
                assert state.get('duplicate_result') and not json.loads(
                    state['duplicate_result'] if state['duplicate_result'].startswith('{') else '{}'
                ).get('ids')
                evidence['duplicate_receipt'] = {'first': first, 'duplicate': duplicate, 'result': state['duplicate_result']}
                await page.screenshot(path=str(out / '05-repeat-cover-stopped.png'))
            await page.screenshot(path=str(out / ('04-six-synthetic-outputs.png' if mode == 'mixed' else '04-synthetic-cover.png')))
            evidence.update(verified=True, stopped_at='platform_assets_complete', assets=final_assets,
                            approved_source_sha256=boards[1]['sha256'], agreement=checked_rows)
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
