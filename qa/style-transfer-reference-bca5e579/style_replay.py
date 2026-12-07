"""Archived #14 style-only shelf test through native Chromium and loopback agents."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward
import reference_panel_replay as shelf
from test_a_class_fullapp_e2e_911 import _attached
from test_e2e_fullapp_982 import _add_flare_models
from ComfyArt.api import bot_asks, wavespeed

OUT = Path(os.environ['PACKAGING_QA_OUT'])
ARCHIVE = Path(os.environ['STYLE_ARCHIVE'])
CASE = json.loads(Path(os.environ['STYLE_CASE']).read_text())
SKILL, BRIEF = CASE['skill'], CASE['brief']
RAW_ROOT = ARCHIVE / 'qa/pr1077-b8219f1f'
REFERENCE = ARCHIVE / '911/style-transfer/style-ref-original.png'
OUTPUT = RAW_ROOT / 'originals/01-ws_7cf2267e0789_0.png'
SOURCE_SHA = CASE['evidence']['files'][0]['sha256']
OUTPUT_SHA = CASE['evidence']['files'][2]['sha256']
MODEL = 'openai/gpt-image-2.6-flare/edit'
ROLE_NOTE = '这张图只作风格参考，保留靛蓝与赭黄、网点和纸纹。主体改为手冲咖啡器具，不沿用鹤或树枝，不加文字。'
STYLE_HINT = 'Use only the visual style, palette and rendering of image 1, not its content.'
TITLE = '3:4 手冲咖啡静物（只迁移参考图风格）'
APPROVAL_COPY = '这个技能每次付费生成都需要你确认'
OLD_THRESHOLD_COPY = '达到了你设置的'
HISTORIC_CHARGE = CASE['evidence']['receipts'][1]['checks']
PRICE_USD = HISTORIC_CHARGE['generation.cost_usd']
VISIBLE_CREDITS = HISTORIC_CHARGE['quoted_credits']
[HISTORIC_TOOL] = [row['input'] for row in json.loads((RAW_ROOT / 'tool-uses.json').read_text()) if row['name'] == 'generate_image']
PROMPT = HISTORIC_TOOL['prompt']


class StylePlanner:
    def __init__(self):
        self.phase = 'skill'
        self.issued = []
        self.waited = None
        self.requested_roles = []

    def call(self, tool, arguments, phase):
        self.phase = phase
        self.issued.append(tool)
        reply = shared._calls((tool, arguments))
        reply['choices'][0]['message']['tool_calls'][0]['id'] = f'style-replay-{len(self.issued)}'
        return reply

    def respond(self, messages):
        if self.phase == 'skill':
            visible = shared._messages_text(messages)
            assert BRIEF in visible and ROLE_NOTE in visible
            [image] = list({row['id']: row for row in _attached(messages)}.values())
            assert image['id'] == 'loose:0' and image['n'] == 1
            return self.call('skill', {'action': 'read', 'id': SKILL}, 'quote')
        args = {'skill': SKILL, 'count': 1, 'ratio': '3:4', 'prompt': PROMPT,
                'refs': ['loose:0'], 'ref_modes': ['style']}
        if self.phase == 'quote':
            skill = json.loads(messages[-1]['content'])
            assert skill['id'] == SKILL
            if skill.get('has_more'):
                return self.call('skill', {'action': 'read', 'id': SKILL, 'offset': skill['next_offset']}, 'quote')
            self.requested_roles.append({'tool': 'quote_plan', 'reference': 'loose:0', 'mode': 'style'})
            return self.call('quote_plan', {'steps': [{'text': TITLE, 'tool': 'generate_image', 'arguments': args}]}, 'generate')
        if self.phase == 'generate':
            self.requested_roles.append({'tool': 'generate_image', 'reference': 'loose:0', 'mode': 'style'})
            return self.call('generate_image', args, 'wait')
        if self.phase == 'wait':
            [holder] = json.loads(messages[-1]['content'])['ids']
            return self.call('wait_generation', {'ids': [holder]}, 'complete')
        assert self.phase == 'complete'
        [self.waited] = shared._last_tool_json(messages, 'results')['results']
        self.phase = 'closed'
        if self.waited.get('placed'):
            return shared._reply('已落板一张手冲咖啡风格迁移图。原图仅作为风格参考。')
        return shared._reply('成品尚未落板。')


@pytest.fixture(autouse=True)
def mount_archives(monkeypatch, fresh_user_dir):
    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines()
    assert actual == [shelf.PIN[k] for k in ('head', 'tree', 'dist')]
    original = OUTPUT.read_bytes()
    assert sha256(original).hexdigest() == OUTPUT_SHA
    assert sha256(REFERENCE.read_bytes()).hexdigest() == SOURCE_SHA
    frozen_prompt = CASE['evidence']['receipts'][0]['checks']['comfyart.actual_agent_prompt_sha256']
    assert sha256(PROMPT.encode()).hexdigest() == frozen_prompt
    assert HISTORIC_TOOL['ref_modes'] == ['style']
    _add_flare_models(monkeypatch)
    monkeypatch.setattr(shared, 'Script', StylePlanner, raising=False)
    shared.write_settings(**shelf.PROFILE)

    def result(model, body):
        if (model, body.get('aspect_ratio'), body.get('resolution')) == (MODEL, '3:4', '2k') and len(body.get('images') or []) == 1:
            return original, {'role': 'historical-style-transfer-output', 'pixels': [1664, 2224]}
        return None

    monkeypatch.setattr(shared, 'mounted_result', result, raising=False)


async def test_style_reference_shelf(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    planner, _, blocked = scripted_llm
    # Use only an explicit local HTTP price fixture. No external key enters the test.
    assert urlsplit(os.environ['WAVESPEED_BASE_URL']).hostname in {'127.0.0.1', '::1', 'localhost'}
    monkeypatch.setenv('WAVESPEED_API_KEY', 'offline-fixture-only')
    mock_ws['price'][MODEL] = PRICE_USD
    threshold = wavespeed.confirm_usd()
    assert PRICE_USD < threshold
    evidence = {'pin': shelf.PIN, 'brief': BRIEF, 'reference_note': ROLE_NOTE,
                'fixture': 'native Chromium/MCP, scripted planner, loopback supplier returns historical ComfyArt PNG',
                'external_provider_charges_usd': 0, 'native_http': []}
    terminals = []
    broadcast = shared.bot_turns.broadcast
    chat = None

    def capture(event, payload):
        if event == 'turn_done':
            terminals.append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(shared.bot_turns, 'broadcast', capture)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path='/usr/bin/chromium')
        page = await shelf.setup_page(browser, {'width': 1440, 'height': 900}, ws_forward)
        page.on('response', lambda r: evidence['native_http'].append((urlsplit(r.url).path.rsplit('/', 1)[-1], r.status))
                if r.request.method == 'POST' and urlsplit(r.url).path.endswith(('/send', '/answer', '/wavespeed/run')) else None)
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-skills').click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id('skills-card-try').click()
            await expect(page.get_by_test_id('composer-skill-chip')).to_be_visible()
            assert not await page.get_by_test_id('skill-run-dialog').count()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
            await page.locator('.lm-loader').wait_for(state='detached')
            await page.locator('.ca-composer__foot input[type=file]').set_input_files(str(REFERENCE))
            panel, card = await shelf.one_reference_panel(page)
            capsule = shelf.loose_capsule(page)
            await expect(capsule).to_have_count(1)
            original_src = await capsule.locator('img').get_attribute('src')
            source = await page.request.get(urljoin(page.url, original_src))
            assert source.ok and sha256(await source.body()).hexdigest() == SOURCE_SHA
            await card.get_by_test_id('project-reference-note').click()
            note = card.get_by_test_id('project-reference-note-input')
            await note.fill(ROLE_NOTE)
            await note.press('Enter')
            await expect(card.get_by_test_id('project-reference-note')).to_have_text(ROLE_NOTE)
            await card.locator('img').first.evaluate('img => img.decode()')
            assert not await shared.canvas_images(page)
            assert not mock_ws['quotes'] and not mock_ws['uploads'] and not mock_ws['submits'] and not evidence['native_http']
            await page.screenshot(path=str(OUT / '01-style-reference-prepared.png'))

            composer = page.locator('.ca-composer__input')
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as posted:
                await composer.press('Enter')
            sent = await posted.value
            assert sent.ok and sent.request.post_data_json['text'] == BRIEF
            [ref] = sent.request.post_data_json['refs']
            assert (ref['id'], ref['kind'], ref['src'], ref['notes']) == ('loose:0', 'image', original_src, ROLE_NOTE)
            chat = urlsplit(sent.url).path.split('/')[-2]
            assert shared.bot_turns.loose_src_map(chat) == {'loose:0': original_src}
            evidence['send'] = {'original_style_asset_sha256': SOURCE_SHA, 'ref_count': 1, 'reference_id': 'loose:0', 'role_note': True}
            quote_card = await shared.wait_card(page, chat)
            [quote] = shared.pending_quote(chat)
            [line] = quote['lines']
            evidence['before_start_diagnostic'] = {'line': line, 'total': quote['total'], 'wire_prices': mock_ws['quotes'][:],
                                                   'visible_prompt': await quote_card.inner_text()}
            assert TITLE in line['text'] and line['source'] == 'quote' and quote['price_state'] == 'quote'
            assert quote['total'] == f'{VISIBLE_CREDITS} 积分', quote
            assert len(mock_ws['quotes']) == 1, mock_ws['quotes']
            price_request = mock_ws['quotes'][0]
            assert price_request['model_id'] == MODEL, price_request
            assert price_request['input']['resolution'] == '2k', price_request
            assert price_request['input']['aspect_ratio'] == '3:4', price_request
            assert price_request['input']['images'] == ['ref-1'], price_request
            await expect(quote_card).to_contain_text(APPROVAL_COPY)
            await expect(quote_card).not_to_contain_text(OLD_THRESHOLD_COPY)
            assert not mock_ws['submits'] and not mock_ws['uploads']
            assert not await shared.canvas_images(page)
            evidence['quote'] = {'rows': 1, 'price_state': line['source'], 'credits': quote['total'],
                                 'free_provider_price_probes_before_start': len(mock_ws['quotes']),
                                 'http_fixture_price_usd': PRICE_USD, 'threshold_usd': threshold,
                                 'price_request': price_request, 'prompt': quote['prompt'],
                                 'media_uploads_before_start': 0, 'media_submits_before_start': 0}
            evidence.pop('before_start_diagnostic', None)
            await quote_card.screenshot(path=str(OUT / '02-one-native-style-quote.png'))
            approved = await shared.confirm(page, quote_card, quote['ask_id'])
            evidence['start'] = {'native_http': approved['status'], 'selected': approved['body']['selected']}
            assert await shared._wait(lambda: terminals, timeout=30)
            [terminal] = terminals
            assert terminal['status'] == 'done' and planner.waited and planner.waited['placed'], terminal
            assert not shared.pending_quote(chat) and not blocked
            assert len(mock_ws['uploads']) == len(mock_ws['submits']) == 1
            all_quote_requests = mock_ws['quotes']
            assert all(request == price_request for request in all_quote_requests), all_quote_requests
            evidence['quote']['free_provider_price_probes_total'] = len(all_quote_requests)
            evidence['supplier_event_order'] = [request['event'] for request in mock_ws['wire']]
            [(model, wire)] = mock_ws['submits']
            assert (model, wire['aspect_ratio'], wire['resolution']) == (MODEL, '3:4', '2k')
            [upload] = wire['images']
            assert wire['prompt'].startswith(PROMPT) and STYLE_HINT in wire['prompt']
            assert mock_ws['uploads'][upload]['sha256'] == SOURCE_SHA
            evidence['supplier'] = {'model': model, 'ratio': wire['aspect_ratio'], 'resolution': wire['resolution'],
                                    'uploads': len(mock_ws['uploads']), 'submits': len(mock_ws['submits']),
                                    'style_only_hint': True, 'reference': mock_ws['uploads'][upload],
                                    'historical_agent_prompt_sha256': sha256(PROMPT.encode()).hexdigest()}
            [output] = await shared.canvas_images(page)
            assert planner.waited['shapes'] == [output['id']] and output['pixels'] == [1664, 2224]
            response = await page.request.get(urljoin(page.url, output['src']))
            assert response.ok
            payload = await response.body()
            assert sha256(payload).hexdigest() == OUTPUT_SHA
            with Image.open(BytesIO(payload)) as image:
                assert image.format == 'PNG' and image.size == (1664, 2224)
            await page.evaluate('()=>{window.__caEditor.selectNone();window.__caEditor.zoomToFit({animation:{duration:0}})}')
            placed_image = page.locator(f'.tl-shape[data-shape-id="{output["id"]}"] img.tl-image')
            await expect(placed_image).to_be_visible()
            assert await placed_image.evaluate('async img => { await img.decode(); return img.naturalWidth; }') > 0
            assert not await page.locator('.lm-loader').count()
            assert evidence['native_http'] == [('send', 200), ('answer', 202), ('run', 200)], evidence['native_http']
            assert len([b for b in shared.block_list(chat) if b.get('kind') == 'plan_quote']) == 1
            assert not [b for b in shared.block_list(chat) if b.get('kind') == 'question']
            evidence['delivery'] = {'original_png_sha256': OUTPUT_SHA, 'mime': response.headers.get('content-type'),
                                     'pixels': output['pixels'], 'placed_canvas_images': 1, 'decoded': True}
            await page.screenshot(path=str(OUT / '03-style-output-canvas.png'))
            evidence['passed'] = True
        finally:
            evidence.update(external_provider_requests=len(blocked), tool_sequence=planner.issued,
                            reference_modes=planner.requested_roles)
            shared.save('receipt.json', evidence)
            if not evidence.get('passed'):
                await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000)
            if chat and (active := shared.bot_turns.ACTIVE_TURNS.get(chat)):
                active.handle.stop_requested = True
                bot_asks.cancel_chat_asks(chat)
                await shared._wait(lambda: chat not in shared.bot_turns.ACTIVE_TURNS, timeout=4)
            await browser.close()
