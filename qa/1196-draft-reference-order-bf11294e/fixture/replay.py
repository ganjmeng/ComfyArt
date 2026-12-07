"""Exercise the two real #39 references and historical output in the packaged app."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from ComfyArt.api import bot_asks
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import _attached

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ['PACKAGING_QA_OUT'])
CASE = json.loads((HERE / 'CASE.json').read_text())
PIN = json.loads((HERE / 'pins.json').read_text())
INPUTS = Path(os.environ['CLOTHING_REFERENCES'])
HISTORICAL = Path(os.environ['CLOTHING_HISTORICAL'])
ROLES = ('person', 'garment')
ORIGINAL = (HISTORICAL / CASE['original']['file']).read_bytes()
PROMPT = (HISTORICAL / 'prompt.txt').read_bytes()
SKILL = 'clothing-swap'
MODEL = shared.EDIT


def check_png(data, expected):
    assert sha256(data).hexdigest() == expected['sha256']
    with Image.open(BytesIO(data)) as image:
        assert image.format == 'PNG' and list(image.size) == expected['pixels']


class Clothing:
    def __init__(self):
        self.phase = 0
        self.issued = []
        self.waited = None
        self.args = None
        self.refs = None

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
            assert skill['id'] == SKILL and isinstance(skill.get('instructions'), str) and skill['instructions']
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
            return self.call('wait_generation', {'ids': shared._all_ids(messages)})
        [self.waited] = shared._last_tool_json(messages, 'results')['results']
        return shared._reply('已按你选的整体换装方案完成，已把 1 张换装图放到画布。' if self.waited.get('placed') else '这张换装图未能放到画布。')


@pytest.fixture(autouse=True)
def archived_media(monkeypatch):
    for role in ROLES:
        check_png((INPUTS / CASE[role]['file']).read_bytes(), CASE[role])
    check_png(ORIGINAL, CASE['original'])
    assert sha256(PROMPT).hexdigest() == CASE['prompt_sha256']
    monkeypatch.setattr(shared, 'Script', Clothing, raising=False)

    def result(model, body):
        if (model, body.get('aspect_ratio'), body.get('resolution'), len(body.get('images') or [])) != (MODEL, '3:4', '2k', 2):
            return None
        return ORIGINAL, {'role': 'historical-clothing-swap', 'pixels': CASE['original']['pixels'], 'ratio': '3:4'}

    monkeypatch.setattr(shared, 'mounted_result', result, raising=False)


async def test_frozen_clothing_swap_draft(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [
        PIN[k] for k in ('head', 'tree', 'dist')]
    script, requests, blocked = scripted_llm
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2.0,
                             'agent-budget-loop': True, 'memory-enabled': False, 'proactive-memory': False,
                             'proactive-skills': False, 'proactive-review': False})
    data = {'pins': PIN, 'brief': CASE['brief'], 'posts': []}
    chat = None
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium')
        ctx = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        await ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        page.set_default_timeout(7000)
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        page.on('response', lambda r: data['posts'].append({'path': urlsplit(r.url).path, 'status': r.status})
                if r.request.method == 'POST' and re.search(r'/(?:send|answer|continue|wavespeed/run)$', urlsplit(r.url).path) else None)
        try:
            await page.goto(local_app)
            prefs = await page.request.put(urljoin(page.url, "/api/comfyart/wavespeed/confirm"),
                                           data={"confirm_credits": 0})
            assert prefs.ok and (await prefs.json())["confirm_credits"] == 0
            data["fixture_confirm_credits"] = 0
            await page.get_by_test_id('rail-new').click()
            await page.locator('.tl-canvas').wait_for()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
            files = page.locator('.ca-composer__foot input[type=file]')
            await page.locator('.lm-loader').wait_for(state='detached')
            chips = page.locator('.ca-composer__chips [data-testid=composer-capsule][data-loose] [data-testid=user-ref-chip]')
            for i, role in enumerate(ROLES):
                await files.set_input_files(str(INPUTS / CASE[role]['file']))
                await chips.nth(i).wait_for()
            assert await chips.all_inner_texts() == ['image-1', 'image-2']
            panel = page.get_by_test_id('project-references')
            await expect(panel).to_be_visible()
            cards = panel.get_by_test_id('project-reference-card')
            await expect(cards).to_have_count(2)
            names = cards.locator('.ca-project-refs__name')
            await expect(names).to_have_text([CASE['garment']['file'], CASE['person']['file']])
            draft = page.locator('[data-testid=composer-capsule][data-loose]')
            badges = cards.get_by_test_id('project-reference-draft-position')
            attach = {role: cards.filter(has_text=CASE[role]['file']).get_by_test_id('project-reference-attach')
                      for role in ROLES}

            async def observe(roles, visible_numbers):
                await expect(chips).to_have_text([f'image-{i}' for i in range(1, len(roles) + 1)])
                for i, role in enumerate(roles):
                    await expect(draft.nth(i)).to_have_attribute('title', CASE[role]['file'])
                    await expect(attach[role]).to_have_accessible_name(
                        f'从草稿移除 · {CASE[role]["file"]} · 草稿附件第 {i + 1} 项')
                await expect(badges).to_have_text(visible_numbers)
                return {'composer': list(roles), 'shelf': ['garment', 'person'], 'shelf_badges': visible_numbers}

            data['ordering'] = {'uploaded': await observe(ROLES, ['2', '1'])}
            await panel.screenshot(path=str(OUT / '00a-shelf-recency.png'))
            await draft.nth(0).get_by_role('button').click()
            await observe(('garment',), ['1'])
            await expect(attach['person']).to_have_accessible_name(f'添加到对话 · {CASE["person"]["file"]}')
            await attach['person'].focus()
            await attach['person'].press('Space')
            data['ordering']['person_reattached'] = await observe(('garment', 'person'), ['1', '2'])
            await panel.screenshot(path=str(OUT / '00b-shelf-after-reattach.png'))
            # Restore the frozen request's person-first semantics through the same UI controls.
            await attach['garment'].click()
            await observe(('person',), ['1'])
            await attach['garment'].focus()
            await attach['garment'].press('Enter')
            data['ordering']['sent'] = await observe(ROLES, ['2', '1'])
            assert not mock_ws['uploads'] and not mock_ws['quotes'] and not mock_ws['submits']
            originals, bounds = [], []
            for role in ROLES:
                card = cards.filter(has_text=CASE[role]['file'])
                thumb = card.get_by_test_id('project-reference-attach')
                await expect(thumb).to_be_visible()
                await expect(thumb).to_have_attribute('aria-pressed', 'true')
                img = thumb.locator('img')
                await img.evaluate('img => img.decode()')
                src = await img.get_attribute('src')
                source = await page.request.get(urljoin(page.url, src))
                assert source.ok
                check_png(await source.body(), CASE[role])
                originals.append({'role': role, 'sha256': CASE[role]['sha256']})
                bounds.append(await thumb.bounding_box())
            [first, second] = bounds
            separate = (first['x'] + first['width'] <= second['x'] or second['x'] + second['width'] <= first['x']
                        or first['y'] + first['height'] <= second['y'] or second['y'] + second['height'] <= first['y'])
            assert separate and not await shared.canvas_images(page)
            data['stage'] = {'visible_cards': 2, 'distinct_thumbnail_bounds': separate, 'canvas_images': 0,
                             'draft': await chips.all_inner_texts(), 'originals_in_draft_order': originals}
            composer = page.locator('.ca-composer__input')
            await composer.fill(CASE['brief'])
            await page.screenshot(path=str(OUT / '00-composer.png'))
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as event:
                await composer.press('Enter')
            sent = await event.value
            assert sent.ok
            sent_refs = sent.request.post_data_json['refs']
            assert [(ref['id'], ref['name'], ref['kind']) for ref in sent_refs] == [
                (f'loose:{i}', CASE[role]['file'], 'image') for i, role in enumerate(ROLES)]
            data['send_references'] = [{'id': ref['id'], 'role': role} for role, ref in zip(ROLES, sent_refs, strict=True)]
            chat = urlsplit(sent.url).path.split('/')[-2]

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
            assert len(quote['lines']) == 1 and not mock_ws['submits'] and not mock_ws['uploads']
            assert not await shared.canvas_images(page)
            await quote_card.screenshot(path=str(OUT / '02-quote.png'))
            data['start'] = await shared.confirm(page, quote_card, quote['ask_id'])
            assert await shared._wait(lambda: script.waited, timeout=32)
            data['wait'] = script.waited
            assert script.waited['status'] == 'done' and script.waited['placed'] and script.waited['generation_succeeded']
            [output_shape] = script.waited['shapes']
            [image] = await shared.canvas_images(page)
            assert image['id'] == output_shape
            downloaded = await page.request.get(urljoin(page.url, image['src']))
            assert downloaded.ok
            delivered = await downloaded.body()
            check_png(delivered, CASE['original'])
            assert delivered == ORIGINAL and image['pixels'] == CASE['original']['pixels']
            data['delivery'] = {'mime': 'image/png', 'pixels': image['pixels'], 'display': image['display'],
                                'sha256': sha256(delivered).hexdigest(), 'same_bytes_as_historical': True, 'canvas_images': 1}
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / '03-canvas.png'))

            assert not blocked and not shared.pending_quote(chat)
            assert not [p for p in data['posts'] if p['path'].endswith('/continue')]
            assert len(mock_ws['quotes']) == len(mock_ws['submits']) == 1
            [(model, payload)] = mock_ws['submits']
            assert model == mock_ws['quotes'][0]['model_id'] == MODEL
            assert (payload['aspect_ratio'], payload['resolution']) == ('3:4', '2k') and 'width' not in payload and 'height' not in payload
            assert len(mock_ws['uploads']) == len(payload['images']) == 2
            data['provider_references'] = [{'role': role, **mock_ws['uploads'][url]}
                                           for role, url in zip(ROLES, payload['images'], strict=True)]
            assert [row['sha256'] for row in data['provider_references']] == [CASE[role]['sha256'] for role in ROLES]
            data['provider_prompt_sha256'] = sha256(payload['prompt'].encode()).hexdigest()
            assert data['provider_prompt_sha256'] == CASE['prompt_sha256']
            assert script.issued == ['skill', 'ask_user', 'quote_plan', 'generate_image', 'wait_generation']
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
