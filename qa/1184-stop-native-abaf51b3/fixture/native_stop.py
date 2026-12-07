"""Native Chromium Stop after real Run approval, before handing off to the canvas."""
import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import aiohttp
from playwright.async_api import async_playwright, expect

from ComfyArt.api import paid_guard
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.providers import BotEvent, ProviderStatus, TurnResult, get_provider
from loopback_fixture import local_app, mock_ws, ws_forward  # noqa: F401
import loopback_fixture as shared
from server import PromptServer

OUTPUT = Path(os.environ['PACKAGING_QA_OUT'])
PIN = json.loads(Path(__file__).with_name('PIN.json').read_text())
GOAL = '请生成一张简单的蓝色圆形插画。'
STOP_COPY = '当前对话轮次已停止，已拒绝提交，未扣费。'


def is_paid_relay(event, data):
    return event == 'comfyart-mcp-command' and data.get('action') == 'generate_image'


async def test_native_stop_after_run_approved(local_app, mock_ws, ws_forward, monkeypatch):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines() == [
        PIN[key] for key in ('head', 'tree', 'dist')]
    approved, release, consumed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    planner_rpc = []
    browser_commands = []
    submit_calls = []
    browser_posts = []
    evidence = {'pins': PIN, 'language': 'zh', 'goal': GOAL}
    provider = get_provider('local-llm')
    assert provider is not None
    real_stop = provider.stop
    real_approval = canvas.maybe_ask_run_approval
    real_submit = canvas.submit_command
    real_sync = PromptServer.instance.send_sync

    async def available():
        return ProviderStatus(available=True, logged_in=True, version='loopback-test')

    async def scripted_plan(turn, emit, handle):
        assert GOAL in turn.user_text and turn.lang == 'zh'
        assert urlsplit(turn.mcp_endpoint).hostname == '127.0.0.1'
        args = {'prompt': 'A simple illustration of a blue circle', 'count': 1}
        await emit(BotEvent(t='tool_use', id='native-1184', name='generate_image', input=args))
        packet = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                  'params': {'name': 'generate_image', 'arguments': args}}
        async with aiohttp.ClientSession() as session:
            async with session.post(turn.mcp_endpoint, json=packet, allow_redirects=False) as response:
                body = await response.json()
                result = body['result']
                [content] = result['content']
                message = content['text']
                planner_rpc.append({'http': response.status, 'is_error': result.get('isError'), 'returned_text': message})
        consumed.set()
        await emit(BotEvent(t='tool_result', id='native-1184', name='generate_image', text=message,
                            is_error=result.get('isError', False)))
        return TurnResult(aborted=handle.stop_requested, error=message if result.get('isError') else '')

    async def pause_after_real_approval(label):
        result = await real_approval(label)
        assert result is None
        approved.set()
        await asyncio.wait_for(release.wait(), timeout=20)
        return result

    async def inspect_real_submit(action, *args, **kwargs):
        if action == 'generate_image':
            submit_calls.append(action)
        return await real_submit(action, *args, **kwargs)

    def inspect_real_browser_dispatch(event, data, sid=None):
        if is_paid_relay(event, data):
            browser_commands.append(data['action'])
        return real_sync(event, data, sid)

    monkeypatch.setattr(provider, 'probe', available)
    monkeypatch.setattr(provider, 'send', scripted_plan)
    assert provider.stop == real_stop
    monkeypatch.setattr(canvas, 'maybe_ask_run_approval', pause_after_real_approval)
    monkeypatch.setattr(canvas, 'submit_command', inspect_real_submit)
    monkeypatch.setattr(PromptServer.instance, 'send_sync', inspect_real_browser_dispatch)
    shared.write_settings(**{'bot-provider': 'local-llm', 'enable-bot': True, 'enable-mcp': True,
                             'memory-enabled': False, 'proactive-memory': False,
                             'proactive-skills': False, 'proactive-review': False})

    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width': 1360, 'height': 850}, locale='zh-CN')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        page.on('response', lambda response: browser_posts.append({'path_end': urlsplit(response.url).path.rsplit('/', 1)[-1],
                                                                  'http': response.status})
                if response.request.method == 'POST' and re.search(r'/(send|answer|stop|wavespeed/run|mcp_command_result)$',
                                                                  urlsplit(response.url).path) else None)
        chat = None
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-new').click()
            composer = page.locator('.ca-composer__input')
            await expect(composer).to_be_visible()
            project, _ = await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
            await page.locator('.lm-loader').wait_for(state='hidden')
            created = await page.request.post(urljoin(page.url, '/api/comfyart/bot/chats'), data={
                'project': project, 'provider': provider.id, 'run_mode': 'ask', 'title': '停止后不发送生成请求',
            })
            assert created.ok
            chat = (await created.json())['chat']['id']
            await page.get_by_role('button', name='历史对话', exact=True).click()
            await page.locator('.ca-history__item').get_by_text('停止后不发送生成请求', exact=True).click()
            await composer.fill(GOAL)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith(f'/{chat}/send')) as sent:
                await composer.press('Enter')
            send = await sent.value
            assert send.ok and send.request.post_data_json['text'] == GOAL
            choice = page.locator('.ca-ask').get_by_role('button', name='运行', exact=True)
            await expect(choice).to_be_visible()
            evidence['visible_run_label'] = await choice.inner_text()
            assert not submit_calls and not browser_commands and not mock_ws['submits']
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as accepted:
                await choice.click()
            approval = await accepted.value
            assert approval.status == 202 and approval.request.post_data_json['selected'] == ['run']
            await asyncio.wait_for(approved.wait(), timeout=5)
            state = shared.bot_turns.ACTIVE_TURNS[chat]
            guard = paid_guard.TURNS[chat]
            assert not guard.used and not guard.submitted and not state.handle.stop_requested
            stop = page.get_by_test_id('composer-stop')
            await expect(stop).to_have_attribute('aria-label', '停止')
            evidence['approval'] = {'http': approval.status, 'selected': 'run', 'held_after_approval_before_relay': True}
            evidence['visible_stop_label'] = await stop.get_attribute('aria-label')
            await page.locator('.ca-agent').screenshot(path=str(OUTPUT / '01-approved-stop-visible.png'))

            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith(f'/{chat}/stop')) as stopped:
                await stop.click()
            stop_reply = await stopped.value
            assert stop_reply.status == 200 and (await stop_reply.json())['ok']
            assert state.handle.stop_requested and paid_guard.TURNS[chat] is guard and not guard.stopped
            evidence['stop'] = {'http': stop_reply.status, 'native_handle_stop_requested': True, 'same_live_guard_at_stop': True}
            release.set()
            await asyncio.wait_for(consumed.wait(), timeout=8)
            assert planner_rpc == [{'http': 200, 'is_error': True, 'returned_text': STOP_COPY}], planner_rpc
            await expect(page.locator('.ca-agent').get_by_text(STOP_COPY, exact=True)).to_be_visible()
            await expect(stop).to_have_count(0)
            assert await shared._wait(lambda: chat not in shared.bot_turns.ACTIVE_TURNS, timeout=5)
            [final] = [m for m in shared.chat_store.list_messages(chat) if m['role'] == 'assistant']
            assert final['status'] == 'aborted'
            assert not submit_calls and not browser_commands and not guard.used and not guard.submitted
            assert not mock_ws['submits'] and not mock_ws['uploads'] and not mock_ws['quotes']
            assert not await shared.canvas_images(page)
            assert not [post for post in browser_posts if post['path_end'] in ('run', 'mcp_command_result')]
            evidence['result'] = {'assistant_status': final['status'], 'guard_used': guard.used,
                                  'guard_submitted': guard.submitted, 'canvas_images': 0}
            await page.locator('.ca-agent').screenshot(path=str(OUTPUT / '02-stopped-native-refusal.png'))
            evidence['passed'] = True
        finally:
            release.set()
            if chat and chat in shared.bot_turns.ACTIVE_TURNS:
                shared.bot_turns.ACTIVE_TURNS[chat].handle.stop_requested = True
                await shared._wait(lambda: chat not in shared.bot_turns.ACTIVE_TURNS, timeout=3)
            evidence.update(planner_rpc=planner_rpc, browser_posts=browser_posts, backend_relay_calls=len(submit_calls),
                            browser_paid_commands=len(browser_commands),
                            supplier={key: len(mock_ws[key]) for key in ('quotes', 'submits', 'uploads')})
            shared.save('EVIDENCE.json', evidence)
            await browser.close()
