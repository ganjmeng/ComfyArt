"""Replay the already paid file with real native confirmation and result preview."""
from base64 import b64decode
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

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from ComfyArt.api import bot_media, bot_turns, mcp_commands
from test_a_class_fullapp_e2e_911 import _attached
from planner_boundary import inspect_planner_images
from probe import CASE, EDIT, OUT, PIN, SOURCE, observe_product

ARCHIVE = Path(os.environ['PORTRAIT_REPLAY_ARCHIVED_ORIGINAL'])
ORIGINAL = ARCHIVE.read_bytes()
ORIGINAL_SHA = '4779328622304a54882d0e9e428b024bbdbe6d5fc53889931ef74922da2c77f7'
REJECTED_LIVE_PREVIEW_SHA = 'c469570aaaeeac4b629408c2e069b147dd2397e1aee2a3fad7497128c40715d2'
assert sha256(ORIGINAL).hexdigest() == ORIGINAL_SHA
SKILL = CASE['skill']
SHOT = 'three_quarter'
LABEL = '七分身专业形象照'
BRIEF = CASE['brief']
FINISH = '已落板一张七分身人像。双膝与下沿取景仍待复核。'
PLAN_FILE = OUT / 'frozen-planner-images.json'


def archived_result(model, request):
    if (model, request.get('aspect_ratio'), request.get('resolution')) != (EDIT, '3:4', '2k'):
        return None
    return ORIGINAL, {'pixels': [1664, 2224], 'archived_provider_task': '6e41aebbb2fd47cdbbde17129d4d38b1'}


class CloseoutScript:
    phase = 'skill'
    ref = None
    holder = None
    shape = None

    def __init__(self):
        self.calls = []
        self.requests = []

    def call(self, name, args):
        self.calls.append({'tool': name, 'arguments': args})
        response = shared._calls((name, args))
        response['choices'][0]['message']['tool_calls'][0]['id'] = f'closeout-{len(self.calls)}'
        return response

    def respond(self, messages):
        allowed = json.loads(PLAN_FILE.read_text())['allowed_inline_sha256']
        sent, authorized = inspect_planner_images(messages, allowed)
        self.requests.append({'phase': self.phase, 'image_digests': sent, 'authorized': authorized})
        assert authorized, self.requests[-1]
        if self.phase == 'skill':
            assert BRIEF in shared._messages_text(messages)
            self.phase = 'plan'
            return self.call('skill', {'action': 'read', 'name': SKILL})
        if self.phase == 'plan':
            [self.ref] = dict.fromkeys(row['id'] for row in _attached(messages))
            self.phase = 'quote'
            return self.call('portrait_studio_plan', {
                'refs': [self.ref], 'shots': SHOT, 'outfit': 'A', 'scene': 'A',
                'locked': ['原发型', '原脸部', '原肤色'],
                'outfit_desc': '黑色针织背心、白色长袖、卡其裤和原橄榄色肩包',
            })
        spec = {'skill': SKILL, 'shot': SHOT, 'count': 1, 'refs': [self.ref],
                'ref_modes': ['content'], 'ratio': '3:4',
                'prompt': 'Natural studio lighting, original olive patterned bag and left strap, both knees visible, mid-calf framing.'}
        if self.phase == 'quote':
            plan = shared._last_tool_json(messages, 'slots')
            assert plan['slots'] == [{'slot': 1, 'shot': SHOT}]
            self.phase = 'generate'
            return self.call('quote_plan', {'steps': [{'text': LABEL, 'tool': 'generate_image', 'arguments': spec}]})
        if self.phase == 'generate':
            self.phase = 'collect'
            return self.call('generate_image', spec)
        if self.phase == 'collect':
            [self.holder] = shared._all_ids(messages)
            self.phase = 'wait'
            return self.call('wait_generation', {'ids': [self.holder]})
        if self.phase == 'wait':
            [row] = shared._last_tool_json(messages, 'results')['results']
            assert row.get('placed') and row.get('generation_succeeded'), row
            [self.shape] = row['shapes']
            self.phase = 'finish'
            return self.call('view_canvas', {'ids': [self.shape], 'max_px': 1024})
        assert self.phase == 'finish'
        [preview] = set(sent).difference(self.source_digests)
        assert preview == REJECTED_LIVE_PREVIEW_SHA
        assert not inspect_planner_images(messages, self.source_digests)[1]
        assert set(sent) == set(self.source_digests).intersection(sent) | {preview}
        self.phase = 'done'
        return shared._reply(FINISH)


async def test_frozen_paid_result_reaches_preview_and_done(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [
        PIN[field] for field in ('head', 'tree', 'dist')]
    source = SOURCE.read_bytes()
    assert sha256(source).hexdigest() == CASE['source_sha256']
    planner_copy = b64decode(bot_media.planner_jpeg(source)['data'])
    sent_copy = b64decode(bot_media.planner_jpeg(planner_copy)['data'])
    script, calls, blocked = scripted_llm
    script.source_digests = sorted({sha256(item).hexdigest() for item in (planner_copy, sent_copy)})
    PLAN_FILE.write_text(json.dumps({'allowed_inline_sha256': script.source_digests}))
    shared.write_settings(**{
        'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True, 'llm_mode': 'official', 'llm_provider': 'deepseek',
        'agent-credits-usd': 2, 'agent-budget-loop': True, 'memory-enabled': False, 'proactive-memory': False,
        'proactive-skills': False, 'proactive-review': False,
    })
    evidence = {'pins': PIN, 'source_sha256': CASE['source_sha256'], 'provider_original_sha256': ORIGINAL_SHA,
                'paid_submissions': 0, 'native_plans': [], 'priced_plans': [], 'resolved_price_inputs': [],
                'placement_receipts': [], 'uses_scripted_planner_and_archived_paid_image': True}
    observe_product(monkeypatch, evidence, verified_original=('task1', ORIGINAL))
    terminal = []
    broadcast = bot_turns.broadcast

    def observe_terminal(event, payload):
        if event == 'turn_done':
            terminal.append(payload)
        return broadcast(event, payload)

    monkeypatch.setattr(bot_turns, 'broadcast', observe_terminal)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-skills').click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id('skills-card-try').click()
            await page.get_by_test_id('composer-skill-chip').wait_for(timeout=15000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(mcp_commands, '_open_pages', lambda: dict(mcp_commands._pages))
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(SOURCE))
            await page.get_by_test_id('user-ref-chip').wait_for(timeout=15000)
            [input_shape] = await shared.canvas_images(page)
            composer = page.locator('.ca-composer__input')
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as response:
                await composer.press('Enter')
            sent = await response.value
            assert sent.ok and [row['id'] for row in sent.request.post_data_json['refs']] == [input_shape['id']]
            chat = urlsplit(sent.url).path.split('/')[-2]
            assert await shared._wait(lambda: shared.pending_quote(chat) or terminal, timeout=30)
            [quote] = shared.pending_quote(chat)
            assert len(quote['lines']) == 1 and not mock_ws['submits'] and not mock_ws['uploads']
            evidence['quote'] = quote
            evidence['native_start'] = await shared.confirm(page, page.get_by_test_id('chat-inline-planquote'), quote['ask_id'])
            assert await shared._wait(lambda: terminal, timeout=55)
            assert terminal[-1]['status'] == 'done', terminal[-1]
            await page.get_by_text(FINISH, exact=True).last.wait_for(timeout=12000)
            [output] = [row for row in await shared.canvas_images(page) if row['id'] != input_shape['id']]
            raw = await page.request.get(urljoin(page.url, output['src']))
            assert raw.ok and await raw.body() == ORIGINAL and output['id'] == script.shape == evidence['preview_shape']
            with Image.open(BytesIO(await raw.body())) as image:
                assert image.size == (1664, 2224)
            check = terminal[-1]['self_check']
            assert {key: check[key] for key in ('expected', 'generated', 'placed', 'missing')} == {
                'expected': 1, 'generated': 1, 'placed': 1, 'missing': 0,
            }
            assert script.phase == 'done' and len(mock_ws['submits']) == len(mock_ws['uploads']) == 1
            assert evidence['native_plans'][0]['slots'] == [{'slot': 1, 'shot': SHOT}]
            assert not blocked and not shared.pending_quote(chat)
            evidence['passed'] = True
            evidence['checked_old_allowlist_rejects_result_preview'] = True
            evidence['reproduced_live_403_preview_sha256'] = REJECTED_LIVE_PREVIEW_SHA
            await page.screenshot(path=str(OUT / 'verified-closeout.png'))
        finally:
            evidence.update(script=script.calls, scripted_requests=script.requests, response_calls=calls,
                            terminal=terminal, external_request_attempts=blocked, mock_supplier=mock_ws)
            shared.save('evidence.json', evidence)
            if not evidence.get('passed'):
                await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000)
            await browser.close()


shared.Script = CloseoutScript
shared.mounted_result = archived_result
