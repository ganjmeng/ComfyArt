"""Frozen SONA user input and real Chromium, with localhost model and image servers."""
from copy import deepcopy
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode, urlsplit

from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import _attached

ROOT = Path(__file__).resolve().parent
OUT = Path(os.environ['SONA_OUT'])
PINS = json.loads(Path(os.environ['SONA_PINS']).read_text())
HEAD, TREE, DIST = (PINS[k] for k in ('head', 'tree', 'dist'))
SKILL = 'product-website'
FROZEN = json.loads((ROOT / 'frozen-brief.json').read_text())
BRIEF = FROZEN['brief']
REPLAY_MANIFEST = Path(os.environ['SONA_ORIGINALS_MANIFEST'])
ROLE_NAMES = ('anchor', 'hero', 'benefits', 'specifications')
REPLAY_ASSETS = json.loads(REPLAY_MANIFEST.read_text())
assert set(REPLAY_ASSETS) == set(ROLE_NAMES)
SOURCE_BYTES = {}
for name in ROLE_NAMES:
    item = REPLAY_ASSETS[name]
    source = REPLAY_MANIFEST.parent / item['file']
    assert source.parent == REPLAY_MANIFEST.parent and source.name.startswith('supplier-')
    bits = source.read_bytes()
    assert sha256(bits).hexdigest() == item['sha256']
    with Image.open(io.BytesIO(bits)) as original:
        assert original.format == 'PNG' and list(original.size) == item['pixels']
    SOURCE_BYTES[name] = bits
SEED_PATH = REPLAY_MANIFEST.parent / REPLAY_ASSETS['anchor']['file']
SEED = SOURCE_BYTES['anchor']
SEED_SHA = REPLAY_ASSETS['anchor']['sha256']
MODE = os.environ['SONA_MODE']
assert MODE in ('anchored', 'early-missing-ref', 'uploaded', 'wrong-upload-ref', 'wrong-anchor-mode', 'uploaded-continue')
ANCHOR_MODES = {'anchored', 'wrong-anchor-mode'}
LOOSE_MODES = {'wrong-upload-ref', 'uploaded-continue'}
UPLOAD_MODES = LOOSE_MODES | {'uploaded'}
NEGATIVE_MODES = {'early-missing-ref', 'wrong-upload-ref', 'wrong-anchor-mode'}
FINISH = '官网分区视觉稿已放上画布。未实测的规格均标注为概念示例。'
REJECTED = '这三个分区保留到产品来源确认之后。'
ASK = FROZEN['ask_fixture']
PROMPTS = json.loads((ROOT / 'prompt-plan.json').read_text())
ANCHOR = {'skill': SKILL, 'count': 1, 'stage': 1, 'ratio': '4:3', 'prompt': PROMPTS['anchor']}
SECTIONS = tuple(zip(('首屏 Hero', '核心卖点', '规格对比'), PROMPTS['sections'], strict=True))


class Sona:
    def __init__(self):
        self.phase = 0
        self.offsets = []
        self.issued = []
        self.anchor_shape = None
        self.followup = [{'tool': 'generate_image', 'text': title,
                          'arguments': {'skill': SKILL, 'count': 1, 'stage': 2, 'ratio': '16:9', 'prompt': prompt}}
                         for title, prompt in SECTIONS]
        self.sent = 0
        self.waited = []
        self.output_ids = {}
        self.finished = 0
        self.resumed = False
        self.before_sections = None
        self.decoy_ref = None

    def command(self, tool, args):
        index = len(self.issued)
        self.issued.append({'tool': tool, 'arguments': deepcopy(args)})
        reply = shared._calls((tool, args))
        for choice in reply['choices']:
            for call in choice['message']['tool_calls']:
                call['id'] = f'sona-{index}-{call["id"]}'
        return reply

    def use_reference(self, shape, *, proposed=None, mode='content'):
        assert shape.startswith(('shape:', 'loose:')), shape
        self.anchor_shape = shape
        for step in self.followup:
            step['arguments'].update(refs=[proposed or shape], ref_modes=[mode])

    def quote_sections(self):
        self.before_sections = self.wire_counts()
        self.phase = 7 if MODE in NEGATIVE_MODES else 6
        return self.command('quote_plan', {'steps': self.followup})

    def respond(self, messages):
        if self.phase == 0:
            self.phase = 1
            return self.command('skill', {'action': 'read', 'name': SKILL})
        if self.phase == 1:
            phrases = ('product-website', 'quote_plan', 'conceptual example data')
            context = shared._messages_text(messages)
            off = (shared._last_tool_json(messages, 'next_offset') or {}).get('next_offset')
            if not all(value in context for value in phrases) and off and off not in self.offsets:
                self.offsets.append(off)
                return self.command('skill', {'action': 'read', 'name': SKILL, 'offset': off})
            assert all(value in context for value in phrases), context[-1400:]
            self.phase = 2
            return self.command('ask_user', ASK)
        if self.phase == 2:
            if MODE in UPLOAD_MODES:
                attachments = list(dict.fromkeys(x['id'] for x in _attached(messages)))
                if MODE == 'wrong-upload-ref':
                    assert attachments == ['loose:0'] and self.decoy_ref, attachments
                    self.use_reference(attachments[0], proposed=self.decoy_ref)
                else:
                    [attachment] = attachments
                    if MODE == 'uploaded-continue':
                        assert self.resumed and attachment == 'loose:0', attachments
                    self.use_reference(attachment)
                return self.quote_sections()
            if MODE == 'early-missing-ref':
                return self.quote_sections()
            self.phase = 3
            return self.command('quote_plan', {'steps': [{'tool': 'generate_image', 'text': '产品基准锚点', 'arguments': ANCHOR}]})
        if self.phase == 3:
            self.phase = 4
            return self.command('generate_image', ANCHOR)
        if self.phase == 4:
            self.phase = 5
            [anchor_id] = shared._all_ids(messages)
            return self.command('wait_generation', {'ids': [anchor_id]})
        if self.phase == 5:
            [row] = shared._last_tool_json(messages, 'results')['results']
            assert row['placed']
            [shape] = row['shapes']
            self.use_reference(shape, mode='style' if MODE == 'wrong-anchor-mode' else 'content')
            return self.quote_sections()
        if self.phase == 7:
            self.finished += 1
            return shared._reply(REJECTED)
        if self.sent < len(self.followup):
            args = self.followup[self.sent]['arguments']
            self.sent += 1
            return self.command('generate_image', args)
        if self.waited and self.waited[-1] not in self.output_ids:
            [result] = shared._last_tool_json(messages, 'results')['results']
            assert result['id'] == self.waited[-1] and result['placed']
            [placed] = result['shapes']
            self.output_ids[result['id']] = placed
        ids = shared._all_ids(messages)[int(MODE in ANCHOR_MODES):]
        assert len(ids) == 3, ids
        left = [holder for holder in ids if holder not in self.waited]
        if left:
            self.waited.append(left[0])
            return self.command('wait_generation', {'ids': left[:1]})
        self.finished += 1
        return shared._reply(FINISH)


def image_fixture(task, ratio, index):
    assert MODE == 'anchored'
    assert task == f'task{index+1}' and ratio == ('4:3' if index == 0 else '16:9')
    return SOURCE_BYTES[ROLE_NAMES[index]]



@pytest.fixture(autouse=True)
def seed_local_replay(monkeypatch):
    monkeypatch.setattr(shared, 'Script', Sona, raising=False)
    monkeypatch.setattr(shared, 'mount_image', image_fixture, raising=False)
    monkeypatch.setattr(shared, 'SIZES', {'4:3': (2048, 1536), '16:9': (2048, 1152)})
    monkeypatch.setattr(shared, 'OUT', OUT)


async def loose_upload(page, origin, name, contents):
    response = await page.request.post(origin + '/api/upload/image', multipart={
        'image': {'name': name, 'mimeType': 'image/png', 'buffer': contents},
        'subfolder': 'comfyart', 'type': 'input',
    })
    assert response.status == 200
    stored = await response.json()
    url = '/api/view?' + urlencode({'filename': stored['name'], 'subfolder': stored['subfolder'], 'type': stored['type']})
    saved = await page.request.get(origin + url)
    assert saved.status == 200 and sha256(await saved.body()).digest() == sha256(contents).digest()
    return url


def decoy_image():
    buf = io.BytesIO()
    Image.new('RGB', (640, 480), '#704038').save(buf, 'PNG')
    return buf.getvalue()


def quote_results(chat):
    return [block for block in shared.block_list(chat)
            if block.get('type') == 'tool_result' and block.get('name') == 'quote_plan']


async def open_skill(page, local_app, script):
    urls = []
    if MODE in LOOSE_MODES:
        app = urlsplit(local_app)
        origin = f'{app.scheme}://{app.netloc}'
        urls.append(await loose_upload(page, origin, 'sona-source-original.png', SEED))
        if MODE == 'wrong-upload-ref':
            script.decoy_ref = await loose_upload(page, origin, 'sona-unrelated.png', decoy_image())
        query = urlencode({'project': f'sona-{MODE}', 'new': '1', 'skill': SKILL, 'mode': 'agent',
                           'ask': BRIEF, 'ref': urls}, doseq=True)
        await page.goto(local_app + '?' + query)
        await page.wait_for_function('(n) => document.querySelectorAll("[data-loose]").length === n', arg=len(urls))
    else:
        await page.goto(local_app)
        await page.get_by_test_id('rail-skills').click()
        tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
        await tile.scroll_into_view_if_needed()
        await tile.hover()
        await tile.get_by_test_id('skills-card-try').click()
    await page.get_by_test_id('composer-skill-chip').wait_for(timeout=12000)
    assert not await page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]').count()
    await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
    if urls:
        assert not await shared.canvas_images(page)
    await shared._bind_open_project(page)
    if MODE == 'uploaded':
        await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(SEED_PATH))
        await page.locator('.ca-composer__chips [data-testid="user-ref-chip"]').wait_for(timeout=15000)
    return urls


async def continue_uploaded_turn(page, chat, script, terminal, wire_counts):
    from ComfyArt.api.providers import ensure_run_store

    assert await shared._wait(lambda: bool(terminal) and chat not in shared.bot_turns.ACTIVE_TURNS, timeout=25)
    store = ensure_run_store()
    [paused] = store.list_runs(chat_id=chat)
    assert paused['status'] == 'paused' and paused['goal'] == BRIEF and wire_counts() == [0, 0, 0]
    assert paused['stop']['reason'] == 'hard_cap', paused['stop']
    user_messages = [message['blocks'] for message in shared.chat_store.list_messages(chat) if message['role'] == 'user']
    [original] = [blocks for blocks in user_messages if any(x.get('text') == BRIEF for x in blocks)]
    [original_ref] = [block for block in original if block.get('type') == 'image']
    assert original_ref['shape'] == 'loose:0' and original_ref['url'].startswith('/api/view?')
    retained = paused['state']['input_image_source']
    assert retained['ref_id'] == original_ref['shape'] and retained['src'] == original_ref['url']
    assert retained['digest'] == SEED_SHA
    await page.screenshot(path=str(OUT / '02-paused-before-quote.png'))
    script.resumed = True
    shared.write_settings(**{'bot-max-steps': 12})
    async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith(f"/{paused['id']}/continue")) as event:
        await page.locator('.ca-run .ca-panel__primary').last.click()
    response = await event.value
    payload = await response.json()
    body = response.request.post_data_json or {}
    assert response.status == 200 and payload['run_id'] == paused['id']
    assert not any(k in body for k in ('refs', 'text', 'goal_text')), body
    current_user_messages = [message for message in shared.chat_store.list_messages(chat) if message['role'] == 'user']
    assert sum(any(x.get('text') == BRIEF for x in message['blocks']) for message in current_user_messages) == 1
    return {'http_status': response.status, 'request': body, 'run_id': paused['id'], 'original_reference': original_ref,
            'checkpoint_image_source': retained,
            'price_submit_upload_before_continue': [0, 0, 0]}


async def verify_before_price_refusal(page, chat, script, data, terminal, wire_counts, blocked):
    anchors_before_bad_quote = int(MODE in ANCHOR_MODES)
    valid_asks = {item['ask_id'] for item in data['start']}
    assert await shared._wait(lambda: bool(terminal) or any(
        card['ask_id'] not in valid_asks for card in shared.pending_quote(chat)), timeout=25)
    assert not shared.pending_quote(chat), 'invalid proposal reached a paid confirmation'
    assert terminal, 'terminal event should follow the quote refusal'
    prior = script.before_sections
    assert prior is not None and wire_counts() == prior and prior[1:] == [anchors_before_bad_quote, 0]
    assert bool(prior[0]) == bool(anchors_before_bad_quote)
    refusals = quote_results(chat)[anchors_before_bad_quote:]
    errors = [str(block.get('text')) for block in refusals if block.get('status') == 'error']
    assert any(message.startswith('[tool error]') for message in errors), refusals
    if MODE != 'early-missing-ref':
        assert any(script.anchor_shape in message for message in errors), errors
    data.update(rejected_quote=refusals, price_submit_upload_after_invalid=wire_counts(), extra_paid_approvals=0,
                final_canvas=await shared.canvas_images(page))
    assert len(data['final_canvas']) == anchors_before_bad_quote and not blocked
    await page.screenshot(path=str(OUT / '05-quote-refused.png'))


async def test_frozen_sona(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [HEAD, TREE, DIST]
    shared._add_flare_models(monkeypatch)
    script, llm, blocked = scripted_llm

    def wire_counts():
        return [len(mock_ws[k]) for k in ('quotes', 'submits', 'uploads')]

    script.wire_counts = wire_counts
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2.0,
                             'bot-max-steps': 2 if MODE == 'uploaded-continue' else 30,
                             'agent-wall-time-min': 4, 'agent-budget-loop': True,
                             'memory-enabled': False, 'proactive-memory': False, 'proactive-skills': False,
                             'proactive-review': False})
    terminal = []
    broadcast = shared.bot_turns.broadcast

    def observe(event, payload):
        if event == 'turn_done':
            terminal.append(payload.copy())
        broadcast(event, payload)

    monkeypatch.setattr(shared.bot_turns, 'broadcast', observe)
    data = {'head': HEAD, 'tree': TREE, 'dist': DIST, 'mode': MODE, 'brief': BRIEF, 'start': []}
    chat = None
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            urls = await open_skill(page, local_app, script)
            monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
            composer = page.locator('.ca-composer__input')
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as response:
                await composer.press('Enter')
            sent = await response.value
            assert sent.status == 200
            data['send'] = sent.request.post_data_json
            chat = urlsplit(sent.url).path.split('/')[-2]
            if MODE in LOOSE_MODES:
                assert [r['id'] for r in data['send']['refs']] == [f'loose:{i}' for i in range(len(urls))]
                assert [r['src'] for r in data['send']['refs']] == urls
            dock = await shared.wait_dock(page, timeout=30000)
            data['intake'] = await shared.read_page(dock)
            assert data['intake']['block_count'] == 3 and data['intake']['selected'] == [0, 0, 0]
            assert wire_counts() == [0, 0, 0]
            await dock.screenshot(path=str(OUT / '01-intake.png'), animations='disabled')
            for i, option in enumerate((1, 2, 0)):
                await shared.select_on_block(dock, i, option)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as response:
                await dock.get_by_role('button', name=re.compile('提交')).click()
            answered = await response.value
            assert answered.status == 202
            data['intake_answer'] = answered.request.post_data_json
            assert {k: v['selected'][0] for k, v in data['intake_answer']['answers'].items()} == FROZEN['frozen_choice']
            if MODE == 'uploaded-continue':
                data['continue_request'] = await continue_uploaded_turn(page, chat, script, terminal, wire_counts)
                assert await shared._wait(lambda: len(terminal) > 1 or shared.pending_quote(chat), timeout=15)
                assert shared.pending_quote(chat), (terminal[-1], quote_results(chat), wire_counts())

            has_first_quote = MODE not in NEGATIVE_MODES or MODE in ANCHOR_MODES
            if has_first_quote:
                card = await shared.wait_card(page, chat)
                first = shared.pending_quote(chat)[0]
                data['first_quote'] = first
                assert not mock_ws['submits']
                assert len(first['lines']) == (1 if MODE in ANCHOR_MODES else 3)
                if MODE == 'uploaded':
                    data['uploaded_before_start'] = await shared.canvas_images(page)
                    assert [row['id'] for row in data['uploaded_before_start']] == [script.anchor_shape]
                await card.screenshot(path=str(OUT / '03-first-quote.png'))
                data['start'].append(await shared.confirm(page, card, first['ask_id']))
            if MODE == 'anchored':
                next_card = await shared.wait_card(page, chat, exclude=first['ask_id'])
                next_quote = shared.pending_quote(chat)[0]
                placed = await shared.canvas_images(page)
                assert len(placed) == 1 and placed[0]['id'] == script.anchor_shape
                assert placed[0]['pixels'] == REPLAY_ASSETS['anchor']['pixels'] and len(next_quote['lines']) == 3
                assert len(mock_ws['submits']) == 1 and not mock_ws['uploads']
                data.update(section_quote=next_quote, anchor_before_second_start=placed)
                await next_card.screenshot(path=str(OUT / '04-section-quote.png'))
                data['start'].append(await shared.confirm(page, next_card, next_quote['ask_id']))

            if MODE in NEGATIVE_MODES:
                await verify_before_price_refusal(page, chat, script, data, terminal, wire_counts, blocked)
                data['observed'] = True
                return

            required_turns = 2 if MODE == 'uploaded-continue' else 1
            assert await shared._wait(lambda: len(terminal) >= required_turns, timeout=45), 'run did not finish'
            assert terminal[-1]['status'] == 'done', terminal[-1]
            assert script.finished == 1 and not blocked
            assert len(script.output_ids) == 3
            await page.get_by_text(FINISH, exact=True).wait_for(timeout=8000)
            await page.evaluate('() => { window.__caEditor.zoomToFit({animation:{duration:0}}) }')
            await page.screenshot(path=str(OUT / '05-final-canvas.png'), mask=[page.get_by_test_id('ws-balance')])
            data['final_canvas'] = await shared.canvas_images(page)
            expected = [shared.EDIT] * 3
            if MODE == 'anchored':
                expected.insert(0, shared.STILL)
            assert [model for model, _ in mock_ws['submits']] == expected
            payloads = [payload for _, payload in mock_ws['submits']]
            assert len(data['final_canvas']) == len(expected) + int(MODE == 'uploaded')
            assert len({item['src'] for item in data['final_canvas']}) == len(data['final_canvas'])
            assert [item['aspect_ratio'] for item in payloads] == (['4:3', '16:9', '16:9', '16:9'] if MODE == 'anchored' else ['16:9'] * 3)
            assert 1 <= len(mock_ws['uploads']) <= 3
            assert all(len(item['images']) == 1 and mock_ws['uploads'][item['images'][0]]['sha256'] == SEED_SHA
                       for item in payloads[int(MODE == 'anchored'):])
            assert wire_counts() == [6, 4, 3]
            identifiers = [script.anchor_shape, *[script.output_ids[key] for key in script.waited]]
            placed_by_id = {row['id']: row for row in data['final_canvas']}
            data['verified_assets'] = {}
            for role, identifier in zip(ROLE_NAMES, identifiers, strict=True):
                shape = placed_by_id[identifier]
                original = REPLAY_ASSETS[role]
                assert shape['pixels'] == original['pixels']
                app = urlsplit(local_app)
                request = await page.request.get(f'{app.scheme}://{app.netloc}'+shape['src'])
                assert request.ok and sha256(await request.body()).hexdigest() == original['sha256']
                data['verified_assets'][role] = {'pixels':original['pixels'],'sha256':original['sha256']}
            data['verified_supplier_upload_count'] = len(mock_ws['uploads'])
            data['observed'] = True
        finally:
            if not data.get('observed'):
                await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000)
            data.update(provider=mock_ws, model_attempts=llm, script=script.issued, browser_terminal=terminal,
                        price_submit_upload_before_sections=script.before_sections, verified_ref=script.anchor_shape,
                        external_request_attempts=blocked, transcript=shared.block_list(chat) if chat else [])
            shared.save('evidence.json', data)
            await browser.close()
