"""Replay the paid #29 board into the local native base gate or actual typography engine."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import numpy as np
from PIL import Image
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import _attached, _cancel_asks

OUT = Path(os.environ['YTBANNER_OUT'])
PIN = json.loads(Path(os.environ['YTBANNER_PINS']).read_text())
FROZEN = json.loads((Path(__file__).resolve().parent / 'frozen-brief.json').read_text())
SKILL, BRIEF, QUESTIONS, COPY = (FROZEN[k] for k in ('skill', 'brief', 'questions', 'copy'))
MODE = os.environ['YTBANNER_MODE']
assert MODE in ('base-cancel', 'base-compose') and os.environ.get('GATE') == '1'
assert not os.environ.get('WAVESPEED_API_KEY') and not os.environ.get('DEEPSEEK_API_KEY')
CANCEL_BASE = MODE == 'base-cancel'
IMPLICIT_BOARD = True
STAGE_LABELS = ['三方向选择板', '方向 A 无字底图与精确排版']
FINISH = '精确排版的频道横幅已放到画布，保留了三行频道信息。'
STRICT = (642, 551, 1918, 889)
HARD = (482, 509, 2078, 931)
SIZES = [[2048, 1152], [2048, 1152], [2560, 1440]]
VENDOR = re.compile(r'gpt\s*image|sunburst|wavespeed', re.I)


def archive_inputs():
    payloads, metadata = {}, {}
    for name in ('board', 'base'):
        known = FROZEN['lovart'][name]
        original = (Path(os.environ['YTBANNER_ARCHIVE_DIR']) / known['file']).read_bytes()
        assert sha256(original).hexdigest() == known['sha256']
        with Image.open(BytesIO(original)) as image:
            assert list(image.size) == known['pixels'] and image.format == 'PNG'
            rgb = image.convert('RGB')
        payloads[name] = original
        metadata[name] = {'archive_sha256': known['sha256'], 'supplied_sha256': sha256(original).hexdigest(),
                          'supplied_bytes': len(original), 'rgb_sha256': sha256(rgb.tobytes()).hexdigest()}
    return payloads, metadata


INPUTS, INPUT_META = archive_inputs()


def published_right_original():
    path = Path(os.environ['YTBANNER_RIGHT_RECEIPT'])
    frozen = path.read_bytes()
    row = json.loads(frozen)
    assert row['stage'] == 'three-direction-board' and row['candidate'] == PIN
    assert row['task'] == '49d200638d184c80ab5172f1520a615f' and row['canvas_matches_original']
    expected = 'd8854004c294c8d37ffb1e18ab3fe8b0553bbf2161210feb539ca6097643f2d5'
    assert row['original']['sha256'] == expected and row['original']['filename'] == 'supplier-original.png'
    original = path.with_name('supplier-original.png').read_bytes()
    assert sha256(original).hexdigest() == expected
    with Image.open(BytesIO(original)) as image:
        assert list(image.size) == row['original']['pixels'] == [2560, 1440] and image.format == 'PNG'
        image.verify()
    return original, sha256(frozen).hexdigest()


RIGHT_ORIGINAL, RIGHT_RECEIPT_SHA = published_right_original()
BOARD_PIXELS = [2560, 1440]


def ask_args(rows):
    questions = []
    for row in rows:
        options = [{'id': chr(ord('A') + i), 'label': label} for i, label in enumerate(row['options'])]
        if row['id'] == 'yt_direction':
            for option, section in zip(options, ('顶部', '中部', '底部'), strict=True):
                option.update(description=f'选择板{section}，沿用对应方向的结构')
        questions.append({**row, 'options': options, 'allow_other': True, 'preselect': False})
    return {'questions': questions}


class Loomi:
    def __init__(self):
        self.phase = 0
        self.issued = []
        self.waits = {}
        self.answers = []
        self.composition = None
        self.instructions_no_vendor = False

    def call(self, name, arguments):
        reply = shared._calls((name, arguments))
        reply['choices'][0]['message']['tool_calls'][0]['id'] = f'loomi-{len(self.issued)}'
        self.issued.append({'tool': name, 'arguments': arguments})
        return reply

    def plan(self, active):
        return self.call('update_plan', {'steps': [
            {'text': text, 'status': 'done' if index < active else 'active' if index == active else 'pending'}
            for index, text in enumerate(STAGE_LABELS)
        ]})

    def quote(self, active, args):
        self.generate = args
        return self.call('quote_plan', {'steps': [
            {'text': STAGE_LABELS[active], 'tool': 'generate_image', 'arguments': args},
        ]})

    def retain_wait(self, messages, role):
        doc = shared._last_tool_json(messages, 'results')
        assert doc and len(doc['results']) == 1, doc
        [row] = doc['results']
        self.waits[role] = row
        if not row.get('placed'):
            self.phase = 14
            return None
        [shape] = row['shapes']
        return shape

    def retain_answer(self, messages, rows):
        doc = shared._last_tool_json(messages, 'answers')
        assert doc and doc['status'] == 'answered' and {k: v['selected'] for k, v in doc['answers'].items()} == {
            q['id']: ['A'] for q in rows
        }, doc
        self.answers.append(doc['answers'])

    def respond(self, messages):
        phase = self.phase
        if phase < 13:
            self.phase += 1
        if phase == 0:
            assert BRIEF in shared._messages_text(messages) and not _attached(messages)
            return self.call('skill', {'action': 'read', 'name': SKILL})
        if phase == 1:
            skill = shared._last_tool_json(messages, 'instructions')
            assert skill and skill['id'] == SKILL
            self.instructions_no_vendor = not VENDOR.search(skill['instructions'])
            assert self.instructions_no_vendor
            return self.call('ask_user', ask_args(QUESTIONS[0]))
        if phase == 2:
            self.retain_answer(messages, QUESTIONS[0])
            return self.plan(0)
        if phase == 3:
            args = {'skill': SKILL, 'count': 1, 'ratio': '16:9',
                    'prompt': '为 Loomi Studio 做一张三方向选择板。上部品牌主导大留白，中部全画幅叙事，下部模块化工作流网格。明亮活泼，蓝色笔触和珊瑚色、奶油黄色点缀。文案仅「Loomi Studio」「AI 绘画教程 · 创意工作流」「每周二 / 周五更新」。'}
            if not IMPLICIT_BOARD:
                args['banner_stage'] = 'board'
            return self.quote(0, args)
        if phase in (4, 9):
            return self.call('generate_image', self.generate)
        if phase in (5, 10):
            holders = shared._all_ids(messages)
            assert len(holders) == (1 if phase == 5 else 2), holders
            return self.call('wait_generation', {'ids': holders[-1:]})
        if phase == 6:
            if not self.retain_wait(messages, 'board'):
                return shared._reply('方向板没有落到画布，先停在这里。')
            return self.call('ask_user', ask_args(QUESTIONS[1]))
        if phase == 7:
            self.retain_answer(messages, QUESTIONS[1])
            return self.plan(1)
        if phase == 8:
            [board] = self.waits['board']['shapes']
            return self.quote(1, {'skill': SKILL, 'banner_stage': 'base', 'count': 1, 'ratio': '16:9',
                                  'refs': [board], 'ref_modes': ['content'], **COPY,
                                  'prompt': '选定方向 A，品牌主导大留白。以所选方向板顶部为内容参考。只做无字底图，右侧保留蓝色颜料笔触与明亮点缀，左侧留白给后置精确排版。'} )
        if phase == 11:
            base = self.retain_wait(messages, 'base')
            if not base:
                return shared._reply('无字底图没有落到画布，先停在这里。')
            return self.call('compose_banner_text', {'skill': SKILL, 'base': base, 'brand_color': '#2F6BFF', **COPY})
        if phase == 12:
            self.composition = shared._last_tool_json(messages, 'all_inside_strict_core')
            if not self.composition:
                return shared._reply('精确排版未落到画布，先停在这里。')
            return self.plan(2)
        if phase == 13 and self.composition:
            return shared._reply(FINISH)
        return shared._reply('暂时没有新的横幅成品。')


def original_output(task, ratio, index):
    assert task == f'task{index + 1}' and ratio == '16:9' and index in (0, 1), (task, ratio, index)
    assert index == 0 or not CANCEL_BASE, 'Cancel must never fetch a base result'
    return RIGHT_ORIGINAL if index == 0 else INPUTS['base']


@pytest.fixture(autouse=True)
def configure_replay(monkeypatch):
    monkeypatch.setattr(shared, 'Script', Loomi, raising=False)
    monkeypatch.setattr(shared, 'mount_image', original_output, raising=False)


async def submit_ask(page, card):
    async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as event:
        await card.get_by_role('button', name=re.compile('提交')).click()
    answer = await event.value
    assert answer.status == 202
    return {'status': answer.status, 'request': answer.request.post_data_json}


async def handle_question(page, rows, stage):
    card = await shared.wait_dock(page, timeout=15000)
    first = await shared.read_page(card)
    assert first['prompts'][0] == rows[0]['prompt'] and all(n == 0 for n in first['selected']), first
    assert all(value is not None for value in first['placeholders']), first
    await card.screenshot(path=str(OUT / f'0{stage}-ask-first.png'), animations='disabled')
    snapshots = [first]
    if first['block_count'] == len(rows):
        for index in range(len(rows)):
            await shared.select_on_block(card, index, 0)
        await card.get_by_test_id('question-body').evaluate('el => { el.scrollTop = el.scrollHeight }')
    else:
        assert stage == 2 and first['block_count'] == 1, first
        await shared.select_on_block(card, 0, 0)
        await card.get_by_role('button', name=re.compile('下一步')).click()
        await card.get_by_text(rows[1]['prompt'], exact=True).wait_for(timeout=8000)
        second = await shared.read_page(card)
        assert second['block_count'] == 1 and second['selected'] == [0], second
        assert second['placeholders'][0] is not None
        snapshots.append(second)
        await card.screenshot(path=str(OUT / '02-ask-text-mode.png'), animations='disabled')
        await shared.select_on_block(card, 0, 0)
    answer = await submit_ask(page, card)
    assert {key: item['selected'] for key, item in answer['request']['answers'].items()} == {
        row['id']: ['A'] for row in rows
    }, answer
    return {'initial': snapshots, 'http': answer}


async def await_quote(page, chat, data, stage):
    card = await shared.wait_card(page, chat)
    [quote] = shared.pending_quote(chat)
    assert len(quote['lines']) == 1 and quote['price_state'] == 'quote'
    assert STAGE_LABELS[stage-1] in await card.inner_text()
    data['quotes'].append(quote)
    await card.screenshot(path=str(OUT / f'0{stage}-quote.png'))
    if CANCEL_BASE and stage == 2:
        await page.screenshot(path=str(OUT / '03-frozen-base-quote.png'))
        async with page.expect_response(lambda r: r.request.method == 'POST' and
                                                r.url.endswith(f"/{quote['ask_id']}/answer")) as event:
            await card.get_by_test_id('chat-inline-confirm-cancel').click()
        answer = await event.value
        assert answer.status == 202 and answer.request.post_data_json.get('selected') == ['cancel']
        data['cancel'] = {'stage': 2, 'status': answer.status, 'body': answer.request.post_data_json,
                          'ask_id': quote['ask_id']}
        return
    data['starts'].append(await shared.confirm(page, card, quote['ask_id']))


async def verify_direction_thumbnails(card, board, data):
    thumbnails = card.get_by_test_id('ask-option-thumb')
    assert await thumbnails.count() == 3
    data['direction_thumbnails'] = await thumbnails.evaluate_all('''async imgs => {
      await Promise.allSettled(imgs.map(img => img.decode()));
      return imgs.map(img => ({src: img.getAttribute('src'), complete: img.complete,
                               pixels: [img.naturalWidth, img.naturalHeight]}));
    }''')
    assert all(row['src'] == board['src'] and row['complete'] and row['pixels'] == board['pixels']
               for row in data['direction_thumbnails']), data['direction_thumbnails']


async def download(page, shape, expected_pixels):
    response = await page.request.get(urljoin(page.url, shape['src']))
    assert response.ok
    image = await response.body()
    with Image.open(BytesIO(image)) as decoded:
        assert list(decoded.size) == expected_pixels == shape['pixels']
    return image


def within(inner, outer):
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def verify_ink(base_png, final_png, composed):
    with Image.open(BytesIO(base_png)) as base, Image.open(BytesIO(final_png)) as final:
        before = np.asarray(base.convert('RGB').resize((2560, 1440), Image.Resampling.LANCZOS))
        after = np.asarray(final.convert('RGB'))
    diff = np.any(before != after, axis=2)
    ys, xs = np.nonzero(diff)
    assert len(xs)
    changed = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    assert within(changed, STRICT) and within(changed, HARD), changed
    lines = [line for line in composed['lines'] if line['text']]
    assert [line['role'] for line in lines] == ['channel', 'tagline', 'schedule'], lines
    assert [line['text'] for line in lines] == list(COPY.values()), lines
    for line in lines:
        left, top, right, bottom = line['ink_bbox']
        assert within(line['ink_bbox'], STRICT) and within(line['ink_bbox'], HARD), line
        assert diff[top:bottom, left:right].any(), line
    assert composed['all_inside_strict_core'] and composed['all_inside_hard_boundary']
    return {'diff_bbox': changed, 'changed_pixels': int(diff.sum()), 'strict_core': STRICT,
            'hard_boundary': HARD, 'text_area_clear': composed['text_area_clear'], 'ink': lines}


async def test_yt_banner_same_input(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines()
    assert actual == [PIN[k] for k in ('head', 'tree', 'dist')]
    script, attempts, blocked = scripted_llm
    terminal = []
    broadcast = shared.bot_turns.broadcast
    def observe(event, payload):
        if event == 'turn_done':
            terminal.append(payload.copy())
        broadcast(event, payload)

    def counts():
        return [len(mock_ws[key]) for key in ('quotes', 'submits', 'uploads')]

    monkeypatch.setattr(shared.bot_turns, 'broadcast', observe)
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2.0,
                             'bot-max-steps': 30, 'agent-wall-time-min': 4, 'agent-budget-loop': True,
                             'memory-enabled': False, 'proactive-memory': False, 'proactive-skills': False,
                             'proactive-review': False})
    data = {'candidate': PIN, 'brief': BRIEF, 'mode': MODE, 'implicit_board': IMPLICIT_BOARD, 'archive_pngs': INPUT_META,
            'asks': [], 'quotes': [], 'starts': [], 'browser_mcp_acks': [], 'canvas_media_http': []}
    chat = None
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN', service_workers='block')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        browser_rejected = []
        browser_started = []

        async def protect_cancel(route):
            req = route.request
            if req.method == 'POST' and (req.post_data_json or {}).get('selected') == ['start']:
                ask = data['quotes'][0]['ask_id'] if len(data['quotes']) == 1 else None
                if ask and not browser_started and urlsplit(req.url).path.endswith(f'/{ask}/answer'):
                    browser_started.append(ask)
                else:
                    browser_rejected.append(urlsplit(req.url).path)
                    await route.abort()
                    return
            await route.fallback()

        if CANCEL_BASE:
            await context.route('**/answer', protect_cancel)
        await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def capture_mcp(response):
            if response.request.method == 'POST' and response.url.endswith('/mcp_command_result'):
                data['browser_mcp_acks'].append({'status': response.status, 'body': response.request.post_data_json or {}})
            target = urlsplit(response.url)
            if target.path == '/api/view':
                data['canvas_media_http'].append({'status': response.status, 'resource_type': response.request.resource_type,
                                                  'path': target.path + '?' + target.query})

        page.on('response', capture_mcp)
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-skills').click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id('skills-card-try').click()
            await page.get_by_test_id('composer-skill-chip').wait_for(timeout=12000)
            assert not await page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]').count()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
            assert not await shared.canvas_images(page)
            await page.screenshot(path=str(OUT / '00-plaza-composer.png'))
            composer = page.locator('.ca-composer__input')
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as event:
                await composer.press('Enter')
            sent = await event.value
            data['send'] = sent.request.post_data_json
            assert sent.status == 200 and not data['send'].get('refs')
            chat = urlsplit(sent.url).path.split('/')[-2]
            assert await shared._wait(lambda: bool(script.issued) and script.issued[-1]['tool'] == 'ask_user', timeout=15)
            assert counts() == [0, 0, 0]
            data['asks'].append(await handle_question(page, QUESTIONS[0], 1))
            await await_quote(page, chat, data, 1)
            assert await shared._wait(lambda: bool(terminal) or 'board' in script.waits, timeout=20)
            assert script.waits.get('board', {}).get('placed'), script.waits
            [board] = await shared.canvas_images(page)
            assert [board['id']] == script.waits['board']['shapes']
            board_bytes = await download(page, board, BOARD_PIXELS)
            assert board_bytes == RIGHT_ORIGINAL
            assert not shared.pending_quote(chat)
            assert counts()[1:] == [1, 0]
            ask2 = await shared.wait_dock(page)
            await ask2.get_by_text(QUESTIONS[1][0]['prompt'], exact=True).wait_for(timeout=8000)
            data.update(board=board, provider_at_direction=counts())
            await page.screenshot(path=str(OUT / '02-board-and-direction.png'))
            await verify_direction_thumbnails(ask2, board, data)
            data['asks'].append(await handle_question(page, QUESTIONS[1], 2))
            await await_quote(page, chat, data, 2)
            [first_quote, second_quote] = [row['arguments']['steps'][0]['arguments'] for row in script.issued
                                           if row['tool'] == 'quote_plan']
            assert 'banner_stage' not in first_quote and not first_quote.get('refs')
            assert second_quote['banner_stage'] == 'base'
            assert second_quote['refs'] == [board['id']] and second_quote['ref_modes'] == ['content']
            assert second_quote['ratio'] == '16:9' and second_quote['count'] == 1
            [first_price, second_price] = mock_ws['quotes']
            assert first_price == {'model_id': shared.STILL, 'input': {'aspect_ratio': '16:9', 'resolution': '2k'}}
            assert second_price == {'model_id': shared.EDIT, 'input': {
                'aspect_ratio': '16:9', 'resolution': '2k', 'images': ['ref-1']}}
            if CANCEL_BASE:
                assert await shared._wait(lambda: terminal, timeout=25)
                assert terminal[-1]['run']['stop']['code']=='user_stop:quote_declined'
                assert counts()==[2,1,0] and len(data['starts'])==1 and len(browser_started)==1
                assert not shared.pending_quote(chat) and not browser_rejected and not blocked
                [original] = await shared.canvas_images(page)
                assert original==board and await download(page,original,BOARD_PIXELS)==board_bytes
                assert set(mock_ws['outputs'])=={'task1'} and not script.composition
                assert [row['tool'] for row in script.issued].count('generate_image')==1
                await page.get_by_text('已取消',exact=True).last.wait_for(timeout=8000)
                await page.screenshot(path=str(OUT/'04-base-cancel-kept-board.png'))
                data.update(observed=True,stage='base-cancel',right_paid_board_sha256=sha256(board_bytes).hexdigest(),
                            right_paid_board_receipt_sha256=RIGHT_RECEIPT_SHA,base_price_wire=second_price,
                            external_charge_usd='0',external_provider_requests=0,paid_base_output=False,
                            right_actual_directions_unchanged=True,replay_answer_provenance='Lovart archived A/A',
                            post_cancel_canvas=[original])
                return
            assert await shared._wait(lambda: terminal, timeout=45)
            images = await shared.canvas_images(page)
            data['final_canvas'] = images
            assert script.composition and script.composition['status'] == 'done' and script.composition['charged'] is False
            assert terminal[-1]['status'] == 'done', terminal
            got = {shape['id']: shape for shape in images}
            [base_id] = script.waits['base']['shapes']
            assert len(images) == 3 and set(got) == {board['id'], base_id, script.composition['id']}
            base_bytes = await download(page, got[base_id], SIZES[1])
            assert base_bytes == INPUTS['base']
            final_png = await download(page, got[script.composition['id']], SIZES[2])
            data['ink_audit'] = verify_ink(base_bytes, final_png, script.composition)
            (OUT / '06-final.png').write_bytes(final_png)
            data['final_png_sha256'] = sha256(final_png).hexdigest()
            assert [model for model, _ in mock_ws['submits']] == [shared.STILL, shared.EDIT]
            [(_, trace_board), (_, trace_base)] = mock_ws['submits']
            assert all(call.get('aspect_ratio') == '16:9' and call.get('resolution') == '2k' for call in (trace_board, trace_base))
            [[first_quote, second_quote], [first_generate, second_generate]] = [
                [call['arguments'] for call in script.issued if call['tool'] == tool]
                for tool in ('quote_plan', 'generate_image')
            ]
            first_proposal = first_quote['steps'][0]['arguments']
            base_proposal = second_quote['steps'][0]['arguments']
            expected_board_stage = None if IMPLICIT_BOARD else 'board'
            for call in (first_proposal, first_generate):
                assert ('banner_stage' in call) is not IMPLICIT_BOARD
                assert call.get('banner_stage') == expected_board_stage
            for call in (base_proposal, second_generate):
                assert call['banner_stage'] == 'base' and call['refs'] == [board['id']] and call['ref_modes'] == ['content']
            assert 'Direction board: ONE 16:9 image made of three stacked' in trace_board['prompt']
            assert not trace_board.get('images') and all(text not in trace_base['prompt'] for text in COPY.values())
            [uploaded] = trace_base['images']
            assert mock_ws['uploads'][uploaded]['sha256'] == sha256(board_bytes).hexdigest()
            assert len(data['starts']) == 2 and len(data['asks']) == 2 and len(mock_ws['uploads']) == 1 and not blocked
            assert not await page.locator('[data-testid="question-dock"] .ca-q').count()
            await page.get_by_text(FINISH, exact=True).last.wait_for(timeout=8000)
            await page.evaluate('() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }')
            await page.screenshot(path=str(OUT / '05-final-canvas.png'))
            data.update(observed=True,stage='base-compose',right_paid_board_sha256=sha256(board_bytes).hexdigest(),
                        right_paid_board_receipt_sha256=RIGHT_RECEIPT_SHA,base_price_wire=second_price,
                        replay_base_sha256=sha256(base_bytes).hexdigest(),replay_base_source='Lovart paid archival base',
                        external_charge_usd='0',external_provider_requests=0,paid_base_output=False,
                        right_actual_directions_unchanged=True,replay_answer_provenance='Lovart archived A/A')
        finally:
            if not data.get('observed'):
                await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000)
            data.update(wire_counts=counts(), upstream=mock_ws, model_attempts=attempts, script=script.issued,
                        model_answer_receipts=script.answers, instructions_no_vendor=script.instructions_no_vendor,
                        waits=script.waits, composition=script.composition, terminal=terminal,
                        external_request_attempts=blocked, browser_rejected_starts=browser_rejected,
                        transcript=shared.block_list(chat) if chat else [])
            shared.save('evidence.json', data)
            if chat:
                _cancel_asks(chat)
            await browser.close()
