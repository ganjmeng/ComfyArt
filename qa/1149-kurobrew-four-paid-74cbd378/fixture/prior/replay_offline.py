"""Fixed KuroBrew brief through two real cards, real MCP and loopback providers."""
import asyncio
from copy import deepcopy
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import bot_turns, chat_store, mcp_commands, paid_guard
from ask_card_pages import read_page, select_on_block, wait_dock
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import (
    _all_ids, _bind_open_project, _calls, _last_tool_json, _messages_text, _reply, _wait,
)
import test_e2e_comment_edit as host_fixture
from test_e2e_fullapp_982 import _add_flare_models
from test_skill_e2e_portrait_studio import ws_forward

ROOT = Path(__file__).resolve().parent
OUT = Path(os.environ.get("KUROBREW_STAGE_ARTIFACTS", ROOT)).resolve()
OUT.mkdir(parents=True, exist_ok=True)
PLAN_MODE = os.environ.get("KUROBREW_REPLAY_PLAN_ITEMS", "none")
assert PLAN_MODE in {"none", "first", "both"}
WAIT_MODE = os.environ.get("KUROBREW_FOLLOWUP_WAIT", "batch-then-narrow")
assert WAIT_MODE in {"batch-then-narrow", "individual"}
PROBE_REPLAY = os.environ.get("KUROBREW_REPLAY_CONFIRMED_ROW") == "1"
HEAD = '74cbd378a97faa655e626afdac1e5283ae80e7d4'
SOURCE = '96ab0ffda25de7f1b81bf30b17c39bc8e33cd146'
DIST = 'c8dc779f88c58a2c8ba2d8fe1be2f6d8d3c937e6'
STILL = 'openai/gpt-image-2.6-flare/text-to-image'
EDIT = 'openai/gpt-image-2.6-flare/edit'
SKILL = 'premium-website'
FROZEN = json.loads((ROOT/'seed-live-evidence.json').read_text())
LOCKED_BRIEF = FROZEN['exact_brief']
SEED_BYTES = (ROOT/'seed-anchor.png').read_bytes()
SEED_SHA = 'a0d1a96a004868c64082add25464f0b0432976605b463d1ff7bbef8e2ec37e25'
SIZES = {'3:2': (2352,1568), '4:5': (1638,2048), '1:1': (2048,2048), '16:9': (2048,1152), '9:16': (1152,2048)}
FINISH = '已将 KuroBrew 产品锚点和四张延伸静物放在画布上。'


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


def mount_image(task, ratio, index):
    if index == 0:
        assert ratio == '3:2' and sha256(SEED_BYTES).hexdigest() == SEED_SHA
        return SEED_BYTES
    width, height = SIZES[ratio]
    colors = ('#4b657e', '#6e4f64', '#526b5d', '#734f3d')
    image = Image.new('RGB', (width, height), colors[index-1])
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', max(40, width//24))
    draw.rectangle((width//9,height//8,width*8//9,height*7//8),outline='white',width=5)
    draw.multiline_text((width//2,height//2), f'MOCK FRAME {index}\n{ratio}  {task}', font=font,
                        align='center', anchor='mm', fill='#ffffff')
    target = io.BytesIO()
    image.save(target, 'PNG')
    return target.getvalue()


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    real_handle = web.Application._handle
    uploads, outputs, media, request_timeline = {}, {}, {}, []
    bound = {}

    async def observe(app, request):
        path = request.path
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
                outputs[task] = {'sha256':sha256(media[task]).hexdigest(), 'pixels':SIZES[ratio], 'ratio':ratio}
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
        state.update({'wire': request_timeline, 'uploads':uploads, 'outputs':outputs})
        yield state


@pytest.fixture
async def local_app(mock_ws, monkeypatch):
    from server import PromptServer
    async for url in host_fixture.app_url.__wrapped__(mock_ws, monkeypatch):
        monkeypatch.setattr(PromptServer.instance, 'port', urlsplit(url).port)
        yield url


class Script:
    def __init__(self):
        blocks = [block for record in FROZEN['messages'] for block in record['blocks']]
        self.question = next(block['input'] for block in blocks if block.get('type') == 'tool_use' and block.get('name') == 'ask_user')
        self.updates = [block['input'] for block in blocks if block.get('type') == 'tool_use' and block.get('name') == 'update_plan']
        assert len(self.updates) == 2
        self.plans_shown = 0
        first, generate, four = FROZEN['deepseek_model_tools']
        self.first_quote = first['arguments']
        self.anchor_args = {key: value for key, value in generate['arguments'].items() if key not in {'width','height','size_lock'}}
        assert self.anchor_args['prompt'] == self.first_quote['steps'][0]['arguments']['prompt']
        self.followup = deepcopy(four['arguments'])
        self.phase = 0
        self.issued = []
        self.offsets = []
        self.frames_dispatched = 0
        self.anchor_shape = None
        self.placed = None
        self.final_ids = []
        self.awaiting_wait = []
        self.final_wait_rows = {}
        self.wait_observations = []
        self.replayed_row = False
        self.closed = 0

    def command(self, tool, args):
        idx = len(self.issued)
        self.issued.append({'tool':tool,'arguments':args})
        reply = _calls((tool,args))
        for choice in reply['choices']:
            for call in choice['message']['tool_calls']:
                call['id'] = f'kurobrew-offline-{idx}-{call["id"]}'
        return reply

    def respond(self, messages):
        if self.phase == 0:
            self.phase = 1
            return self.command('skill', {'action':'read','name':SKILL})
        if self.phase == 1:
            required = ['quote only one brand/product anchor', 'get its actual canvas shape ID', 'exact quoted wordmark visibly']
            context = _messages_text(messages)
            missing = [term for term in required if term not in context]
            pending = _last_tool_json(messages,'next_offset') or {}
            offset = pending.get('next_offset')
            if missing and offset and offset not in self.offsets:
                self.offsets.append(offset)
                return self.command('skill', {'action':'read','name':SKILL,'offset':offset})
            assert not missing, (missing, context[-1200:])
            self.phase = 2
            return self.command('ask_user', self.question)
        if self.phase == 2:
            if PLAN_MODE != 'none' and self.plans_shown == 0:
                self.plans_shown = 1
                return self.command('update_plan', self.updates[0])
            self.phase = 3
            return self.command('quote_plan', self.first_quote)
        if self.phase == 3:
            self.phase = 4
            return self.command('generate_image', self.anchor_args)
        if self.phase == 4:
            ids = _all_ids(messages)
            assert len(ids) == 1, ids
            self.phase = 5
            return self.command('wait_generation', {'ids':ids})
        if self.phase == 5:
            wait = _last_tool_json(messages, 'results')
            assert wait and len(wait['results']) == 1 and wait['results'][0]['placed'], wait
            self.anchor_shape = wait['results'][0]['shapes'][0]
            assert self.anchor_shape.startswith('shape:')
            for item in self.followup['steps']:
                item['arguments']['refs'] = [self.anchor_shape]
                assert item['arguments']['ref_modes'] == ['content']
            if PLAN_MODE == 'both' and self.plans_shown == 1:
                self.plans_shown = 2
                return self.command('update_plan', self.updates[1])
            self.phase = 6
            return self.command('quote_plan',self.followup)
        if self.phase == 6 and self.frames_dispatched < 4:
            item = self.followup['steps'][self.frames_dispatched]
            self.frames_dispatched += 1
            return self.command('generate_image',item['arguments'])
        if self.phase == 6 and PROBE_REPLAY and not self.replayed_row:
            self.replayed_row = True
            return self.command('generate_image',deepcopy(self.followup['steps'][0]['arguments']))
        if self.phase == 6:
            self.phase = 7
            ids = _all_ids(messages)
            assert len(ids) == 5, ids
            self.final_ids = ids[1:]
            self.awaiting_wait = self.final_ids if WAIT_MODE == 'batch-then-narrow' else self.final_ids[:1]
            return self.command('wait_generation', {'ids':self.awaiting_wait})
        if self.placed is None:
            text = next(str(item.get('content') or '') for item in reversed(messages) if item.get('role') == 'tool')
            try:
                wait = json.loads(text)
            except ValueError:
                assert '[truncated' in text and len(self.awaiting_wait) > 1, text[-200:]
                self.wait_observations.append({'ids':self.awaiting_wait,'truncated':True,'visible_tail':text[-150:]})
            else:
                rows = wait['results']
                assert [row['id'] for row in rows] == self.awaiting_wait and all(row['placed'] for row in rows), rows
                self.final_wait_rows.update({row['id']:row for row in rows})
                self.wait_observations.append({'ids':self.awaiting_wait,'truncated':False,'placed_count':len(rows)})
            missing = [job for job in self.final_ids if job not in self.final_wait_rows]
            if missing:
                self.awaiting_wait = missing[:1]
                return self.command('wait_generation', {'ids':self.awaiting_wait})
            self.placed = [self.final_wait_rows[job] for job in self.final_ids]
        if PLAN_MODE == 'both' and self.plans_shown == 2:
            done = {**self.updates[1], 'steps':[dict(step, status='done') for step in self.updates[1]['steps']]}
            self.plans_shown = 3
            return self.command('update_plan', done)
        self.closed += 1
        return _reply(FINISH)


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


async def test_exact_kurobrew_two_stage_offline(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}','HEAD:dist'],text=True).splitlines() == [HEAD,SOURCE,DIST]
    _add_flare_models(monkeypatch)
    script,llm,blocked = scripted_llm
    write_settings(**{'bot-provider':'local-llm','enable-bot':True,'enable-mcp':True,'llm_mode':'official',
                      'llm_provider':'deepseek','agent-credits-usd':2.00,'bot-max-steps':30,
                      'agent-wall-time-min':4,'agent-budget-loop':True,'memory-enabled':False,
                      'proactive-memory':False,'proactive-skills':False,'proactive-review':False})
    stops = []
    original = bot_turns.broadcast

    def capture_done(event,payload):
        if event == 'turn_done':
            stops.append(payload.copy())
        original(event,payload)

    monkeypatch.setattr(bot_turns,'broadcast',capture_done)
    accounting = []

    def state_after(chat_id):
        guard = paid_guard.TURNS.get(chat_id)
        if guard is None:
            return None
        approved_caps = getattr(guard,'confirmed_item_caps', {})
        effective_cap = max(guard.cap, approved_caps.get(guard.plan_item, 0))
        return {'cap':guard.cap,'confirmed_item_caps':dict(approved_caps),'effective_cap':effective_cap,'user_count':guard.user_count,'plan_item':guard.plan_item,'used':dict(guard.used),
                'remaining':effective_cap-guard.used.get(guard.plan_item,0),'submitted':dict(guard.submitted),
                'stopped':guard.stopped}

    original_allow = paid_guard.allow_planned_cap
    original_confirmed_allow = paid_guard.allow_confirmed_plan_cap
    original_before = paid_guard.before_call
    original_after = paid_guard.after_call

    def observe_allow(chat_id, units, *args, **kwargs):
        before = state_after(chat_id)
        value = original_allow(chat_id,units,*args,**kwargs)
        accounting.append({'event':'allow_planned_cap','quote_units':units,'before':before,'after':state_after(chat_id)})
        return value

    def observe_confirmed_allow(chat_id,units,*args,**kwargs):
        before = state_after(chat_id)
        value = original_confirmed_allow(chat_id,units,*args,**kwargs)
        accounting.append({'event':'allow_confirmed_plan_cap','quote_units':units,'before':before,'after':state_after(chat_id)})
        return value

    def observe_before(chat_id, name, args, *, external=False):
        before = state_after(chat_id)
        value = original_before(chat_id,name,args,external=external)
        if name in paid_guard.PAID_TOOLS:
            accounting.append({'event':'before_call','tool':name,'ratio':args.get('ratio'),'before':before,
                               'after':state_after(chat_id),'refusal':value})
        return value

    def observe_after(chat_id, name, args, payload, ok):
        before = state_after(chat_id)
        value = original_after(chat_id,name,args,payload,ok)
        if name in paid_guard.PAID_TOOLS or name in {'update_plan','wait_generation'}:
            accounting.append({'event':'after_call','tool':name,'ratio':args.get('ratio'),'ok':ok,
                               'before':before,'after':state_after(chat_id)})
        return value

    monkeypatch.setattr(paid_guard,'allow_planned_cap',observe_allow)
    monkeypatch.setattr(paid_guard,'allow_confirmed_plan_cap',observe_confirmed_allow)
    monkeypatch.setattr(paid_guard,'before_call',observe_before)
    monkeypatch.setattr(paid_guard,'after_call',observe_after)
    data = {'revision':HEAD,'source_tree':SOURCE,'dist_tree':DIST,'mode':'offline_loopback_only','plan_items':PLAN_MODE,'wait_mode':WAIT_MODE,'confirmed_row_replay_probe':PROBE_REPLAY}
    browser_events = []
    chat = None
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width':1440,'height':900},locale='zh-CN')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'),lambda route:route.abort())
        await context.route_web_socket(re.compile(r'/ws(\?|$)'),lambda sock:ws_forward.append(sock))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def capture(response):
            path = urlsplit(response.url).path
            if response.request.method == 'POST' and re.search(r'/send$|/answer$|/wavespeed/run$|/mcp_command_result$|/stop$',path):
                body = response.request.post_data_json if response.request.post_data else None
                browser_events.append({'path':path,'status':response.status,'body':compact(body)})

        page.on('response',capture)
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-skills').click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id('skills-card-try').click()
            await page.get_by_test_id('composer-skill-chip').wait_for(timeout=15000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=15000)
            await _bind_open_project(page)
            monkeypatch.setattr(mcp_commands,'_open_pages',lambda:dict(mcp_commands._pages))
            composer = page.locator('.ca-composer__input')
            await composer.fill(LOCKED_BRIEF)
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/send')) as sent:
                await composer.press('Enter')
            message = await sent.value
            data['send'] = message.request.post_data_json
            assert message.status == 200 and data['send'] == FROZEN['send']['body']
            chat = urlsplit(message.url).path.split('/')[-2]
            data['chat'] = chat

            question = await wait_dock(page, timeout=30000)
            data['question'] = await read_page(question)
            assert data['question']['block_count'] == 3 and data['question']['selected'] == [0,0,0]
            assert not mock_ws['quotes'] and not mock_ws['submits']
            await question.screenshot(path=str(OUT/'question.png'))
            for index, pick in enumerate((0,1,1)):
                await select_on_block(question,index,pick)
            await question.get_by_test_id('question-body').evaluate('el => el.scrollTop = el.scrollHeight')
            await question.screenshot(path=str(OUT/'selected.png'))
            async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/answer')) as answered:
                await question.get_by_role('button',name=re.compile('提交')).click()
            answer = await answered.value
            data['answer'] = answer.request.post_data_json
            assert answer.status == 202 and data['answer'] == FROZEN['answer']

            first_card = await wait_card(page,chat)
            first = pending_quote(chat)[0]
            data['first_quote'] = first
            await first_card.screenshot(path=str(OUT/'anchor-quote.png'))
            assert len(first['lines']) == 1 and len(mock_ws['submits']) == 0
            data['anchor_start'] = await confirm(page,first_card,first['ask_id'])

            second_card = await wait_card(page,chat,exclude=first['ask_id'])
            second = pending_quote(chat)[0]
            data['second_quote'] = second
            data['canvas_before_followup_approval'] = await canvas_images(page)
            await second_card.screenshot(path=str(OUT/'followup-quote.png'))
            await page.evaluate('() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }')
            await page.screenshot(path=str(OUT/'one-placed-before-confirm.png'))
            assert len(mock_ws['submits']) == 1 and len(mock_ws['uploads']) == 0
            assert len(second['lines']) == 4 and all(row['source']=='quote' for row in second['lines'])
            assert data['canvas_before_followup_approval'][0]['id'] == script.anchor_shape
            assert len(data['canvas_before_followup_approval']) == 1
            assert data['canvas_before_followup_approval'][0]['pixels'] == list(SIZES['3:2'])
            data['followup_start'] = await confirm(page,second_card,second['ask_id'])

            assert await _wait(lambda:bool(stops),timeout=65.0), 'run did not reach terminal event'
            await page.evaluate('() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }')
            await page.screenshot(path=str(OUT/'final-canvas.png'))
            data['final_canvas'] = await canvas_images(page)
            assert stops[-1]['status'] == 'done', stops[-1]
            await page.get_by_text(FINISH,exact=True).wait_for(timeout=8000)
            assert len(mock_ws['submits']) == 5 and script.frames_dispatched == 4
            assert script.closed == 1,script.closed
            assert not pending_quote(chat)
            assert len([block for block in block_list(chat) if block.get('kind') == 'plan_quote']) == 2
            if PROBE_REPLAY:
                generated = [item['arguments'] for item in script.issued if item['tool'] == 'generate_image']
                assert len(generated) == 6 and generated[-1] == generated[1]
            assert [model for model,_ in mock_ws['submits']] == [STILL,EDIT,EDIT,EDIT,EDIT]
            assert all(body['resolution']=='2k' for _,body in mock_ws['submits'])
            assert [body['aspect_ratio'] for _,body in mock_ws['submits']] == list(SIZES)
            submits = [body for _,body in mock_ws['submits']]
            assert not submits[0].get('images')
            for body,step in zip(submits[1:],script.followup['steps'],strict=True):
                assert step['arguments']['prompt'] == body['prompt']
                assert len(body['images']) == 1
                assert mock_ws['uploads'][body['images'][0]]['sha256'] == SEED_SHA
            assert len({body['prompt'] for body in submits}) == 5
            assert len({row['src'] for row in data['final_canvas']}) == 5
            assert sorted(map(tuple,[row['pixels'] for row in data['final_canvas']])) == sorted(SIZES.values())
            assert not blocked
            grants = [item for item in accounting if item['event'] == 'allow_confirmed_plan_cap']
            assert [item['quote_units'] for item in grants] == [1,4]
            if PLAN_MODE in {'none','first'}:
                assert grants[1]['before']['remaining'] == 3 and grants[1]['after']['remaining'] == 4, grants
            data['uploads_match_anchor'] = True
            data['verified'] = True
        finally:
            if not data.get('verified'):
                await page.screenshot(path=str(OUT/'diagnostic.png'),timeout=5000)
            data.update({'provider': mock_ws, 'script_tools':script.issued, 'model_attempts':llm,
                         'anchor_shape':script.anchor_shape,'followup_placement':script.placed,
                         'script_finish_responses':script.closed,'wait_observations':script.wait_observations,
                         'resent_model_row':script.replayed_row,'external_request_attempts':blocked,
                         'browser_http':browser_events,'turn_done':stops,'paid_guard':accounting,'transcript':block_list(chat) if chat else []})
            save('evidence.json',data)
            print('stage_summary', json.dumps({'provider_submits':len(mock_ws['submits']), 'provider_quote_probes':len(mock_ws['quotes']),
                  'charged_requests':0,'verified':data.get('verified',False), 'browser_send':len([event for event in browser_events if event['path'].endswith('/send')]),
                  'turn_done':stops,'external_request_attempts':blocked},ensure_ascii=False),flush=True)
            await browser.close()
