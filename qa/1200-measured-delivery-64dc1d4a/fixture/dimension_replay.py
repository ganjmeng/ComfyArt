"""Compare the requested pixel box with original delivered pixels through native ordinary Agent."""
from hashlib import sha256
from io import BytesIO
import json
import os
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright, expect

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
import replay as model_replay
from ComfyArt.api import bot_asks, bot_turns, mcp_commands
from test_e2e_fullapp_982 import _add_flare_models

OUT = model_replay.OUT
PIN = model_replay.PIN
REQUESTED = [3072, 4096]
ACTUAL = model_replay.HISTORIC['capture']['pixels']
REQUEST_COPY = '请求 3072×4096 · 3:4 · 4K 档'
DONE_PREFIX = '已生成完成：全身棚拍原片'
NEXT_LINE = '下一轮请求仍可沿用 3072×4096。'
STALE_DONE = f'{DONE_PREFIX}（3:4，3072×4096）。\n\n{NEXT_LINE}'
EXPECTED_DONE = f'{DONE_PREFIX}（3:4，2480×3312）。'


class DimensionPlanner(model_replay.Planner):
    def respond(self, messages):
        response = super().respond(messages)
        if self.phase == 'closed' and (self.delivered or {}).get('placed'):
            # Freeze the same mistaken Done claim across both pins. The product owns the correction.
            return shared._reply(STALE_DONE)
        return response


shared.Script = DimensionPlanner
model_replay.LABEL = f'完整站姿高像素原片 · {REQUEST_COPY}'


async def test_native_approved_edit_closeout_uses_original_pixels(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [
        PIN[key] for key in ('head', 'tree', 'dist')]
    assert sha256(model_replay.SOURCE.read_bytes()).hexdigest() == model_replay.CASE['source_sha256']
    assert sha256(model_replay.RESULT.read_bytes()).hexdigest() == model_replay.HISTORIC['capture']['sha256']
    assert urlsplit(os.environ['WAVESPEED_BASE_URL']).hostname == '127.0.0.1'
    monkeypatch.setenv('WAVESPEED_API_KEY', 'local-fixture-only')
    _add_flare_models(monkeypatch)
    mock_ws['price'][model_replay.EDIT] = model_replay.COST
    shared.write_settings(**{
        'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True, 'llm_mode': 'official', 'llm_provider': 'deepseek',
        'agent-credits-usd': 2.0, 'agent-budget-loop': True, 'memory-enabled': False, 'proactive-memory': False,
        'proactive-skills': False, 'proactive-review': False,
    })
    planner, _, blocked = scripted_llm
    evidence = {'pin': PIN, 'archive_snapshot': '7f779a84aaddf7d414a13f0a76239c9df971e040',
                'reference_sha256': model_replay.CASE['source_sha256'],
                'archived_png_sha256': model_replay.HISTORIC['capture']['sha256'],
                'scripted_done_line': STALE_DONE, 'requested_pixels': REQUESTED,
                'external_provider_spend_usd': 0, 'relays': [], 'resolved_edits': [], 'native_http': []}
    model_replay._observe_relay(monkeypatch, evidence)
    terminal = []
    broadcast = bot_turns.broadcast

    def record(event, body):
        if event == 'turn_done':
            check = body.get('self_check') or {}
            terminal.append({'status': body.get('status'), 'self_check': {key: check.get(key) for key in ('expected', 'generated', 'placed', 'missing')}})
        return broadcast(event, body)

    monkeypatch.setattr(bot_turns, 'broadcast', record)
    chat = None
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width': 1520, 'height': 960}, locale='zh-CN')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def observe(response):
            endpoint = urlsplit(response.url).path.rsplit('/', 1)[-1]
            if response.request.method == 'POST' and endpoint in {'send', 'answer', 'run'}:
                evidence['native_http'].append({'endpoint': endpoint, 'status': response.status})

        page.on('response', observe)
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-new').click()
            composer = page.locator('.ca-composer__input')
            await expect(composer).to_be_visible(timeout=15000)
            await expect(page.get_by_test_id('composer-skill-chip')).to_have_count(0)
            await shared._bind_open_project(page)
            monkeypatch.setattr(mcp_commands, '_open_pages', lambda: dict(mcp_commands._pages))
            await page.locator('.lm-loader').wait_for(state='detached')
            preferences = await page.request.put(urljoin(page.url, '/api/comfyart/wavespeed/confirm'), data={'confirm_credits': 0})
            assert preferences.ok and (await preferences.json())['confirm_credits'] == 0
            await page.locator('.ca-composer__foot input[type=file]').set_input_files(str(model_replay.SOURCE))
            await page.locator('.ca-composer [data-testid="composer-capsule"]').wait_for(timeout=15000)
            before = {shape['id'] for shape in await shared.canvas_images(page)}
            await composer.fill(model_replay.CASE['brief'])
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as sent:
                await composer.press('Enter')
            response = await sent.value
            assert response.ok
            [ref] = response.request.post_data_json['refs']
            source = await page.request.get(urljoin(page.url, ref['src']))
            assert source.ok and sha256(await source.body()).hexdigest() == evidence['reference_sha256']
            chat = urlsplit(response.url).path.split('/')[-2]
            card = await shared.wait_card(page, chat)
            [quote] = shared.pending_quote(chat)
            [line] = quote['lines']
            assert line['source'] == 'quote' and REQUEST_COPY in line['text'] and quote['total'] == '18 积分'
            assert len(mock_ws['quotes']) == 1 and not mock_ws['uploads'] and not mock_ws['submits']
            evidence['quote'] = {'label': line['text'], 'before_start_price': model_replay._price_summary(mock_ws['quotes'][0])}
            await card.screenshot(path=str(OUT / '01-requested-3072x4096.png'))
            await shared.confirm(page, card, quote['ask_id'])
            assert await shared._wait(lambda: terminal, timeout=40)
            assert terminal == [{'status': 'done', 'self_check': {'expected': 1, 'generated': 1, 'placed': 1, 'missing': 0}}], terminal
            assert evidence['native_http'] == [{'endpoint': 'send', 'status': 200}, {'endpoint': 'answer', 'status': 202},
                                               {'endpoint': 'run', 'status': 200}]
            [output] = [shape for shape in await shared.canvas_images(page) if shape['id'] not in before]
            assert planner.delivered and planner.delivered.get('placed') and planner.delivered['shapes'] == [output['id']]
            placed = planner.delivered.get('placed_output')
            asset = await page.evaluate('''id => {
                const editor = window.__caEditor;
                const shape = editor.getShape(id);
                const asset = editor.getAsset(shape.props.assetId);
                return {id: asset.id, kind: asset.type, src: asset.props.src, pixels: [asset.props.w, asset.props.h]};
            }''', output['id'])
            evidence['approved_wait'] = {'status': planner.delivered.get('status'), 'delivered': planner.delivered.get('delivered'),
                                         'delivered_size': planner.delivered.get('delivered_size'), 'size_info': planner.delivered.get('size_info'),
                                         'placed_output_binding': bool(placed and placed == {
                                             'shape_id': output['id'], 'asset_id': asset['id'], 'kind': asset['kind'], 'src': asset['src'],
                                         }), 'placed_task_marker': bool(planner.delivered.get('placed_task_id'))}
            evidence['approved_wait']['placed_url_matches_asset'] = [urljoin(page.url, url) for url in planner.delivered['urls']] == [urljoin(page.url, asset['src'])]
            assert evidence['approved_wait']['placed_url_matches_asset'], evidence['approved_wait']
            assert not placed or evidence['approved_wait']['placed_output_binding']
            result = await page.request.get(urljoin(page.url, asset['src']))
            assert result.ok
            raw = await result.body()
            with Image.open(BytesIO(raw)) as png:
                assert png.format == 'PNG'
                dimensions = list(png.size)
            assert dimensions == asset['pixels'] == output['pixels'] == ACTUAL
            png_sha = sha256(raw).hexdigest()
            assert png_sha == evidence['archived_png_sha256']
            await page.evaluate('()=>{window.__caEditor.zoomToFit({animation:{duration:0}})}')
            image = page.locator(f'.tl-shape[data-shape-id="{output["id"]}"] img.tl-image')
            await expect(image).to_be_visible()
            decoded = await image.evaluate('async img => { await img.decode(); return [img.naturalWidth, img.naturalHeight]; }')
            assert decoded == ACTUAL
            await image.click()
            size_label = page.locator('.ca-label__size')
            await expect(size_label).to_have_text('2480 × 3312')
            close = page.get_by_text(re.compile(DONE_PREFIX)).last
            await expect(close).to_be_visible(timeout=12000)
            await expect(page.get_by_text(NEXT_LINE, exact=True).last).to_be_visible()
            first_line = (await close.inner_text()).strip()
            evidence['delivery'] = {'actual_pixels': dimensions, 'decoded_pixels': decoded, 'selection_label': await size_label.inner_text(),
                                    'png_sha256': png_sha, 'same_as_archive': True}
            evidence['visible_done_claim'] = first_line
            evidence['visible_future_request'] = NEXT_LINE
            await close.screenshot(path=str(OUT / '02-chat-completion.png'))
            await page.screenshot(path=str(OUT / '03-canvas-actual-pixels.png'))
            [relay] = evidence['relays']
            assert [relay['width'], relay['height']] == REQUESTED
            assert relay['approved_model'] == model_replay.EDIT
            assert len(mock_ws['uploads']) == len(mock_ws['submits']) == 1
            [(model, wire)] = mock_ws['submits']
            [reference] = wire['images']
            assert mock_ws['uploads'][reference]['sha256'] == evidence['reference_sha256']
            assert (model, wire['aspect_ratio'], wire['resolution']) == (model_replay.EDIT, '3:4', '4k')
            assert not blocked
            checked = evidence['approved_wait']['delivered_size']
            assert checked == {'width': ACTUAL[0], 'height': ACTUAL[1]} and first_line == EXPECTED_DONE, (
                f'Actual original {dimensions}, approved wait delivered_size {checked!r}, visible Done {first_line!r}')
            evidence['passed'] = True
        finally:
            evidence.update(terminal=terminal, price_probes=[model_replay._price_summary(body) for body in mock_ws['quotes']],
                            supplier_uploads=list(mock_ws['uploads'].values()),
                            supplier_posts=[{'model': model, 'resolution': body.get('resolution'), 'aspect_ratio': body.get('aspect_ratio'),
                                             'size': body.get('size'), 'references': len(body.get('images') or [])}
                                            for model, body in mock_ws['submits']], external_request_attempts=len(blocked))
            shared.save('receipt.json', evidence)
            if not evidence.get('delivery'):
                await page.screenshot(path=str(OUT / 'setup-diagnostic.png'), timeout=5000)
            if chat and (active := bot_turns.ACTIVE_TURNS.get(chat)):
                active.handle.stop_requested = True
                bot_asks.cancel_chat_asks(chat)
                await shared._wait(lambda: chat not in bot_turns.ACTIVE_TURNS, timeout=5)
            await browser.close()
