"""Reconcile only accepted, persisted WaveSpeed image placements into their original turn."""

from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier, local

import pytest
from aiohttp.test_utils import make_mocked_request

from ComfyArt.api import bot_turns, chat_store, project_store, recovered_delivery, wavespeed


TASK = 'accepted-poster'
HOLDER = 'shape:generated-holder'
FIRST = {'filename': 'North Bank + 01.png', 'subfolder': 'recovered/Dec', 'type': 'output'}
FIRST_URL = '/api/view?filename=North+Bank+%2B+01.png&subfolder=recovered%2FDec&type=output'
SECOND = {'filename': 'alternate.png', 'type': 'output'}
SECOND_URL = '/api/view?filename=alternate.png&subfolder=&type=output'
ORIGINAL_TEXT = {'type': 'text', 'text': '海报暂未落板，已保留源图。'}


@pytest.fixture
def original():
    chat = chat_store.create_chat(user='alice', project='poster-project', provider='local-llm')
    message = chat_store.create_message(chat_id=chat['id'], role='assistant', blocks=[ORIGINAL_TEXT], status='error')
    return {'user': chat['user'], 'project': chat['project'], 'chat_id': chat['id'], 'message_id': message['id']}


@pytest.fixture
def events(monkeypatch):
    seen = []
    monkeypatch.setattr(bot_turns, 'broadcast', lambda name, body: seen.append((name, body)))
    return seen


def _snapshot(*placements):
    store = {}
    for shape_id, source, task in placements:
        asset_id = 'asset:' + shape_id.removeprefix('shape:')
        store[shape_id] = {'id': shape_id, 'typeName': 'shape', 'type': 'image',
                           'props': {'assetId': asset_id}, 'meta': {'recoveredTask': f'ws:{task}'} if task else {}}
        store[asset_id] = {'id': asset_id, 'typeName': 'asset', 'type': 'image', 'props': {'src': source}}
    return {'document': {'store': store}}


def _save(origin, snapshot):
    user, project = origin['user'], origin['project']
    project_store.save_project(user, project, json.dumps(snapshot), 'Poster', [])
    recovered_delivery.reconcile_saved_project(user, project, json.loads(project_store.get_snapshot(user, project)))


def _message(origin):
    return next(m for m in chat_store.list_messages(origin['chat_id']) if m['id'] == origin['message_id'])


def _wait_result(**result):
    return {'type': 'tool_result', 'name': 'mcp__comfyart__wait_generation', 'id': 'wait-original',
            'text': json.dumps({'results': [{'id': HOLDER, **result}]})}


def _receipt(task, srcs, shapes):
    return {'type': 'recovered_delivery', 'id': f'ws:{task}', 'holder': HOLDER,
            'srcs': srcs, 'shapes': shapes, 'charged': None}


def _event(origin):
    return ('delivery_recovered', {'chat_id': origin['chat_id'], 'message_id': origin['message_id']})


@pytest.mark.parametrize('cached', [False, True])
async def test_stopped_bound_history_keeps_interruption_and_known_quote(original, monkeypatch, cached):
    assert recovered_delivery.bind(TASK, original, HOLDER)
    recovered_delivery.stop(TASK)
    saved_info = {'exception_message': 'WaveSpeed task stopped', 'ws_charged': 0.13}
    saved = wavespeed._history(TASK, 'failed', [['execution_interrupted', saved_info]], {})
    monkeypatch.setattr(wavespeed, '_jobs', {TASK: {'result': saved}} if cached else {})

    async def unexpected_poll(_):
        pytest.fail('Stopped history must not poll the provider')

    monkeypatch.setattr(wavespeed, 'poll', unexpected_poll)
    request = make_mocked_request('GET', '/', headers={'comfy-user': 'alice'}, match_info={'task': TASK})
    result = json.loads((await wavespeed.wavespeed_history(request)).body)[f'ws:{TASK}']
    [[kind, info]] = result['status']['messages']
    assert kind == 'execution_interrupted' and result['generation_succeeded'] is False
    assert info.get('ws_charged') == (0.13 if cached else None)


def test_accepted_result_updates_only_original_chat_and_branch(original, events):
    branch = chat_store.branch_chat(original['chat_id'], original['message_id'])
    [branch_message] = chat_store.list_messages(branch['id'])
    fork = {**original, 'chat_id': branch['id'], 'message_id': branch_message['id']}
    chat_store.update_message(original['chat_id'], original['message_id'], usage={'cost_usd': 0.14})
    before = _message(original)
    assert recovered_delivery.bind(TASK, original, HOLDER)
    assert not recovered_delivery.bind(TASK, fork, 'shape:other-holder')
    recovered_delivery.provider_result(TASK, [FIRST])
    marked = _snapshot(('shape:poster-01', FIRST_URL, TASK))

    _save({**original, 'user': 'bob'}, marked)
    _save({**original, 'project': 'with-same-task-open'}, marked)
    assert _message(original) == before
    assert not events

    _save(original, marked)
    _save(original, marked)
    expected = _receipt(TASK, [FIRST_URL], ['shape:poster-01'])
    assert _message(original) == {**before, 'blocks': [ORIGINAL_TEXT, expected]}
    assert _message(fork) == branch_message
    assert events == [_event(original)]


@pytest.mark.parametrize('mismatch', ['unmarked', 'other-task', 'wrong-url', 'missing-asset', 'other-shape-kind'])
def test_saved_shape_must_link_marked_task_to_exact_image_asset(original, events, mismatch):
    assert recovered_delivery.bind(TASK, original, HOLDER)
    recovered_delivery.provider_result(TASK, [FIRST])
    marked = _snapshot(('shape:poster-01', FIRST_URL, TASK))
    store = marked['document']['store']
    shape = store['shape:poster-01']
    if mismatch == 'unmarked':
        shape['meta'].clear()
    elif mismatch == 'other-task':
        shape['meta']['recoveredTask'] = 'ws:unrelated-accepted-task'
    elif mismatch == 'wrong-url':
        store['asset:poster-01']['props']['src'] = SECOND_URL
        shape['props']['src'] = FIRST_URL
    elif mismatch == 'missing-asset':
        del store['asset:poster-01']
    elif mismatch == 'other-shape-kind':
        shape['type'] = 'video'

    _save(original, marked)
    assert _message(original)['blocks'] == [ORIGINAL_TEXT]
    assert not events


@pytest.mark.parametrize('case', ['unbound', 'pending', 'provider-failed', 'stopped', 'refunded-wait', 'stopped-wait',
                                  'foreign-chat-message', 'streaming-message', 'user-message'])
def test_missing_or_terminal_delivery_lineage_cannot_append_receipt(original, events, case):
    origin = original.copy()
    if case == 'foreign-chat-message':
        branch = chat_store.branch_chat(origin['chat_id'], origin['message_id'])
        origin['chat_id'] = branch['id']
    elif case == 'streaming-message':
        chat_store.update_message(origin['chat_id'], origin['message_id'], status='streaming')
    elif case == 'user-message':
        chat_store.update_message(origin['chat_id'], origin['message_id'], role='user')
    elif case == 'refunded-wait':
        wait = _wait_result(status='error', refunded=True)
        chat_store.update_message(origin['chat_id'], origin['message_id'], blocks=[wait, ORIGINAL_TEXT])
    elif case == 'stopped-wait':
        wait = _wait_result(status='stopped', refunded=False)
        chat_store.update_message(origin['chat_id'], origin['message_id'], blocks=[wait, ORIGINAL_TEXT])

    before = _message(original)
    if case != 'unbound':
        assert recovered_delivery.bind(TASK, origin, HOLDER)
    if case == 'stopped':
        recovered_delivery.stop(TASK)
    if case != 'pending':
        recovered_delivery.provider_result(TASK, [FIRST], failed=case == 'provider-failed')

    _save(original, _snapshot(('shape:poster-01', FIRST_URL, TASK)))
    assert _message(original) == before
    assert not events


def test_multi_output_recovery_grows_one_receipt_from_saved_shapes(original, events):
    assert recovered_delivery.bind(TASK, original, HOLDER)
    recovered_delivery.provider_result(TASK, [FIRST, SECOND])
    _save(original, _snapshot(('shape:poster-02', SECOND_URL, TASK)))
    assert _message(original)['blocks'] == [ORIGINAL_TEXT, _receipt(TASK, [SECOND_URL], ['shape:poster-02'])]

    _save(original, _snapshot(('shape:poster-01', FIRST_URL, TASK)))
    _save(original, _snapshot(('shape:poster-02', SECOND_URL, TASK)))
    assert _message(original)['blocks'] == [
        ORIGINAL_TEXT, _receipt(TASK, [FIRST_URL, SECOND_URL], ['shape:poster-01', 'shape:poster-02']),
    ]
    assert events == [_event(original), _event(original)]


def test_multi_output_recovery_excludes_slot_already_in_wait_history(original, events):
    assert recovered_delivery.bind(TASK, original, HOLDER)
    recovered_delivery.provider_result(TASK, [FIRST, SECOND])
    prior = _wait_result(status='done', placed=True, urls=[FIRST_URL])
    chat_store.update_message(original['chat_id'], original['message_id'], blocks=[prior, ORIGINAL_TEXT])

    _save(original, _snapshot(('shape:already-placed', FIRST_URL, TASK), ('shape:poster-02', SECOND_URL, TASK)))
    assert _message(original)['blocks'] == [prior, ORIGINAL_TEXT, _receipt(TASK, [SECOND_URL], ['shape:poster-02'])]
    assert events == [_event(original)]


@pytest.mark.parametrize('same_task', [True, False], ids=['duplicate-task', 'different-tasks'])
def test_concurrent_project_saves_compare_and_swap_message(original, events, monkeypatch, same_task):
    assert recovered_delivery.bind(TASK, original, HOLDER)
    recovered_delivery.provider_result(TASK, [FIRST])
    first = _snapshot(('shape:poster-01', FIRST_URL, TASK))
    second = first
    expected = [_receipt(TASK, [FIRST_URL], ['shape:poster-01'])]
    if not same_task:
        other = 'accepted-alternate'
        assert recovered_delivery.bind(other, original, HOLDER)
        recovered_delivery.provider_result(other, [SECOND])
        second = _snapshot(('shape:poster-02', SECOND_URL, other))
        expected.append(_receipt(other, [SECOND_URL], ['shape:poster-02']))

    # Make both calls compute from the same pre-update SQLite row before either attempts the write.
    barrier, thread = Barrier(2, timeout=5), local()
    read_receipt = recovered_delivery._receipt

    def read_together(row, blocks, placements):
        receipt = read_receipt(row, blocks, placements)
        if not getattr(thread, 'already_read', False):
            thread.already_read = True
            assert blocks == [ORIGINAL_TEXT]
            barrier.wait()
        return receipt

    monkeypatch.setattr(recovered_delivery, '_receipt', read_together)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(recovered_delivery.reconcile_saved_project, original['user'], original['project'], snapshot)
                   for snapshot in (first, second)]
        for future in futures:
            future.result(timeout=10)

    text, *receipts = _message(original)['blocks']
    assert text == ORIGINAL_TEXT
    assert sorted(receipts, key=lambda block: block['id']) == sorted(expected, key=lambda block: block['id'])
    assert events == [_event(original)] * len(expected)
