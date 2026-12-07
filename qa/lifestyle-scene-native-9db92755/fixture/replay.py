"""Native browser replay of the frozen KAIRO Studio source and paid output."""
import asyncio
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
from ComfyArt.api import bot_asks
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import _attached
from test_e2e_fullapp_982 import _add_flare_models

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ['PACKAGING_QA_OUT'])
CASE = json.loads((HERE / 'CASE.json').read_text())
PIN = json.loads((HERE / 'pins.json').read_text())
REF = Path(os.environ['KAIRO_REFERENCE'])
ORIGINAL = Path(os.environ['KAIRO_ORIGINAL']).read_bytes()
SKILL = CASE['skill']
MODEL = 'openai/gpt-image-2.6-flare/edit'


class Kairo:
    def __init__(self):
        self.phase = 0
        self.issued = []
        self.ref = None
        self.waited = None

    def call(self, name, args, text=None):
        result = shared._calls((name, args))
        self.issued.append(name)
        packet = result['choices'][0]['message']
        packet['tool_calls'][0]['id'] = f'kairo-{len(self.issued)}'
        if text:
            packet['content'] = text
        return result

    def respond(self, messages):
        phase = self.phase
        self.phase += 1
        if phase == 0:
            assert CASE['brief'] in shared._messages_text(messages)
            [row] = _attached(messages)
            assert row['n'] == 1 and row['name'] == REF.name
            self.ref = row['id']
            return self.call('skill', {'action': 'read', 'name': SKILL})
        if phase == 1:
            return self.call('view_canvas', {'ids': [self.ref], 'max_px': 1024})
        if phase == 2:
            return self.call('ask_user', {'allow_other': True, 'questions': CASE['questions']}, CASE['analysis'])
        if phase == 3:
            answered = shared._last_tool_json(messages, 'answers')['answers']
            assert {k: {'selected': v['selected']} for k, v in answered.items()} == CASE['choices']
            return self.call('update_plan', {'steps': CASE['plans'][0]})
        if phase == 4:
            quote = CASE['quote_step']
            return self.call('quote_plan', {'steps': [{**quote, 'arguments': {**quote['arguments'], 'refs': [self.ref]}}]})
        if phase == 5:
            return self.call('generate_image', {**CASE['generate_args'], 'refs': [self.ref]})
        if phase == 6:
            [task] = shared._all_ids(messages)
            return self.call('wait_generation', {'ids': [task]})
        if phase == 7:
            [self.waited] = shared._last_tool_json(messages, 'results')['results']
            if self.waited.get('placed'):
                return self.call('view_canvas', {'ids': self.waited['shapes'], 'max_px': 1024})
            return shared._reply('成片未落到画布。')
        if phase == 8:
            return self.call('update_plan', {'steps': CASE['plans'][1]})
        return shared._reply('已交付一张清晨卧室床头成片，保留陶瓷微颗粒、木环薄雾和暖色底灯。')


@pytest.fixture(autouse=True)
def configure_archive(monkeypatch):
    assert sha256(REF.read_bytes()).hexdigest() == CASE['source_sha256']
    assert sha256(ORIGINAL).hexdigest() == CASE['original_bytes_sha256']
    with Image.open(BytesIO(ORIGINAL)) as decoded:
        assert decoded.format == 'PNG' and list(decoded.size) == CASE['original_pixels']
    _add_flare_models(monkeypatch)
    monkeypatch.setattr(shared, 'Script', Kairo, raising=False)

    def mounted(model, body):
        if (model, body.get('aspect_ratio'), body.get('resolution'), len(body.get('images') or [])) != (MODEL, '3:4', '2k', 1):
            return None
        return ORIGINAL, {'role': 'historical-kairo', 'pixels': CASE['original_pixels'], 'ratio': '3:4'}

    monkeypatch.setattr(shared, 'mounted_result', mounted, raising=False)


async def intake(page, chat, mock_ws):
    card = await shared.wait_dock(page)
    snap = await shared.read_page(card)
    assert snap['prompts'] == [q['prompt'] for q in CASE['questions']] and snap['selected'] == [0, 0, 0]
    assert snap['labels'] == [[o['label'] for o in q['options']] for q in CASE['questions']]
    text_fields = card.locator('.ca-q__block input.ca-q__input')
    assert await text_fields.count() == 3
    snap['editable'] = [await text_fields.nth(i).is_editable() for i in range(3)]
    assert all(snap['editable']) and not mock_ws['quotes'] and not mock_ws['submits'] and not mock_ws['uploads']
    await card.screenshot(path=str(OUT / '01-intake.png'))
    for i in range(3):
        await shared.select_on_block(card, i, 0)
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
    choices = {k: {'selected': v['selected']} for k, v in answer.request.post_data_json['answers'].items()}
    assert answer.status == 202 and choices == CASE['choices']
    return {'snapshot': snap, 'answers': choices, 'status': answer.status}


async def check_raster(page, output_id):
    [shape] = [item for item in await shared.canvas_images(page) if item['id'] == output_id]
    response = await page.request.get(urljoin(page.url, shape['src']))
    assert response.ok
    payload = await response.body()
    assert payload == ORIGINAL and shape['pixels'] == CASE['original_pixels']
    return {'pixels': shape['pixels'], 'display_pixels': shape['display'],
            'sha256': sha256(payload).hexdigest(), 'mime': response.headers.get('content-type'), 'same_bytes': True}


async def wait_saved_project(page, output_id):
    [project] = parse_qs(urlsplit(page.url).query)['project']
    url = urljoin(page.url, f'/api/comfyart/projects/{project}')
    for _ in range(80):
        response = await page.request.get(url)
        assert response.ok
        project_json = await response.json()
        record = project_json['document']['store'].get(output_id, {})
        if record.get('type') == 'image':
            return
        await asyncio.sleep(.1)
    raise AssertionError('Generated shape was not present in project autosave')


async def test_frozen_kairo(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [
        PIN[k] for k in ('head', 'tree', 'dist')]
    script, requests, blocked = scripted_llm
    mock_ws['price'][MODEL] = .1035
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2.0,
                             'agent-budget-loop': True, 'memory-enabled': False, 'proactive-memory': False,
                             'proactive-skills': False, 'proactive-review': False})
    data = {'pins': PIN, 'brief': CASE['brief'], 'browser_posts': []}
    chat = None
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium')
        ctx = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        await ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        page.on('response', lambda r: data['browser_posts'].append({'path': urlsplit(r.url).path.rsplit('/', 1)[-1], 'status': r.status})
                if r.request.method == 'POST' and re.search(r'/(send|answer|continue|wavespeed/run)$', urlsplit(r.url).path) else None)
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-skills').click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id('skills-card-try').click()
            await page.get_by_test_id('composer-skill-chip').wait_for()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
            await page.locator('.ca-composer__foot input[type=file]').set_input_files(str(REF))
            await page.locator('.ca-composer__chips [data-testid=user-ref-chip]').wait_for()
            composer = page.locator('.ca-composer__input')
            await composer.fill(CASE['brief'])
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as event:
                await composer.press('Enter')
            sent = await event.value
            assert sent.ok
            chat = urlsplit(sent.url).path.split('/')[-2]
            data['intake'] = await intake(page, chat, mock_ws)
            quote_card = await shared.wait_card(page, chat)
            [quote] = shared.pending_quote(chat)
            assert len(quote['lines']) == 1 and not mock_ws['submits']
            data['quote'] = quote
            await quote_card.screenshot(path=str(OUT / '02-quote.png'))
            data['start'] = await shared.confirm(page, quote_card, quote['ask_id'])
            assert await shared._wait(lambda: script.waited, timeout=35)
            data['wait'] = script.waited
            assert script.waited['status'] == 'done' and script.waited['placed'] and script.waited['generation_succeeded']
            [output_id] = script.waited['shapes']
            assert await shared._wait(lambda: any(b.get('type') == 'run_stop' for b in shared.block_list(chat)), timeout=12)
            [stop] = [b for b in shared.block_list(chat) if b.get('type') == 'run_stop']
            data['stop'] = {k: stop[k] for k in ('done', 'self_check', 'copy') if k in stop}
            assert len(await shared.canvas_images(page)) == 2
            data['canvas'] = await check_raster(page, output_id)
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / '03-canvas-and-done.png'))
            await wait_saved_project(page, output_id)
            await page.reload()
            await page.wait_for_function("() => window.__caEditor?.getCurrentPageShapes().filter(s=>s.type==='image').length===2", timeout=20000)
            data['after_reload'] = await check_raster(page, output_id)
            assert data['after_reload']['sha256'] == data['canvas']['sha256']
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.wait_for_function("""id => {
                const shape = [...document.querySelectorAll('.tl-shape')].find(el => el.dataset.shapeId === id);
                const img = shape?.querySelector('img');
                return img?.complete && img.naturalWidth > 0 && img.getBoundingClientRect().width > 0;
            }""", arg=output_id, timeout=15000)
            await page.locator('.lm-loader').wait_for(state='detached', timeout=10000)
            data['after_reload']['native_image_decoded'] = True
            await page.screenshot(path=str(OUT / '04-after-reload.png'))
            assert not blocked and not shared.pending_quote(chat)
            assert len(mock_ws['quotes']) == len(mock_ws['submits']) == len(mock_ws['uploads']) == 1
            [(model, wire)] = mock_ws['submits']
            assert model == mock_ws['quotes'][0]['model_id'] == MODEL
            assert (wire['aspect_ratio'], wire['resolution']) == ('3:4', '2k')
            [url] = wire['images']
            data['provider_reference'] = mock_ws['uploads'][url]
            assert data['provider_reference']['sha256'] == CASE['source_sha256']
            data['provider_prompt_sha256'] = sha256(wire['prompt'].encode()).hexdigest()
            assert data['provider_prompt_sha256'] == CASE['prompt_sha256']
            gen = [b['input'] for b in shared.block_list(chat) if b.get('type') == 'tool_use' and b.get('name') == 'generate_image']
            [request] = gen
            assert request['refs'] == [script.ref] and request['ref_modes'] == ['content']
            data['planned'] = {'width': request['width'], 'height': request['height'], 'ratio': request['ratio'], 'count': request['count'],
                               'ref_mode': 'content', 'ref_count': 1}
            assert not [r for r in data['browser_posts'] if r['path'] == 'continue']
            data['passed'] = True
        finally:
            data.update(supplier=mock_ws, planner_requests=requests, tool_sequence=script.issued,
                        external_requests=blocked, transcript=shared.block_list(chat) if chat else [])
            shared.save('evidence.json', data)
            try:
                if not data.get('passed'):
                    await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000)
            finally:
                if chat and (active := shared.bot_turns.ACTIVE_TURNS.get(chat)):
                    active.handle.stop_requested = True
                    bot_asks.cancel_chat_asks(chat)
                    await shared._wait(lambda: chat not in shared.bot_turns.ACTIVE_TURNS, timeout=4)
                await browser.close()
