"""Actual bundled Chromium and MCP using fixed #1089 inputs and loopback providers."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import auto_models, bot_turns, chat_store, gen_ledger, mcp_commands
from ComfyArt.api.mcp_tools import canvas as mcp_canvas
from ComfyArt.api.providers import ensure_run_store
from ComfyArt.bot.guide import AGENT_GUIDE
from ask_card_pages import read_page, select_on_block, wait_dock
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _all_ids, _bind_open_project, _calls, _last_tool_json, _messages_text, _reply, _wait
import test_e2e_comment_edit as host_fixture
from test_skill_e2e_portrait_studio import ws_forward
from case_fixture import ANCHOR_ASSET, ANCHOR_SHA256, BRIEF, SALES_COPY, SKILL_ID, board_question, board_steps, hero_step, initial_case

ROOT = Path(__file__).resolve().parent
OUT = Path(os.environ['TAOBAO_OUT']).resolve()
OUT.mkdir(parents=True, exist_ok=True)
MODE = os.environ.get('TAOBAO_PATH', 'hero')
assert MODE in {'hero','boards'}
HEAD = os.environ['TAOBAO_HEAD']
SOURCE = os.environ['TAOBAO_SOURCE']
DIST = os.environ['TAOBAO_DIST']
BUYER_NOTE = '暂无现成实拍图，当前画面为示意渲染，上架前请核对实物的造型、材质和接口。'
HISTORIC_ANCHOR = 'bytedance/seedream-v5.0-pro'
HISTORIC_HERO = 'openai/gpt-image-2/edit'
HERO_ASSET = ROOT/'right'/'ws_02914ee745d1_0.png'
HERO_SHA256 = 'b3a5c62daf6171ccc748a6b90d946fee294ff0af3eec814bcd011d1edd6ad9a4'
MODELS = (HISTORIC_ANCHOR,HISTORIC_HERO,'openai/gpt-image-2.6-flare/text-to-image','openai/gpt-image-2.6-flare/edit')
RECRAFT = 'recraft-ai/recraft-v3'
FLARE = 'openai/gpt-image-2.6-flare/text-to-image'
MODEL_ID = re.compile(r'\b(?:bytedance|openai|google|recraft-ai|wavespeed-ai)/[A-Za-z0-9][A-Za-z0-9./_-]+',re.I)


def compact(value):
    if isinstance(value, dict):
        return {key: compact(item) for key, item in value.items()
                if key not in {'token','authorization','api_key','mcp_token','resume_token_after'}}
    if isinstance(value, list):
        return [compact(item) for item in value]
    if isinstance(value, str) and len(value)>20_000:
        data=value.encode()
        return {'inline_bytes':len(data),'sha256':sha256(data).hexdigest()}
    return value


def save(name,data):
    (OUT/name).write_text(json.dumps(compact(data),ensure_ascii=False,indent=2,default=str)+'\n')


def provider_asset(index):
    if index == 1:
        return ANCHOR_ASSET,'image/jpeg'
    if MODE == 'hero':
        assert index == 2
        return HERO_ASSET,'image/png'
    return ROOT/'fixtures'/f'mock-board-{chr(63+index)}.png','image/png'


def donor_provenance():
    history=(ROOT/'right'/'chat-text.txt').read_text()
    assert BRIEF in history
    historical_answers=['只要 1 张 1:1 主图','年轻租房女性','暖奶油白 + 浅木色']
    assert all(f'答: {answer}' in history for answer in historical_answers)
    originals=[]
    for index,role,expected in ((1,'anchor',ANCHOR_SHA256),(2,'hero',HERO_SHA256)):
        path,mime=provider_asset(index)
        assert sha256(path.read_bytes()).hexdigest()==expected
        with Image.open(path) as image:
            assert image.size==(2048,2048)
            originals.append({'role':role,'file':path.name,'mime':mime,'sha256':expected,'pixels':list(image.size)})
    return {'product_revision':'dbc4f7316d95fd92b3b6ee14fefe739d2dfadc08',
            'archive_revision':'3146bbd1ad3872f76df2060a342de2f310c96549',
            'archive_directory':'qa/pr1090-dbc4f731','same_exact_brief':True,
            'donor_answers':historical_answers,'donor_audience_details':'20–30 岁，注重颜值与氛围感',
            'replay_answers':['1 张首图主视觉','25–35 岁都市青年 / 独居租房'],
            'replay_palette_question':False,'donor_originals':originals,
            'donor_models':[HISTORIC_ANCHOR,HISTORIC_HERO],
            'historical_provider_charges_usd':{'anchor':0.081,'hero':0.1045,'total':0.1855},
            'this_run_external_provider_charges_usd':0}


async def placed_asset(page, shape, expected):
    response=await page.request.get(urljoin(page.url,shape['src']))
    assert response.ok, response.status
    data=await response.body()
    actual=sha256(data).hexdigest()
    assert actual==expected,(shape,actual)
    with Image.open(BytesIO(data)) as image:
        assert image.size==(2048,2048)
        return {'sha256':actual,'bytes':len(data),'pixels':list(image.size),'format':image.format}


def rendered_pixels(screenshot, rendered, original):
    bounds=rendered['bounds']
    width,height=round(bounds['width']),round(bounds['height'])
    with Image.open(screenshot) as current,Image.open(original) as donor:
        donor=donor.convert('RGB').resize((width,height),Image.Resampling.LANCZOS)
        current=current.convert('RGB')
        matches=[]
        for fx,fy in ((.20,.20),(.35,.31),(.57,.41),(.22,.63),(.63,.67),(.76,.79)):
            x,y=round(width*fx),round(height*fy)
            pixel=current.getpixel((round(bounds['left'])+x,round(bounds['top'])+y))
            expected=donor.getpixel((x,y))
            error=max(abs(a-b) for a,b in zip(pixel,expected,strict=True))
            matches.append({'position':[x,y],'canvas_rgb':pixel,'donor_rgb':expected,'channel_error':error})
    assert sum(row['channel_error']<=28 for row in matches)>=5,matches
    return matches


async def accounting(page, mock, task_ids):
    response=await page.request.get(urljoin(page.url,'/api/comfyart/usage?include_unknown=1&page_size=50'))
    assert response.ok,response.status
    listing=await response.json()
    assert listing['total']==len(listing['items']),listing
    usage=[{key:row.get(key) for key in ('tool','detail','amount_usd','status')} for row in listing['items']]
    provider_rows=[]
    for task,(model,_body) in zip(task_ids,mock['submits'],strict=True):
        submitted=gen_ledger.run(task)
        assert submitted and submitted['model']==model and submitted['outputs']==1,submitted
        assert submitted['generation_succeeded'] is True and submitted['status']=='completed',submitted
        assert submitted['quoted_usd']==pytest.approx(mock['price'][model]),submitted
        provider_rows.append({key:submitted[key] for key in ('task_id','model','feature','quoted_usd','status','outputs')})
    assert not gen_ledger.failures()
    raw=[{key:event.get(key) for key in ('tool','reason','amount_usd','status','call_id')}
         for event in ensure_run_store().list_usage_events() if event['kind']=='paid_call']
    provider_usage=[row for row in raw if str(row.get('call_id') or '').startswith('ws:')]
    assert sorted(row['call_id'] for row in provider_usage)==sorted(f'ws:{task}' for task in task_ids),raw
    assert sum(row['amount_usd'] for row in provider_usage)==pytest.approx(sum(row['quoted_usd'] for row in provider_rows)),raw
    return {'provider_task_ledger':provider_rows,'customer_usage_rows':usage,'internal_usage_rows':raw,
            'provider_task_quote_total_usd':round(sum(row['quoted_usd'] for row in provider_rows),6),
            'customer_usage_total_usd':round(sum(row['amount_usd'] or 0 for row in usage),6),
            'external_charges_usd':0}


@pytest.fixture
async def mock_ws(monkeypatch,fresh_user_dir):
    original_handle=web.Application._handle
    uploads,outputs,wire={}, {}, []
    for model in MODELS:
        assert model in host_fixture.FIXTURE
    monkeypatch.setattr(host_fixture,'MODELS',[item for item in host_fixture.MODELS if item['model_id'] not in MODELS]+[host_fixture.FIXTURE[m] for m in MODELS])
    bound={}

    async def handle(app,request):
        path=request.path
        if path == '/api/v3/balance':
            return web.json_response({'code':200,'data':{'balance':10.0}})
        if path == '/api/v3/media/upload/binary' and request.method == 'POST':
            async for part in await request.multipart():
                if part.name == 'file':
                    data=bytes(await part.read())
                    url=str(request.url.with_path(f'/cdn/upload-{len(uploads)+1}.jpg').with_query(None))
                    uploads[url]={'bytes':len(data),'sha256':sha256(data).hexdigest()}
                    wire.append({'event':'upload','url':url,**uploads[url]})
                    return web.json_response({'code':200,'data':{'download_url':url}})
            raise web.HTTPBadRequest(text='expected an image')
        if path.startswith('/api/v3/predictions/') and path.endswith('/result'):
            task=path.split('/')[-2]
            idx=int(task.removeprefix('task'))
            file,mime=provider_asset(idx)
            url=str(request.url.with_path(f'/cdn/replay-{task}{file.suffix}').with_query(None))
            if task not in outputs:
                outputs[task]={'fixture':file.name,'sha256':sha256(file.read_bytes()).hexdigest(),'mime':mime,'url':url}
                wire.append({'event':'result','task':task,**outputs[task]})
            return web.json_response({'code':200,'data':{'id':task,'status':'completed','outputs':[url]}})
        if path.startswith('/cdn/replay-task'):
            file,mime=provider_asset(int(Path(path).stem.removeprefix('replay-task')))
            return web.Response(body=file.read_bytes(),content_type=mime)
        if request.method == 'POST' and path.startswith('/api/v3/'):
            body=await request.json()
            wire.append({'event':'quote' if path.endswith('/model/price') else 'submit','body':body,'path':path})
        return await original_handle(app,request)

    monkeypatch.setattr(web.Application,'_handle',handle)
    async for state in host_fixture.mock_ws.__wrapped__(monkeypatch,fresh_user_dir):
        bound['state']=state
        state['price'].update({m:(.082 if '/edit' not in m else .107) for m in MODELS})
        state.update({'wire':wire,'uploads':uploads,'outputs':outputs})
        yield state


@pytest.fixture
async def local_app(mock_ws,monkeypatch):
    from server import PromptServer
    async for url in host_fixture.app_url.__wrapped__(mock_ws,monkeypatch):
        monkeypatch.setattr(PromptServer.instance,'port',urlsplit(url).port)
        yield url


class Script:
    def __init__(self):
        self.fixed=initial_case(MODE)
        self.phase='skill'
        self.issued=[]
        self.offsets=[]
        self.anchor=None
        self.steps=[]
        self.waited=[]
        self.notes=[]
        self.finish=None
        self.system_guide=False

    def call(self,name,args):
        self.issued.append({'name':name,'args':args})
        data=_calls((name,args))
        for choice in data['choices']:
            for row in choice['message']['tool_calls']:
                row['id']=f'taobao-replay-{len(self.issued)}-{row["id"]}'
        return data

    def record_generation(self,messages):
        generated=_last_tool_json(messages,'ids')
        assert generated and len(generated['ids']) == 1, generated
        choice=generated.get('model_choice') or {}
        if choice:
            assert choice['note'] == auto_models.note(choice), choice
            assert not MODEL_ID.search(choice['note']), choice
            self.notes.append(choice['note'])
        return self.call('wait_generation',{'ids':generated['ids']})

    def record_wait(self,messages):
        result=_last_tool_json(messages,'results')
        assert result and len(result['results'])==1 and result['results'][0]['placed'],result
        return result['results'][0]

    def respond(self,messages):
        if self.phase == 'skill':
            system=_messages_text(messages)
            assert 'never write a raw WaveSpeed model id (owner/slug) in user-visible text' in system
            self.system_guide=True
            self.phase='intake'
            return self.call('skill',{'action':'read','name':SKILL_ID})
        if self.phase == 'intake':
            context=_messages_text(messages)
            checks=('quote/confirm it first','anchor shape id','preselect false','verified against the physical product')
            missing=[term for term in checks if term not in context]
            offset=(_last_tool_json(messages,'next_offset') or {}).get('next_offset')
            if missing and offset and offset not in self.offsets:
                self.offsets.append(offset)
                return self.call('skill',{'action':'read','name':SKILL_ID,'offset':offset})
            assert not missing,(missing,context[-1400:])
            self.phase='quote_anchor'
            return self.call('ask_user',self.fixed['intake'])
        if self.phase == 'quote_anchor':
            self.phase='generate_anchor'
            return self.call('quote_plan',{'steps':[self.fixed['anchor_step']]})
        if self.phase == 'generate_anchor':
            self.phase='anchor_wait'
            return self.call('generate_image',self.fixed['anchor_step']['arguments'])
        if self.phase == 'anchor_wait':
            self.phase='quote_second'
            return self.record_generation(messages)
        if self.phase == 'quote_second':
            self.anchor=self.record_wait(messages)
            shape=self.anchor['shapes'][0]
            self.steps=[hero_step(shape)] if MODE == 'hero' else board_steps(shape)
            self.phase='generate_followup'
            return self.call('quote_plan',{'steps':self.steps})
        if self.phase == 'followup_wait':
            self.phase='after_wait'
            return self.record_generation(messages)
        if self.phase == 'after_wait':
            self.waited.append(self.record_wait(messages))
            self.phase='generate_followup'
        if self.phase == 'generate_followup' and len(self.waited)<len(self.steps):
            self.phase='followup_wait'
            return self.call('generate_image',self.steps[len(self.waited)]['arguments'])
        if MODE == 'boards':
            self.phase='direction'
            result=self.call('ask_user',board_question(self.waited))
            for item in result['choices']:
                item['message']['content']=BUYER_NOTE
            return result
        assert len(self.notes)==2, self.notes
        self.phase='done'
        self.finish='已按锁定要求交付一张淘宝首图，锚点保留在画布供核对。\n'+BUYER_NOTE+'\n'+ '\n'.join(self.notes)
        return _reply(self.finish)


@pytest.fixture
async def scripted_llm(monkeypatch):
    script,attempts,blocked=Script(),[],[]
    app=web.Application()

    async def complete(request):
        body=await request.json()
        attempts.append({'model':body.get('model'),'phase':script.phase})
        try:
            return web.json_response(script.respond(body['messages']))
        except AssertionError as error:
            attempts[-1]['assertion']=str(error)
            raise

    async def models(_request):
        return web.json_response({'data':[{'id':'deepseek-flash','context_length':65536}]})

    app.router.add_post('/chat/completions',complete)
    app.router.add_get('/models',models)
    server=TestServer(app)
    await server.start_server()
    orig=aiohttp.ClientSession._request

    async def request(session,method,url,*args,**kwargs):
        address=urlsplit(str(url))
        if address.hostname=='api.deepseek.com':
            assert address.path in {'/chat/completions','/models'}
            url=server.make_url(address.path)
            kwargs['allow_redirects']=False
        elif address.hostname=='llm.wavespeed.ai' and method.upper()=='GET' and address.path=='/v1/models':
            url=server.make_url('/models')
            kwargs['allow_redirects']=False
        elif address.hostname not in {'127.0.0.1','localhost','::1'}:
            blocked.append({'method':method,'host':address.hostname,'path':address.path})
            raise RuntimeError('unexpected non-loopback traffic blocked')
        return await orig(session,method,url,*args,**kwargs)

    monkeypatch.setattr(aiohttp.ClientSession,'_request',request)
    monkeypatch.setenv('DEEPSEEK_API_KEY','offline-fixture-not-a-key')
    yield script,attempts,blocked
    await server.close()


def blocks(chat):
    return [b for message in chat_store.list_messages(chat) for b in message.get('blocks',[])]


def quotes(chat):
    return [b for b in blocks(chat) if b.get('kind')=='plan_quote']


async def canvas(page):
    return await page.evaluate('''() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').map(s=>{
      const a=window.__caEditor.getAsset(s.props.assetId);return {id:s.id,src:a?.props.src,pixels:[a?.props.w,a?.props.h]};
    })''')


async def capture_quote(page,chat,seen,filename):
    assert await _wait(lambda:[row for row in quotes(chat) if row['status']=='pending' and row['ask_id'] not in seen],timeout=24)
    row=next(row for row in quotes(chat) if row['status']=='pending' and row['ask_id'] not in seen)
    locator=page.get_by_test_id('chat-inline-planquote')
    await locator.wait_for(timeout=8000)
    await locator.screenshot(path=str(OUT/filename))
    return row,locator


async def start(page,row,locator):
    async with page.expect_response(lambda event:event.request.method=='POST' and event.url.endswith(f'/{row["ask_id"]}/answer')) as posted:
        await locator.get_by_test_id('chat-inline-confirm-ok').click()
    seen=await posted.value
    assert seen.status==202 and seen.request.post_data_json['selected']==['start']
    return {'status':seen.status,'request':seen.request.post_data_json,'ask_id':row['ask_id']}


def historical_copy_probe():
    notes=[]
    assert 'never write a raw WaveSpeed model id (owner/slug) in user-visible text' in AGENT_GUIDE
    for model,fallback in [(HISTORIC_ANCHOR,None),(HISTORIC_HERO,HISTORIC_ANCHOR)]:
        raw=f'{model} {fallback or ""}'.strip()
        choice={'model':model,'fallback':fallback,'category':'references','auto':True,'reason':{'zh':raw,'en':raw}}
        value=auto_models.note(choice)
        assert not MODEL_ID.search(value) and auto_models.short_name(model) in value
        notes.append({'exercise':'historical route and optional fallback','actual_note':value})
    def schema(ratios):
        return {'api_schema': {'api_schemas': [{'request_schema': {'properties': {'aspect_ratio': {'enum': ratios}}}}]}}
    logo = 'Design a logo for a tea brand'
    model, parameters = mcp_canvas.quote_route('generate_image',
        {'prompt':logo,'size_lock':True,'width':2048,'height':1366,'ratio':'3:2'},
        user_text=logo,catalog={RECRAFT:schema(['1:1','4:3']),FLARE:schema(['1:1','3:2','4:3'])})
    choice = parameters['_model_choice']
    assert model == FLARE and choice['category'] == 'default', choice
    assert all(RECRAFT in choice['reason'][lang] for lang in ('zh','en')),choice
    display = auto_models.note(choice)
    assert not MODEL_ID.search(display) and display.count('Recraft V3')==2 and display.count('GPT Image 2.6 Flare')==2,display
    notes.append({'exercise':'independent 3:2 size-lock fallback; not a Taobao generated sample',
                  'diagnostic_reason':choice['reason'],'actual_note':display})
    return notes


async def test_taobao_real_browser_loopback(local_app,mock_ws,scripted_llm,ws_forward,monkeypatch):
    assert subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}','HEAD:dist'],text=True).splitlines()==[HEAD,SOURCE,DIST]
    script,llm,blocked=scripted_llm
    write_settings(**{'bot-provider':'local-llm','enable-bot':True,'enable-mcp':True,'llm_mode':'official',
                      'llm_provider':'deepseek','agent-credits-usd':2,'bot-max-steps':25,'agent-wall-time-min':4,
                      'agent-budget-loop':True,'memory-enabled':False,'proactive-memory':False,
                      'proactive-skills':False,'proactive-review':False})
    result={'head':HEAD,'source':SOURCE,'dist':DIST,'case':MODE,'copy_probe':historical_copy_probe()}
    if MODE == 'hero':
        result['archive_provenance']=donor_provenance()
    traffic,done=[],[]
    chat=None
    base=bot_turns.broadcast

    def broadcast(event,payload):
        if event=='turn_done':
            done.append(payload.copy())
        base(event,payload)

    monkeypatch.setattr(bot_turns,'broadcast',broadcast)
    async with async_playwright() as p:
        browser=await p.chromium.launch(executable_path='/usr/bin/chromium')
        ctx=await browser.new_context(viewport={'width':1440,'height':900},locale='zh-CN')
        await ctx.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'),lambda route:route.abort())
        await ctx.route_web_socket(re.compile(r'/ws(\?|$)'),lambda sock:ws_forward.append(sock))
        page=await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def response(row):
            path=urlsplit(row.url).path
            if row.request.method=='POST' and re.search(r'/send$|/answer$|/wavespeed/run$|/stop$',path):
                traffic.append({'path':path,'status':row.status,'body':compact(row.request.post_data_json) if row.request.post_data else None})

        page.on('response',response)
        try:
            await page.goto(local_app)
            await page.get_by_test_id('rail-skills').click()
            tile=page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL_ID}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id('skills-card-try').click()
            await page.get_by_test_id('composer-skill-chip').wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await _bind_open_project(page)
            monkeypatch.setattr(mcp_commands,'_open_pages',lambda:dict(mcp_commands._pages))
            composer=page.locator('.ca-composer__input')
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/send')) as request:
                await composer.press('Enter')
            sent=await request.value
            result['send']=sent.request.post_data_json
            assert sent.status==200 and result['send']['text']==BRIEF and result['send']['refs']==[]
            chat=urlsplit(sent.url).path.split('/')[-2]
            result['chat']=chat

            ask=await wait_dock(page,timeout=26000)
            result['initial_card']=await read_page(ask)
            picks=[ord(v[0])-ord('A') for v in script.fixed['selected'].values()]
            assert result['initial_card']['selected']==[0]*len(picks)
            assert all(result['initial_card']['placeholders'])
            assert result['initial_card']['labels']==[[o['label'] for o in q['options']] for q in script.fixed['intake']['questions']]
            assert not mock_ws['quotes'] and not mock_ws['submits']
            await ask.screenshot(path=str(OUT/'01-question.png'))
            for idx,pick in enumerate(picks):
                await select_on_block(ask,idx,pick)
            await ask.get_by_test_id('question-body').evaluate('el=>el.scrollTop=el.scrollHeight')
            async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/answer')) as request:
                await ask.get_by_role('button',name=re.compile('提交')).click()
            answered=await request.value
            result['intake_answer']=answered.request.post_data_json
            assert answered.status==202
            assert {key:item['selected'] for key,item in result['intake_answer']['answers'].items()}==script.fixed['selected']

            first,card=await capture_quote(page,chat,[],'02-anchor-quote.png')
            result['first_quote']=first
            assert len(first['lines'])==1 and len(mock_ws['submits'])==0
            result['anchor_start']=await start(page,first,card)
            second,card=await capture_quote(page,chat,[first['ask_id']],'03-dependent-quote.png')
            result['second_quote']=second
            result['at_dependent_quote']=await canvas(page)
            assert len(result['at_dependent_quote'])==1 and len(mock_ws['submits'])==1 and not mock_ws['uploads']
            assert result['at_dependent_quote'][0]['id']==script.anchor['shapes'][0]
            assert result['at_dependent_quote'][0]['pixels']==[2048,2048]
            if MODE == 'hero':
                result['anchor_before_second_start']=await placed_asset(page,result['at_dependent_quote'][0],ANCHOR_SHA256)
                result['accounting_before_second_start']=await accounting(page,mock_ws,['task1'])
            await page.screenshot(path=str(OUT/'04-one-placed.png'))
            expected=1 if MODE=='hero' else 3
            assert len(second['lines'])==expected and all(line['source']=='quote' for line in second['lines'])
            result['dependent_start']=await start(page,second,card)
            if MODE=='boards':
                direction=await wait_dock(page,timeout=40000)
                result['direction_card']=await read_page(direction)
                snap=result['direction_card']
                assert snap['selected']==[0] and snap['placeholders'][0]
                expected_thumbs=[item['urls'][0] for item in script.waited]
                assert snap['thumbs']==[expected_thumbs] and len(set(expected_thumbs))==3
                await page.wait_for_function('''() => { const imgs=[...document.querySelectorAll('[data-testid="ask-option-thumb"]')];
                  return imgs.length===3 && imgs.every(i=>i.complete && i.naturalWidth===2048); }''', timeout=9000)
                result['direction_recommendation_badges']=await direction.locator('.ca-q__rec').count()
                assert await direction.locator('.ca-q__submit').is_disabled()
                await direction.screenshot(path=str(OUT/'05-direction-pending.png'))
                assert not done
            else:
                assert await _wait(lambda:bool(done),timeout=35)
                assert done[-1]['status']=='done',done[-1]
                await page.get_by_text('已按锁定要求交付一张淘宝首图',exact=False).wait_for(timeout=7000)
                assert len(script.notes)==2 and script.system_guide
                assert BUYER_NOTE in await page.locator('body').inner_text()
            result['canvas']=await canvas(page)
            await page.evaluate('() => { const ed=window.__caEditor; ed.selectNone(); ed.zoomToFit({animation:{duration:0}}); }')
            if MODE == 'hero':
                shape_ids=[shape['id'] for shape in result['canvas']]
                await page.wait_for_function('''ids => ids.every(id => {
                  const el=document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`);
                  if (!el?.complete || !el.naturalWidth) return false;
                  const r=el.getBoundingClientRect(), style=getComputedStyle(el);
                  return r.width>80 && r.height>80 && r.left>0 && r.top>0 && r.right<innerWidth && r.bottom<innerHeight
                      && style.display!=='none' && style.visibility==='visible' && Number(style.opacity)>0;
                })''',arg=shape_ids,timeout=15000)
                result['canvas_render']=await page.evaluate('''async ids => {
                  const nodes=()=>ids.map(id=>document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`));
                  await Promise.all(nodes().map(el=>el.decode()));
                  await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
                  return nodes().map(el=>({src:el.currentSrc,natural:[el.naturalWidth,el.naturalHeight],
                    bounds:el.getBoundingClientRect().toJSON()}));
                }''',shape_ids)
            path=OUT/'06-canvas.png'
            await page.screenshot(path=str(path))
            if MODE == 'hero':
                final_assets={shape['id']:(shape,rendered) for shape,rendered in zip(result['canvas'],result['canvas_render'],strict=True)}
                result['historical_assets_placed']={}
                for role,placement,original,checksum in (
                        ('anchor',script.anchor,ANCHOR_ASSET,ANCHOR_SHA256),
                        ('hero',script.waited[0],HERO_ASSET,HERO_SHA256)):
                    shape,rendered=final_assets[placement['shapes'][0]]
                    result['historical_assets_placed'][role]={**await placed_asset(page,shape,checksum),
                        'canvas_pixel_match':rendered_pixels(path,rendered,original)}
                result['accounting_after_second_start']=await accounting(page,mock_ws,['task1','task2'])

            result['visible']=await page.locator('body').inner_text()
            assert not MODEL_ID.search(result['visible'])
            assert len(result['canvas'])==expected+1 and all(image['pixels']==[2048,2048] for image in result['canvas'])
            assert len({image['src'] for image in result['canvas']})==expected+1
            assert len(quotes(chat))==2 and len(mock_ws['submits'])==expected+1
            assert all(q['status']=='answered' and q['selected']==['start'] for q in quotes(chat))
            assert len([row for row in traffic if row['path'].endswith('/wavespeed/run')])==expected+1
            assert not blocked
            for planned,(model,body) in zip(script.steps,mock_ws['submits'][1:],strict=True):
                assert planned['arguments']['refs']==[script.anchor['shapes'][0]] and planned['arguments']['ref_modes']==['content']
                assert model.endswith('/edit') and len(body['images'])==1 and body['prompt']==planned['arguments']['prompt']
                assert mock_ws['uploads'][body['images'][0]]['sha256']==ANCHOR_SHA256
                assert all(f'"{phrase}"' in body['prompt'] for phrase in SALES_COPY)
            assert all(body['aspect_ratio']=='1:1' for _,body in mock_ws['submits'])
            assert not mock_ws['submits'][0][1].get('images') and len(mock_ws['uploads'])==1
            result['verified']=True
        finally:
            if not result.get('verified'):
                await page.screenshot(path=str(OUT/'diagnostic.png'),timeout=5000)
            result.update({'script_tools':script.issued,'model_notes':script.notes,'guide_seen':script.system_guide,
                           'provider':mock_ws,'mcp_blocks':blocks(chat) if chat else [],'model_http':llm,'non_loopback':blocked,
                           'browser_http':list(traffic),'turn_done':list(done)})
            save('evidence.json',result)
            if chat in bot_turns.ACTIVE_TURNS:
                await page.request.post(local_app.split('/comfyart/')[0]+f'/api/comfyart/bot/chats/{chat}/stop')
                await _wait(lambda:chat not in bot_turns.ACTIVE_TURNS,timeout=8)
            print('TAOBAO REPLAY',MODE,HEAD,'verified',result.get('verified',False),'mock submits',len(mock_ws['submits']),'external',blocked,flush=True)
            await browser.close()
