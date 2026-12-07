"""Frozen #1102 native no-reference portrait through a scoped supplier fence."""
import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import aiohttp
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import _attached
from ComfyArt.api import gen_ledger, wavespeed
from ComfyArt.api.providers import ensure_run_store
from ComfyArt.bot.local_llm import LocalLlmProvider
from supplier_transport import BALANCE, MODEL, ORIGIN, TIER, SupplierFence

OUT = Path(os.environ['AIMODEL_OUT'])
PIN = json.loads(Path(os.environ['AIMODEL_PINS']).read_text())
MODE = os.environ['AIMODEL_MODE']
assert MODE in ('dry', 'quote', 'live')
OFFICIAL = MODE in ('quote', 'live')
VISUAL_GUIDANCE = PIN['visual_guidance']
REQUESTED_PIXELS = (1536, 2048)
FROZEN_PAID_SHA = "d44523ce1b30f37d8d524dd8e4fb5cc4125ded79b67e65a2aa4c5e75f6c5dc77"
FROZEN_PAID_PIXELS = (1664, 2224)
FROZEN_PAID = os.environ.get("AIMODEL_FROZEN_PAID_PNG")
assert not FROZEN_PAID or MODE == "dry"


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(wavespeed._base() + BALANCE) as response:
            assert response.ok
            return (await response.json())['data']['balance']

FROZEN = json.loads((Path(__file__).resolve().parent / 'frozen-brief.json').read_text())
SKILL, BRIEF, QUESTIONS = (FROZEN[k] for k in ('skill', 'brief', 'questions'))
FIXTURE_PROMPT = '电商详情页使用的一张头肩底图。清冷东方气质的女性模特，象牙白肤色，纯白背景，自然表情和克制妆造，给详情页文案留出空白。画面中完全不加文字、品牌、价格或数字。'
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
            user_context = shared._messages_text(messages)
            assert BRIEF in user_context and not _attached(messages)
            assert VISUAL_GUIDANCE in user_context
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


def placeholder(task, ratio, pixels, index):
    assert task == 'task1' and ratio == '3:4' and index == 0, (task, ratio, index)
    if FROZEN_PAID:
        raw = Path(FROZEN_PAID).read_bytes()
        assert sha256(raw).hexdigest() == FROZEN_PAID_SHA
        with Image.open(BytesIO(raw)) as source:
            assert source.format == "PNG" and source.size == FROZEN_PAID_PIXELS
        return raw
    w, h = pixels
    image = Image.new('RGB', pixels, '#f9f8f6')
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', int(w * 0.035))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((w * .23, h * .31, w * .77, h * .60), radius=40, outline='#4c6268', width=4)
    draw.text((w / 2, h * .44), 'LOCAL DIMENSION FIXTURE', font=font, fill='#4c6268', anchor='mm')
    draw.text((w / 2, h * .51), f'{w} x {h}', font=font, fill='#4c6268', anchor='mm')
    target = BytesIO()
    image.save(target, 'PNG')
    return target.getvalue()


@pytest.fixture(autouse=True)
def configure_replay(monkeypatch):
    monkeypatch.setattr(shared, 'Script', Portrait, raising=False)
    monkeypatch.setattr(shared, 'mount_image', placeholder, raising=False)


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
                             'bot-max-steps': 20, 'agent-wall-time-min': 19 if MODE == 'live' else 4, 'agent-budget-loop': True,
                             'memory-enabled': False, 'proactive-memory': False, 'proactive-skills': False,
                             'proactive-review': False})
    data = {'candidate': PIN, 'brief': BRIEF, 'mode': MODE, 'browser_mcp_acks': [],
            'requested_pixels': REQUESTED_PIXELS, 'source_ref_count': 0, 'browser_job_status': []}
    chat = None
    if OFFICIAL:
        monkeypatch.setenv('WAVESPEED_BASE_URL', ORIGIN)
    fence = SupplierFence(OUT, wavespeed._base(), MODE, PIN, lambda: shared.block_list(chat))
    fence.install(monkeypatch)
    initial_balance = await balance()
    native_quotes = []
    real_quote = LocalLlmProvider._quote_steps
    allow_browser_catalog = asyncio.Event()
    catalog_probe = data['catalog_probe'] = {'browser_requests_delayed': 0}

    async def capture_quote(provider, steps, *args, **kwargs):
        catalog_probe['cached_models_at_quote_entry'] = len(wavespeed.cached_models())
        fence.record('native_quote_entered', cached_models=catalog_probe['cached_models_at_quote_entry'])
        try:
            quote = await real_quote(provider, steps, *args, **kwargs)
            catalog_probe['backend_model_get_statuses'] = fence.catalog_reads.copy()
            catalog_probe['sunburst_available_before_card'] = MODEL in wavespeed.cached_models()
            assert catalog_probe['sunburst_available_before_card'] and 200 in fence.catalog_reads
            if quote is not None:
                native_quotes.append((steps, quote))
            return quote
        finally:
            allow_browser_catalog.set()

    monkeypatch.setattr(LocalLlmProvider, '_quote_steps', capture_quote)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        async def defer_browser_catalog(route):
            if not allow_browser_catalog.is_set():
                catalog_probe['browser_requests_delayed'] += 1
                await allow_browser_catalog.wait()
            await route.continue_()

        app_origin = urlsplit(local_app)
        model_pattern = rf"^{re.escape(app_origin.scheme + '://' + app_origin.netloc)}/(?:api/)?comfyart/wavespeed/models(?:\?|$)"
        await context.route(re.compile(model_pattern), defer_browser_catalog)
        await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def capture_mcp(response):
            if response.request.method == 'POST' and response.url.endswith('/wavespeed/run'):
                data['browser_job_status'].append(response.status)
            if response.request.method == 'POST' and response.url.endswith('/mcp_command_result'):
                body = response.request.post_data_json or {}
                data['browser_mcp_acks'].append({'status': response.status, 'body': body})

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
            await page.screenshot(path=str(OUT / '00-plaza-composer.png'), mask=[page.get_by_test_id('ws-balance')])
            composer = page.locator('.ca-composer__input')
            await composer.fill(BRIEF)
            catalog_probe['cached_models_at_send'] = len(wavespeed.cached_models())
            assert catalog_probe['cached_models_at_send'] == 0 and not fence.catalog_reads
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as event:
                await composer.press('Enter')
            sent = await event.value
            assert sent.status == 200
            data['send'] = sent.request.post_data_json
            assert data['send']['text'] == BRIEF and not data['send'].get('refs')
            chat = urlsplit(sent.url).path.split('/')[-2]

            card = await shared.wait_dock(page)
            intake = await shared.read_page(card)
            data['intake'] = intake
            assert intake['block_count'] == 2 and intake['selected'] == [0, 0], intake
            assert intake['scroll_card'] is not None and all(value is not None for value in intake['placeholders']), intake
            assert intake['prompts'] == [row['prompt'] for row in QUESTIONS] and not VENDOR.search(await card.inner_text())
            assert wire_counts() == [0, 0, 0]
            await card.screenshot(path=str(OUT / '01-questions.png'), animations='disabled')
            for index in range(2):
                await shared.select_on_block(card, index, 0)
            await card.get_by_test_id('question-body').evaluate('el => { el.scrollTop = el.scrollHeight }')
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as event:
                await card.get_by_role('button', name=re.compile('提交')).click()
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
            assert quote['price_state'] == 'quote' and len(quote['lines']) == 1
            assert not mock_ws['submits'] and not mock_ws['uploads'] and not fence.submits
            [[step], priced] = native_quotes[0]
            assert len(native_quotes) == 1 and len(priced.lines) == 1
            prompt = step['arguments']['prompt']
            assert prompt.startswith(FIXTURE_PROMPT) and prompt.count(VISUAL_GUIDANCE) == 1
            data['visual_guidance_kept_in_quote_prompt'] = True
            fence.stage(quote['ask_id'], step, priced.lines[0])
            data["wallet_covers_quote"] = float(initial_balance) >= float(fence.price)
            await quote_card.screenshot(path=str(OUT / '02-quote.png'))
            if MODE == 'quote':
                async with page.expect_response(
                    lambda r: r.request.method == 'POST' and r.url.endswith(f"/{quote['ask_id']}/answer")
                ) as event:
                    await quote_card.get_by_test_id('chat-inline-confirm-cancel').click()
                cancelled = await event.value
                assert cancelled.status == 202 and cancelled.request.post_data_json['selected'] == ['cancel']
                assert await shared._wait(lambda: terminal, timeout=25)
                assert terminal[-1]['run']['stop']['code'] == 'user_stop:quote_declined'
                assert not fence.task and not fence.submits and not data['browser_job_status']
                assert wire_counts() == [0, 0, 0] and not blocked
                assert not await shared.canvas_images(page)
                data['wallet_delta_usd'] = round(initial_balance - await balance(), 8)
                assert data['wallet_delta_usd'] == 0
                data.update(observed=True, disposition='cancelled_native_quote')
                return
            await fence.release(initial_balance)
            data['start'] = await shared.confirm(page, quote_card, quote['ask_id'])
            assert await shared._wait(lambda: terminal, timeout=850 if MODE == 'live' else 25)
            data['canvas'] = await shared.canvas_images(page)
            await page.evaluate('() => { window.__caEditor.zoomToFit({animation:{duration:0}}) }')
            await page.screenshot(path=str(OUT / '03-canvas.png'), mask=[page.get_by_test_id('ws-balance')])

            assert not blocked and fence.submits == 1 and fence.task and fence.original
            assert data['browser_job_status'] == [200] and not mock_ws['uploads']
            if MODE == 'dry':
                [[model, submit]] = mock_ws['submits']
                assert model == MODEL and {name: submit[name] for name in fence.tier} == fence.tier
                assert not VENDOR.search(submit['prompt'])
            else:
                assert wire_counts() == [0, 0, 0]
            assert script.wait_result and terminal[-1]['status'] == 'done', terminal
            [placed] = data['canvas']
            assert script.wait_result['placed'] and script.wait_result['shapes'] == [placed['id']]
            binary = await page.request.get(urljoin(page.url, placed['src']))
            fixture_bytes = await binary.body()
            with Image.open(BytesIO(fixture_bytes)) as image:
                data['downloaded_pixels'] = list(image.size)
            assert binary.ok and sha256(fixture_bytes).hexdigest() == fence.original['sha256']
            if MODE == 'dry':
                expected_pixels = FROZEN_PAID_PIXELS if FROZEN_PAID else REQUESTED_PIXELS
                assert data['downloaded_pixels'] == list(expected_pixels)
                assert sha256(fixture_bytes).hexdigest() == mock_ws['outputs'][fence.task]['sha256']
            assert data['downloaded_pixels'] == fence.original['pixels']
            data['output_pixel_match'] = tuple(data['downloaded_pixels']) == REQUESTED_PIXELS
            data['actual_long_edge'] = max(data['downloaded_pixels'])
            data['actual_ratio'] = data['downloaded_pixels'][0] / data['downloaded_pixels'][1]
            data['actual_ratio_pass'] = abs(data['actual_ratio'] / (3/4) - 1) <= 0.015
            assert data['actual_ratio_pass']
            ext = Path(fence.original['file']).suffix
            with (OUT / f'04-ai-model-native-original{ext}').open('xb') as file:
                file.write(fixture_bytes)
            generation = gen_ledger.run(fence.task)
            [usage] = [row for row in ensure_run_store().list_usage_events(run_id=f'ws:{fence.task}')
                       if row['kind'] == 'paid_call' and row['tool'] == 'text_to_image']
            assert generation and generation['model'] == MODEL and generation['status'] == 'completed'
            assert generation['quoted_usd'] == float(fence.price) and usage['amount_usd'] == float(fence.price)
            assert usage['status'] == 'done'
            data['wallet_delta_usd'] = round(initial_balance - await balance(), 8)
            expected = float(fence.price) if MODE == 'live' else 0.0
            assert abs(data['wallet_delta_usd'] - expected) <= 0.0001
            await page.get_by_text(FINISH, exact=True).last.wait_for(timeout=8000)
            assert not await page.locator('[data-testid="question-dock"] .ca-q').count()
            assert len([call for call in script.issued if call['tool'] == 'ask_user']) == 1
            data['observed'] = True
        finally:
            allow_browser_catalog.set()
            if not data.get('observed'):
                await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000, mask=[page.get_by_test_id('ws-balance')])
            data.update(wire_counts=wire_counts(), provider_model=MODEL, provider_tier=fence.tier,
                        supplier_price_usd=float(fence.price) if fence.price is not None else None,
                        supplier_submits=fence.submits, supplier_task=fence.task,
                        supplier_original=fence.original, effective_prompt_sha256=fence.prompt_sha256,
                        provider=mock_ws, model_attempts=attempts, script=script.issued,
                        skill_instruction_check=script.skill_proof, model_answer_receipt=script.answer,
                        wait_result=script.wait_result, terminal=terminal, external_request_attempts=blocked,
                        transcript=shared.block_list(chat) if chat else [])
            shared.save('evidence.json', data)
            await browser.close()
