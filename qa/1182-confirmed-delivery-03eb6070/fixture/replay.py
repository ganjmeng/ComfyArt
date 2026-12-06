"""#1182 native Local-agent and Chromium replay for complete and incomplete delivery."""
from copy import deepcopy
from functools import partial
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import _PLAN_REFUSE
from test_a_class_fullapp_e2e_911 import _attached
from test_product_packaging_flow import CALL

OUT = Path(os.environ['PACKAGING_QA_OUT'])
VARIANT = os.environ['PACKAGING_QA_MODE']
assert VARIANT in {'complete', 'missing'}
MISSING_OUTER_BOX = VARIANT == 'missing'
PIN = json.loads(Path(os.environ['PACKAGING_QA_PINS']).read_text())
ROOT = Path(os.environ['PACKAGING_QA_ARCHIVE_DIR'])
CASE = json.loads((Path(__file__).resolve().parent / 'frozen-case.json').read_text())
SKILL, BRIEF = 'product-to-packaging', CASE['user_text']
UPLOAD = ROOT / CASE['input_file']
ORIGINAL = UPLOAD.read_bytes()
assert sha256(ORIGINAL).hexdigest() == CASE['input_sha256']
ROWS = [row for group in CASE['quotes'] for row in group['rows']]
ASSET_BY_ROLE = {row['role']: (ROOT / row['mock_output']).read_bytes() for row in ROWS}
for row in ROWS:
    assert sha256(ASSET_BY_ROLE[row['role']]).hexdigest() == row['mock_output_sha256']
ANSWERS = {q: info['selected'] for q, info in CASE['answers'].items()}
TITLES = ['产品主视觉锚点', '包装核心三件延展']
LABELS = ['产品主视觉锚点', '外盒', '瓶标', '内托']
PROMPTS = [
    '【产品锚点】同一张画面呈现真实滴管瓶和包装关键视觉。沿用上传图中的品类与瓶型，琥珀棕配暖沙白。',
    '【外盒】展示外盒结构、开合和正侧背多角度。保持选定的琥珀棕暖沙白包装体系及滴管瓶识别。',
    '【瓶标】贴近瓶身展示瓶标正面层级与识别。沿用锚点的配色、材质和品牌处理。',
    '【内托】展示开盒后的内托与滴管瓶贴合关系。沿用锚点的配色、材质和包装系统。',
]
FINISH = '已交付主视觉、外盒、瓶标和内托四张包装图，原产品图留在画布上。'
EXPECTED_PLACED = [row['role'] for row in ROWS if not (MISSING_OUTER_BOX and row['role'] == 'outer-box')]


def mounted_result(model, body):
    prompt = str(body.get('prompt') or '')
    row = next((r for r, intended in zip(ROWS, PROMPTS, strict=True) if intended.split('】')[0] + '】' in prompt), None)
    if not row or model != CASE['model'] or body.get('aspect_ratio') != row['ratio'] or body.get('resolution') != '2k':
        return None
    return ASSET_BY_ROLE[row['role']], {'role': row['role'], 'pixels': row['mock_output_pixels'], 'ratio': row['ratio']}


def generate_args(index, refs):
    return {'skill': SKILL, 'count': 1, 'ratio': ROWS[index]['ratio'],
            'refs': refs, 'ref_modes': ['content'] * len(refs), 'prompt': PROMPTS[index]}


class Packaging:
    def __init__(self, *, missing_outer_box):
        self.missing_outer_box = missing_outer_box
        self.phase = 'skill'
        self.issued = []
        self.product = None
        self.anchor = None
        self.answer = None
        self.extensions = []
        self.attempted = []
        self.waited = []
        self.failed = []
        self.anchor_holder = None
        self.seen_holders = set()
        self.finished = False

    def call(self, name, arguments):
        reply = shared._calls((name, arguments))
        reply['choices'][0]['message']['tool_calls'][0]['id'] = f'packaging-{len(self.issued)}'
        self.issued.append({'tool': name, 'arguments': deepcopy(arguments)})
        return reply

    def plan(self, active):
        return self.call('update_plan', {'steps': [
            {'text': title, 'status': 'done' if index < active else 'active' if index == active else 'pending'}
            for index, title in enumerate(TITLES)
        ]})

    def quote(self, indices):
        return self.call('quote_plan', {'steps': [
            {'text': LABELS[i], 'tool': 'generate_image', 'arguments': self.arguments(i)} for i in indices
        ]})

    def arguments(self, index):
        return generate_args(index, [self.product, self.anchor] if index else [self.product])

    def next_extension(self):
        if len(self.attempted) == 3:
            self.finished = True
            self.phase = 'finished'
            if self.failed:
                return shared._reply('已将成功的包装图放到画布。未交付的部分保留待处理。')
            return shared._reply(FINISH)
        index = len(self.attempted) + 1
        self.attempted.append(index)
        self.phase = 'extension_dispatch'
        args = self.arguments(index)
        if self.missing_outer_box and ROWS[index]['role'] == 'outer-box':
            # Change only the submit after its Start. The native quote gate must refuse
            # it before the supplier sees a request, and the quoted obligation stays open.
            args['prompt'] += '\n这是未列入原报价的构图修改。'
        return self.call('generate_image', args)

    def respond(self, messages):
        if self.phase == 'skill':
            assert BRIEF in shared._messages_text(messages)
            self.phase = 'ask'
            return self.call('skill', {'action': 'read', 'name': SKILL})
        if self.phase == 'ask':
            [self.product] = list(dict.fromkeys(row['id'] for row in _attached(messages)))
            assert self.product.startswith('shape:'), self.product
            self.phase = 'answer'
            return self.call('ask_user', deepcopy(CALL['zh']))
        if self.phase == 'answer':
            received = shared._last_tool_json(messages, 'answers')
            assert {key: item['selected'] for key, item in received['answers'].items()} == ANSWERS, received
            self.answer = received['answers']
            self.phase = 'quote_anchor'
            return self.plan(0)
        if self.phase == 'quote_anchor':
            self.phase = 'generate_anchor'
            return self.quote([0])
        if self.phase == 'generate_anchor':
            self.phase = 'wait_anchor'
            return self.call('generate_image', self.arguments(0))
        if self.phase == 'wait_anchor':
            [self.anchor_holder] = shared._all_ids(messages)
            self.seen_holders.add(self.anchor_holder)
            self.phase = 'after_anchor'
            return self.call('wait_generation', {'ids': [self.anchor_holder]})
        if self.phase == 'after_anchor':
            [row] = shared._last_tool_json(messages, 'results')['results']
            assert row['placed'] and row['generation_succeeded'], row
            [self.anchor] = row['shapes']
            self.waited.append({'role': 'anchor', 'result': row})
            self.phase = 'quote_extensions'
            return self.plan(1)
        if self.phase == 'quote_extensions':
            self.phase = 'generate_extensions'
            return self.quote([1, 2, 3])
        if self.phase == 'generate_extensions':
            return self.next_extension()
        if self.phase == 'extension_dispatch':
            index = self.attempted[-1]
            holders = [holder for holder in shared._all_ids(messages) if holder not in self.seen_holders]
            if not holders:
                # Do not retry or change the approved arguments after a real tool rejection.
                message = next((m.get('content') for m in reversed(messages) if m.get('role') == 'tool'), '')
                self.failed.append({'role': ROWS[index]['role'], 'tool_reply': str(message)})
                return self.next_extension()
            [holder] = holders
            self.seen_holders.add(holder)
            self.phase = 'extension_wait'
            return self.call('wait_generation', {'ids': [holder]})
        if self.phase == 'extension_wait':
            role = ROWS[self.attempted[-1]]['role']
            [row] = shared._last_tool_json(messages, 'results')['results']
            if row.get('placed'):
                self.waited.append({'role': role, 'result': row})
            else:
                self.failed.append({'role': role, 'tool_reply': row})
            return self.next_extension()
        return shared._reply(FINISH if not self.failed else '已有包装图放在画布，缺失部分未重试。')


@pytest.fixture(autouse=True)
def configure_replay(monkeypatch):
    monkeypatch.setattr(shared, 'Script', partial(Packaging, missing_outer_box=MISSING_OUTER_BOX), raising=False)
    monkeypatch.setattr(shared, 'mounted_result', mounted_result, raising=False)


async def fetch_canvas_png(page, shape, expected_pixels):
    response = await page.request.get(urljoin(page.url, shape['src']))
    assert response.ok and list(shape['pixels']) == expected_pixels
    raw = await response.body()
    with Image.open(BytesIO(raw)) as im:
        assert list(im.size) == expected_pixels
    return raw


async def capture_pending_quote(page, chat, data, filename):
    card = await shared.wait_card(page, chat)
    [quote] = shared.pending_quote(chat)
    data['quotes'].append(quote)
    await card.screenshot(path=str(OUT / filename))
    return card, quote


def assert_terminal_delivery(result, renders, *, missing_outer_box):
    check = result['self_check']
    missing = int(missing_outer_box)
    assert {k: check.get(k) for k in ('self_check', 'kind', 'expected', 'generated', 'placed', 'missing')} == {
        'self_check': 'fail' if missing else 'pass', 'kind': 'image', 'expected': 4,
        'generated': 4 - missing, 'placed': 4 - missing, 'missing': missing,
    }, result
    assert sorted(check['placed_ids']) == sorted(r['shape']['id'] for r in renders)
    stop = (result.get('run') or {}).get('stop') or {}
    if not missing:
        assert result['status'] == 'done' and stop.get('code') == 'done', result
        return
    assert stop.get('sub') == 'self_check_failed', result
    assert result['status'] != 'done', result
    named_missing = {k: v for k, v in check.items() if k.startswith('missing') and k != 'missing'}
    terminal_text = str(result.get('error') or '')
    assert '外盒' in json.dumps(named_missing, ensure_ascii=False) or re.search(
        r'(?:缺|未交付|未完成)[^\n。.!！]{0,90}外盒', terminal_text,
    ), {'missing_fields': named_missing, 'terminal_error': terminal_text}


async def test_packaging_delivery_1182(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [
        PIN[key] for key in ('head', 'tree', 'dist')]
    script, requests, blocked = scripted_llm
    terminal, decisions, provider_route = [], [], []
    real_broadcast = shared.bot_turns.broadcast
    real_route = canvas.quote_route

    def broadcast(event, payload):
        if event == 'turn_done':
            terminal.append(payload.copy())
        return real_broadcast(event, payload)

    def observe_route(action, args, *positionals, **keywords):
        chosen = real_route(action, args, *positionals, **keywords)
        if action == 'generate_image' and args.get('skill') == SKILL:
            provider_route.append({'arguments': deepcopy(args), 'position': keywords.get('position'),
                                   'routed': deepcopy(chosen)})
        return chosen

    monkeypatch.setattr(shared.bot_turns, 'broadcast', broadcast)
    monkeypatch.setattr(canvas, 'quote_route', observe_route)
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2.0,
                             'bot-max-steps': 30, 'agent-wall-time-min': 4, 'agent-budget-loop': True,
                             'memory-enabled': False, 'proactive-memory': False, 'proactive-skills': False,
                             'proactive-review': False})
    data = {'candidate': PIN, 'case': f'1182-{VARIANT}', 'brief': BRIEF,
            'quotes': [], 'starts': [], 'browser_http': decisions}
    chat = None
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path='/usr/bin/chromium')
        ctx = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        await ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def observe_browser(response):
            path = urlsplit(response.url).path
            if response.request.method == 'POST' and re.search(r'/send$|/answer$|/wavespeed/run$|/mcp_command_result$', path):
                decisions.append({'path': path, 'status': response.status, 'body': response.request.post_data_json or {}})

        page.on('response', observe_browser)
        page.on('pageerror', lambda error: data.setdefault('page_errors', []).append(str(error)))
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
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(UPLOAD))
            await page.locator('.ca-composer__chips [data-testid="user-ref-chip"]').wait_for(timeout=15000)
            [uploaded] = await shared.canvas_images(page)
            assert await fetch_canvas_png(page, uploaded, CASE['input_pixels']) == ORIGINAL
            data['uploaded'] = {**uploaded, 'sha256': CASE['input_sha256'], 'bytes': len(ORIGINAL)}
            composer = page.locator('.ca-composer__input')
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as event:
                await composer.press('Enter')
            sent = await event.value
            data['send'] = sent.request.post_data_json
            assert sent.status == 200 and [r['id'] for r in data['send']['refs']] == [uploaded['id']]
            chat = urlsplit(sent.url).path.split('/')[-2]

            card = await shared.wait_dock(page, timeout=22000)
            snap = await shared.read_page(card)
            assert snap['block_count'] == 3 and snap['selected'] == [0, 0, 0]
            assert all(snap['placeholders']) and '护肤精华油' in snap['labels'][0][0]
            assert all(component in snap['labels'][2][0] for component in ('外盒', '瓶标', '内托'))
            assert '琥珀棕' in snap['labels'][1][0] and '暖沙白' in snap['labels'][1][0]
            data['initial_card'] = snap
            assert not mock_ws['quotes'] and not mock_ws['submits'] and not mock_ws['uploads']
            await card.screenshot(path=str(OUT / '01-question.png'))
            for i in range(3):
                await shared.select_on_block(card, i, 0)
            await card.get_by_test_id('question-body').evaluate('el => { el.scrollTop = el.scrollHeight }')
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as event:
                await card.get_by_role('button', name=re.compile('提交')).click()
            answered = await event.value
            data['answer'] = answered.request.post_data_json
            assert answered.status == 202 and {k: v['selected'] for k, v in data['answer']['answers'].items()} == ANSWERS

            cost, first = await capture_pending_quote(page, chat, data, '02-anchor-quote.png')
            assert len(first['lines']) == 1 and not mock_ws['submits']
            data['first_quote_routes'] = deepcopy(provider_route)
            data['starts'].append(await shared.confirm(page, cost, first['ask_id']))

            cost, second = await capture_pending_quote(page, chat, data, '03-extension-quote.png')
            assert len(second['lines']) == 3 and len(mock_ws['submits']) == 1
            assert all(str(line.get('text') or '').startswith(label)
                       for line, label in zip(second['lines'], LABELS[1:], strict=True))
            [anchor] = [image for image in await shared.canvas_images(page) if image['id'] == script.anchor]
            assert await fetch_canvas_png(page, anchor, ROWS[0]['mock_output_pixels']) == ASSET_BY_ROLE['anchor']
            data['at_extension_quote'] = {'anchor': anchor, 'upstream_submit_count': len(mock_ws['submits'])}
            data['second_quote_routes'] = deepcopy(provider_route[len(data['first_quote_routes']):])
            await page.screenshot(path=str(OUT / '04-anchor-and-quote.png'))
            data['starts'].append(await shared.confirm(page, cost, second['ask_id']))

            assert await shared._wait(lambda: terminal, timeout=45)
            [result] = [row for row in terminal if row['chat_id'] == chat]
            data['terminal_check'] = result['self_check']
            images = await shared.canvas_images(page)
            assert uploaded['id'] in {row['id'] for row in images}
            renders = []
            for item in script.waited:
                [shape] = [image for image in images if image['id'] in item['result']['shapes']]
                row = next(row for row in ROWS if row['role'] == item['role'])
                content = await fetch_canvas_png(page, shape, row['mock_output_pixels'])
                assert content == ASSET_BY_ROLE[row['role']]
                renders.append({'role': row['role'], 'shape': shape, 'sha256': sha256(content).hexdigest()})
            data['generated_canvas_assets'] = renders
            await page.evaluate('() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }')
            await page.screenshot(path=str(OUT / '05-final-observed.png'))
            failure = page.locator('.ca-run[data-key="stuck:self_check_failed"]').last
            if await failure.count():
                await failure.wait_for()
                data['visible_stop'] = await failure.inner_text()
                await failure.screenshot(path=str(OUT / '06-self-check.png'))
            assert not blocked and script.finished and len(data['starts']) == 2
            assert len({row['ask_id'] for row in data['starts']}) == 2
            assert not shared.pending_quote(chat)
            assert len([row for row in script.issued if row['tool'] == 'ask_user']) == 1

            quotes = [row['routed'] for row in data['second_quote_routes'] if row['routed']]
            ratios = [inputs.get('aspect_ratio', inputs.get('ratio')) for _, inputs in quotes]
            data['acceptance'] = {'extension_quote_ratios': ratios, 'placed_roles': [row['role'] for row in renders],
                                  'failed_roles': [row['role'] for row in script.failed]}
            assert ratios == ['4:3'] * 3, ratios
            assert len(mock_ws['submits']) == len(EXPECTED_PLACED)
            assert data['acceptance']['placed_roles'] == EXPECTED_PLACED
            assert len(images) == len(EXPECTED_PLACED) + 1, images  # including the original
            if MISSING_OUTER_BOX:
                assert data['acceptance']['failed_roles'] == ['outer-box']
                [refusal] = script.failed
                assert any(copy in refusal['tool_reply'] for copy in _PLAN_REFUSE.values()), refusal
            else:
                assert not script.failed

            expected = [CASE['input_sha256'], ROWS[0]['mock_output_sha256']]
            for role, (model, body) in zip(EXPECTED_PLACED, mock_ws['submits'], strict=True):
                row = next(row for row in ROWS if row['role'] == role)
                assert model == CASE['model'] and body['aspect_ratio'] == row['ratio'] and body['resolution'] == '2k'
                assert mounted_result(model, body)[1]['role'] == role
                assert [mock_ws['uploads'][url]['sha256'] for url in body['images']] == (
                    expected[:1] if role == 'anchor' else expected)
            assert_terminal_delivery(result, renders, missing_outer_box=MISSING_OUTER_BOX)
            if MISSING_OUTER_BOX:
                assert data.get('visible_stop'), 'The browser did not render the self-check stop card.'
            else:
                await page.get_by_text(FINISH, exact=True).last.wait_for(timeout=8000)
            data['observed'] = True
        finally:
            if not data.get('observed'):
                try:
                    await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000)
                except Exception as error:
                    data['diagnostic_capture_error'] = str(error)
            data.update(upstream=mock_ws, scripted_model_requests=requests, script=script.issued, model_answer=script.answer,
                        model_product_shape=script.product, model_anchor_shape=script.anchor, paid_failures=script.failed,
                        wait_results=script.waited, quote_route_calls=provider_route, terminal=terminal,
                        external_request_attempts=blocked, transcript=shared.block_list(chat) if chat else [])
            shared.save('evidence.json', data)
            await browser.close()
