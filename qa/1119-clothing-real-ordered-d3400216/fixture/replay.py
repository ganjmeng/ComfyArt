"""Single native Start with two original #39 references and a separate release."""
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from ComfyArt.api import bot_asks, gen_ledger
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.run_store import get_run_store
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from released_two_refs import ReleasedTwoRefs, SUFFIXES, checked_cancel
from test_a_class_fullapp_e2e_911 import _attached
from test_product_packaging_quote_e2e_959 import _send_text

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ['PACKAGING_QA_OUT'])
CASE = json.loads((HERE / 'CASE.json').read_text())
PIN = json.loads((HERE / 'pins.json').read_text())
INPUTS = Path(os.environ['CLOTHING_REFERENCES'])
HISTORICAL = Path(os.environ['CLOTHING_HISTORICAL'])
ROLES = ('person', 'garment')
PROMPT = (HISTORICAL / 'prompt.txt').read_bytes()
SKILL = 'clothing-swap'
MODEL = shared.EDIT
PRICE_INPUT = {'resolution': '2k', 'aspect_ratio': '3:4', 'images': ['ref-1', 'ref-2']}
MODE = os.environ['CLOTHING_START_MODE']


def check_png(data, expected):
    assert sha256(data).hexdigest() == expected['sha256']
    with Image.open(BytesIO(data)) as image:
        assert image.format == 'PNG' and list(image.size) == expected['pixels']


class Clothing:
    def __init__(self):
        self.phase = 0
        self.issued = []
        self.args = None
        self.refs = None
        self.waited = None
        self.ids = None

    def call(self, tool, arguments):
        response = shared._calls((tool, arguments))
        self.issued.append(tool)
        response['choices'][0]['message']['tool_calls'][0]['id'] = f'clothing-replay-{len(self.issued)}'
        return response

    def respond(self, messages):
        phase = self.phase
        self.phase += 1
        if phase == 0:
            assert CASE['brief'] in shared._messages_text(messages)
            self.refs = _attached(messages)
            assert [(r['n'], r['name']) for r in self.refs] == [(n, CASE[role]['file']) for n, role in enumerate(ROLES, 1)]
            return self.call('skill', {'action': 'read', 'name': SKILL})
        if phase == 1:
            skill = shared._last_tool_json(messages, 'instructions')
            assert skill['id'] == SKILL and skill['output']['agent_plan'] is True
            return self.call('ask_user', {'questions': [CASE['question']]})
        if phase == 2:
            answer = shared._last_tool_json(messages, 'answers')
            [choice] = answer['answers'].values()
            assert answer['status'] == 'answered' and choice['selected'] == [CASE['choice']]
            self.args = {'skill': SKILL, 'count': 1, 'prompt': PROMPT.decode(),
                         'refs': [row['id'] for row in self.refs], 'ref_modes': ['content']}
            return self.call('quote_plan', {'steps': [{
                'tool': 'generate_image', 'text': '将人物上装整体换成宝蓝 T 恤，输出一张 3:4 换装图', 'arguments': self.args,
            }]})
        if phase == 3:
            return self.call('generate_image', self.args)
        if phase == 4:
            self.ids = shared._all_ids(messages)
            assert len(self.ids) == 1
            return self.call('wait_generation', {'ids': self.ids})
        assert phase <= 6
        wait = shared._last_tool_json(messages, 'results')
        [self.waited] = wait['results']
        if self.waited['status'] == 'running':
            return self.call('wait_generation', {'ids': self.ids})
        return shared._reply('已按你选的整体换装方案完成，已把 1 张换装图放到画布。')


@pytest.fixture(autouse=True)
def archived_media(monkeypatch):
    for role in ROLES:
        check_png((INPUTS / CASE[role]['file']).read_bytes(), CASE[role])
    assert sha256(PROMPT).hexdigest() == CASE['prompt_sha256']
    monkeypatch.setattr(shared, 'Script', Clothing, raising=False)

async def test_frozen_clothing_swap_single_released_start(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [
        PIN[k] for k in ('head', 'tree', 'dist')]
    script, requests, blocked = scripted_llm
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2.0,
                             'agent-budget-loop': True, 'memory-enabled': False, 'proactive-memory': False,
                             'proactive-skills': False, 'proactive-review': False})
    official = MODE == 'live'
    assert MODE in {'simulate', 'live'}
    data = {'pins': PIN, 'brief': CASE['brief'], 'posts': [], 'supplier_mode': MODE,
            'media_spend_usd': '0' if not official else None, 'verified': False}
    chat = None
    terminal, media_attempts, quote_values, start_answers = [], [], [], []
    tagged_refs = []
    real_broadcast = shared.bot_turns.broadcast
    real_quote = LocalLlmProvider._quote_steps

    def record_turn(event, payload):
        if event == 'turn_done' and payload.get('chat_id') == chat:
            terminal.append(dict(payload))
        return real_broadcast(event, payload)

    async def capture_quote(self, steps, *args, **kwargs):
        result = await real_quote(self, steps, *args, **kwargs)
        if result:
            quote_values.append(result)
        return result

    monkeypatch.setattr(shared.bot_turns, 'broadcast', record_turn)
    monkeypatch.setattr(LocalLlmProvider, '_quote_steps', capture_quote)
    scope = {'pins': PIN, 'brief': CASE['brief'], 'prompt_sha256': CASE['prompt_sha256'], 'scenario': 'clothing-swap-frozen-39',
             'role': CASE['live_stage']['label'], 'model': MODEL, 'tier': PRICE_INPUT, 'maximum_usd': CASE['live_stage']['maximum_usd'],
             'references': [{'role': role, 'name': CASE[role]['file'], 'sha256': CASE[role]['sha256'],
                             'pixels': CASE[role]['pixels']} for role in ROLES]}
    checked = checked_cancel(os.environ['CLOTHING_CANCEL_RECEIPT'], os.environ['CLOTHING_CANCEL_SHA256'], scope, live=official)
    if official:
        path = Path(os.environ['CLOTHING_START_REHEARSAL'])
        raw = path.read_bytes()
        assert sha256(raw).hexdigest() == os.environ['CLOTHING_START_REHEARSAL_SHA256']
        dry = json.loads(raw)
        assert dry['verified'] and dry['supplier_mode'] == 'simulate' and dry['pins'] == PIN and dry['scope'] == scope
        assert dry['supplier_uploads'] == 2 and dry['supplier_submits'] == dry['native_starts'] == dry['price_requests'] == 1
        assert dry['wallet_delta_usd'] == dry['usage_usd'] == scope['maximum_usd'] and dry['media_spend_usd'] == '0'
    else:
        mock_ws['price'][MODEL] = float(Decimal(checked['amount_usd']))
        raw = Path(os.environ['CLOTHING_PAID_RECEIPT']).read_bytes()
        paid_digest = sha256(raw).hexdigest()
        assert paid_digest == os.environ['CLOTHING_PAID_RECEIPT_SHA256']
        paid = json.loads(raw)
        service, native, actual = paid['provider'], paid['native'], paid['right']
        assert paid['case'] == 39 and paid['pins'] == PIN and paid['frozen_brief'] == scope['brief']
        assert paid['references'] == scope['references'] and paid['operator_answer'] == {'garment_change': {'selected': ['A']}}
        assert (service['model'], service['price_input'], service['prompt_sha256']) == (MODEL, PRICE_INPUT, scope['prompt_sha256'])
        assert native['terminal_status'] == 'done' and service['accepted_tasks'] == native['starts'] == service['price_requests'] == 1
        assert service['source_uploads'] == 2 and service['wallet_delta_usd'] == service['usage_usd'] == scope['maximum_usd']
        assert native['canvas_sha256'] == actual['sha256'] and actual['format'] == 'PNG'
        assert actual['path'] == 'supplier-original.png'
        archived = (Path(os.environ['CLOTHING_PAID_RECEIPT']).parent / actual['path']).read_bytes()
        check_png(archived, actual)
        data['replayed_paid_receipt_sha256'] = paid_digest
        data['replayed_paid_original_sha256'] = actual['sha256']
        monkeypatch.setattr(shared, 'mounted_result', lambda _m, _b: (
            archived, {'role': 'current-official-paid-original-replay', 'pixels': actual['pixels']}), raising=False)
    marker = Path(os.environ['CLOTHING_START_MARKER'])
    fence = ReleasedTwoRefs(monkeypatch, OUT, scope, checked, mock_ws, live=official, marker=marker)
    fence.opening = await fence.balance()
    data.update(scope=scope, cancel_receipt_sha256=checked['sha256'])
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium', args=['--disable-background-networking'])
        ctx = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN', service_workers='block')

        async def browser_boundary(route):
            request = route.request
            address = urlsplit(request.url)
            if address.hostname != '127.0.0.1':
                await route.abort()
                return
            if request.method == 'POST' and address.path.endswith('/answer') and request.post_data_json.get('selected') == ['start']:
                if start_answers or not fence.release or not address.path.endswith(f"/{fence.release['ask_id']}/answer"):
                    media_attempts.append('unexpected_start')
                    return await route.abort()
                start_answers.append('start')
            if request.method == 'POST' and address.path.endswith('/wavespeed/run'):
                inputs = request.post_data_json.get('inputs') or {}
                accepted = (start_answers == ['start'] and fence.release and fence.confirmation == fence.release['ask_id']
                            and not fence.browser_job and inputs.get('confirmed') is True
                            and inputs.get('feature') == 'image_edit' and inputs.get('model') == MODEL
                            and inputs.get('images') == tagged_refs and len(tagged_refs) == 2
                            and not any(inputs.get(k) for k in ('image','refs','base','controls','mask'))
                            and sha256(inputs.get('prompt','').encode()).hexdigest() == CASE['prompt_sha256'])
                if not accepted:
                    media_attempts.append({'type':'unexpected_generation', 'model': inputs.get('model'),
                                           'feature': inputs.get('feature'), 'confirmed': inputs.get('confirmed'),
                                           'reference_slots': len(inputs.get('images') or []),
                                           'reference_order_match': inputs.get('images') == tagged_refs,
                                           'prompt_match': sha256(inputs.get('prompt','').encode()).hexdigest() == CASE['prompt_sha256']})
                    return await route.abort()
                fence.browser_job = True
            await route.continue_()

        await ctx.route('**/*', browser_boundary)
        await ctx.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        mask_wallet = [page.get_by_test_id('ws-balance')] if official else []
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        page.on('response', lambda r: data['posts'].append({'path': urlsplit(r.url).path, 'status': r.status})
                if r.request.method == 'POST' and re.search(r'/(?:send|answer|continue|wavespeed/run)$', urlsplit(r.url).path) else None)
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
            files = page.locator('.ca-composer__foot input[type=file]')
            chips = page.locator('.ca-composer__chips [data-testid=user-ref-chip]')
            for i, role in enumerate(ROLES):
                await files.set_input_files(str(INPUTS / CASE[role]['file']))
                await chips.nth(i).wait_for()
            assert await chips.all_inner_texts() == ['image-1', 'image-2']
            original_items = await shared.canvas_images(page)
            assert len(original_items) == 2
            composer = page.locator('.ca-composer__input')
            await composer.fill(CASE['brief'])
            await page.screenshot(path=str(OUT / '00-composer.png'), mask=mask_wallet)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as event:
                await _send_text(page, CASE['brief'])
            sent = await event.value
            assert sent.ok
            chat = urlsplit(sent.url).path.split('/')[-2]
            submitted = sent.request.post_data_json
            assert submitted['text'] == CASE['brief'] and not submitted.get('preset')
            sent_refs = submitted['refs']
            assert len(sent_refs) == 2 and {row['id'] for row in sent_refs} == {row['id'] for row in original_items}
            assert [row['name'] for row in sent_refs] == [CASE[role]['file'] for role in ROLES]
            ref_receipts = []
            for role, row in zip(ROLES, sent_refs, strict=True):
                url = urljoin(page.url, row['src'])
                assert urlsplit(url).netloc == urlsplit(local_app).netloc
                attachment = await page.request.get(url, max_redirects=0)
                assert attachment.ok
                ref = await attachment.body()
                check_png(ref, CASE[role])
                fields = parse_qs(urlsplit(row['src']).query)
                assert fields['type'] == ['input']
                folder, filename = fields.get('subfolder', [''])[0], fields['filename'][0]
                tagged_refs.append(f'{folder}/{filename} [input]' if folder else f'{filename} [input]')
                ref_receipts.append({'role': role, 'native_id': row['id'], 'sha256': sha256(ref).hexdigest(),
                                     'pixels': CASE[role]['pixels']})
            data['ordered_native_refs'] = ref_receipts

            card = await shared.wait_dock(page)
            snap = await shared.read_page(card)
            data['intake'] = snap
            question = CASE['question']
            assert snap['prompts'] == [question['prompt']] and snap['selected'] == [0]
            assert snap['labels'][0][:len(question['options'])] == [row['label'] for row in question['options']]
            snap['editable'] = await card.locator('.ca-q__block input.ca-q__input').is_editable()
            assert snap['editable'] and await card.locator('.ca-q__submit').is_disabled()
            assert not mock_ws['quotes'] and not mock_ws['submits'] and not mock_ws['uploads']
            await card.screenshot(path=str(OUT / '01-intake.png'))
            await shared.select_on_block(card, 0, 0)
            # A long list may need to scroll the inline card down to its button.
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
            answer = await event.value
            assert answer.status == 202
            data['answer'] = answer.request.post_data_json['answers']
            assert [x['selected'] for x in data['answer'].values()] == [['A']]

            quote_card = await shared.wait_card(page, chat)
            [quote] = shared.pending_quote(chat)
            data['quote'] = quote
            assert len(quote['lines']) == 1 and quote['price_state'] == 'quote'
            assert not mock_ws['submits'] and not mock_ws['uploads']
            [quote_value] = quote_values
            [line] = quote_value.lines
            amount = fence.amount
            assert amount == Decimal(str(quote_value.total)) == Decimal(str(line.amount))
            assert line.units == 1 and line.source == 'quote' and fence.price_count == 1
            data.update(quote_total_usd=str(amount), official_quote=official)
            assert sha256(script.args['prompt'].encode()).hexdigest() == CASE['prompt_sha256']
            assert script.args['refs'] == [row['id'] for row in sent_refs] and script.args['ref_modes'] == ['content']
            await quote_card.screenshot(path=str(OUT / '02-quote.png'))
            await fence.await_release(quote)
            async with page.expect_response(lambda r: r.request.method == 'POST' and
                                            r.url.endswith(f"/{quote['ask_id']}/answer")) as event:
                await quote_card.get_by_test_id('chat-inline-confirm-ok').click()
            response = await event.value
            assert response.status == 202 and response.request.post_data_json['selected'] == ['start']
            data['start'] = {'status': response.status, 'selected': ['start'], 'ask_id': quote['ask_id']}
            assert await shared._wait(lambda: terminal, timeout=270 if official else 28)
            [done] = terminal
            assert done['status'] == 'done' and script.waited and script.waited['placed'] and script.waited['generation_succeeded']
            check = done['self_check']
            assert check['self_check'] in {'pass', 'skip'}
            data['native_self_check'] = check
            assert not blocked and not shared.pending_quote(chat) and not media_attempts
            assert len([p for p in data['posts'] if p['path'].endswith('/wavespeed/run')]) == 1
            shapes = await shared.canvas_images(page)
            assert len(shapes) == 3 and all(item in shapes for item in original_items)
            [output] = [item for item in shapes if item not in original_items]
            assert script.waited['shapes'] == [output['id']]
            source = await page.request.get(urljoin(page.url, output['src']), max_redirects=0)
            assert source.ok and fence.original
            landed = await source.body()
            assert landed == (OUT / fence.original['filename']).read_bytes() and output['pixels'] == fence.original['pixels']
            pixels = fence.original['pixels']
            ratio_delta = abs((Decimal(pixels[0]) / Decimal(pixels[1])) / Decimal('0.75') - 1)
            assert ratio_delta <= Decimal('0.01')
            [usage] = [row for row in get_run_store().list_usage_events(run_id=f'ws:{fence.task}') if row['kind'] == 'paid_call']
            tracked = gen_ledger.run(fence.task)
            assert tracked['status'] == 'completed' and Decimal(str(tracked['quoted_usd'])) == amount
            assert usage['status'] == 'done' and Decimal(str(usage['amount_usd'])) == amount
            delta = fence.opening - await fence.balance()
            if not official:
                assert len(mock_ws['submits']) == 1 and len(mock_ws['uploads']) == 2 and delta == 0
                # The supplier simulator has a static balance; debit the one accepted mock task only in the receipt.
                delta = amount
            evidence = [json.loads(Path(str(marker) + suffix).read_bytes()) for suffix in SUFFIXES]
            assert [r['event'] for r in evidence] == ['release_reserved','upload_attempt','upload_accepted','upload_attempt',
                                                    'upload_accepted','generation_attempt','generation_accepted']
            assert evidence[-1]['task'] == fence.task and all(r['ask_id'] == quote['ask_id'] for r in evidence)
            assert start_answers == ['start'] and fence.price_count == 1 and len(fence.upload_urls) == 2
            data.update(wallet_delta_usd=str(delta.normalize()), usage_usd=str(amount.normalize()), native_terminal=done,
                        original=fence.original, canvas_sha256=sha256(landed).hexdigest(), measured_ratio_error=str(ratio_delta),
                        exact_lovart_pixels=pixels == [1536,2048], reference_reservations=evidence, native_starts=1,
                        supplier_submits=1, supplier_uploads=2, price_requests=fence.price_count, mock_wallet=not official)
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / '03-output-and-original-refs.png'), mask=mask_wallet)
            assert delta == amount
            data.update(verified=True, media_spend_usd=str(delta.normalize()) if official else '0')
        finally:
            if official and (fence.task or marker.exists()) and 'wallet_delta_usd' not in data:
                try:
                    data['unreconciled_wallet_delta_usd'] = str((fence.opening - await fence.balance()).normalize())
                except Exception:
                    data['unreconciled_wallet_delta_usd'] = None
            data.update(planner_requests=requests, tool_sequence=script.issued, provider_task=fence.task,
                        external_requests=blocked, media_attempts=media_attempts, supplier_audit=fence.audit,
                        transcript=shared.block_list(chat) if chat else [], terminal_events=terminal)
            shared.save('evidence.json', data)
            try:
                if not data.get('verified'):
                    await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000, mask=mask_wallet)
            finally:
                if chat and (active := shared.bot_turns.ACTIVE_TURNS.get(chat)):
                    active.handle.stop_requested = True
                    bot_asks.cancel_chat_asks(chat)
                    await shared._wait(lambda: chat not in shared.bot_turns.ACTIVE_TURNS, timeout=4)
                await browser.close()
