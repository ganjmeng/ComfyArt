"""Native ordinary-Agent replay of one approved 4K Sunburst edit. All services loop back."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright, expect

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from ComfyArt.api import bot_asks, bot_turns, mcp_commands, wavespeed
from ComfyArt.api.mcp_tools import canvas
from test_a_class_fullapp_e2e_911 import _attached
from test_e2e_fullapp_982 import _add_flare_models

OUT = Path(os.environ['PACKAGING_QA_OUT'])
PIN = json.loads(Path(os.environ['REPLAY_PIN']).read_text())
CASE = json.loads(Path(os.environ['REPLAY_CASE']).read_text())
SOURCE = Path(os.environ['PORTRAIT_SOURCE'])
ARCHIVE = Path(os.environ['PORTRAIT_ARCHIVE'])
HISTORIC = json.loads((ARCHIVE / 'receipt.json').read_text())
RESULT = ARCHIVE / HISTORIC['capture']['file']
MODE = os.environ['REPLAY_MODE']
EDIT = HISTORIC['provider_model']
COST = float(HISTORIC['media_delta_usd'])
LABEL = '完整站姿高像素原片 · 3:4 · 4K'
FINISH = '已落板一张完整站姿的棚拍原片。'
PROMPT = ('Keep the same person and exact face from the supplied content reference. Preserve original hairstyle, '
          'black knitted vest, long white sleeves, khaki trousers, belt, heart pendant and olive patterned '
          'shoulder bag and strap on the subject’s left shoulder. Full-length studio photograph on a warm '
          'neutral gray background with natural soft lighting. Show the complete figure, including ankles, '
          'both shoes and visible floor beneath them. Pose naturally with relaxed hands, separate legs about '
          'shoulder-width apart, both knee outlines fully visible, and both feet in the same row. Keep head '
          'near 7%, knees near 65%, and soles near 94% of the image height. No text.')


class Planner:
    phase = 'quote'
    holder = None
    delivered = None

    def __init__(self):
        self.calls = []

    def call(self, name, arguments, phase):
        self.phase = phase
        self.calls.append(name)
        answer = shared._calls((name, arguments))
        answer['choices'][0]['message']['tool_calls'][0]['id'] = f'model-parity-{len(self.calls)}'
        return answer

    def respond(self, messages):
        if self.phase == 'quote':
            assert CASE['brief'] in shared._messages_text(messages)
            [ref] = list({image['id']: image for image in _attached(messages)}.values())
            self.ref = ref['id']
            self.args = {'model': EDIT, 'prompt': PROMPT, 'count': 1, 'refs': [self.ref], 'ref_modes': ['content'],
                         'ratio': '3:4', 'width': 3072, 'height': 4096}
            row = {'text': LABEL, 'tool': 'generate_image', 'arguments': self.args}
            if MODE == 'top-level':
                row['model'] = self.args.pop('model')
            return self.call('quote_plan', {'steps': [row]}, 'generate')
        if self.phase == 'generate':
            return self.call('generate_image', self.args, 'wait')
        if self.phase == 'wait':
            ids = shared._all_ids(messages)
            if ids:
                [self.holder] = ids
                return self.call('wait_generation', {'ids': [self.holder]}, 'collect')
            self.phase = 'closed'
            return shared._reply('本轮没有提交生成。')
        if self.phase == 'collect':
            rows = (shared._last_tool_json(messages, 'results') or {}).get('results', [])
            self.delivered = next((row for row in rows if row.get('id') == self.holder), None)
            self.phase = 'closed'
        return shared._reply(FINISH if (self.delivered or {}).get('placed') else '原片未落板。')


def _price_summary(body):
    inputs = body.get('input') or {}
    return {'model': body.get('model_id'), 'resolution': inputs.get('resolution'),
            'aspect_ratio': inputs.get('aspect_ratio'), 'ref_count': len(inputs.get('images') or []),
            'quality': inputs.get('quality')}


def _observe_relay(monkeypatch, evidence):
    relay = canvas.submit_command
    choose = wavespeed.resolve_model_choice

    async def command(action, arguments, *args, **kwargs):
        if action != 'generate_image':
            return await relay(action, arguments, *args, **kwargs)
        attempt = {k: arguments.get(k) for k in ('model', 'edit_model', 'approved_model', 'auto_model', 'ref_modes', 'width', 'height')}
        evidence['relays'].append(attempt)
        result = await relay(action, arguments, *args, **kwargs)
        attempt['response'] = {key: result.get(key) for key in ('kind', 'status', 'submitted', 'generation_succeeded', 'charged')}
        return result

    def model_choice(feature, inputs):
        result = choose(feature, inputs)
        if feature == 'image_edit' and inputs.get('prompt'):
            evidence['resolved_edits'].append({'provided': inputs.get('model'), 'approved': inputs.get('approved_model'),
                                               'selected': result[0], 'auto': inputs.get('auto_model')})
        return result

    monkeypatch.setattr(canvas, 'submit_command', command)
    monkeypatch.setattr(wavespeed, 'resolve_model_choice', model_choice)


def _mounted(model, body):
    if (model, body.get('aspect_ratio'), body.get('resolution'), len(body.get('images') or [])) != (EDIT, '3:4', '4k', 1):
        return None
    return RESULT.read_bytes(), {'pixels': HISTORIC['capture']['pixels'], 'origin': 'historical-paid-full-capture'}


shared.Script = Planner
shared.mounted_result = _mounted


async def test_native_sunburst_4k_quote_and_execution(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch, tmp_path):
    assert MODE in {'baseline', 'success', 'stock', 'unavailable', 'top-level', 'price-rise'}
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [
        PIN[key] for key in ('head', 'tree', 'dist')]
    assert sha256(SOURCE.read_bytes()).hexdigest() == CASE['source_sha256'] == HISTORIC['source_sha256']
    assert sha256(RESULT.read_bytes()).hexdigest() == HISTORIC['capture']['sha256']
    assert urlsplit(os.environ['WAVESPEED_BASE_URL']).hostname == '127.0.0.1'
    monkeypatch.setenv('WAVESPEED_API_KEY', 'local-fixture-only')
    _add_flare_models(monkeypatch)
    mock_ws['price'][EDIT] = COST
    shared.write_settings(**{
        'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True, 'llm_mode': 'official', 'llm_provider': 'deepseek',
        'agent-credits-usd': 2.0, 'agent-budget-loop': True, 'memory-enabled': False, 'proactive-memory': False,
        'proactive-skills': False, 'proactive-review': False,
    })
    if MODE in {'baseline', 'success'}:
        # Hold only the edit default constant on both pins. The stock edit categories still run.
        config = json.loads(Path(wavespeed.CURATED).read_text())
        config['features']['image_edit']['default'] = EDIT
        path = tmp_path / 'curated-models.json'
        path.write_text(json.dumps(config))
        monkeypatch.setattr(wavespeed, 'CURATED', str(path))
    evidence = {'pin': PIN, 'mode': MODE, 'edit_default': wavespeed.load_config()['features']['image_edit']['default'],
                'fixture': 'scripted loopback planner and supplier using archived historical paid PNG',
                'historical_input_sha256': CASE['source_sha256'], 'historical_output_sha256': HISTORIC['capture']['sha256'],
                'native_http': [], 'relays': [], 'resolved_edits': [], 'external_provider_spend_usd': 0}
    planner, _, blocked = scripted_llm
    _observe_relay(monkeypatch, evidence)
    terminal = []
    broadcast = bot_turns.broadcast

    def record(event, body):
        if event == 'turn_done':
            terminal.append({'status': body.get('status'), 'self_check': body.get('self_check')})
        return broadcast(event, body)

    monkeypatch.setattr(bot_turns, 'broadcast', record)
    chat = None
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def record_response(response):
            endpoint = urlsplit(response.url).path.rsplit('/', 1)[-1]
            if response.request.method == 'POST' and endpoint in {'send', 'answer', 'run'}:
                evidence['native_http'].append({'endpoint': endpoint, 'status': response.status})

        page.on('response', record_response)
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-new').click()
            await expect(page.locator('.ca-composer__input')).to_be_visible(timeout=15000)
            await expect(page.get_by_test_id('composer-skill-chip')).to_have_count(0)
            await shared._bind_open_project(page)
            monkeypatch.setattr(mcp_commands, '_open_pages', lambda: dict(mcp_commands._pages))
            await page.locator('.lm-loader').wait_for(state='detached')
            limits = urljoin(page.url, '/api/comfyart/wavespeed/confirm')
            agreed = await page.request.put(limits, data={'confirm_credits': 0})
            assert agreed.ok and (await agreed.json())['confirm_credits'] == 0
            await page.locator('.ca-composer__foot input[type=file]').set_input_files(str(SOURCE))
            await page.locator('.ca-composer [data-testid="composer-capsule"]').wait_for(timeout=15000)
            source_shapes = [shape['id'] for shape in await shared.canvas_images(page)]
            composer = page.locator('.ca-composer__input')
            await composer.fill(CASE['brief'])
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as sent:
                await composer.press('Enter')
            response = await sent.value
            assert response.ok
            [ref] = response.request.post_data_json['refs']
            source = await page.request.get(urljoin(page.url, ref['src']))
            assert source.ok and sha256(await source.body()).hexdigest() == CASE['source_sha256']
            chat = urlsplit(response.url).path.split('/')[-2]
            card = await shared.wait_card(page, chat)
            [quote] = shared.pending_quote(chat)
            [line] = quote['lines']
            evidence['quote'] = {'text': line['text'], 'source': line['source'], 'total': quote['total'],
                                 'before_start_price_probes': [_price_summary(body) for body in mock_ws['quotes']]}
            assert line['source'] == 'quote' and LABEL in line['text'] and 'Sunburst' in line['text'], line
            assert len(mock_ws['quotes']) == 1 and quote['total'] == '18 积分'
            assert evidence['quote']['before_start_price_probes'] == [
                {'model': EDIT, 'resolution': '4k', 'aspect_ratio': '3:4', 'ref_count': 1, 'quality': None}]
            assert not mock_ws['uploads'] and not mock_ws['submits']
            await card.screenshot(path=str(OUT / '01-approved-sunburst-quote.png'))
            if MODE == 'unavailable':
                preferences = page.locator('.ca-composer .ca-modelprefs__btn')
                await preferences.click()
                menu = page.locator('.ca-menu.ca-modelprefs')
                auto = menu.get_by_role('switch')
                await expect(auto).to_have_attribute('aria-checked', 'true')
                await auto.click()
                await expect(auto).to_have_attribute('aria-checked', 'false')
                sunburst = menu.get_by_role('checkbox', name=re.compile(r'^GPT Image 2\.6 Sunburst\b'))
                flare = menu.get_by_role('checkbox', name=re.compile(r'^GPT Image 2\.6 Flare\b'))
                await expect(sunburst).to_be_enabled()
                await flare.check()
                await sunburst.uncheck()
                await expect(flare).to_be_checked()
                await expect(sunburst).not_to_be_checked()
                evidence['preference_after_quote'] = {'auto': False, 'disabled': EDIT.replace('/edit', '/text-to-image'),
                                                      'other_available': 'openai/gpt-image-2.6-flare/text-to-image'}
                await page.screenshot(path=str(OUT / '02-sunburst-disabled-before-start.png'))
                await preferences.click()
                assert not mock_ws['uploads'] and not mock_ws['submits']
            if MODE == 'price-rise':
                mock_ws['price'][EDIT] = .20
                evidence['fixture_prices_usd'] = {'before_start': COST, 'fresh_post_approval': .20}
            approved = await shared.confirm(page, card, quote['ask_id'])
            evidence['start'] = {'native_http': approved['status'], 'selected': approved['body']['selected']}
            assert await shared._wait(lambda: terminal, timeout=45)
            # Record the actual Local/MCP tool reply without retaining signed paths or IDs.
            replies = [b for b in shared.block_list(chat) if b.get('type') == 'tool_result' and str(b.get('name', '')).endswith('generate_image')]
            if replies:
                message = replies[-1]['text']
                try:
                    structured = json.loads(message)
                except ValueError:
                    evidence['stored_tool_reply'] = message
                else:
                    evidence['stored_tool_reply'] = {key: structured.get(key) for key in ('kind', 'status', 'submitted', 'generation_succeeded', 'charged')}
            after = [row for row in await shared.canvas_images(page) if row['id'] not in source_shapes]
            if MODE in {'unavailable', 'price-rise'}:
                assert not mock_ws['uploads'] and not mock_ws['submits'] and not after
                kind = 'approved_model_changed' if MODE == 'unavailable' else 'approved_price_changed'
                [relay] = evidence['relays']
                rejection = relay['response']
                assert rejection['kind'] == kind and rejection['submitted'] is False and rejection['charged'] is False, rejection
                calls = [row['status'] for row in evidence['native_http'] if row['endpoint'] == 'run']
                assert calls == ([] if MODE == 'unavailable' else [409]), calls
                await expect(page.locator('.ca-chat')).to_contain_text('这次图片编辑未提交，也未扣费。请重新报价并确认开始。', timeout=12000)
                await page.screenshot(path=str(OUT / f'03-{kind}.png'))
            else:
                [(model, wire)] = mock_ws['submits']
                assert model == EDIT, f'Approved {EDIT} but submitted {model}'
                assert (wire['resolution'], wire['aspect_ratio'], wire.get('quality')) == ('4k', '3:4', None)
                [relay] = evidence['relays']
                assert relay['edit_model'] == relay['approved_model'] == EDIT, relay
                assert terminal[-1]['status'] == 'done' and planner.delivered and planner.delivered.get('placed'), terminal
                await page.get_by_text(FINISH, exact=True).last.wait_for(timeout=12000)
                [upload] = wire['images']
                assert len(mock_ws['uploads']) == 1 and mock_ws['uploads'][upload]['sha256'] == CASE['source_sha256']
                assert all(_price_summary(body) == evidence['quote']['before_start_price_probes'][0] for body in mock_ws['quotes'])
                [output] = after
                assert output['id'] in planner.delivered['shapes']
                result = await page.request.get(urljoin(page.url, output['src']))
                assert result.ok
                raw = await result.body()
                with Image.open(BytesIO(raw)) as image:
                    assert image.format == 'PNG'
                    pixels = image.size
                assert list(pixels) == HISTORIC['capture']['pixels']
                output_sha = sha256(raw).hexdigest()
                assert output_sha == HISTORIC['capture']['sha256']
                evidence['delivery'] = {'placed': len(after), 'actual_pixels': list(pixels), 'sha256': output_sha}
                await page.evaluate('()=>{window.__caEditor.selectNone();window.__caEditor.zoomToFit({animation:{duration:0}})}')
                image = page.locator(f'.tl-shape[data-shape-id="{output["id"]}"] img.tl-image')
                await expect(image).to_be_visible()
                await image.evaluate('image => image.decode()')
                await page.screenshot(path=str(OUT / '02-historical-full-capture-placed.png'))
            assert not blocked and not shared.pending_quote(chat)
            assert [row for row in evidence['native_http'] if row['endpoint'] == 'answer'] == [{'endpoint': 'answer', 'status': 202}]
            evidence['passed'] = True
        finally:
            evidence.update(terminal=terminal, planner_calls=planner.calls,
                            planner_model_location='quote-step' if MODE == 'top-level' else 'quote-and-generate-arguments',
                            price_requests=[_price_summary(body) for body in mock_ws['quotes']],
                            supplier_uploads=list(mock_ws['uploads'].values()),
                            supplier_generation_posts=[{'model': model, 'resolution': body.get('resolution'),
                                'aspect_ratio': body.get('aspect_ratio'), 'size': body.get('size'),
                                'ref_count': len(body.get('images') or []) + bool(body.get('image'))}
                                for model, body in mock_ws['submits']],
                            external_request_attempts=len(blocked))
            shared.save('receipt.json', evidence)
            if not evidence.get('passed'):
                await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000)
            if chat and (active := bot_turns.ACTIVE_TURNS.get(chat)):
                active.handle.stop_requested = True
                bot_asks.cancel_chat_asks(chat)
                await shared._wait(lambda: chat not in bot_turns.ACTIVE_TURNS, timeout=5)
            await browser.close()
