"""One real planner intake, stopped on the first native question card."""
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

import aiohttp
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from ComfyArt.api import bot_asks
from loopback_fixture import local_app, mock_ws, ws_forward  # noqa: F401

OUT = Path(os.environ['PACKAGING_QA_OUT'])
PIN = json.loads(os.environ['PHOTO_SPLIT_PIN'])
CASE = json.loads(Path(os.environ['PHOTO_SPLIT_CASE']).read_text())
BROKER = os.environ['PHOTO_SPLIT_BROKER']
GRANT = os.environ['PHOTO_SPLIT_GRANT']


@pytest.fixture
async def official_only(monkeypatch):
    original_request = aiohttp.ClientSession._request
    blocked = []

    async def route(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        kwargs['allow_redirects'] = False
        if address.netloc == 'api.deepseek.com' and address.scheme == 'https':
            assert (method, address.path) in {('GET', '/models'), ('GET', '/v1/models'),
                                              ('POST', '/chat/completions'), ('POST', '/v1/chat/completions')}
            url = f'http://127.0.0.1:{BROKER}{address.path}'
            kwargs['headers'] = {**(kwargs.get('headers') or {}), 'X-Smoke-Grant': GRANT}
        elif address.hostname not in ('127.0.0.1', 'localhost', '::1') or (
                method == 'POST' and (address.path.startswith('/api/v3/') or address.path.endswith('/wavespeed/run'))):
            blocked.append((method, address.path))
            raise RuntimeError('Supplier and other external routes disabled for planner smoke')
        return await original_request(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, '_request', route)
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'isolated-loopback-placeholder')
    return blocked


async def test_official_deepseek_native_intake(local_app, mock_ws, ws_forward, official_only, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [
        PIN[k] for k in ('head', 'tree', 'dist')]
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'llm_mode': 'official', 'llm_provider': 'deepseek', 'agent-credits-usd': 2,
                             'agent-budget-loop': True, 'memory-enabled': False, 'proactive-memory': False,
                             'proactive-skills': False, 'proactive-review': False})
    data = {'pin': PIN, 'brief': CASE['brief'], 'browser_posts': []}
    chat = None
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium')
        ctx = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        await ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await ctx.route(re.compile(r'/wavespeed/run(?:\?|$)'), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        page.on('request', lambda r: data['browser_posts'].append(urlsplit(r.url).path.rsplit('/', 1)[-1])
                if r.method == 'POST' and re.search(r'/(send|answer|continue|wavespeed/run)$', urlsplit(r.url).path) else None)
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-skills').click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{CASE["skill"]}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id('skills-card-try').click()
            await page.get_by_test_id('composer-skill-chip').wait_for()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
            composer = page.locator('.ca-composer__input')
            await composer.fill(CASE['brief'])
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as event:
                await composer.press('Enter')
            sent = await event.value
            assert sent.ok and sent.request.post_data_json['text'] == CASE['brief']
            chat = urlsplit(sent.url).path.split('/')[-2]
            card = await shared.wait_dock(page, timeout=110_000)
            snap = await shared.read_page(card)
            data['card'] = snap
            inputs = card.locator('.ca-q__block input.ca-q__input')
            snap['editable_fields'] = [await inputs.nth(n).is_editable() for n in range(await inputs.count())]
            snap['submit_disabled'] = await card.locator('.ca-q__submit').is_disabled()
            await card.screenshot(path=str(OUT / '01-live-intake.png'))
            questions = [b for b in shared.block_list(chat) if b.get('kind') == 'question']
            data['question_states'] = [q.get('status') for q in questions]
            data['no_canvas_images'] = not await shared.canvas_images(page)
            is_layout = r'分割|分屏|对半|版式|构图|拼接'
            is_ratio = r'画幅|比例|尺寸|[0-9]\s*[:：]\s*[0-9]'
            is_abstraction = r'抽象|几何化'
            is_source = r'来源|从哪|素材|照片怎么|怎么来|照片用'
            rows = [' '.join([prompt, *options]) for prompt, options in zip(snap['prompts'], snap['labels'], strict=True)]
            data['role_evidence'] = {
                'layout_and_ratio': [i + 1 for i, row in enumerate(rows) if re.search(is_layout, row) and re.search(is_ratio, row)],
                'abstraction': [i + 1 for i, prompt in enumerate(snap['prompts']) if re.search(is_abstraction, prompt)],
                'photo_source': [i + 1 for i, (prompt, row) in enumerate(zip(snap['prompts'], rows, strict=True))
                                 if re.search(is_source, prompt) and re.search(r'上传|提供', row) and re.search(r'生成', row)],
                'standalone_edge': [i + 1 for i, prompt in enumerate(snap['prompts']) if re.search(r'边缘|硬边|柔边', prompt)],
            }
            assert data['browser_posts'] == ['send'] and data['no_canvas_images']
            assert all(not mock_ws[key] for key in ('quotes', 'submits', 'uploads'))
            assert all(method == 'GET' and path in ('/v1/models', '/models') for method, path in official_only)
            assert data['question_states'] == ['pending'] and snap['block_count'] == 3, snap
            assert snap['selected'] == [0, 0, 0] and snap['editable_fields'] == [True, True, True], snap
            roles = data['role_evidence']
            assert not roles['standalone_edge'], roles
            assert all(len(roles[key]) == 1 for key in ('layout_and_ratio', 'abstraction', 'photo_source')), roles
            assert sorted(roles['layout_and_ratio'] + roles['abstraction'] + roles['photo_source']) == [1, 2, 3], roles
            data['passed'] = True
        finally:
            data.update(supplier_counts={k: len(mock_ws[k]) for k in ('quotes', 'submits', 'uploads')},
                        supplier_or_other_outbound_attempts=official_only)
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
