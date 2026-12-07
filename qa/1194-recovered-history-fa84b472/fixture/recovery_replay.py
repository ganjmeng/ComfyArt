"""Extend the published #46 recover case with #1194 history and idempotence assertions."""
import asyncio
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

from playwright.async_api import Page, expect
import pytest

import replay as frozen
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401

shared = frozen.shared
TARGET_TASK = 'task2'


@pytest.fixture(autouse=True)
def archive(monkeypatch, fresh_user_dir):
    frozen.mount_archives.__wrapped__(monkeypatch)


def text_blocks(message):
    return [str(block.get('text') or '') for block in message['blocks'] if block.get('type') == 'text']


def assistant_messages(chat):
    return [row for row in shared.chat_store.list_messages(chat) if row['role'] == 'assistant']


def all_blocks(messages):
    return [block for row in messages for block in row['blocks']]


def appended_blocks(before, after):
    """Leave unchanged block copies out, and retain duplicate blocks as individual entries."""
    before_keys = Counter(json.dumps(block, sort_keys=True) for block in all_blocks(before))
    result = []
    for block in all_blocks(after):
        key = json.dumps(block, sort_keys=True)
        if before_keys[key]:
            before_keys[key] -= 1
        else:
            result.append(block)
    return result


def recovery_receipts(before, after):
    return [block for block in appended_blocks(before, after)
            if block.get('type') == 'recovered_delivery' and block.get('id') == f'ws:{TARGET_TASK}']


def activity(mock_ws, planner):
    return {'price_requests': len(mock_ws['quotes']), 'supplier_submits': len(mock_ws['submits']),
            'supplier_uploads': len(mock_ws['uploads']), 'planner_requests': len(planner)}


def counter_delta(before, after):
    return {key: after[key] - before[key] for key in before}


async def check_history_view(page):
    chat = page.locator('.ca-agent .ca-chat')
    plans = chat.locator('.ca-plan__head .ca-chat__status')
    await expect(plans.last).to_have_text('2/2', timeout=7000)
    photos = chat.locator('.ca-chat__thumb img')
    await expect(photos).to_have_count(2, timeout=7000)
    hashes = []
    for i in range(2):
        thumb = photos.nth(i)
        await expect(thumb).to_be_visible()
        await thumb.evaluate('(image) => image.decode()')
        resource = await thumb.get_attribute('src')
        assert resource
        response = await page.request.get(urljoin(page.url, resource))
        assert response.ok
        hashes.append(sha256(await response.body()).hexdigest())
    expected = [asset['sha256'] for asset in frozen.CASE['assets'].values()]
    assert sorted(hashes) == sorted(expected), hashes
    localized = chat.get_by_test_id('recovered-delivery')
    await expect(localized).to_have_count(1)
    await expect(localized).to_have_text('已恢复交付并放到画布', timeout=7000)
    return {'plan': '2/2', 'visible_thumbnail_count': 2, 'thumbnail_sha256': hashes,
            'localized_status': (await localized.inner_text()).strip()}


async def test_done_history_recovers_once(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    _, planner, blocked = scripted_llm
    binding = {}
    evidence = {'pins': frozen.PIN, 'mode': 'loopback historical #46 recover'}
    wait_card = shared.wait_card
    reload_case = frozen.reload_and_recover
    reopen_original = frozen.inspect_recovered_chat
    screenshot = Page.screenshot

    async def remember_chat(page, chat, *args, **kwargs):
        if 'chat' in binding:
            assert binding['chat'] == chat
        binding['chat'] = chat
        return await wait_card(page, chat, *args, **kwargs)

    async def before_reload(page, wire):
        before = deepcopy(assistant_messages(binding['chat']))
        [original] = before
        assert original['status'] == 'done' and any(frozen.PENDING_REPLY in line for line in text_blocks(original))
        chat = page.locator('.ca-agent .ca-chat')
        await expect(chat.locator('.ca-chat__thumb img')).to_have_count(1)
        await expect(chat.locator('.ca-plan__head .ca-chat__status').last).to_have_text('1/2')
        holder = await page.evaluate("() => window.__caEditor.getCurrentPageShapes().find(s => s.type==='generator' && s.meta.job?.id==='ws:task2')?.id")
        assert holder
        plans = [b for b in original['blocks'] if b.get('type')=='tool_use' and str(b.get('name')).split('__')[-1]=='update_plan']
        binding.update(before=before, original_id=original['id'], original_poster_plan=plans[-1]['id'],
                       holder=holder, activity=activity(mock_ws, planner))
        assert binding['activity']['supplier_submits'] == 2
        evidence['before_reload'] = {'assistant_status': original['status'], 'plan': '1/2', 'thumbnails': 1,
                                     'original_pending_copy_persisted': True, **binding['activity']}
        return await reload_case(page, wire)

    async def inspect_after_reload(page, chat):
        # Canvas installation precedes the acknowledgement POST. Wait briefly for the report
        # to round-trip before opening history, but preserve the red UI if the report never arrives.
        await shared._wait(lambda: recovery_receipts(binding['before'], assistant_messages(chat)), timeout=6)
        await reopen_original(page, chat)
        after = assistant_messages(chat)
        matching = recovery_receipts(binding['before'], after)
        evidence['appended_block_types'] = [row.get('type') for row in appended_blocks(binding['before'], after)]
        evidence['appended_recovery_receipts'] = len(matching)
        evidence['recovery_activity'] = counter_delta(binding['activity'], activity(mock_ws, planner))
        assert len(matching) == 1, evidence
        [receipt] = matching
        assert receipt['holder'] == binding['holder'] and receipt['charged'] is None
        [src] = receipt['srcs']
        [shape] = receipt['shapes']
        assert 'filename=ws_task2_0.png' in src and shape != binding['holder']
        assert receipt['plan'] == {'id': binding['original_poster_plan'], 'step': 1}, receipt
        original = next(row for row in after if row['id'] == binding['original_id'])
        assert original['status'] == 'done' and any(frozen.PENDING_REPLY in line for line in text_blocks(original))
        evidence['after_reload'] = {'original_copy_still_stored': True, 'recovered_task': TARGET_TASK,
                                    'receipt_type': receipt['type'], 'same_original_holder': True,
                                    'original_plan_step': 2, 'charged_usd': receipt['charged'], **await check_history_view(page)}
        assert not any(evidence['recovery_activity'].values())
        await page.screenshot(path=str(frozen.OUT / '1194-recovered-history.png'))

        [project] = parse_qs(urlsplit(page.url).query)['project']
        project_path = urljoin(page.url, f'/api/comfyart/projects/{project}')
        snapshot = await page.request.get(project_path)
        assert snapshot.ok
        index = await page.request.get(urljoin(page.url, '/api/comfyart/projects'))
        assert index.ok
        [entry] = [item for item in (await index.json())['projects'] if item['id'] == project]
        payload = {'snapshot': await snapshot.json(), 'name': entry['name'], 'covers': entry.get('covers', [])}
        writes = await asyncio.gather(*[page.request.put(project_path, data=payload) for _ in range(2)])
        assert all(result.ok for result in writes)
        assert recovery_receipts(binding['before'], assistant_messages(chat)) == matching
        evidence['parallel_snapshot_replays'] = {'http': [result.status for result in writes], 'receipt_count': 1}

        await page.reload()
        await page.locator('.lm-loader').wait_for(state='hidden', timeout=12000)
        await reopen_original(page, chat)
        repeated = recovery_receipts(binding['before'], assistant_messages(chat))
        assert repeated == matching
        evidence['second_reopen'] = {'receipt_count': len(repeated), **await check_history_view(page)}
        evidence['reopen_activity'] = counter_delta(binding['activity'], activity(mock_ws, planner))
        assert not any(evidence['reopen_activity'].values()) and not blocked
        return evidence['after_reload']

    async def one_snapshot(page, *args, **kwargs):
        filename = Path(kwargs.get('path') or '').name
        if filename in ('1194-recovered-history.png', 'diagnostic-recover.png'):
            return await screenshot(page, *args, **kwargs)
        return b''

    monkeypatch.setattr(shared, 'wait_card', remember_chat)
    monkeypatch.setattr(frozen, 'reload_and_recover', before_reload)
    monkeypatch.setattr(frozen, 'inspect_recovered_chat', inspect_after_reload)
    monkeypatch.setattr(Page, 'screenshot', one_snapshot)
    try:
        await frozen.test_photo_split_replay(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch, 'recover')
        base = json.loads((frozen.OUT / 'recover-receipt.json').read_text())
        evidence['base'] = {key: base[key] for key in ('poster_history_http', 'loopback_generation_posts',
                                                      'loopback_uploads', 'external_provider_requests')}
        evidence['passed'] = True
    finally:
        shared.save('1194-recovery-evidence.json', evidence)
