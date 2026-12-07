"""Original Lovart A/A/A → A decision path, through native Chromium and loopback."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode, urljoin, urlsplit

from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from ask_card_pages import is_submit_label
from live_transport import StudioEdit
from ComfyArt.api import gen_ledger
from ComfyArt.api.providers import ensure_run_store
from ComfyArt.bot.local_llm import LocalLlmProvider
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import _attached

OUT = Path(os.environ['STUDIO_OUT'])
PIN = json.loads(Path(os.environ['STUDIO_PINS']).read_text())
EXPECT_SOURCE_ATTESTATIONS = PIN.get('source_attestations', 0)
EXPECTED_PRICE_REQUESTS = PIN.get('price_requests_after_start', 1)
INPUT = Path(os.environ['STUDIO_REFERENCE_PNG'])
FROZEN = json.loads((Path(__file__).resolve().parent / 'frozen-brief.json').read_text())
SKILL, BRIEF = FROZEN['skill'], FROZEN['brief']
assert sha256(INPUT.read_bytes()).hexdigest() == FROZEN['input']['sha256']
MODE = os.environ['STUDIO_MODE']
assert MODE in ('with-garment', 'cancel', 'missing-garment', 'omitted-reference', 'different-reference')
HAS_GARMENT = MODE != 'missing-garment'
USES_REFERENCE = MODE in ('with-garment', 'cancel')
FINISH = '这张 3:4 棚拍上身图已放到画布。'
MISSING = '请先上传服装原图，才能确认颜色和印花。'
USE_UPLOADED = '需要在棚拍报价里引用刚上传的服装原图。'
PHOTO = FROZEN['replay_prompt']


def ask_args(questions):
    return {'questions': [{**row, 'allow_other': True, 'options': [
        {'id': chr(ord('A') + index), 'label': label} for index, label in enumerate(row['options'])
    ]} for row in questions]}


class Studio:
    def __init__(self):
        self.phase = 0
        self.issued = []
        self.garment = None
        self.approval_seen = False
        self.wait_placed = None
        self.finished = False
        self.answer_receipts = []
        self.refused_before_submit = False
        self.decoy = None

    def command(self, name, args):
        reply = shared._calls((name, args))
        for call in reply['choices'][0]['message']['tool_calls']:
            call['id'] = f'studio-{len(self.issued)}-{call["id"]}'
        self.issued.append({'tool': name, 'arguments': args})
        return reply

    def propose_quote(self):
        self.generate = {'skill': SKILL, 'count': 1, 'ratio': '3:4', 'prompt': PHOTO}
        if USES_REFERENCE:
            self.generate.update(refs=[self.garment], ref_modes=['content'])
        if MODE == 'different-reference':
            assert self.decoy
            self.generate.update(refs=[self.decoy], ref_modes=['content'])
        self.phase = 4
        return self.command('quote_plan', {'steps': [
            {'tool': 'generate_image', 'text': '一张 3:4 棚拍上身图', 'arguments': self.generate}
        ]})

    def check_answer(self, messages, questions):
        receipt = shared._last_tool_json(messages, 'answers')
        assert receipt and receipt['status'] == 'answered', receipt
        assert {key: item['selected'] for key, item in receipt['answers'].items()} == {
            row['id']: ['A'] for row in questions
        }, receipt
        self.answer_receipts.append(receipt['answers'])

    def respond(self, messages):
        text = shared._messages_text(messages)
        if self.phase == 0:
            assert BRIEF in text
            self.phase = 1
            return self.command('skill', {'action': 'read', 'name': SKILL})
        if self.phase == 1:
            attached = list(dict.fromkeys(row['id'] for row in _attached(messages)))
            if not HAS_GARMENT:
                assert not attached, attached
                return self.propose_quote()
            [self.garment] = attached
            assert self.garment.startswith('shape:'), self.garment
            self.phase = 2
            return self.command('ask_user', ask_args(FROZEN['questions'][0]))
        if self.phase == 2:
            self.check_answer(messages, FROZEN['questions'][0])
            self.phase = 3
            return self.command('ask_user', ask_args(FROZEN['questions'][1]))
        if self.phase == 3:
            self.check_answer(messages, FROZEN['questions'][1])
            return self.propose_quote()
        if self.phase == 4:
            if MODE == 'cancel':
                self.finished = True
                return shared._reply('这次没有开始生成。')
            if not USES_REFERENCE and not self.approval_seen:
                self.finished = True
                return shared._reply(USE_UPLOADED if HAS_GARMENT else MISSING)
            self.phase = 5
            return self.command('generate_image', self.generate)
        if self.phase == 5:
            holders = shared._all_ids(messages)
            if not USES_REFERENCE and not holders:
                self.refused_before_submit = 'blocked before submitting' in text
                self.finished = True
                return shared._reply(MISSING)
            [holder] = holders
            self.phase = 6
            return self.command('wait_generation', {'ids': [holder]})
        [placed] = shared._last_tool_json(messages, 'results')['results']
        assert placed['placed'] and len(placed['shapes']) == 1, placed
        self.wait_placed = placed['shapes'][0]
        self.finished = True
        return shared._reply(FINISH)


def output_fixture(task, ratio, index):
    assert task == 'task1' and ratio == '3:4' and index == 0, (task, ratio, index)
    image = Image.new('RGB', (1536, 2048), '#e8d9c6')
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 66)
    draw = ImageDraw.Draw(image)
    draw.rectangle((240, 630, 1296, 1440), outline='#315a83', width=15)
    draw.text((768, 940), 'STUDIO MODEL', font=font, fill='#315a83', anchor='mm')
    draw.text((768, 1090), 'LOOPBACK FIXTURE', font=font, fill='#315a83', anchor='mm')
    data = BytesIO()
    image.save(data, 'PNG')
    return data.getvalue()


@pytest.fixture(autouse=True)
def configure_replay(monkeypatch):
    monkeypatch.setattr(shared, 'Script', Studio, raising=False)
    monkeypatch.setattr(shared, 'mount_image', output_fixture, raising=False)


async def answer_card(page, questions, wire_counts, number):
    dock = await shared.wait_dock(page, timeout=20000)
    card = dock.filter(has_text=questions[0]['prompt'])
    await card.wait_for(timeout=12000)
    state = await shared.read_page(card)
    assert state['block_count'] == len(questions) and state['selected'] == [0] * len(questions), state
    assert state['prompts'] == [row['prompt'] for row in questions]
    assert all(placeholder is not None for placeholder in state['placeholders']), state
    assert wire_counts() == [0, 0, 0]
    await card.screenshot(path=str(OUT / f'0{number}-question.png'), animations='disabled')
    for index in range(len(questions)):
        await shared.select_on_block(card, index, 0)
    body = card.get_by_test_id('question-body').or_(card.locator('.ca-q__body')).first
    submit = card.locator('.ca-q__submit')
    for _ in range(8):
        if await body.count():
            await body.evaluate('el => { el.scrollTop = el.scrollHeight }')
        if is_submit_label((await submit.text_content() or '').strip()) and await submit.is_enabled():
            break
        if await submit.is_enabled():
            await submit.click(timeout=4000)
    assert is_submit_label((await submit.text_content() or '').strip()), await submit.text_content()
    async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as event:
        await submit.click(timeout=4000)
    response = await event.value
    body = response.request.post_data_json
    assert response.status == 202 and {key: value['selected'] for key, value in body['answers'].items()} == {
        row['id']: ['A'] for row in questions
    }, body
    return {'visible': state, 'answer': body, 'status': response.status,
            'selected_labels': [row['options'][0] for row in questions]}


async def upload_unselected_decoy(page):
    buf = BytesIO()
    Image.new('RGB', (640, 480), '#7a3432').save(buf, 'PNG')
    png = buf.getvalue()
    response = await page.request.post(urljoin(page.url, '/api/upload/image'), multipart={
        'image': {'name': 'unselected-decoy.png', 'mimeType': 'image/png', 'buffer': png},
        'type': 'input', 'subfolder': 'comfyart',
    })
    assert response.ok
    payload = await response.json()
    path = '/api/view?' + urlencode({'filename': payload['name'], 'type': payload['type'], 'subfolder': payload['subfolder']})
    fetched = await page.request.get(urljoin(page.url, path))
    assert fetched.ok and sha256(await fetched.body()).digest() == sha256(png).digest()
    return path


async def test_frozen_studio_model(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    hashes = subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines()
    assert hashes == [PIN[name] for name in ('head', 'tree', 'dist')]
    script, attempts, blocked = scripted_llm
    assert MODE == 'with-garment'
    chat = None
    paid = StudioEdit(monkeypatch, OUT, PIN, BRIEF, PHOTO, lambda: shared.block_list(chat))
    initial_balance = await paid.balance()
    native_quotes = []
    original_quote = LocalLlmProvider._quote_steps

    async def capture_quote(provider, steps, *args, **kwargs):
        result = await original_quote(provider, steps, *args, **kwargs)
        if result is not None:
            native_quotes.append((steps, result))
        return result

    monkeypatch.setattr(LocalLlmProvider, '_quote_steps', capture_quote)
    terminal = []
    broadcast = shared.bot_turns.broadcast

    def observe(event, payload):
        if event == 'turn_done':
            terminal.append(payload.copy())
        broadcast(event, payload)

    def wire_counts():
        return paid.counts()

    monkeypatch.setattr(shared.bot_turns, 'broadcast', observe)
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2.0,
                             'bot-max-steps': 20, 'agent-wall-time-min': 19, 'agent-budget-loop': True,
                             'memory-enabled': False, 'proactive-memory': False, 'proactive-skills': False,
                             'proactive-review': False})
    data = {'candidate': PIN, 'mode': MODE, 'brief': BRIEF, 'media_mode': 'official-native-edit',
            'reference_sha256': FROZEN['input']['sha256'], 'left_original_sha256': FROZEN['result']['sha256'],
            'cards': [], 'start': [], 'browser_mcp_acks': []}
    chat = None
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def capture_mcp(response):
            if response.request.method == 'POST' and response.url.endswith('/mcp_command_result'):
                body = response.request.post_data_json or {}
                data['browser_mcp_acks'].append({'status': response.status,
                                                'body': {k: v for k, v in body.items() if k != 'token'}})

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
            if HAS_GARMENT:
                await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(INPUT))
                await page.locator('.ca-composer__chips [data-testid="user-ref-chip"]').wait_for(timeout=15000)
                [garment] = await shared.canvas_images(page)
                original = await page.request.get(urljoin(page.url, garment['src']))
                assert original.ok and sha256(await original.body()).hexdigest() == FROZEN['input']['sha256']
                data['uploaded_garment'] = garment
                if MODE == 'different-reference':
                    script.decoy = await upload_unselected_decoy(page)
                    data['unselected_decoy'] = script.decoy
            else:
                assert not await shared.canvas_images(page)
            await page.screenshot(path=str(OUT / '00-plaza-composer.png'), mask=[page.get_by_test_id('ws-balance')])
            composer = page.locator('.ca-composer__input')
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as event:
                await composer.press('Enter')
            response = await event.value
            assert response.status == 200
            data['send'] = response.request.post_data_json
            chat = urlsplit(response.url).path.split('/')[-2]
            if HAS_GARMENT:
                assert [ref['id'] for ref in data['send']['refs']] == [garment['id']]
                for index, questions in enumerate(FROZEN['questions'], 1):
                    data['cards'].append(await answer_card(page, questions, wire_counts, index))
            assert await shared._wait(lambda: terminal or shared.pending_quote(chat), timeout=25)
            if shared.pending_quote(chat):
                [quote] = shared.pending_quote(chat)
                data['quote'] = quote
                assert len(quote['lines']) == 1 and wire_counts() == [1, 0, 0]
                card = await shared.wait_card(page, chat)
                await card.screenshot(path=str(OUT / '03-quote.png'))
                [[step], priced] = native_quotes[0]
                assert len(native_quotes) == 1 and len(priced.lines) == 1
                args = step["arguments"]
                assert step["tool"] == "generate_image" and args["skill"] == SKILL
                assert args["refs"] == [garment["id"]] and args["count"] == 1 and args["ratio"] == "3:4"
                assert sha256(args["prompt"].strip().encode()).hexdigest() == paid.prompt_sha
                await paid.stage(quote, priced.lines[0], initial_balance)
                script.approval_seen = True
                data['start'].append(await shared.confirm(page, card, quote['ask_id']))

            assert await shared._wait(lambda: terminal, timeout=850)
            data['canvas'] = await shared.canvas_images(page)
            await page.evaluate('() => { window.__caEditor.zoomToFit({animation:{duration:0}}) }')
            await page.screenshot(path=str(OUT / '04-canvas.png'), mask=[page.get_by_test_id('ws-balance')])
            assert not blocked and wire_counts() == [2, 1, 1]
            assert all(not mock_ws[key] for key in ('quotes', 'submits', 'uploads'))
            assert terminal[-1]['status'] == 'done' and script.finished
            assert len(data['cards']) == 2 and len(data['start']) == 1 and script.garment == garment['id']
            attestations = [ack for ack in data['browser_mcp_acks']
                            if ack['body'].get('action') == 'verify_approved_image_source']
            assert len(attestations) == EXPECT_SOURCE_ATTESTATIONS
            assert all(ack['status'] == 200 and ack['body'].get('result') == {'current': True}
                       for ack in attestations)
            assert len(data['canvas']) == 2 and not shared.pending_quote(chat)
            [result] = [row for row in data['canvas'] if row['id'] == script.wait_placed]
            assert paid.task and paid.original
            served = await page.request.get(urljoin(page.url, result['src']))
            delivered = await served.body()
            assert served.ok and sha256(delivered).hexdigest() == paid.original["sha256"]
            with Image.open(BytesIO(delivered)) as image:
                assert list(image.size) == paid.original["pixels"]
            suffix = Path(paid.original["file"]).suffix
            (OUT / f'canvas-download{suffix}').write_bytes(delivered)
            data['delivered'] = paid.original.copy()
            row = gen_ledger.run(paid.task)
            [usage] = [event for event in ensure_run_store().list_usage_events(run_id=f'ws:{paid.task}')
                       if event["kind"] == "paid_call"]
            assert row["status"] == "completed" and row["quoted_usd"] == float(paid.amount)
            assert usage["status"] == "done" and usage["amount_usd"] == float(paid.amount)
            data['wallet_delta_usd'] = float(initial_balance - await paid.balance())
            assert abs(data['wallet_delta_usd'] - float(paid.amount)) <= 0.0001
            await page.get_by_text(FINISH, exact=True).last.wait_for(timeout=8000)
            assert not await page.locator('[data-testid="question-dock"] .ca-q').count()
            data['observed'] = True
        finally:
            if not data.get('observed'):
                await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000, mask=[page.get_by_test_id('ws-balance')])
            data.update(supplier_task=paid.task, supplier_price_usd=float(paid.amount), raw=paid.original,
                        wire_counts=wire_counts(), model_attempts=attempts, script=script.issued,
                        model_answer_receipts=script.answer_receipts,
                        terminal=terminal, external_request_attempts=blocked)
            shared.save('evidence.json', data)
            await browser.close()
