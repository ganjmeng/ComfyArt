"""Loopback-only supply, LLM and browser helpers adapted from the #1149 shared replay."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image
import pytest

from ComfyArt.api import bot_turns, chat_store, mcp_commands
from ask_card_pages import read_page, select_on_block, wait_dock
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _all_ids, _bind_open_project, _calls, _last_tool_json, _messages_text, _reply, _wait
import test_e2e_comment_edit as host_fixture
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

OUT = Path(os.environ["YTBANNER_OUT"])
STILL = "openai/gpt-image-2.6-sunburst/text-to-image"
EDIT = "openai/gpt-image-2.6-sunburst/edit"
SIZES = {"16:9": (2048, 1152)}


def compact(value):
    if isinstance(value, dict):
        return {key: compact(item) for key, item in value.items()
                if key not in {'token', 'authorization', 'api_key', 'mcp_token', 'resume_token_after'}}
    if isinstance(value, list):
        return [compact(item) for item in value]
    if isinstance(value, str) and len(value) > 20_000:
        data = value.encode()
        return {'inline_bytes': len(data), 'sha256': sha256(data).hexdigest()}
    return value


def save(name, data):
    (OUT/name).write_text(json.dumps(compact(data), ensure_ascii=False, indent=2, default=str)+'\n')


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    real_handle = web.Application._handle
    uploads, outputs, media, request_timeline = {}, {}, {}, []
    cancel_base = os.environ['YTBANNER_MODE'] == 'base-cancel'
    denied = []
    bound = {}
    catalog_fixture = json.loads((host_fixture.ROOT / 'tests/fixtures/wavespeed_catalog_subset.json').read_text())

    async def observe(app, request):
        path = request.path
        if (cancel_base and path.startswith('/api/v3/') and request.method == 'POST'
                and path != '/api/v3/model/price'
                and (path != f'/api/v3/{STILL}' or bound['state']['submits'])):
            denied.append({'method': request.method, 'path': path})
            raise web.HTTPForbidden(text='base-cancel replay permits only one local board submit')
        if path == '/api/v3/models' and request.method == 'GET':
            response = await real_handle(app, request)
            body = json.loads(response.body)
            body['data'] = [row for row in body['data'] if row.get('model_id') not in (STILL, EDIT)]
            body['data'].extend(catalog_fixture[model] for model in (STILL, EDIT))
            return web.json_response(body)
        if path == '/api/v3/balance':
            return web.json_response({'code': 200, 'data': {'balance': 10.0}})
        if path == '/api/v3/media/upload/binary' and request.method == 'POST':
            async for part in await request.multipart():
                if part.name != 'file':
                    continue
                data = bytes(await part.read())
                url = str(request.url.with_path(f'/cdn/upload-{len(uploads)+1}.png').with_query(None))
                uploads[url] = {'sha256': sha256(data).hexdigest(), 'bytes': len(data)}
                request_timeline.append({'event':'upload', 'url':url, **uploads[url]})
                return web.json_response({'code': 200, 'data': {'download_url': url}})
            raise web.HTTPBadRequest(text='expected image upload')
        if path.startswith('/api/v3/predictions/') and path.endswith('/result'):
            task = path.split('/')[-2]
            idx = int(task.removeprefix('task'))-1
            _, body = bound['state']['submits'][idx]
            ratio = body['aspect_ratio']
            if task not in media:
                media[task] = mount_image(task, ratio, idx)
                with Image.open(BytesIO(media[task])) as original:
                    pixels = list(original.size)
                outputs[task] = {'sha256':sha256(media[task]).hexdigest(), 'pixels':pixels, 'ratio':ratio}
                request_timeline.append({'event':'result', 'task':task, **outputs[task]})
            url = str(request.url.with_path(f'/cdn/mock-{task}.png').with_query(None))
            return web.json_response({'code':200, 'data':{'id':task, 'status':'completed', 'outputs':[url]}})
        if path.startswith('/cdn/mock-'):
            return web.Response(body=media[Path(path).stem.removeprefix('mock-')], content_type='image/png')
        if request.method == 'POST' and path.startswith('/api/v3/'):
            body = await request.json()
            kind = 'quote' if path.endswith('/model/price') else 'submit'
            request_timeline.append({'event':kind,'path':path,'body':body})
        return await real_handle(app, request)

    monkeypatch.setattr(web.Application,'_handle',observe)
    async for state in host_fixture.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        bound['state'] = state
        state['price'].update({STILL: .09, EDIT: .1035})
        state.update({'wire': request_timeline, 'uploads':uploads, 'outputs':outputs, 'denied':denied})
        yield state


@pytest.fixture
async def local_app(mock_ws, monkeypatch):
    from server import PromptServer
    async for url in host_fixture.app_url.__wrapped__(mock_ws, monkeypatch):
        monkeypatch.setattr(PromptServer.instance, 'port', urlsplit(url).port)
        yield url


@pytest.fixture
async def scripted_llm(monkeypatch):
    script = Script()
    events = []
    app = web.Application()

    async def complete(request):
        body = await request.json()
        events.append({'path':request.path,'model':body.get('model'), 'phase':script.phase})
        try:
            answer = script.respond(body['messages'])
        except AssertionError as error:
            events[-1]['assertion'] = compact(error.args)
            raise
        return web.json_response(answer)

    async def list_models(request):
        return web.json_response({'data':[{'id':'deepseek-flash','context_length':65536}]})

    app.router.add_post('/chat/completions',complete)
    app.router.add_get('/models',list_models)
    server = TestServer(app)
    await server.start_server()
    original_request = aiohttp.ClientSession._request
    blocked = []

    async def loopback_only(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if address.hostname == 'api.deepseek.com':
            assert address.path in {'/chat/completions','/models'}, address.path
            url = server.make_url(address.path)
            kwargs['allow_redirects'] = False
        elif address.hostname == 'llm.wavespeed.ai' and method.upper() == 'GET' and address.path == '/v1/models':
            url = server.make_url('/models')
            kwargs['allow_redirects'] = False
        elif address.hostname not in {'127.0.0.1','localhost','::1'}:
            blocked.append({'method': method, 'host':address.hostname, 'path':address.path})
            raise RuntimeError('offline network guard: unexpected non-loopback host')
        return await original_request(session,method,url,*args,**kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, '_request',loopback_only)
    monkeypatch.setenv('DEEPSEEK_API_KEY','mock-offline-not-a-key')
    yield script,events,blocked
    await server.close()


def block_list(chat):
    return [block for message in chat_store.list_messages(chat) for block in message.get('blocks',[]) ]


def pending_quote(chat):
    return [block for block in block_list(chat) if block.get('kind') == 'plan_quote' and block.get('status') == 'pending']


async def canvas_images(page):
    return await page.evaluate('''() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
      const a = window.__caEditor.getAsset(s.props.assetId); return {id:s.id, src:a?.props.src,
        pixels:[a?.props.w,a?.props.h], display:[s.props.w,s.props.h]};
    })''')


async def wait_card(page, chat, exclude=None):
    card = page.get_by_test_id('chat-inline-planquote')
    assert await _wait(lambda: [p for p in pending_quote(chat) if p['ask_id'] != exclude], timeout=25.0)
    await card.wait_for(timeout=10000)
    return card


async def confirm(page, card, ask_id):
    async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith(f'/{ask_id}/answer')) as event:
        await card.get_by_test_id('chat-inline-confirm-ok').click()
    approved = await event.value
    assert approved.status == 202 and approved.request.post_data_json.get('selected') == ['start']
    return {'ask_id':ask_id,'status':approved.status,'body':approved.request.post_data_json}
