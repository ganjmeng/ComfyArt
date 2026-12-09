"""Exercise named export dimensions and a local JPG reference through actual Chromium Composer."""
from hashlib import sha256
import json
import os
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

import loopback_fixture as shared
from test_a_class_fullapp_e2e_911 import _calls, _reply

def digest(data):
    return sha256(data).hexdigest()


@pytest.fixture
async def planner(local_app):
    current, calls = {}, []
    app = web.Application()
    async def complete(request):
        body = await request.json()
        assert request.url.host in {'127.0.0.1','localhost'}
        assert body['model']=='qa-named-native-exports' and 'data:image' not in json.dumps(body['messages'])
        index = current['count']
        current['count'] += 1
        plan = current['plan']
        repair_rounds = 1
        assert index <= len(plan) + repair_rounds, 'Unexpected extra language request'
        tool = plan[index] if index < len(plan) else None
        event={'case':current['case'],'ordinal':index+1,'tool':tool[0] if tool else None}
        if tool is None:
            messages=body['messages']
            edits=[call for m in messages if m.get('role')=='assistant' for call in (m.get('tool_calls') or [])
                   if call.get('function',{}).get('name')=='update_shapes']
            assert len(edits)==1
            call_id=edits[0]['id']
            matched=[m for m in messages if m.get('role')=='tool' and m.get('tool_call_id')==call_id]
            assert len(matched)==1
            result=matched[0]['content']
            assert isinstance(result,str) and 'get_canvas' in result and '没有可编辑文字' in result
            event['actual_model_context']={'update_tool_call_id':call_id,'update_tool_result':result,
                                            'role_sequence':[m.get('role') for m in messages],
                                            'update_tool_result_sha256':digest(result.encode()),
                                            'scripted_completion_after_error':current['claim']}
        calls.append(event)
        outgoing=_calls(tool) if tool else _reply(current['claim'])
        if tool:
            outgoing['choices'][0]['message']['tool_calls'][0]['id']=f'qa-edit-claim-{index+1}'
        return web.json_response(outgoing)
    async def models(request):
        return web.json_response({'data':[{'id':'qa-named-native-exports','context_length':65536}]})
    app.router.add_post('/chat/completions',complete)
    app.router.add_get('/models',models)
    server = TestServer(app)
    await server.start_server()
    shared.write_settings(**{'enable-bot':True,'enable-mcp':True,'bot-provider':'local-llm','llm_mode':'custom',
        'llm_provider':'local','bot-local-llm-url':str(server.make_url('')).rstrip('/'),
        'bot-model-local-llm':'qa-named-native-exports','memory-enabled':False,'proactive-memory':False,
        'proactive-skills':False,'proactive-review':False})
    try:
        yield current,calls
    finally:
        await server.close()


async def submit(page,prompt,terminals):
    before=len(terminals)
    await page.locator('.ca-composer__input').fill(prompt)
    async with page.expect_response(lambda res:res.request.method=='POST' and res.url.endswith('/send')) as pending:
        await page.locator('button.ca-composer__slot[data-slot="send"]').click()
    response=await pending.value
    assert response.ok
    request=response.request.post_data_json
    assert request['text']==prompt and not request.get('attachments')
    chat=response.url.split('/')[-2]
    terminal=await shared._wait(lambda: terminals[-1] if len(terminals)>before else None,timeout=75)
    messages=shared.chat_store.list_messages(chat)
    assistant=[m for m in messages if m['role']=='assistant'][-1]
    assert assistant['status']==terminal['status']
    saved=await page.request.get(urljoin(page.url,f'/api/comfyart/bot/chats/{chat}'))
    assert saved.ok
    persisted,=[m for m in (await saved.json())['messages'] if m['id']==assistant['id']]
    assert persisted['status']==assistant['status'] and persisted['blocks']==assistant['blocks']
    return response.status,terminal,assistant


