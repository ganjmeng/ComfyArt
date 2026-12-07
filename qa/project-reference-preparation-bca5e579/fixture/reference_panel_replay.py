"""Exercise project references with the published #41 frozen native crayon scenario."""
import asyncio
from contextvars import ContextVar
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, urljoin, urlsplit

from playwright.async_api import async_playwright, expect
import pytest

import replay as frozen
import loopback_fixture as shared
from ComfyArt.api import bot_asks, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import _PlanGate
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401

OUT = Path(os.environ['PACKAGING_QA_OUT'])
PIN = json.loads(Path(os.environ['REFERENCE_PANEL_PIN']).read_text())
LOOSE = 'loose:0'
PURPOSE = '人物身份参考，保留眼镜、发型和神态。'
PROFILE = {'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True, 'llm_mode': 'official',
           'llm_provider': 'deepseek', 'agent-credits-usd': 2.0, 'agent-budget-loop': True,
           'memory-enabled': False, 'proactive-memory': False, 'proactive-skills': False, 'proactive-review': False}


class ShelfCrayon(frozen.Crayon):
    def __init__(self):
        super().__init__()
        self.requested_references = []
        self.planner_input = None

    def call(self, tool, args, phase):
        if tool in ('quote_plan', 'generate_image'):
            media = args['steps'][0]['arguments'] if tool == 'quote_plan' else args
            assert media['refs'] == [LOOSE] and media['ref_modes'] == ['content']
            self.requested_references.append({'tool': tool, 'ref': LOOSE, 'mode': 'content'})
        return super().call(tool, args, phase)

    def respond(self, messages):
        if self.phase == 'skill':
            [attached] = list({row['id']: row for row in frozen._attached(messages)}.values())
            assert attached['id'] == LOOSE and attached['n'] == 1
            assert PURPOSE in shared._messages_text(messages)
            self.planner_input = attached
        return super().respond(messages)


@pytest.fixture(autouse=True)
def archive(monkeypatch, fresh_user_dir):
    frozen.archived_media.__wrapped__(monkeypatch)
    monkeypatch.setattr(shared, 'Script', ShelfCrayon)
    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines()
    assert actual == [PIN[key] for key in ('head', 'tree', 'dist')]
    shared.write_settings(**PROFILE)


class NativeQuoteAudit:
    """Observe product routing, pricing, and the approval gate without changing their results."""

    def __init__(self, monkeypatch):
        routing = ContextVar('qa_reference_quote_routing', default=False)
        self.route_inputs = []
        self.price_checks = []
        self.approvals = []
        self.paid_gate = []
        self.start_clicked = False
        quote_route = canvas.quote_route
        choose = canvas.select_model
        price_detail = wavespeed.quote_detail
        gate_allow = _PlanGate.allow
        gate_blocks = _PlanGate.blocks

        def observe_route(*args, **kwargs):
            token = routing.set(True)
            try:
                return quote_route(*args, **kwargs)
            finally:
                routing.reset(token)

        def observe_choice(action, args, *rest, **kwargs):
            if routing.get() and action == 'generate_image':
                self.route_inputs.append({'refs': list(args.get('refs') or []),
                                          'ref_modes': list(args.get('ref_modes') or []),
                                          'before_start': not self.start_clicked})
            return choose(action, args, *rest, **kwargs)

        async def observe_price(model, inputs):
            answer = await price_detail(model, inputs)
            if model == frozen.MODEL:
                amount, source, reason = answer
                self.price_checks.append({'model': model, 'images': list(inputs.get('images') or []),
                                          'before_start': not self.start_clicked, 'amount_usd': amount,
                                          'source': source, 'reason': reason})
            return answer

        def observe_approval(gate, quote, strict, raw_keys=()):
            gate_allow(gate, quote, strict, raw_keys)
            self.approvals.append({'strict': strict, 'approved_keys': len(gate.keys),
                                   'raw_keys': len(gate.raw_keys), 'provider_quote_id_present': bool(quote.quote_id),
                                   'start_already_clicked': self.start_clicked})

        def observe_gate(gate, name, args, model_args=None):
            denied = gate_blocks(gate, name, args, model_args)
            if gate.strict and name == 'generate_image':
                self.paid_gate.append({'denied': denied, 'start_already_clicked': self.start_clicked})
            return denied

        monkeypatch.setattr(canvas, 'quote_route', observe_route)
        monkeypatch.setattr(canvas, 'select_model', observe_choice)
        monkeypatch.setattr(wavespeed, 'quote_detail', observe_price)
        monkeypatch.setattr(_PlanGate, 'allow', observe_approval)
        monkeypatch.setattr(_PlanGate, 'blocks', observe_gate)


async def setup_page(browser, viewport, ws_forward, mobile=False):
    context = await browser.new_context(viewport=viewport, locale='zh-CN', is_mobile=mobile, has_touch=mobile)
    await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
    await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
    page = await context.new_page()
    await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
    return page


async def open_crayon(page, local_app, monkeypatch):
    await page.goto(local_app)
    await page.get_by_test_id('rail-skills').click()
    tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{frozen.SKILL}"]')
    await tile.scroll_into_view_if_needed()
    await tile.hover()
    await tile.get_by_test_id('skills-card-try').click()
    await page.get_by_test_id('composer-skill-chip').wait_for()
    assert not await page.get_by_test_id('skill-run-dialog').count()
    await shared._bind_open_project(page)
    monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
    await page.locator('.lm-loader').wait_for(state='detached')


async def stored_reference(page, src):
    assert src and urlsplit(urljoin(page.url, src)).hostname == '127.0.0.1'
    response = await page.request.get(urljoin(page.url, src))
    assert response.ok
    data = await response.body()
    assert sha256(data).hexdigest() == frozen.REF_SHA
    return {'sha256': frozen.REF_SHA, 'bytes': len(data), 'mime': response.headers.get('content-type')}


async def one_reference_panel(page):
    panel = page.get_by_test_id('project-references')
    await expect(panel).to_be_visible()
    card = panel.get_by_test_id('project-reference-card')
    await expect(card).to_have_count(1)
    await expect(card).to_be_visible()
    return panel, card


def loose_capsule(page):
    return page.locator('.ca-composer [data-testid="composer-capsule"][data-loose]')


async def submit_frozen_intake(page, chat, mock_ws):
    dock = await shared.wait_dock(page, timeout=20000)
    snapshot = await shared.read_page(dock)
    assert snapshot['prompts'] == frozen.STEMS and snapshot['selected'] == [0, 0, 0]
    assert [labels[0] for labels in snapshot['labels']] == frozen.LABELS
    fields = dock.locator('.ca-q__block input.ca-q__input')
    assert await fields.count() == 3
    snapshot['editable'] = [await fields.nth(i).is_editable() for i in range(3)]
    assert all(snapshot['editable'])
    assert len(await shared.canvas_images(page)) == 0
    assert not mock_ws['quotes'] and not mock_ws['uploads'] and not mock_ws['submits']
    await dock.screenshot(path=str(OUT / '02-intake.png'))
    for i in range(3):
        await shared.select_on_block(dock, i, 0)
    body = dock.get_by_test_id('question-body')
    submit = dock.locator('.ca-q__submit')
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
    assert {k: a['selected'] for k, a in answer.request.post_data_json['answers'].items()} == {k: ['A'] for k in frozen.FIELDS}
    return {'snapshot': snapshot, 'http': answer.status, 'selections': ['A', 'A', 'A']}


async def wait_for_project_save(page, shape_id):
    [project] = parse_qs(urlsplit(page.url).query)['project']
    url = urljoin(page.url, f'/api/comfyart/projects/{project}')
    for _ in range(80):
        response = await page.request.get(url)
        assert response.ok
        stored = (await response.json())['document']['store']
        if stored.get(shape_id, {}).get('type') == 'image':
            return
        await asyncio.sleep(.1)
    raise AssertionError('Project autosave did not store the delivered image')


async def test_desktop_reference_shelf_crayon(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    script, requests, blocked = scripted_llm
    audit = NativeQuoteAudit(monkeypatch)
    mock_ws['price'][frozen.MODEL] = .1035
    terminals = []
    broadcast = shared.bot_turns.broadcast

    def capture(event, payload):
        if event == 'turn_done':
            terminals.append(payload.copy())
        broadcast(event, payload)

    monkeypatch.setattr(shared.bot_turns, 'broadcast', capture)
    data = {'pins': PIN, 'brief': frozen.BRIEF, 'viewport': [1440, 900], 'browser_posts': []}
    chat = None
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium')
        page = await setup_page(browser, {'width': 1440, 'height': 900}, ws_forward)
        page.on('response', lambda r: data['browser_posts'].append({'action': urlsplit(r.url).path.rsplit('/', 1)[-1], 'status': r.status})
                if r.request.method == 'POST' and re.search(r'/(send|answer|continue|wavespeed/run)$', urlsplit(r.url).path) else None)
        try:
            await open_crayon(page, local_app, monkeypatch)
            toggle = page.get_by_test_id('project-reference-toggle')
            await expect(toggle).to_be_visible()
            await page.locator('.ca-composer__foot input[type=file]').set_input_files(str(frozen.REF))
            panel, card = await one_reference_panel(page)
            capsule = loose_capsule(page)
            await expect(capsule).to_have_count(1)
            [stored] = await capsule.locator('img').evaluate_all('images => images.map(image => image.getAttribute("src"))')
            data['stage'] = {'panel_revealed_by_composer_upload': True, 'reference': await stored_reference(page, stored),
                             'canvas_images': len(await shared.canvas_images(page))}
            assert data['stage']['canvas_images'] == 0
            await expect(panel.get_by_test_id('project-reference-add')).to_be_visible()
            await expect(panel.get_by_test_id('project-reference-file')).to_have_count(1)
            note = card.get_by_test_id('project-reference-note')
            await note.click()
            purpose = card.get_by_test_id('project-reference-note-input')
            await purpose.fill(PURPOSE)
            await purpose.press('Enter')
            await expect(note).to_have_text(PURPOSE)
            menu = card.get_by_test_id('project-reference-menu')
            await menu.click()
            await expect(menu).to_have_attribute('aria-expanded', 'true')
            await page.screenshot(path=str(OUT / '01b-reference-card-menu.png'))
            await menu.click()
            await expect(menu).to_have_attribute('aria-expanded', 'false')
            data['stage']['purpose_note'] = PURPOSE
            data['stage']['card_menu_opened'] = True
            await page.screenshot(path=str(OUT / '01-desktop-reference-shelf.png'))

            await capsule.locator('button').click()
            await expect(capsule).to_have_count(0)
            composer = page.locator('.ca-composer__input')
            await composer.fill('@')
            at_choices = page.get_by_test_id('at-menu').locator('[data-at-group="references"]')
            choice = at_choices.get_by_role('button', name=frozen.REF.name, exact=True)
            await expect(choice).to_be_visible()
            await page.screenshot(path=str(OUT / '01c-composer-at-reference.png'))
            await choice.click()
            await expect(composer).to_have_value('')
            await expect(capsule).to_have_count(1)
            assert await capsule.locator('img').get_attribute('src') == stored
            assert not await shared.canvas_images(page)
            data['reattach'] = {'method': 'composer_at', 'same_stored_url': True,
                                'composer_capsule_count': 1, 'canvas_images': 0}
            await composer.fill(frozen.BRIEF)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as event:
                await composer.press('Enter')
            sent = await event.value
            assert sent.ok
            chat = urlsplit(sent.url).path.split('/')[-2]
            [reference] = sent.request.post_data_json['refs']
            assert reference['id'] == LOOSE and reference['src'] == stored and reference['kind'] == 'image'
            assert reference['notes'] == PURPOSE
            assert shared.bot_turns.loose_src_map(chat) == {LOOSE: stored}
            data['send'] = {'http': sent.status, 'ref_id': reference['id'], 'resolved_to_shelf_url': True, 'purpose_note': reference['notes']}
            if not await panel.is_visible():
                await toggle.click()
            await one_reference_panel(page)
            data['shelf_after_send'] = True
            data['intake'] = await submit_frozen_intake(page, chat, mock_ws)

            quote_card = await shared.wait_card(page, chat)
            [quote] = shared.pending_quote(chat)
            assert len(quote['lines']) == 1 and frozen.TITLE in quote['lines'][0]['text'] and not mock_ws['submits']
            assert audit.route_inputs == [{'refs': [stored], 'ref_modes': ['content'], 'before_start': True}], audit.route_inputs
            assert [event['event'] for event in mock_ws['wire']] == ['quote'], mock_ws['wire']
            [price_wire] = mock_ws['quotes']
            assert price_wire['model_id'] == frozen.MODEL
            price_input = price_wire['input']
            assert (price_input['aspect_ratio'], price_input['resolution'], price_input['images']) == ('3:4', '2k', ['ref-1'])
            [price] = [row for row in audit.price_checks if row['before_start']]
            assert price['images'] == ['ref-1'] and price['amount_usd'] == .1035 and price['source'] == 'quote' and price['reason'] == 'live', price
            assert quote['price_state'] == 'quote' and quote['lines'][0]['source'] == 'quote'
            data['pre_start_price'] = {'route_original_url_matches_shelf': True, 'route_ref_count': 1,
                                       'route_ref_mode': 'content', 'mock_http_body': price_wire,
                                       'quoted_price': price, 'quote_card_price_state': quote['price_state'],
                                       'media_posts_before_start': 0}
            await quote_card.screenshot(path=str(OUT / '03-quote.png'))
            audit.start_clicked = True
            data['start'] = await shared.confirm(page, quote_card, quote['ask_id'])
            assert await shared._wait(lambda: terminals, timeout=35)
            [terminal] = terminals
            check = terminal['self_check']
            assert terminal['status'] == 'done' and [check[k] for k in ('self_check', 'expected', 'generated', 'placed', 'missing')] == ['pass', 1, 1, 1, 0]
            assert script.waited['placed'] and script.waited['generation_succeeded']
            data['terminal'] = {'status': terminal['status'], 'self_check': check}
            assert len(mock_ws['quotes']) == len(mock_ws['submits']) == len(mock_ws['uploads']) == 1
            assert [event['event'] for event in mock_ws['wire']] == ['quote', 'upload', 'submit', 'result']
            assert any(row['strict'] and row['approved_keys']==1 and row['start_already_clicked'] for row in audit.approvals)
            assert audit.paid_gate and all(not row['denied'] and row['start_already_clicked'] for row in audit.paid_gate)
            [(model, wire)] = mock_ws['submits']
            assert (model, wire['aspect_ratio'], wire['resolution']) == (frozen.MODEL, '3:4', '2k')
            [upload_url] = wire['images']
            assert mock_ws['uploads'][upload_url]['sha256'] == frozen.REF_SHA
            data['supplier_reference'] = mock_ws['uploads'][upload_url]
            [output] = await shared.canvas_images(page)
            assert script.waited['shapes'] == [output['id']]
            assert await frozen.get_png(page, output) == frozen.RAW.read_bytes()
            data['delivery'] = {'sha256': frozen.RAW_SHA, 'canvas_image_count': 1, 'pixels': output['pixels']}
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / '04-canvas-output.png'))
            await wait_for_project_save(page, output['id'])
            await page.reload()
            await page.wait_for_function("() => window.__caEditor?.getCurrentPageShapes().filter(s=>s.type==='image').length===1", timeout=20000)
            await page.locator('.lm-loader').wait_for(state='detached', timeout=10000)
            panel = page.get_by_test_id('project-references')
            if not await panel.is_visible():
                await page.get_by_test_id('project-reference-toggle').click()
            _, restored_card = await one_reference_panel(page)
            await expect(restored_card.get_by_test_id('project-reference-note')).to_have_text(PURPOSE)
            preview = restored_card.locator('img').first
            await expect(preview).to_be_visible()
            assert await preview.evaluate('(img) => img.decode().then(() => img.naturalWidth)') > 0
            [restored] = await shared.canvas_images(page)
            assert restored['id'] == output['id'] and await frozen.get_png(page, restored) == frozen.RAW.read_bytes()
            await restored_card.get_by_test_id('project-reference-attach').click()
            await expect(capsule).to_have_count(1)
            assert await capsule.locator('img').get_attribute('src') == stored
            data['reload'] = {'same_shelf_asset_url': True, 'same_purpose_note': True, 'canvas_output_same_sha': True, 'canvas_image_count': 1}
            await page.screenshot(path=str(OUT / '05-shelf-after-reload.png'))

            await capsule.locator('button').click()
            draft_capsules = page.locator('.ca-composer [data-testid="composer-capsule"]')
            await expect(draft_capsules).to_have_count(0)
            selected = "() => window.__caEditor.getSelectedShapeIds().length"
            assert await page.evaluate(selected) == 0
            await restored_card.get_by_test_id('project-reference-menu').click()
            await page.get_by_role('button', name='放到画布', exact=True).click()
            await page.wait_for_function("() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').length===2")
            [placed_ref] = [image for image in await shared.canvas_images(page) if image['id'] != output['id']]
            assert sha256(await frozen.get_png(page, placed_ref)).hexdigest() == frozen.REF_SHA
            assert await page.evaluate(selected) == 0
            await expect(draft_capsules).to_have_count(0)
            await expect(restored_card.get_by_test_id('project-reference-attach')).to_have_attribute('aria-pressed', 'false')
            data['explicit_canvas_placement'] = {'new_canvas_images': 1, 'reference_same_sha': True,
                                                 'selected_shapes': 0, 'draft_refs_after': 0}
            await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.wait_for_function("""id => {
                const shape = [...document.querySelectorAll('.tl-shape')].find(el => el.dataset.shapeId === id);
                const image = shape?.querySelector('img');
                return image?.complete && image.naturalWidth > 0 && image.getBoundingClientRect().width > 0;
            }""", arg=placed_ref['id'], timeout=12000)
            data['explicit_canvas_placement']['browser_decoded_original'] = True
            await page.screenshot(path=str(OUT / '05b-explicit-place-on-canvas.png'))
            assert not blocked and not shared.pending_quote(chat) and len(mock_ws['submits']) == 1
            assert [row['action'] for row in data['browser_posts']] == ['send', 'answer', 'answer', 'run']
            data['passed'] = True
        finally:
            data.update(tool_loose_references=script.requested_references, planner_requests=requests,
                        loopback_wire=mock_ws['wire'], external_requests=blocked,
                        quote_route_inputs=audit.route_inputs, quote_price_details=audit.price_checks,
                        quote_approval=audit.approvals, strict_paid_gate=audit.paid_gate)
            shared.save('desktop-evidence.json', data)
            if not data.get('passed'):
                await page.screenshot(path=str(OUT / 'desktop-diagnostic.png'), timeout=5000)
            if chat and (active := shared.bot_turns.ACTIVE_TURNS.get(chat)):
                active.handle.stop_requested = True
                bot_asks.cancel_chat_asks(chat)
                await shared._wait(lambda: chat not in shared.bot_turns.ACTIVE_TURNS, timeout=4)
            await browser.close()


async def test_mobile_reference_shelf_returns_to_composer(local_app, mock_ws, ws_forward, monkeypatch):
    data = {'pins': PIN, 'viewport': [390, 844], 'source': 'mobile explicit Composer reference shelf opener',
            'browser_posts': []}
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium')
        page = await setup_page(browser, {'width': 390, 'height': 844}, ws_forward, mobile=True)
        page.on('request', lambda req: data['browser_posts'].append(urlsplit(req.url).path.rsplit('/', 1)[-1])
                if req.method == 'POST' and re.search(r'/(send|answer|continue|wavespeed/run)$', urlsplit(req.url).path) else None)
        try:
            await open_crayon(page, local_app, monkeypatch)
            await page.locator('.ca-composer__foot button[title="添加"]').click()
            opener = page.get_by_test_id('composer-project-references')
            await expect(opener).to_be_visible()
            await opener.click()
            panel = page.get_by_test_id('project-references')
            await expect(panel).to_be_visible()
            await panel.get_by_test_id('project-reference-add').click()
            async with page.expect_file_chooser() as event:
                await page.get_by_role('button', name='上传文件', exact=True).click()
            await (await event.value).set_files(str(frozen.REF))
            _, card = await one_reference_panel(page)
            attach = card.get_by_test_id('project-reference-attach')
            action = attach.locator('.ca-project-refs__tap')
            await expect(action).to_be_visible()
            data['explicit_touch_action'] = await action.inner_text()
            await page.screenshot(path=str(OUT / '06-mobile-reference-shelf.png'))
            await attach.click()
            composer = page.locator('.ca-composer__input')
            await expect(composer).to_be_visible()
            await expect(loose_capsule(page)).to_be_visible()
            await expect(panel).to_be_hidden()
            data['reference'] = await stored_reference(page, await loose_capsule(page).locator('img').get_attribute('src'))
            assert not await shared.canvas_images(page)
            assert not mock_ws['quotes'] and not mock_ws['submits'] and not mock_ws['uploads']
            assert not data['browser_posts']
            await page.screenshot(path=str(OUT / '07-mobile-return-to-composer.png'))
            data.update(capsule_visible=True, composer_visible=True, canvas_image_count=0, supplier_submits=0, passed=True)
        finally:
            shared.save('mobile-evidence.json', data)
            if not data.get('passed'):
                await page.screenshot(path=str(OUT / 'mobile-diagnostic.png'), timeout=5000)
            await browser.close()
