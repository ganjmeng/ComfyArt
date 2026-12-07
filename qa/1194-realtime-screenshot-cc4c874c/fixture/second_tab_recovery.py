"""Observe actual recovered-delivery WebSocket state in an already-open history tab."""
import asyncio
import json
import re
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

from playwright.async_api import Page, expect
import pytest

import recovery_replay as recovery
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401

frozen = recovery.frozen
shared = recovery.shared


@pytest.fixture(autouse=True)
def archive(monkeypatch, fresh_user_dir):
    frozen.mount_archives.__wrapped__(monkeypatch)


async def wait_for_pending_project(page, project):
    project_path = urljoin(page.url, f'/api/comfyart/projects/{project}')
    for _ in range(70):
        response = await page.request.get(project_path)
        assert response.ok
        store = (await response.json())['document']['store']
        if any(((record.get('meta') or {}).get('job') or {}).get('id') == 'ws:task2'
               and ((record.get('meta') or {}).get('job') or {}).get('uncertain') is True
               for record in store.values()):
            return
        await asyncio.sleep(.1)
    raise AssertionError('Original tab did not save the pending holder before the observer opened')


async def test_live_second_tab_history(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    _, planner, _ = scripted_llm
    evidence = {'pins': frozen.PIN, 'mode': 'real server broadcast received by an already-open second browser tab'}
    original_recover = frozen.reload_and_recover
    observer_counts = {'top_level_navigations': 0, 'blocked_history_reads': 0, 'blocked_project_saves': 0}

    async def observe_before_primary_reload(primary, wire):
        href = urlsplit(primary.url)
        [project] = parse_qs(href.query)['project']
        canonical = urlunsplit(href._replace(query=urlencode({'project': project}), fragment=''))
        await wait_for_pending_project(primary, project)
        observer = await primary.context.new_page()
        history_reads = []
        observer.on('response', lambda resp: history_reads.append(resp)
                    if resp.request.method == 'GET' and re.search(r'/comfyart/bot/chats/[^/]+$', urlsplit(resp.url).path) else None)
        observer.on('framenavigated', lambda frame: observer_counts.__setitem__(
            'top_level_navigations', observer_counts['top_level_navigations'] + 1) if frame == observer.main_frame else None)
        await observer.add_init_script("""(() => {
            localStorage.setItem('comfyart.lang','zh');
            localStorage.setItem('comfyart.theme','light');
            window.__qaViewBoot = crypto.randomUUID();
            window.__qaRecoveredEvents = [];
            const Socket = window.WebSocket;
            window.WebSocket = class extends Socket {
                constructor(...args) {
                    super(...args);
                    this.addEventListener('message', ({data}) => {
                        if (typeof data !== 'string') return;
                        try {
                            const message = JSON.parse(data);
                            if (message.type === 'comfyart-bot' && message.data?.event === 'delivery_recovered')
                                window.__qaRecoveredEvents.push(message.data);
                        } catch {}
                    });
                }
            };
        })()""")

        async def deny_poster_recovery(route):
            observer_counts['blocked_history_reads'] += 1
            await route.fulfill(status=400, json={'error': {'message': 'Observer tab does not recover the producer task'}})

        async def deny_observer_save(route):
            if route.request.method != 'PUT':
                await route.continue_()
                return
            observer_counts['blocked_project_saves'] += 1
            await route.abort()

        await observer.route(re.compile(r'/wavespeed/history/task2(?:\?|$)'), deny_poster_recovery)
        await observer.route(re.compile(r'/comfyart/projects/[^/?]+(?:\?|$)'), deny_observer_save)
        await observer.goto(canonical)
        await observer.locator('.lm-loader').wait_for(state='hidden', timeout=12000)
        await observer.get_by_role('button', name='历史对话', exact=True).click()
        history = observer.locator('.ca-history__item')
        await history.wait_for(timeout=12000)
        await expect(history).to_have_count(1)
        await history.click()
        chat_view = observer.locator('.ca-agent .ca-chat')
        await expect(chat_view.get_by_text(frozen.PENDING_REPLY, exact=True)).to_be_visible()
        await expect(chat_view.locator('.ca-plan__head .ca-chat__status').last).to_have_text('1/2')
        await expect(chat_view.locator('.ca-chat__thumb img')).to_have_count(1)
        await expect(chat_view.get_by_test_id('recovered-delivery')).to_have_count(0)
        boot = await observer.evaluate('window.__qaViewBoot')
        start_navigations = observer_counts['top_level_navigations']
        history_reads_before_recovery = len(history_reads)
        before = recovery.activity(mock_ws, planner)
        assert await observer.evaluate('window.__qaRecoveredEvents') == []
        evidence['observer_before'] = {'same_project': True, 'history_is_open': True, 'plan': '1/2', 'thumbnails': 1}

        primary_result = await original_recover(primary, wire)
        await observer.wait_for_function('() => window.__qaRecoveredEvents.length === 1', timeout=6000)
        [event] = await observer.evaluate('window.__qaRecoveredEvents')
        [original] = recovery.assistant_messages(event['chat_id'])
        assert event['message_id'] == original['id'] and original['status'] == 'done'
        try:
            evidence['observer_after'] = await recovery.check_history_view(observer)
        finally:
            same_boot = await observer.evaluate('window.__qaViewBoot') == boot
            navigation_delta = observer_counts['top_level_navigations'] - start_navigations
            evidence['live_event'] = {'name': event['event'], 'received': 1, 'original_completed_message': True,
                                      'same_page_lifecycle': same_boot, 'navigation_count': navigation_delta}
            evidence['observer_display'] = {
                'plan': await chat_view.locator('.ca-plan__head .ca-chat__status').last.inner_text(),
                'thumbnail_count': await chat_view.locator('.ca-chat__thumb img').count(),
                'recovery_marker_count': await chat_view.get_by_test_id('recovered-delivery').count(),
                'stale_project_banner_visible': await observer.locator('.ca-stale').is_visible(),
            }
            followups = []
            for response in history_reads[history_reads_before_recovery:]:
                if urlsplit(response.url).path.rsplit('/', 1)[-1] != event['chat_id']:
                    continue
                packet = await response.json() if response.ok else {}
                saved = [row for row in packet.get('messages', []) if row.get('id') == event['message_id']]
                count = sum(block.get('type') == 'recovered_delivery' for message in saved for block in message['blocks'])
                followups.append({'http': response.status, 'saved_receipt_count': count})
            evidence['observer_history_reads_after_event'] = followups
            evidence['observer_isolation'] = {k: observer_counts[k] for k in ('blocked_history_reads', 'blocked_project_saves')}
            evidence['recovery_activity'] = recovery.counter_delta(before, recovery.activity(mock_ws, planner))
        assert same_boot and navigation_delta == 0 and not any(evidence['recovery_activity'].values())
        assert evidence['observer_display']['stale_project_banner_visible']
        assert followups == [{'http': 200, 'saved_receipt_count': 1}]
        await observer.locator('.ca-plan').last.scroll_into_view_if_needed()
        await observer.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
        image_path = frozen.OUT / 'observer-live-1194.png'
        await take_screenshot(observer, path=str(image_path), animations='disabled')
        assert image_path.stat().st_size > 0
        return primary_result

    take_screenshot = Page.screenshot

    async def omit_screenshots(page, *args, **kwargs):
        return b''

    monkeypatch.setattr(frozen, 'reload_and_recover', observe_before_primary_reload)
    monkeypatch.setattr(Page, 'screenshot', omit_screenshots)
    try:
        await recovery.test_done_history_recovers_once(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch)
        evidence['passed'] = True
    finally:
        evidence['observer_network_counts'] = observer_counts
        shared.save('1194-second-tab-evidence.json', evidence)
