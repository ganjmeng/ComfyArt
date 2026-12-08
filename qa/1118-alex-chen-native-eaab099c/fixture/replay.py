"""Run the frozen #37 staged UI with a scripted planner and a loopback supplier."""
import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageDraw
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import bot_asks, wavespeed
from ask_card_pages import is_submit_label
import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import _attached

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ['PACKAGING_QA_OUT'])
CASE = json.loads((HERE / 'case.json').read_text())
PIN = json.loads(Path(os.environ['LINKEDIN_PINS']).read_text())
QUOTE_MODE = os.environ.get('LINKEDIN_QUOTE_MODE', '')
ONE_BOARD = QUOTE_MODE == 'one-board-dry'
DELAY_SECONDS = int(os.environ.get('LINKEDIN_RESULT_DELAY', '0'))
if QUOTE_MODE in {'fenced-dry', 'official'}:
    from official_price import balance as quote_balance, install as quote_fence
INPUTS = Path(os.environ['LINKEDIN_REFERENCES'])
SKILL, MODEL = CASE['skill'], CASE['model']


def size_for(row):
    return '*'.join(map(str, row['pixels']))


def read_original(row, pixels):
    data = (INPUTS / row['file']).read_bytes()
    assert sha256(data).hexdigest() == row['sha256']
    with Image.open(BytesIO(data)) as image:
        assert list(image.size) == pixels
    return data


class Planner:
    def __init__(self):
        self.phase = 0
        self.issued = []
        self.waited = {}
        self.jobs = {}

    def call(self, tool, arguments):
        self.issued.append(tool)
        reply = shared._calls((tool, arguments))
        reply['choices'][0]['message']['tool_calls'][0]['id'] = f'linkedin-{len(self.issued)}'
        return reply

    def confirm_answers(self, messages, picks):
        answer = shared._last_tool_json(messages, 'answers')
        assert answer['status'] == 'answered'
        assert [row['selected'] for row in answer['answers'].values()] == [[x] for x in picks]

    def respond(self, messages):
        phase = self.phase
        self.phase += 1
        assert not _attached(messages), 'frozen intake requires abstract tech graphics with no portrait'
        board, final = CASE['board'], CASE['final']
        args = {name: {'skill': SKILL, 'count': 1, 'prompt': row['prompt'], 'ratio': row['ratio']}
                for name, row in [('board', board), ('final', final)]}
        if phase == 0:
            assert CASE['brief'] in shared._messages_text(messages)
            return self.call('skill', {'action': 'read', 'name': SKILL})
        if phase == 1:
            skill = shared._last_tool_json(messages, 'instructions')
            assert skill['id'] == SKILL and skill['output']['agent_plan'] is True
            assert set(skill['output']['ratio_pixels']) >= {'4:1', '4:3'}
            return self.call('ask_user', {'questions': CASE['questions']})
        if phase in (2, 7):
            if phase == 2:
                self.confirm_answers(messages, CASE['intake_answer'])
            else:
                self.confirm_answers(messages, [CASE['direction_answer']['id']])
            return self.call('update_plan', {'steps': [
                {'text': board['label'], 'status': 'active' if phase == 2 else 'done'},
                {'text': final['label'], 'status': 'pending' if phase == 2 else 'active'},
            ]})
        if phase in (3, 8):
            if phase == 3:
                role, row = 'board', board
            else:
                role, row = 'final', final
            return self.call('quote_plan', {'steps': [{
                'tool': 'generate_image', 'text': row['label'], 'arguments': args[role],
            }]})
        if phase in (4, 9):
            return self.call('generate_image', args['board' if phase == 4 else 'final'])
        if phase in (5, 10):
            role = 'board' if phase == 5 else 'final'
            latest = shared._last_tool_json(messages, 'ids')
            [job] = latest['ids']
            assert job not in self.jobs.values(), (role, job, self.jobs)
            self.jobs[role] = job
            return self.call('wait_generation', {'ids': [job], **({'timeout_s': DELAY_SECONDS + 40}
                                                            if ONE_BOARD and DELAY_SECONDS else {})})
        role = 'board' if phase == 6 else 'final'
        assert phase in (6, 11), phase
        [self.waited[role]] = shared._last_tool_json(messages, 'results')['results']
        assert self.waited[role]['status'] == 'done' and self.waited[role]['placed']
        if phase == 6:
            return self.call('ask_user', {'questions': [CASE['direction']]})
        return shared._reply('已将方向 C 的 LinkedIn 横幅放到画布。')


@pytest.fixture(autouse=True)
def archived_media(monkeypatch):
    board = read_original(CASE['board'], CASE['board']['pixels'])
    read_original(CASE['final'], CASE['final']['lovart_pixels'])
    image = Image.new('RGB', CASE['final']['pixels'], '#102d50')
    ImageDraw.Draw(image).text((820, 160), 'LOCAL 4:1 FIXTURE / ALEX CHEN', fill='white')
    buffer = BytesIO()
    image.save(buffer, 'PNG')
    final = buffer.getvalue()
    host = shared.host_fixture
    monkeypatch.setattr(host, 'MODELS', [m for m in host.MODELS if m['model_id'] != MODEL] + [host.FIXTURE[MODEL]])
    monkeypatch.setattr(shared, 'Script', Planner, raising=False)

    def result(model, body):
        if model != MODEL or set(body) - {'size', 'prompt', 'seed'}:
            return None
        for role, artwork, provenance in [('board', board, 'Lovart benchmark PNG fixture'), ('final', final, 'synthetic PNG fixture')]:
            row = CASE[role]
            if (body['size'], body['prompt']) == (size_for(row), row['prompt']):
                return artwork, {'role': role, 'pixels': row['pixels'], 'provenance': provenance}
        return None

    monkeypatch.setattr(shared, 'mounted_result', result, raising=False)


async def answer(page, state, card, questions, picks):
    snap = await shared.read_page(card)
    assert snap['prompts'] == [row['prompt'] for row in questions], snap
    for row, labels in zip(questions, snap['labels'], strict=True):
        assert labels[:len(row['options'])] == [option['label'] for option in row['options']]
    assert snap['selected'] == [0] * len(questions)
    assert await card.locator('.ca-q__block input.ca-q__input').count() == len(questions)
    await card.screenshot(path=str(OUT / f'{state}-unselected.png'))
    for i, (row, pick) in enumerate(zip(questions, picks, strict=True)):
        option_index = [option['id'] for option in row['options']].index(pick)
        block = card.locator('.ca-q__block').nth(i)
        option = block.locator('button.ca-q__opt').nth(option_index)
        await option.scroll_into_view_if_needed()
        await option.click(timeout=6000)
        await block.locator('button.ca-q__opt[data-on]').wait_for(timeout=5000)
    submit = card.locator('.ca-q__submit')
    body = card.locator('.ca-q__body')
    for _ in range(12):
        if await body.count():
            await body.evaluate('el => { el.scrollTop = el.scrollHeight }')
        text = (await submit.text_content() or '').strip()
        if is_submit_label(text):
            break
        if await submit.is_enabled():
            await submit.click(timeout=2000)
        await asyncio.sleep(0.1)
    assert is_submit_label((await submit.text_content() or '').strip())
    async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as submitted:
        await submit.click()
    result = await submitted.value
    assert result.status == 202
    assert [x['selected'] for x in result.request.post_data_json['answers'].values()] == [[x] for x in picks]
    return {'zero_preselected': True, 'selection': picks, 'http': result.status, 'card': snap}


async def decline(page, card, ask):
    async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith(f'/{ask}/answer')) as event:
        await card.get_by_test_id('chat-inline-confirm-cancel').click()
    response = await event.value
    assert response.status == 202 and response.request.post_data_json['selected'] == ['cancel']
    return {'http': response.status, 'selected': ['cancel']}


async def deliver(page, receipt, role, trusted_outputs):
    [shape] = receipt['shapes']
    [image] = [item for item in await shared.canvas_images(page) if item['id'] == shape]
    downloaded = await page.request.get(urljoin(page.url, image['src']))
    assert downloaded.ok
    payload = await downloaded.body()
    digest = sha256(payload).hexdigest()
    [record] = [row for row in trusted_outputs.values() if row['role'] == role]
    with Image.open(BytesIO(payload)) as img:
        assert img.format == 'PNG' and list(img.size) == image['pixels'] == CASE[role]['pixels']
    assert digest == record['sha256']
    return {'sha256': digest, 'pixels': image['pixels'], 'matches_fixture_bytes': True, 'provenance': record['provenance']}


@pytest.mark.parametrize('mode', ['board-cancel','direction-hold','final-cancel','final-start'])
async def test_frozen_alex_chen(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch, mode):
    out = OUT / mode
    out.mkdir()
    # Helpers use a common base directory. Each lane keeps its own result and screenshot paths.
    monkeypatch.setattr(shared, 'OUT', out)
    monkeypatch.setitem(globals(), 'OUT', out)
    mock_ws['price'][MODEL] = CASE['fixture_price_usd']
    script, requests, blocked = scripted_llm
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2.0,
                             'agent-budget-loop': True, 'memory-enabled': False, 'proactive-memory': False,
                             'proactive-skills': False, 'proactive-review': False})
    data = {'pins': PIN, 'brief': CASE['brief'], 'mode': mode, 'provider_scope': 'loopback only',
            'actual_provider_spend_usd': 0, 'browser_jobs': [], 'stages': {}, 'terminals': []}
    quote_mode = QUOTE_MODE
    fence = board_fence = None
    if ONE_BOARD:
        from one_board import BoardFence, verified_quote

        assert mode == 'direction-hold'
        row = CASE['board']
        scenario = {'scenario': 'linkedin-alex-chen-board-only',
                    'pins': PIN, 'role': row['label'], 'model': MODEL, 'tier': {'size': size_for(row)},
                    'pixels': row['pixels'], 'prompt_sha256': sha256(row['prompt'].encode()).hexdigest()}
        evidence = verified_quote(Path(os.environ['LINKEDIN_OFFICIAL_QUOTE']), CASE, scenario)
        mock_ws['price'][MODEL] = float(evidence['amount_usd'])
        board_fence = BoardFence(monkeypatch, out, scenario, evidence, delay_seconds=DELAY_SECONDS)
        data.update(scenario=scenario, verified_official_price=evidence)
    if quote_mode in {'fenced-dry', 'official'}:
        assert mode == 'board-cancel' and quote_mode in {'fenced-dry', 'official'}
        fence, official_attempts, unexpected = quote_fence(
            monkeypatch, out, MODEL, size_for(CASE['board']), official=quote_mode == 'official',
        )
        data['provider_scope'] = 'WaveSpeed pricing-only' if quote_mode == 'official' else 'loopback fenced'
        data['official_price_requested'] = quote_mode == 'official'
        # A different project's actual wallet job may overlap official quote-only validation.
        opening = await quote_balance() if quote_mode == 'fenced-dry' else None
    chat = None
    poll = wavespeed._poll_once
    data['poll_errors'] = []

    async def observed_poll(*args, **kwargs):
        try:
            return await poll(*args, **kwargs)
        except Exception as exc:
            data['poll_errors'].append({'type': type(exc).__name__, 'message': str(exc)})
            raise

    monkeypatch.setattr(wavespeed, '_poll_once', observed_poll)
    broadcast = shared.bot_turns.broadcast

    def capture(event, payload):
        if event == 'turn_done' and payload.get('chat_id') == chat:
            data['terminals'].append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(shared.bot_turns, 'broadcast', capture)
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium', args=['--disable-background-networking'])
        ctx = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN', service_workers='block')
        await ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        data['browser_errors'] = []
        page.on('pageerror', lambda exc: data['browser_errors'].append(str(exc)))
        page.on('console', lambda msg: data['browser_errors'].append(msg.text) if msg.type == 'error' else None)
        page.on('response', lambda r: data['browser_jobs'].append(r.status)
                if r.request.method == 'POST' and urlsplit(r.url).path.endswith('/wavespeed/run') else None)
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-skills').click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id('skills-card-try').click()
            await page.get_by_test_id('composer-skill-chip').wait_for()
            assert not await page.get_by_test_id('skill-run-dialog').count()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
            assert not await page.get_by_test_id('user-ref-chip').count()
            composer = page.locator('.ca-composer__input')
            await composer.fill(CASE['brief'])
            await page.screenshot(path=str(OUT / '00-composer.png'), mask=[page.get_by_test_id('ws-balance')])
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as event:
                await composer.press('Enter')
            sent = await event.value
            assert sent.ok
            chat = urlsplit(sent.url).path.split('/')[-2]
            question = await shared.wait_dock(page)
            assert not mock_ws['quotes'] and not mock_ws['submits'] and not mock_ws['uploads']
            data['intake'] = await answer(page, '01-intake', question, CASE['questions'], CASE['intake_answer'])

            previous = None
            for index, role in enumerate(['board', 'final'] if mode.startswith('final') else ['board']):
                row = CASE[role]
                quote_card = await shared.wait_card(page, chat, exclude=previous)
                [quote] = shared.pending_quote(chat)
                previous = quote['ask_id']
                [line] = quote['lines']
                assert quote['price_state'] == line['source'] == 'quote' and MODEL in line['text']
                assert len(mock_ws['submits']) == index and len(data['browser_jobs']) == index
                assert not mock_ws['uploads'] and not blocked
                price_wires = official_attempts if fence else mock_ws['quotes']
                matching = [x for x in price_wires if x['model_id'] == MODEL and x['input'].get('size') == size_for(row)]
                assert len(matching) == 1 and set(matching[0]['input']) == {'size'}, mock_ws['quotes']
                stage = data['stages'][role] = {'quote': quote, 'quote_wire': matching[0],
                                                'prompt_sha256': sha256(row['prompt'].encode()).hexdigest()}
                await quote_card.screenshot(path=str(OUT / f'{index + 2:02d}-{role}-quote.png'))
                if mode == f'{role}-cancel':
                    stage['cancel'] = await decline(page, quote_card, quote['ask_id'])
                    assert await shared._wait(lambda: any(t['run']['stop']['code'] == 'user_stop:quote_declined'
                                                          for t in data['terminals']), timeout=25)
                    assert len(mock_ws['submits']) == index and len(data['browser_jobs']) == index
                    break
                stage['start'] = await shared.confirm(page, quote_card, quote['ask_id'])
                assert await shared._wait(lambda: script.waited.get(role), timeout=DELAY_SECONDS + 32)
                assert script.waited[role]['status'] == 'done' and script.waited[role].get('placed'), script.waited[role]
                stage['delivery'] = await deliver(page, script.waited[role], role, mock_ws['outputs'])
                model, wire = mock_ws['submits'][index]
                assert model == MODEL and set(wire) <= {'size', 'prompt', 'seed'}, wire
                assert wire['size'] == size_for(row) and wire['prompt'] == row['prompt'], wire
                if role == 'board':
                    direction = await shared.wait_dock(page, timeout=10000)
                    snapshot = await shared.read_page(direction)
                    assert snapshot['prompts'] == [CASE['direction']['prompt']] and snapshot['selected'] == [0]
                    assert snapshot['labels'][0][:3] == [x['label'] for x in CASE['direction']['options']]
                    assert not shared.pending_quote(chat) and len(mock_ws['quotes']) == 1
                    await page.screenshot(path=str(OUT / '03-direction-stop.png'))
                    if mode == 'direction-hold':
                        data['direction'] = {'zero_preselected': True, 'selection': [], 'card': snapshot}
                    else:
                        data['direction'] = await answer(page, '03-direction', direction, [CASE['direction']],
                                                         [CASE['direction_answer']['id']])
                        data['direction']['meaning'] = CASE['direction_answer']['meaning']
            assert not blocked and not shared.pending_quote(chat) and not mock_ws['uploads']
            assert len(await shared.canvas_images(page)) == {'board-cancel': 0, 'direction-hold': 1,
                                                              'final-cancel': 1, 'final-start': 2}[mode]
            await page.screenshot(path=str(OUT / 'final-state.png'), mask=[page.get_by_test_id('ws-balance')])
            if board_fence:
                assert board_fence.confirmation == data['stages']['board']['start']['ask_id']
                assert board_fence.task and board_fence.marker.is_file()
                assert board_fence.original['sha256'] == data['stages']['board']['delivery']['sha256']
                assert len(mock_ws['submits']) == len(data['browser_jobs']) == 1
                assert len(mock_ws['quotes']) == 1 and data['direction']['selection'] == []
                if DELAY_SECONDS:
                    renewed = [row for row in board_fence.audit if row['event'] == 'lease_renewal' and row['held']]
                    assert board_fence.delay_released - board_fence.wait_started >= DELAY_SECONDS
                    assert any(row['seconds_since_result_wait'] > row['ttl_seconds'] for row in renewed), renewed
            if fence:
                [exact_price] = fence.prices
                assert not fence.blocked and not unexpected and len(official_attempts) == 1
                assert not mock_ws['uploads'] and not mock_ws['submits'] and not data['browser_jobs']
                assert bool(mock_ws['quotes']) == (quote_mode == 'fenced-dry')
                data.update(quote_price=exact_price, wallet_delta_measured=opening is not None)
                if opening is not None:
                    delta = opening - await quote_balance()
                    data['wallet_delta_usd'] = str(delta.normalize())
                    assert delta == 0
            data['verified'] = True
        finally:
            if board_fence:
                data.update(single_attempt_marker=board_fence.marker.exists(), one_board_timeline=board_fence.audit,
                            one_board_supplier_original=board_fence.original)
            if fence:
                data.update(price_attempts=official_attempts, fenced_prices=fence.prices,
                            blocked_provider_operations=fence.blocked, unexpected_external=unexpected)
            data.update(supplier=mock_ws, planner_requests=requests, tool_sequence=script.issued,
                        external_requests=blocked, transcript=shared.block_list(chat) if chat else [])
            shared.save('evidence.json', data)
            if not data.get('verified'):
                await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000, mask=[page.get_by_test_id('ws-balance')])
            if chat and mode == 'direction-hold':
                # Clean up only after evidence has recorded the genuine pending browser state.
                bot_asks.cancel_chat_asks(chat)
            await browser.close()
