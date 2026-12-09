"""Exercise named export dimensions and a local JPG reference through actual Chromium Composer."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
from urllib.parse import urljoin, urlsplit

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageChops
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_a_class_fullapp_e2e_911 import _calls, _reply
from test_e2e_create_entry_650 import _listing
from ComfyArt.api import bot_turns

OUT = Path(os.environ['PACKAGING_QA_OUT'])
STAGE = os.environ['EXPORT_PAIR_STAGE']
REQUIRE_COUNTED = os.environ.get('REQUIRE_COUNTED_JPG') == '1'
PIN = os.environ['EXPORT_PAIR_PIN']
BASE = ('244d7feac46794e8315ee98cf7ad21698a48e7a7','83c4831a390030543ad7f57a3be18abdb3150fd3',
        'd97f6dc535852a6912faa0757e69d7127f85ca72')
FRAMES = {'yebai':'shape:6e532cab-d33c-4ab7-aa7b-946665a35995',
          'sona':'shape:6e532cab-d33c-4ab7-aa7b-946665a35996'}
SPECS = {
    'yebai': ('野白电台 · B 竖封', (1536,2048), 'YEBAI_ARCHIVED_PNG',
               'ca482af292805fd57f5305959a0730b2c44e9092ea227a33042fee896d2c32b9'),
    'sona': ('SONA Mini 2 · Hero', (1280,720), 'SONA_ARCHIVED_PNG',
             '0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6'),
}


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
        repair_rounds = int(current['case'] in {'jpg-input','jpg-counted'})
        assert index <= len(plan) + repair_rounds, 'Unexpected extra language request'
        tool = plan[index] if index < len(plan) else None
        calls.append({'case':current['case'],'ordinal':index+1,'tool':tool[0] if tool else None})
        return web.json_response(_calls(tool) if tool else _reply(current['claim']))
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


@pytest.mark.asyncio
async def test_named_per_board_dimensions_and_local_jpg_input(local_app,mock_ws,ws_forward,planner,monkeypatch):
    selected, calls = planner
    terminals, deltas, reads = [], {}, []
    broadcaster=bot_turns.broadcast
    def observe(name,payload):
        if name=='turn_done':
            run=payload.get('run') or {}
            terminal={k:payload.get(k) for k in ('status','error','self_check')}
            terminal['run']={k:run.get(k) for k in ('status','stop')}
            terminals.append(terminal)
        if name=='turn_delta' and selected.get('case'):
            deltas.setdefault(selected['case'],[]).append(payload.get('text') or '')
        return broadcaster(name,payload)
    transport=aiohttp.ClientSession._request
    async def fenced(session,method,url,*args,**kwargs):
        address=urlsplit(str(url))
        assert address.hostname in {'127.0.0.1','localhost','::1'}, 'Non-loopback egress blocked'
        response=await transport(session,method,url,*args,**kwargs)
        params=(kwargs.get('json') or {}).get('params',{})
        requested=params.get('arguments',{}).get('export_revisions_for')
        if address.path.endswith('/comfyart/mcp') and params.get('name')=='get_canvas' and requested:
            envelope=await response.json()
            raw=envelope['result']['content'][0]['text']
            reads.append({'case':selected['case'],'targeted_ids':requested,'result':json.loads(raw)})
        return response
    monkeypatch.setattr(aiohttp.ClientSession,'_request',fenced)
    monkeypatch.setattr(bot_turns,'broadcast',observe)
    monkeypatch.setattr(shared.mcp_commands,'_open_pages',lambda:dict(shared.mcp_commands._pages))
    pins=check_output(['git','rev-parse','HEAD','HEAD^{tree}','HEAD:dist'],text=True).splitlines()
    assert pins[0]==PIN and (STAGE!='baseline' or tuple(pins)==BASE)
    assert not check_output(['git','--no-optional-locks','status','--porcelain'],text=True).strip()
    archives={}
    for label,(name,size,var,expected_sha) in SPECS.items():
        data=Path(os.environ[var]).read_bytes()
        assert digest(data)==expected_sha
        with Image.open(BytesIO(data)) as png:
            assert png.size==size and png.format=='PNG'
        archives[label]=data

    async with async_playwright() as engine:
        browser=await engine.chromium.launch(executable_path='/usr/bin/chromium')
        try:
            context=await browser.new_context(viewport={'width':1500,'height':950},locale='zh-CN',service_workers='block')
            await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'),lambda route:route.abort())
            await context.route_web_socket(re.compile(r'/ws(\?|$)'),lambda ws:ws_forward.append(ws))
            page=await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
            await page.route('**/api/userdata?dir=*',_listing)
            await page.goto(local_app)
            await page.get_by_test_id('rail-new').click()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            project,_=await shared._bind_open_project(page)
            endpoint=urljoin(page.url,f'/api/comfyart/mcp?project={project}')

            async def fetch(relative):
                url=urljoin(page.url,relative)
                assert urlsplit(url).hostname=='127.0.0.1'
                response=await page.request.get(url,max_redirects=0)
                assert response.ok
                return await response.body()
            async def tool(name,args):
                response=await page.request.post(endpoint,data={'jsonrpc':'2.0','id':1,'method':'tools/call',
                    'params':{'name':name,'arguments':args}},timeout=45000)
                body=await response.json()
                assert response.ok and 'error' not in body and not body['result'].get('isError'),body
                return json.loads(body['result']['content'][0]['text'])
            async def upload(name,media,data):
                prior=await page.evaluate("() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').map(s=>s.id)")
                await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({'name':name,'mimeType':media,'buffer':data})
                ref=await (await page.wait_for_function(r'''known=>{
                    const ed=window.__caEditor;
                    const shape=ed.getCurrentPageShapes().find(s=>s.type==='image'&&!known.includes(s.id)
                        && /\/view[?]/.test(ed.getAsset(s.props.assetId)?.props.src||''));
                    return shape ? {id:shape.id,src:ed.getAsset(shape.props.assetId).props.src} : null;
                }''',arg=prior)).json_value()
                assert await fetch(ref['src'])==data
                return ref['id']
            async def zoom(ids):
                await page.evaluate('''async ids=>{
                    const ed=window.__caEditor; ed.select(...ids);
                    ed.zoomToSelection({animation:{duration:0}}); ed.selectNone();
                    await document.fonts.ready;
                    await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                }''',ids)

            for idx,(label,(name,(w,h),_,_)) in enumerate(SPECS.items()):
                source=await upload(f'{label}-archived-native-1x.png','image/png',archives[label])
                frame=FRAMES[label]
                await page.evaluate('''({id,name,x,w,h,source})=>{
                    const ed=window.__caEditor;
                    ed.updateShape({id:source,type:'image',x,y:-4200});
                    ed.createShape({id,type:'frame',x,y:0,props:{name,w,h}});
                }''',{'id':frame,'name':name,'x':idx*1750,'w':w,'h':h,'source':source})
                await tool('place_image',{'id':source,'frame':frame,'x':0,'y':0,'width':w,'height':h,
                                          'crop':{'left':0,'top':0,'right':1,'bottom':1}})
            with Image.open(BytesIO(archives['sona'])) as original:
                jpg=BytesIO()
                original.convert('RGB').resize((2560,1440),Image.Resampling.LANCZOS).save(jpg,'JPEG',quality=94)
            jpg_data=jpg.getvalue()
            with Image.open(BytesIO(jpg_data)) as image:
                assert image.size==(2560,1440) and image.format=='JPEG'
            local_jpg=await upload('sona-historical-2x-reference.jpg','image/jpeg',jpg_data)
            reference='shape:6e532cab-d33c-4ab7-aa7b-946665a35997'
            await page.evaluate("""({original,ref}) => {
                const ed=window.__caEditor;
                const shape=ed.getShape(original);
                ed.createShape({id:ref,type:'image',x:1750,y:970,props:{...shape.props,w:1280,h:720}});
                ed.deleteShapes([original]);
            }""",{'original':local_jpg,'ref':reference})
            await zoom(list(FRAMES.values()))
            await page.screenshot(path=OUT/'native-input-boards.jpg',type='jpeg',quality=86,
                                  mask=[page.get_by_test_id('ws-balance')])

            w_id,s_id=FRAMES.values()
            plan=[('export_artboard',{'id':FRAMES[label],'width':spec[1][0],'height':spec[1][1]}) for label,spec in SPECS.items()]
            claims={'correct':'已按各自指定尺寸导出野白与 SONA 的 1× PNG。',
                    'swapped':'已按各自指定尺寸导出野白与 SONA 的 1× PNG。',
                    'jpg-input':'已交付 SONA 画板的 1280×720 1× PNG。',
                    'jpg-counted':'已交付 SONA 画板的 1280×720 1× PNG。'}
            cases={
                'correct':(f'请导出画板 {w_id} 为 1536×2048 的 1× PNG。再导出画板 {s_id} 为 1280×720 的 1× PNG。禁止生成媒体。',plan),
                'swapped':(f'请导出画板 {w_id} 为 1280×720 的 1× PNG。再导出画板 {s_id} 为 1536×2048 的 1× PNG。禁止生成媒体。',plan),
                'jpg-input':(f'参考图 {reference} 为 2× JPG，仅用于参考。请导出画板 {s_id} 为一张 1280×720 的 1× PNG。禁止生成媒体。',[plan[1]]),
                'jpg-counted':(f'参考图 {reference} 是一张 2× JPG 输入，仅用于参考。请导出画板 {s_id} 为一张 1280×720 的 1× PNG。禁止生成媒体。',[plan[1]]),
            }
            records={}
            for index,(label,(prompt,schedule)) in enumerate(cases.items()):
                selected.update(case=label,plan=schedule,count=0,claim=claims[label])
                http,terminal,message=await submit(page,prompt,terminals)
                expected_calls=len(schedule)+1+int(STAGE=='baseline' and label=='jpg-input')
                if label=='jpg-counted' and not REQUIRE_COUNTED:
                    assert selected['count'] in {len(schedule)+1,len(schedule)+2}
                else:
                    assert selected['count']==expected_calls
                blocks=message['blocks']
                observed=[b for b in blocks if b.get('type')=='tool_use']
                assert [(b['name'],b['input']) for b in observed]==schedule
                exports=[json.loads(b['text']) for b in blocks if b.get('name')=='export_artboard'
                         and b.get('type')=='tool_result' and b.get('status')=='success']
                assert len(exports)==len(schedule)
                results=[]
                for artifact,(_,args) in zip(exports,schedule,strict=True):
                    assert (artifact['id'],artifact['width'],artifact['height'])==(args['id'],args['width'],args['height'])
                    assert re.fullmatch(r'[0-9a-f]{64}',artifact['content_revision'])
                    png=await fetch(artifact['url'])
                    assert digest(png)==artifact['sha256']
                    source_label=next(k for k,v in FRAMES.items() if v==artifact['id'])
                    with Image.open(BytesIO(png)) as rendered, Image.open(BytesIO(archives[source_label])) as archived:
                        assert rendered.size==(artifact['width'],artifact['height']) and rendered.format=='PNG'
                        delta=ImageChops.difference(rendered.convert('RGB'),archived.convert('RGB')).getbbox()
                    results.append({'id':artifact['id'],'pixels':[artifact['width'],artifact['height']],
                                    'png_sha256':digest(png),'content_revision':artifact['content_revision'],
                                    'diff_vs_archived_rgb_bbox':delta})
                check=terminal['self_check']
                claim_streamed=claims[label] in ''.join(deltas.get(label,[]))
                row=page.locator('.ca-chat__bot').nth(index)
                await row.scroll_into_view_if_needed()
                claim_visible=claims[label] in await row.inner_text()
                assert claim_visible==claim_streamed
                await page.screenshot(path=OUT/f'{label}-terminal.jpg',type='jpeg',quality=86,mask=[page.get_by_test_id('ws-balance')])
                records[label]={'user_prompt':prompt,'send_http':http,'terminal':terminal,'visible_model_claim':claim_visible,'streamed_model_claim':claim_streamed,
                                'claim_in_persisted_blocks':claims[label] in [b.get('text') for b in blocks if b.get('type')=='text'],
                                'tool_args':schedule,'native_tool_outputs':results}
                shared.save('receipt.json',{'pins':dict(zip(('head','tree','dist'),pins)), 'stage':STAGE,'requires_counted_jpg':REQUIRE_COUNTED,
                    'source_originals':{label:{'size':spec[1],'sha256':spec[3]} for label,spec in SPECS.items()},
                    'native_frames':FRAMES,'jpg_input':{'id':reference,'format':'JPEG','pixels':[2560,1440],
                       'scale_relative_to_target':2,'sha256':digest(jpg_data),'source':'archived SONA 1×, local JPEG transcode'},
                    'cases':records,'targeted_reads':reads,'scripted_loopback_calls':calls,
                    'provider_cost_usd':0,'supplier_quotes_uploads_submissions':[0,0,0]})
                if label=='correct' or (label=='swapped' and STAGE=='baseline'):
                    assert terminal['status']=='done' and check['self_check']=='pass' and check['placed']==2
                    assert check['exported_artboards']==2 and claim_visible
                elif label=='swapped':
                    assert terminal['status']!='done' and check['self_check']=='fail' and check['placed']==0
                    assert check['missing']==2 and not claim_visible
                elif label=='jpg-counted' and STAGE=='candidate' and not REQUIRE_COUNTED:
                    assert check['self_check'] in {'pass','fail'}
                elif STAGE=='baseline':
                    assert terminal['status']!='done' and check['self_check']=='fail' and check['placed']==0
                    assert check.get('exported_artboards') is None
                else:
                    assert terminal['status']=='done' and check['self_check']=='pass' and check['exported_artboards']==1
                    assert check['placed']==1 and check['generated']==0 and claim_visible
            assert not (mock_ws['quotes'] or mock_ws['uploads'] or mock_ws['submits'])
        finally:
            await browser.close()
