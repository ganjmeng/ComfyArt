"""Frozen #1102 brief through the exact packaged Chromium app and local HTTP fixtures."""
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
from ComfyArt.api import bot_asks
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import _attached

OUT = Path(os.environ['AIMODEL_OUT'])
PIN = json.loads(Path(os.environ['AIMODEL_PINS']).read_text())
FROZEN = json.loads((Path(__file__).resolve().parent / 'frozen-brief.json').read_text())
SKILL, BRIEF, QUESTIONS = (FROZEN[k] for k in ('skill', 'brief', 'questions'))
RIGHT = FROZEN['archived_right']
ORIGINAL = Path(os.environ['AIMODEL_HISTORICAL_PNG']).read_bytes()
PROMPT_BYTES = Path(os.environ['AIMODEL_HISTORICAL_PROMPT']).read_bytes()
assert sha256(ORIGINAL).hexdigest() == RIGHT['sha256']
assert sha256(PROMPT_BYTES).hexdigest() == RIGHT['prompt_sha256']
FIXTURE_PROMPT = PROMPT_BYTES.decode().strip()
FINISH = '头肩底图已放到画布。后续可在同一张底图上换装或换背景。'
VENDOR = re.compile(r'gpt\s*image|sunburst|wavespeed', re.I)


class Portrait:
    def __init__(self):
        self.phase = 0
        self.issued = []
        self.skill_proof = {}
        self.answer = None
        self.wait_result = None

    def command(self, name, arguments):
        call = shared._calls((name, arguments))
        for item in call['choices'][0]['message']['tool_calls']:
            item['id'] = f'ai-model-{len(self.issued)}-{item["id"]}'
        self.issued.append({'tool': name, 'arguments': arguments})
        return call

    def respond(self, messages):
        if self.phase == 0:
            assert BRIEF in shared._messages_text(messages) and not _attached(messages)
            self.phase = 1
            return self.command('skill', {'action': 'read', 'name': SKILL})
        if self.phase == 1:
            skill = shared._last_tool_json(messages, 'instructions')
            assert skill and skill['id'] == SKILL
            assert not VENDOR.search(skill['instructions']), skill['instructions']
            self.skill_proof = {'id': skill['id'], 'no_vendor_in_instructions': True, 'output': skill.get('output')}
            self.phase = 2
            questions = [{**row, 'allow_other': True, 'options': [
                {'id': chr(ord('A') + index), 'label': label} for index, label in enumerate(row['options'])
            ]} for row in QUESTIONS]
            return self.command('ask_user', {'questions': questions})
        if self.phase == 2:
            receipt = shared._last_tool_json(messages, 'answers')
            assert receipt and receipt['status'] == 'answered', receipt
            assert {k: v['selected'] for k, v in receipt['answers'].items()} == {row['id']: ['A'] for row in QUESTIONS}
            self.answer = receipt['answers']
            self.phase = 3
            self.generate = {'skill': SKILL, 'count': 1, 'ratio': '3:4', 'prompt': FIXTURE_PROMPT}
            return self.command('quote_plan', {'steps': [{
                'tool': 'generate_image', 'text': '一张 3:4 头肩底图', 'arguments': self.generate,
            }]})
        if self.phase == 3:
            self.phase = 4
            return self.command('generate_image', self.generate)
        if self.phase == 4:
            self.phase = 5
            [holder] = shared._all_ids(messages)
            return self.command('wait_generation', {'ids': [holder]})
        [self.wait_result] = shared._last_tool_json(messages, 'results')['results']
        return shared._reply(FINISH if self.wait_result.get('placed') else '这张头肩底图未落到画布。')


def archived_image(task, ratio, pixels, index):
    assert (task, ratio, pixels, index) == ('task1', '3:4', (1536, 2048), 0)
    return ORIGINAL


@pytest.fixture(autouse=True)
def configure_replay(monkeypatch):
    monkeypatch.setattr(shared, 'Script', Portrait, raising=False)
    monkeypatch.setattr(shared, 'mount_image', archived_image, raising=False)


async def test_ai_model_same_input(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines()
    assert actual == [PIN[k] for k in ('head', 'tree', 'dist')]
    script, attempts, blocked = scripted_llm
    terminal = []
    broadcast = shared.bot_turns.broadcast

    def observe(event, payload):
        if event == 'turn_done':
            terminal.append(payload.copy())
        broadcast(event, payload)

    def wire_counts():
        return [len(mock_ws[key]) for key in ('quotes', 'submits', 'uploads')]

    monkeypatch.setattr(shared.bot_turns, 'broadcast', observe)
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2.0,
                             'bot-max-steps': 20, 'agent-wall-time-min': 4, 'agent-budget-loop': True,
                             'memory-enabled': False, 'proactive-memory': False, 'proactive-skills': False,
                             'proactive-review': False})
    data = {'candidate': PIN, 'brief': BRIEF, 'historical_right': RIGHT,
            'browser_mcp_acks': [], 'continue_posts': []}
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
                data['browser_mcp_acks'].append({'status': response.status, 'body': body})

        page.on('response', capture_mcp)
        page.on('request', lambda request: data['continue_posts'].append(urlsplit(request.url).path)
                if request.method == 'POST' and urlsplit(request.url).path.endswith('/continue') else None)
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
            assert sent.status == 200
            data['send'] = sent.request.post_data_json
            assert not data['send'].get('refs')
            chat = urlsplit(sent.url).path.split('/')[-2]

            card = await shared.wait_dock(page)
            intake = await shared.read_page(card)
            data['intake'] = intake
            assert intake['block_count'] == 2 and intake['selected'] == [0, 0], intake
            assert intake['scroll_card'] is not None and all(value is not None for value in intake['placeholders']), intake
            editable = card.locator('.ca-q__block input.ca-q__input')
            assert await editable.count() == 2
            intake['editable'] = [await editable.nth(i).is_editable() for i in range(2)]
            assert intake['editable'] == [True, True]
            assert [choices[0] for choices in intake['labels']] == RIGHT['choices'][:2]
            assert intake['prompts'] == [row['prompt'] for row in QUESTIONS] and not VENDOR.search(await card.inner_text())
            assert wire_counts() == [0, 0, 0]
            await card.screenshot(path=str(OUT / '01-questions.png'), animations='disabled')
            for index in range(2):
                await shared.select_on_block(card, index, 0)
            body = card.get_by_test_id('question-body')
            submit = card.locator('.ca-q__submit')
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as event:
                for _ in range(6):
                    if not await submit.count():
                        break
                    if await body.count():
                        await body.evaluate('el => { el.scrollTop = el.scrollHeight }')
                    await submit.click(timeout=2500)
                    if await shared._wait(lambda: any(b.get('kind') == 'question' and b.get('status') == 'answered'
                                                      for b in shared.block_list(chat)), timeout=0.5):
                        break
            answered = await event.value
            data['answer'] = answered.request.post_data_json
            data['answer_status'] = answered.status
            assert answered.status == 202 and {k: v['selected'] for k, v in data['answer']['answers'].items()} == {
                row['id']: ['A'] for row in QUESTIONS
            }, data['answer']

            quote_card = await shared.wait_card(page, chat)
            [quote] = shared.pending_quote(chat)
            data['quote'] = quote
            data['quote_visible_copy'] = await quote_card.inner_text()
            assert len(quote['lines']) == 1 and not mock_ws['submits']
            await quote_card.screenshot(path=str(OUT / '02-quote.png'))
            data['start'] = await shared.confirm(page, quote_card, quote['ask_id'])
            assert await shared._wait(lambda: terminal, timeout=25)
            data['canvas'] = await shared.canvas_images(page)
            await page.evaluate('() => { window.__caEditor.zoomToFit({animation:{duration:0}}) }')
            await page.screenshot(path=str(OUT / '03-canvas.png'))

            assert not blocked and [model for model, _ in mock_ws['submits']] == [shared.STILL]
            [[_, sent_request]] = mock_ws['submits']
            assert sent_request.get('aspect_ratio') == '3:4' and sent_request.get('resolution') == '2k'
            assert not sent_request.get('images') and not {'size', 'width', 'height'} & sent_request.keys()
            assert sent_request.get('prompt') == FIXTURE_PROMPT and not VENDOR.search(FIXTURE_PROMPT)
            assert wire_counts() == [1, 1, 0] and not data['continue_posts']
            assert mock_ws['quotes'][0]['model_id'] == shared.STILL
            assert mock_ws['quotes'][0]['input'].get('aspect_ratio') == '3:4'
            assert mock_ws['quotes'][0]['input'].get('resolution') == '2k'
            assert script.wait_result and terminal[-1]['status'] == 'done', terminal
            assert terminal[-1]['run']['stop']['code'] == 'done'
            [placed] = data['canvas']
            assert script.wait_result['placed'] and script.wait_result['shapes'] == [placed['id']]
            check = terminal[-1]['self_check']
            assert (check['self_check'], check['expected'], check['generated'], check['placed']) == ('pass', 1, 1, 1)
            assert check['placed_ids'] == [placed['id']]
            binary = await page.request.get(urljoin(page.url, placed['src']))
            fixture_bytes = await binary.body()
            with Image.open(BytesIO(fixture_bytes)) as image:
                assert image.format == 'PNG'
                data['downloaded_pixels'] = list(image.size)
            assert binary.ok and mock_ws['outputs']['task1']['sha256'] == RIGHT['sha256']
            assert data['downloaded_pixels'] == placed['pixels'] == RIGHT['pixels']
            assert fixture_bytes == ORIGINAL
            (OUT / 'delivered.png').write_bytes(fixture_bytes)
            data['delivery'] = {'mime': 'image/png', 'data_pixels': data['downloaded_pixels'],
                                'canvas_display_pixels': placed['display'], 'sha256': sha256(fixture_bytes).hexdigest(),
                                'same_as_historical_original': True, 'resized': False}
            await page.get_by_text(FINISH, exact=True).last.wait_for(timeout=8000)
            assert not await page.locator('[data-testid="question-dock"] .ca-q').count()
            assert len([call for call in script.issued if call['tool'] == 'ask_user']) == 1
            data['observed'] = True
        finally:
            if not data.get('observed'):
                await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000)
                if chat:
                    bot_asks.cancel_chat_asks(chat)
            data.update(wire_counts=wire_counts(), provider=mock_ws, model_attempts=attempts, script=script.issued,
                        skill_instruction_check=script.skill_proof, model_answer_receipt=script.answer,
                        wait_result=script.wait_result, terminal=terminal, external_request_attempts=blocked,
                        transcript=shared.block_list(chat) if chat else [])
            shared.save('evidence.json', data)
            await browser.close()
