"""Frozen SONA user input and real Chromium, with localhost model and image servers."""
from copy import deepcopy
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import _attached

ROOT = Path(__file__).resolve().parent
OUT = Path(os.environ['SONA_OUT'])
HEAD = '94dcc27fd906bdb7ad1f4903fb00c67b1fd4e83b'
TREE = 'abb95d7e63ba59ba738389e7fc6dfd697b8f26fa'
DIST = '324948986ab12e802d1f7003ad06117c492c1cd0'
SKILL = 'product-website'
BRIEF = '为便携音频硬件品牌「声屿 SONA」的桌面蓝牙音箱「SONA Mini 2」设计产品官网落地页视觉：主打铝镁合金声学腔体、360° 全向声场与 24 小时续航，调性冷静克制偏工业设计极简感，需要涵盖首屏 Hero、核心卖点展示与规格对比区，暂无现成产品图或官网线框。'
SEED_PATH = Path(os.environ["SONA_REFERENCE_PNG"])
SEED = SEED_PATH.read_bytes()
SEED_SHA = sha256(SEED).hexdigest()
MODE = os.environ['SONA_MODE']
assert MODE in ('anchored', 'early-missing-ref', 'uploaded', 'archived-png')
FINISH = '官网分区视觉稿已放上画布。未实测的规格均标注为概念示例。'
ASK = {'questions': [
    {'id': 'scope', 'prompt': '这组声屿落地页希望以什么形态交付？', 'options': [
        {'id': 'A', 'label': '整幅长页视觉'}, {'id': 'B', 'label': '分区视觉稿一组 3 张'},
        {'id': 'C', 'label': '先明确首屏方向'}], 'allow_other': True},
    {'id': 'copy', 'prompt': 'SONA Mini 2 的页面文案用什么语言？', 'options': [
        {'id': 'A', 'label': '中文'}, {'id': 'B', 'label': '英文'}, {'id': 'C', 'label': '中英混排'}],
     'allow_other': True},
    {'id': 'comparison', 'prompt': '产品规格要和哪个对象比较？', 'options': [
        {'id': 'A', 'label': '上一代 SONA Mini'}, {'id': 'B', 'label': '只展示本代规格'}], 'allow_other': True},
]}
ANCHOR = {'skill': SKILL, 'count': 1, 'ratio': '4:3', 'prompt': 'SONA Mini 2 干净的产品基准图。桌面蓝牙音箱，铝镁合金腔体，冷静工业极简，显示 SONA 字样，无官网布局。'}
SECTIONS = (
    ('首屏 Hero', 'SONA Mini 2 官网首屏 Hero。双语排版，冷静工业极简，突出产品与 SONA 标识。'),
    ('核心卖点', 'SONA Mini 2 官网核心卖点。展示铝镁合金声学腔体、360° 全向声场与 24 小时续航，双语排版。'),
    ('规格对比', 'SONA Mini 2 官网规格对比区。与上一代 SONA Mini 对比。未给实测的值清楚标注为概念示例数据。'),
)


class Sona:
    def __init__(self):
        self.phase = 0
        self.offsets = []
        self.issued = []
        self.anchor_shape = None
        self.followup = [{'tool': 'generate_image', 'text': title,
                          'arguments': {'skill': SKILL, 'count': 1, 'ratio': '16:9', 'prompt': prompt}}
                         for title, prompt in SECTIONS]
        self.sent = 0
        self.waited = []
        self.finished = 0

    def command(self, tool, args):
        index = len(self.issued)
        self.issued.append({'tool': tool, 'arguments': deepcopy(args)})
        reply = shared._calls((tool, args))
        for choice in reply['choices']:
            for call in choice['message']['tool_calls']:
                call['id'] = f'sona-{index}-{call["id"]}'
        return reply

    def use_verified_reference(self, shape):
        assert shape.startswith('shape:')
        self.anchor_shape = shape
        for step in self.followup:
            step['arguments'].update(refs=[shape], ref_modes=['content'])

    def respond(self, messages):
        if self.phase == 0:
            self.phase = 1
            return self.command('skill', {'action': 'read', 'name': SKILL})
        if self.phase == 1:
            phrases = ('first submit a quote_plan', 'ref_modes content', 'conceptual example data')
            context = shared._messages_text(messages)
            off = (shared._last_tool_json(messages, 'next_offset') or {}).get('next_offset')
            if not all(value in context for value in phrases) and off and off not in self.offsets:
                self.offsets.append(off)
                return self.command('skill', {'action': 'read', 'name': SKILL, 'offset': off})
            assert all(value in context for value in phrases), context[-1400:]
            self.phase = 2
            return self.command('ask_user', ASK)
        if self.phase == 2:
            if MODE in ('early-missing-ref', 'uploaded'):
                if MODE == 'uploaded':
                    [attachment] = _attached(messages)
                    self.use_verified_reference(attachment['id'])
                self.phase = 6
                return self.command('quote_plan', {'steps': self.followup})
            self.phase = 3
            return self.command('quote_plan', {'steps': [{'tool': 'generate_image', 'text': '产品基准锚点', 'arguments': ANCHOR}]})
        if self.phase == 3:
            self.phase = 4
            return self.command('generate_image', ANCHOR)
        if self.phase == 4:
            self.phase = 5
            [anchor_id] = shared._all_ids(messages)
            return self.command('wait_generation', {'ids': [anchor_id]})
        if self.phase == 5:
            [row] = shared._last_tool_json(messages, 'results')['results']
            if MODE == 'archived-png':
                assert row['status'] == 'error', row
                self.finished += 1
                return shared._reply('原始 PNG 锚点未能放上画布。')
            assert row['placed']
            [shape] = row['shapes']
            self.use_verified_reference(shape)
            self.phase = 6
            return self.command('quote_plan', {'steps': self.followup})
        if self.sent < len(self.followup):
            args = self.followup[self.sent]['arguments']
            self.sent += 1
            return self.command('generate_image', args)
        ids = shared._all_ids(messages)[int(MODE == 'anchored'):]
        assert len(ids) == 3, ids
        left = [holder for holder in ids if holder not in self.waited]
        if left:
            self.waited.append(left[0])
            return self.command('wait_generation', {'ids': left[:1]})
        self.finished += 1
        return shared._reply(FINISH)


def image_fixture(task, ratio, index):
    if MODE in ('anchored', 'archived-png') and index == 0:
        assert ratio == '4:3' and sha256(SEED).hexdigest() == SEED_SHA
        return SEED
    assert ratio == '16:9'
    image = Image.new('RGB', (2048, 1152), ['#40505b', '#394c42', '#4b4251'][index % 3])
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 88)
    draw.text((1024, 576), f'SONA loopback {task}', fill='white', font=font, anchor='mm')
    buf = io.BytesIO()
    image.save(buf, 'PNG')
    return buf.getvalue()


@pytest.fixture(autouse=True)
def seed_local_replay(monkeypatch):
    monkeypatch.setattr(shared, 'Script', Sona, raising=False)
    monkeypatch.setattr(shared, 'mount_image', image_fixture, raising=False)
    monkeypatch.setattr(shared, 'SIZES', {'4:3': (2048, 1536), '16:9': (2048, 1152)})
    monkeypatch.setattr(shared, 'OUT', OUT)


async def test_frozen_sona(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [HEAD, TREE, DIST]
    shared._add_flare_models(monkeypatch)
    script, llm, blocked = scripted_llm
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2.0,
                             'bot-max-steps': 30, 'agent-wall-time-min': 4, 'agent-budget-loop': True,
                             'memory-enabled': False, 'proactive-memory': False, 'proactive-skills': False,
                             'proactive-review': False})
    terminal = []
    broadcast = shared.bot_turns.broadcast

    def observe(event, payload):
        if event == 'turn_done':
            terminal.append(payload.copy())
        broadcast(event, payload)

    monkeypatch.setattr(shared.bot_turns, 'broadcast', observe)
    data = {'head': HEAD, 'tree': TREE, 'dist': DIST, 'mode': MODE, 'brief': BRIEF, 'start': []}
    chat = None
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
            await page.get_by_test_id('composer-skill-chip').wait_for(timeout=12000)
            assert not await page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]').count()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
            if MODE == 'uploaded':
                await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(SEED_PATH))
                await page.locator('.ca-composer__chips [data-testid="user-ref-chip"]').wait_for(timeout=15000)
            composer = page.locator('.ca-composer__input')
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as response:
                await composer.press('Enter')
            sent = await response.value
            assert sent.status == 200
            data['send'] = sent.request.post_data_json
            chat = urlsplit(sent.url).path.split('/')[-2]
            dock = await shared.wait_dock(page, timeout=30000)
            data['intake'] = await shared.read_page(dock)
            assert data['intake']['block_count'] == 3 and data['intake']['selected'] == [0, 0, 0]
            assert not mock_ws['quotes'] and not mock_ws['submits']
            await dock.screenshot(path=str(OUT / '01-intake.png'))
            for i, option in enumerate((1, 2, 0)):
                await shared.select_on_block(dock, i, option)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as response:
                await dock.get_by_role('button', name=re.compile('提交')).click()
            answered = await response.value
            assert answered.status == 202
            data['intake_answer'] = answered.request.post_data_json

            card = await shared.wait_card(page, chat)
            first = shared.pending_quote(chat)[0]
            data['first_quote'] = first
            assert not mock_ws['submits']
            assert len(first['lines']) == (1 if MODE in ('anchored', 'archived-png') else 3)
            if MODE == 'uploaded':
                data['uploaded_before_start'] = await shared.canvas_images(page)
                assert [row['id'] for row in data['uploaded_before_start']] == [script.anchor_shape]
            await card.screenshot(path=str(OUT / '02-first-quote.png'))
            data['start'].append(await shared.confirm(page, card, first['ask_id']))
            if MODE == 'anchored':
                next_card = await shared.wait_card(page, chat, exclude=first['ask_id'])
                next_quote = shared.pending_quote(chat)[0]
                placed = await shared.canvas_images(page)
                assert len(placed) == 1 and placed[0]['id'] == script.anchor_shape
                assert placed[0]['pixels'] == [2048, 1536] and len(next_quote['lines']) == 3
                assert len(mock_ws['submits']) == 1 and not mock_ws['uploads']
                data.update(section_quote=next_quote, anchor_before_second_start=placed)
                await next_card.screenshot(path=str(OUT / '03-section-quote.png'))
                data['start'].append(await shared.confirm(page, next_card, next_quote['ask_id']))

            assert await shared._wait(lambda: bool(terminal), timeout=45), 'run did not finish'
            assert terminal[-1]['status'] == 'done', terminal[-1]
            assert script.finished == 1 and not blocked
            if MODE == 'archived-png':
                assert len(mock_ws['submits']) == 1 and not await shared.canvas_images(page)
                await page.screenshot(path=str(OUT / '04-final-canvas.png'))
                data['observed'] = True
                return
            await page.get_by_text(FINISH, exact=True).wait_for(timeout=8000)
            await page.evaluate('() => { window.__caEditor.zoomToFit({animation:{duration:0}}) }')
            await page.screenshot(path=str(OUT / '04-final-canvas.png'))
            data['final_canvas'] = await shared.canvas_images(page)
            expected = [shared.EDIT if MODE != 'early-missing-ref' else shared.STILL] * 3
            if MODE == 'anchored':
                expected.insert(0, shared.STILL)
            assert [model for model, _ in mock_ws['submits']] == expected
            payloads = [payload for _, payload in mock_ws['submits']]
            assert len(data['final_canvas']) == len(expected) + int(MODE == 'uploaded')
            assert len({item['src'] for item in data['final_canvas']}) == len(data['final_canvas'])
            assert [item['aspect_ratio'] for item in payloads] == (['4:3', '16:9', '16:9', '16:9'] if MODE == 'anchored' else ['16:9'] * 3)
            if MODE in ('anchored', 'uploaded'):
                assert all(len(item['images']) == 1 and mock_ws['uploads'][item['images'][0]]['sha256'] == SEED_SHA
                           for item in payloads[int(MODE == 'anchored'):])
            else:
                assert not mock_ws['uploads'] and all(not item.get('images') for item in payloads)
            data['observed'] = True
        finally:
            if not data.get('observed'):
                await page.screenshot(path=str(OUT / 'diagnostic.png'), timeout=5000)
            data.update(provider=mock_ws, model_attempts=llm, script=script.issued, browser_terminal=terminal,
                        external_request_attempts=blocked, transcript=shared.block_list(chat) if chat else [])
            shared.save('evidence.json', data)
            await browser.close()
