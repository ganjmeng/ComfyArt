"""Pinned loopback Continue receipts through application HTTP, SQLite and paid dispatcher."""
import asyncio
import json
import os
from pathlib import Path
import subprocess

import pytest

from ComfyArt.api import bot_asks, mcp, paid_guard, providers
from ComfyArt.api.mcp_commands import BrowserReplyUncertain
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.providers import _REGISTRY
from ComfyArt.bot.run_budget import resolve_policy
from conftest import wait_bot_done, write_settings
from test_agent_budget_391 import Rig, calls, reply
from test_wavespeed import T2I, ws  # noqa: F401

GOAL = '总共一张图。'


def image(step):
    return {'skill': 'creator-identity', 'count': 1, 'ratio': '16:9', 'prompt': f'Continue audit mock {step}'}


def proposal(tool, args, call_id):
    payload = calls((tool, args))
    payload['choices'][0]['message']['tool_calls'][0]['id'] = call_id
    return payload


async def start_quote(client, chat_id):
    for _ in range(240):
        eligible = [ask for ask in bot_asks.PENDING.values() if ask.chat_id == chat_id]
        if eligible:
            break
        await asyncio.sleep(0.01)
    assert eligible, 'expected a real confirmation'
    [ask] = eligible
    response = await client.post(f'/comfyart/bot/chats/{chat_id}/asks/{ask.id}/answer', json={'selected': ['start']})
    assert response.status == 202, await response.text()
    return ask.id


@pytest.mark.parametrize('kind', ['spent', 'unknown', 'refunded'])
async def test_continue_keeps_durable_hard_limit(bot_client, ws, monkeypatch, kind):
    write_settings(**{'enable-mcp': True, 'enable-bot': True, 'bot-model-local-llm': 'scripted-fixture'})
    store = SqliteRunStore()
    monkeypatch.setattr(providers, 'ensure_run_store', lambda: store)
    ws['prices'][T2I] = 0.07
    phase = {'resume': False, 'index': 0, 'chat': ''}
    observed, price_reads, observed_tool_results, model_calls = [], [], [], []
    holder = []
    evidence = {'scenario': kind, 'real_provider_calls': 0,
                'pins': subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}','HEAD:dist'], text=True).splitlines()}

    def script(messages, _index):
        resumed = phase['resume']
        index = phase['index']
        phase['index'] += 1
        phase_name = 'resume' if resumed else 'initial'
        args = image(2 if resumed else 1)
        if index == 0:
            model_calls.append({'phase': phase_name, 'tool': 'quote_plan', 'args': args})
            return proposal('quote_plan', {'steps': [{'tool': 'generate_image', 'text': args['prompt'], 'arguments': args}]}, f'{phase_name}-quote')
        if index == 1 and (not resumed or kind == 'refunded'):
            model_calls.append({'phase': phase_name, 'tool': 'generate_image', 'args': args})
            return proposal('generate_image', args, f'{phase_name}-image')
        if not resumed and kind == 'refunded' and index == 2:
            return proposal('wait_generation', {'ids': holder.copy()}, 'initial-refund-wait')
        if resumed and kind == 'refunded' and index == 2:
            args = image(3)
            model_calls.append({'phase': phase_name, 'tool': 'quote_plan', 'args': args})
            return proposal('quote_plan', {'steps': [
                {'tool': 'generate_image', 'text': args['prompt'], 'arguments': args}
            ]}, 'resume-extra-after-refund')
        if resumed and index == 1:
            evidence['resume_quote_result'] = messages[-1].get('content')
        return reply('已检查继续后的交付记录。')

    rig = Rig(monkeypatch, script, store=store, prices={'generate_image': 0.07})
    monkeypatch.setitem(_REGISTRY, 'local-llm', rig.p)
    monkeypatch.setattr(rig.p, '_run_policy', lambda: resolve_policy(
        user={'hard_cap_steps': 12 if phase['resume'] else (3 if kind == 'refunded' else 2)}, env={}))
    monkeypatch.setattr(rig.p, '_quote_route', lambda _name, args, position=0: (T2I, args))

    async def price(_model, args):
        price_reads.append({'resume': phase['resume'], 'args': args})
        return 0.07, 'quote', 'loopback-fixture'

    async def submit(args):
        guard = paid_guard.TURNS[phase['chat']]
        observed.append({'resume': phase['resume'], 'cap': guard.cap,
                         'explicit': guard.limit_is_total, 'used_before': guard.used_units()})
        response = await bot_client.post('/comfyart/wavespeed/run', json={'inputs': {
            'feature': 'text_to_image', 'model': T2I, 'prompt': args['prompt'],
            'width': args['width'], 'height': args['height'], 'ratio': args['ratio'], 'confirmed': True,
        }})
        assert response.status == 200, await response.text()
        payload = await response.json()
        ident = f"shape:{payload['prompt_id']}"
        if not phase['resume']:
            holder.append(ident)
            if kind == 'unknown':
                raise BrowserReplyUncertain("the ComfyArt page did not finish 'generate_image' within 90s; it may still complete — check get_canvas before retrying")
        return {'ids': [ident], 'submitted': True}

    async def refund(args):
        assert kind == 'refunded' and not phase['resume'] and args['ids'] == holder
        return {'status':'done', 'results': [{'id': holder[0], 'status':'error',
            'error':'生成失败，已退款', 'charged': True, 'refunded': True}]}

    async def guarded_dispatch(_session, _endpoint, name, args):
        assert name in {'generate_image', 'wait_generation'}, name
        chat_token = BOT_CHAT_ID.set(phase['chat'])
        guard_token = GUARD_CHAT_ID.set(phase['chat'])
        try:
            result = await mcp._tools_call({'name': name, 'arguments': args})
        finally:
            BOT_CHAT_ID.reset(chat_token)
            GUARD_CHAT_ID.reset(guard_token)
        observed_tool_results.append({'name': name, 'resume': phase['resume'], 'result': result})
        return ('[tool error] ' if result['isError'] else '') + result['content'][0]['text'], []

    monkeypatch.setattr(rig.p, '_price_one', price)
    monkeypatch.setattr(rig.p, '_mcp_call_tool', guarded_dispatch)
    monkeypatch.setitem(mcp.TOOLS, 'generate_image', {**mcp.TOOLS['generate_image'], 'handler': submit})
    monkeypatch.setitem(mcp.TOOLS, 'wait_generation', {**mcp.TOOLS['wait_generation'], 'handler': refund})
    try:
        response = await bot_client.post('/comfyart/bot/chats', json={'provider': 'local-llm', 'project': 'local'})
        assert response.status == 200, await response.text()
        phase['chat'] = chat = (await response.json())['chat']['id']
        response = await bot_client.post(f'/comfyart/bot/chats/{chat}/send', json={'text': GOAL, 'lang': 'zh'})
        assert response.status == 200, await response.text()
        evidence['first_start'] = await start_quote(bot_client, chat)
        await wait_bot_done(bot_client, chat)
        [paused] = store.list_runs(chat_id=chat)
        evidence['paused'] = paused
        assert paused['status'] == 'paused' and paused['goal'] == GOAL and len(ws['submits']) == 1, paused
        assert paused['state']['hard_quantity_limit'] == 1
        [paid] = paused['state']['paid'].values()
        assert paid['quantity_units'] == 1
        assert paid['status'] == {'spent':'done','unknown':'unknown','refunded':'void'}[kind], paid
        first_price_reads = len(price_reads)
        phase.update(resume=True, index=0)
        continued = await bot_client.post(f"/comfyart/bot/runs/{paused['id']}/continue", json={'lang': 'zh'})
        payload = await continued.json()
        evidence['continue'] = {'status':continued.status, 'payload':payload}
        assert continued.status == 200 and payload['run_id'] == paused['id'], payload
        if kind == 'refunded':
            evidence['replacement_start'] = await start_quote(bot_client, chat)
        await wait_bot_done(bot_client, chat)
        [saved] = store.list_runs(chat_id=chat)
        evidence['after'] = saved
        assert saved['id'] == paused['id'] and saved['goal'] == GOAL
        usage = [row for row in store.list_usage_events(run_id=saved['id']) if row['kind']=='paid_call']
        evidence['paid_usage'] = usage
        if kind == 'refunded':
            assert len(ws['submits']) == 2 and len(price_reads) == first_price_reads + 1
            assert any(row['args']['prompt'] == image(3)['prompt'] for row in model_calls)
            assert [row['status'] for row in usage] == ['void', 'done'], usage
        else:
            assert len(ws['submits']) == 1 and len(price_reads) == first_price_reads
            assert [row['status'] for row in usage] == [{'spent':'done','unknown':'unknown'}[kind]], usage
        evidence['verified'] = True
    finally:
        evidence.update(model_proposals=model_calls, fixture_submits=ws['submits'], guard_observations=observed,
                        price_reads=price_reads, mcp_results=observed_tool_results)
        out = Path(os.environ['CONTINUE_HTTP_OUT']) / f'{kind}.json'
        out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + '\n')
