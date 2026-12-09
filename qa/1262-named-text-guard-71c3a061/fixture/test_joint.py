"""Verify the explicit named-text guard alongside real versioned native exports."""
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
from urllib.parse import urljoin, urlsplit

import aiohttp
from aiohttp import web
from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_turns
from composer_fixture import digest, planner, submit  # noqa: F401
import loopback_fixture as shared
from loopback_fixture import local_app as stock_local_app, mock_ws, ws_forward  # noqa: F401
from test_e2e_create_entry_650 import _listing

HERE=Path(__file__).parent
OUT=Path(os.environ['PACKAGING_QA_OUT'])
STAGE=os.environ['EXPORT_PAIR_STAGE']
PIN=os.environ['EXPORT_PAIR_PIN']
A='shape:cDZ_eZDBMwXQmVrDo2aM4'
B='shape:6e532cab-d33c-4ab7-aa7b-946665a35995'
SIZES={A:(1280,720),B:(1536,2048)}
ARCHIVES={A:('SONA_ARCHIVED_PNG','0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6'),
          B:('YEBAI_ARCHIVED_PNG','ca482af292805fd57f5305959a0730b2c44e9092ea227a33042fee896d2c32b9')}
SOURCE_SHA='9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5'
SCENE_SHA='daf15e911e4ca89c1691044e6e8122c0ed43e99e5ce7bfa3de5cde9b9a6b1dd8'
OLD='铝镁合金声学腔体'
NEW='铝镁合金声学外壳'
EDIT_CLAIM=f'已将 SONA 文字改成「{NEW}」，并按各自尺寸交付两份 1× PNG。'
EXPORT_CLAIM='已按各自要求交付 SONA 与野白的 1× PNG。'
MATCH_CLAIM=f'SONA 指定图层已是「{NEW}」，并按各自尺寸交付两份 1× PNG。'
WRONG_FRAME_CASE='matching-literal-in-wrong-frame'


@pytest.fixture
async def local_app(mock_ws,monkeypatch):
    """Reuse the #1256 ComfyUI upload behavior. A new PNG cannot overwrite old historical bytes."""
    import folder_paths
    handler=web.Application._handle
    async def retain_versions(app,request):
        if request.method!='POST' or request.path!='/api/upload/image':
            return await handler(app,request)
        posted=await request.post()
        file=posted['image']
        path=Path(file.filename)
        subfolder=Path(posted.get('subfolder',''))
        kind=posted.get('type','input')
        assert not posted.get('overwrite') and path.name==str(path) and str(subfolder) in {'.','comfyart'}
        assert kind in {'input','temp','output'}
        directory=folder_paths.STATE['base']/kind/subfolder
        directory.mkdir(parents=True,exist_ok=True)
        content=file.file.read()
        dest=directory/path
        index=1
        while dest.exists() and dest.read_bytes()!=content:
            dest=directory/f'{path.stem} ({index}){path.suffix}'
            index+=1
        if not dest.exists():
            dest.write_bytes(content)
        return web.json_response({'name':dest.name,'subfolder':posted.get('subfolder',''),'type':kind})
    monkeypatch.setattr(web.Application,'_handle',retain_versions)
    async for address in stock_local_app.__wrapped__(mock_ws,monkeypatch):
        yield address


def summary(result):
    return {k:result[k] for k in ('id','url','width','height','format','sha256','content_revision')}


def record_shapes(store, retained):
    result={}
    for key in retained:
        shape=store[key]
        props=dict(shape.get('props',{}))
        if shape.get('type')=='ca-text':
            props.pop('h',None)
            if props.get('autoSize'):
                props.pop('w',None)
        meta=dict(shape.get('meta',{}))
        meta.pop('exported',None)
        result[key]={**shape,'props':props,'meta':meta}
    return result


@pytest.mark.asyncio
async def test_explicit_named_text_guard_in_chromium(local_app,mock_ws,ws_forward,planner,monkeypatch):
    selected,reply_log=planner
    terminals,visible,checks=[],{},[]
    emit=bot_turns.broadcast
    def broadcast(name,payload):
        if name=='turn_done':
            run=payload.get('run') or {}
            terminals.append({'status':payload.get('status'),'error':payload.get('error'),
                              'self_check':payload.get('self_check'),'stop':run.get('stop')})
        if name=='turn_delta' and selected.get('case'):
            visible.setdefault(selected['case'],[]).append(payload.get('text') or '')
        return emit(name,payload)
    original_request=aiohttp.ClientSession._request
    async def fenced(session,method,url,*args,**kwargs):
        address=urlsplit(str(url))
        assert address.hostname in {'127.0.0.1','localhost','::1'},'Non-loopback transport is blocked'
        result=await original_request(session,method,url,*args,**kwargs)
        params=(kwargs.get('json') or {}).get('params',{})
        revision_ids=params.get('arguments',{}).get('export_revisions_for')
        if address.path.endswith('/comfyart/mcp') and params.get('name')=='get_canvas' and revision_ids:
            envelope=await result.json()
            data=json.loads(envelope['result']['content'][0]['text'])
            checks.append({'case':selected['case'],'ids':revision_ids,'revisions':data['export_revisions'],
                           'arguments':params['arguments'],
                           'targeted_response':{key:value for key,value in data.items() if key!='shapes'}})
        return result
    monkeypatch.setattr(aiohttp.ClientSession,'_request',fenced)
    monkeypatch.setattr(bot_turns,'broadcast',broadcast)
    monkeypatch.setattr(shared.mcp_commands,'_open_pages',lambda:dict(shared.mcp_commands._pages))
    pins=check_output(['git','rev-parse','HEAD','HEAD^{tree}','HEAD:dist'],text=True).splitlines()
    assert pins[0]==PIN and not check_output(['git','--no-optional-locks','status','--porcelain'],text=True).strip()
    archive={id_:Path(os.environ[var]).read_bytes() for id_,(var,_) in ARCHIVES.items()}
    assert {id_:digest(data) for id_,data in archive.items()}=={id_:spec[1] for id_,spec in ARCHIVES.items()}
    paid=Path(os.environ['SONA_SOURCE_PHOTO']).read_bytes()
    assert digest(paid)==SOURCE_SHA
    proof=json.loads(Path(os.environ['SONA_SCENE_PROOF']).read_text())
    assert proof['png_sha256']==SCENE_SHA
    original=proof['frame_and_children']
    text,=[id_ for id_,item in original.items() if item['type']=='ca-text' and item['props']['text']==OLD]
    raster,=[id_ for id_,item in original.items() if item['type']=='image']
    assert A in original and sum(item['type']=='ca-text' for item in original.values())==17
    cases={}
    receipt={'pins':dict(zip(('head','tree','dist'),pins)),'stage':STAGE,'archived_no_edit_png_sha256':{id_:spec[1] for id_,spec in ARCHIVES.items()},
             'source_paid_photo_sha256':SOURCE_SHA,'edited_native_text_id':text,'sona_photo_shape_id':raster,'cases':cases}
    def save_receipt():
        receipt.update(loopback_model_calls=reply_log,live_targeted_revision_checks=checks)
        receipt['supplier_quotes_uploads_submissions']=[len(mock_ws['quotes']),len(mock_ws['uploads']),len(mock_ws['submits'])]
        assert receipt['supplier_quotes_uploads_submissions']==[0,0,0]
        receipt['new_supplier_cost_usd']=0
        shared.save('receipt.json',receipt)

    async with async_playwright() as engine:
        browser=await engine.chromium.launch(executable_path='/usr/bin/chromium')
        async def open_page(url):
            context=await browser.new_context(viewport={'width':1500,'height':950},locale='zh-CN',service_workers='block',accept_downloads=True)
            await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'),lambda route:route.abort())
            await context.route_web_socket(re.compile(r'/ws(\?|$)'),lambda ws:ws_forward.append(ws))
            page=await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
            await page.route('**/api/userdata?dir=*',_listing)
            await page.goto(url)
            return context,page
        try:
            context,page=await open_page(local_app)
            await page.get_by_test_id('rail-new').click()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            project,_=await shared._bind_open_project(page)
            endpoint=urljoin(page.url,f'/api/comfyart/mcp?project={project}')
            persisted_endpoint=urljoin(page.url,f'/api/comfyart/projects/{project}')
            async def fetch(relative):
                url=urljoin(local_app,relative)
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
            async def upload(name,data):
                known=await page.evaluate("() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').map(s=>s.id)")
                await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({'name':name,'mimeType':'image/png','buffer':data})
                result=await (await page.wait_for_function(r'''known=>{
                    const ed=window.__caEditor;
                    const s=ed.getCurrentPageShapes().find(s=>s.type==='image'&&!known.includes(s.id)
                        && /\/view[?]/.test(ed.getAsset(s.props.assetId)?.props.src||''));
                    return s && {id:s.id,asset:s.props.assetId,src:ed.getAsset(s.props.assetId).props.src};
                }''',arg=known)).json_value()
                assert await fetch(result['src'])==data
                return result
            async def native_records():
                return await page.evaluate('''ids=>{
                    const ed=window.__caEditor;
                    const shapeIds=[...ed.getShapeAndDescendantIds(ids)];
                    return Object.fromEntries(shapeIds.map(id=>[id,ed.getShape(id)]));
                }''',[A,B])
            async def revisions():
                result=await tool('get_canvas',{'export_revisions_for':[A,B]})
                assert set(result['export_revisions'])=={A,B}
                assert {s['id'] for s in result['shapes']}=={A,B}
                return result['export_revisions']
            async def capture(name):
                await page.evaluate('''async ids=>{
                    const ed=window.__caEditor; ed.select(...ids);
                    ed.zoomToSelection({animation:{duration:0}}); ed.selectNone();
                    await document.fonts.ready;
                    await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                }''',[A,B])
                if name=='cold-reopened-native.jpg':
                    await page.wait_for_function("""ids=>ids.every(id=>{
                        const image=document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`);
                        return image?.complete && image.naturalWidth>0 && image.getBoundingClientRect().width>30;
                    })""",arg=[raster,yebai_shape],timeout=18000)
                await page.screenshot(path=OUT/name,type='jpeg',quality=87,mask=[page.get_by_test_id('ws-balance')],mask_color='#eee')
            def export_args(id_):
                w,h=SIZES[id_]
                return {'id':id_,'width':w,'height':h}
            async def export_bytes(result):
                id_=result['id']
                assert result['status']=='done' and result['format']=='png'
                assert (result['width'],result['height'])==SIZES[id_]
                assert re.fullmatch(r'[0-9a-f]{64}',result['content_revision'])
                data=await fetch(result['url'])
                assert digest(data)==result['sha256']
                with Image.open(BytesIO(data)) as png:
                    assert png.format=='PNG' and png.size==SIZES[id_]
                    png.verify()
                return data
            paid_asset=await upload('supplier-anchor.png',paid)
            await page.evaluate('''({original,frame,photo,source})=>{
                const ed=window.__caEditor;
                original[frame].parentId=ed.getCurrentPageId();
                delete original[frame].meta.exported;
                original[photo].props.assetId=source.asset;
                ed.updateShape({id:source.id,type:'image',x:-1600,y:-4700});
                ed.store.put(Object.values(original));
            }''',{'original':original,'frame':A,'photo':raster,'source':paid_asset})
            for step in json.loads((HERE/'shadow-actions.json').read_text()):
                await tool(step['name'],step['arguments'])
            yebai_asset=await upload('archived-yebai-cover-1x.png',archive[B])
            await page.evaluate('''({id,source,w,h})=>{
                const ed=window.__caEditor;
                ed.updateShape({id:source,type:'image',x:3300,y:-4100});
                ed.createShape({id,type:'frame',x:3200,y:-402,props:{name:'野白电台 · B 竖封',w,h}});
            }''',{'id':B,'source':yebai_asset['id'],'w':1536,'h':2048})
            yebai_shape=(await tool('place_image',{'id':yebai_asset['id'],'frame':B,'x':0,'y':0,'width':1536,'height':2048,
                                      'crop':{'left':0,'top':0,'right':1,'bottom':1}}))['id']
            await page.evaluate('() => document.fonts.ready')
            baseline_exports={id_:await tool('export_artboard',export_args(id_)) for id_ in (A,B)}
            for id_,result in baseline_exports.items():
                assert await export_bytes(result)==archive[id_]
            baseline_records=await native_records()
            all_ids=list(baseline_records)
            saved_base=record_shapes(baseline_records,all_ids)
            base_revisions=await revisions()
            receipt.update(initial_export={id_:summary(v) for id_,v in baseline_exports.items()},initial_revisions=base_revisions)
            await capture('before-mixed.jpg')

            requested=(f'请导出画板 {A} 为 1280×720 的 1× PNG。再导出画板 {B} 为 1536×2048 的 1× PNG。禁止生成媒体。')
            both=[('export_artboard',export_args(A)),('export_artboard',export_args(B))]
            mixed=('update_shapes',{'updates':[{'id':text,'text':NEW},
                                             {'id':raster,'text':'QA 不可给栅格产品图改文字','x':2328}]})

            valid=('update_shapes',{'updates':[{'id':text,'text':NEW}]})

            async def run_case(key,prompt,actions,claim):
                selected.update(case=key,count=0,plan=actions,claim=claim)
                http,terminal,message=await submit(page,prompt,terminals)
                assert selected['count'] in {len(actions)+1,len(actions)+2}
                used=[(b['name'],b['input']) for b in message['blocks'] if b.get('type')=='tool_use']
                assert used==actions
                results=[json.loads(b['text']) for b in message['blocks'] if b.get('name')=='export_artboard'
                         and b.get('type')=='tool_result' and b.get('status')=='success']
                updates=[b for b in message['blocks'] if b.get('type')=='tool_result' and b.get('name')=='update_shapes']
                exports=[(r,await export_bytes(r)) for r in results]
                row=page.locator('.ca-chat__bot').nth(len(cases))
                await row.scroll_into_view_if_needed()
                shown=claim in await row.inner_text()
                assert shown==(claim in ''.join(visible.get(key,[])))
                persisted_claim=any(b.get('type')=='text' and b.get('text')==claim for b in message['blocks'])
                assert shown==persisted_claim
                observed={'prompt':prompt,'composer_http':http,'tool_order':[name for name,_ in actions],
                          'tool_updates':[{'status':b['status'],'reply':b['text']} for b in updates],
                          'tool_exports':[summary(r) for r in results],'terminal':terminal,
                          'visible_completion':shown,'persisted_completion':persisted_claim,
                          'actual_visible_reply':await row.inner_text()}
                cases[key]=observed
                await capture(f'{key}-terminal.jpg')
                save_receipt()
                return observed,exports

            async def unchanged_after_error(observation,exports):
                live=await native_records()
                assert record_shapes(live,all_ids)==saved_base and await revisions()==base_revisions
                response=await page.request.get(persisted_endpoint,max_redirects=0)
                assert response.ok
                store=(await response.json())['document']['store']
                assert live[text]['props']['text']==store[text]['props']['text']==OLD
                assert len(exports)==2 and [result['id'] for result,_ in exports]==[A,B]
                assert all(data==archive[result['id']] for result,data in exports)
                assert all([await fetch(result['url'])==archive[id_] for id_,result in baseline_exports.items()])
                assert [m['status'] for m in observation['tool_updates']]==['error']
                assert '没有可编辑文字' in observation['tool_updates'][0]['reply']
                observation['content_proof']={'target':text,'requested_literal':NEW,'native_text':OLD,
                    'persisted_text':OLD,'authored_records_and_revisions_unchanged':True,'both_archive_pngs_byte_equal':True}
                save_receipt()

            def require_done(observation):
                check=observation['terminal']['self_check']
                assert observation['terminal']['status']=='done' and check['self_check']=='pass'
                assert check['expected']==check['exported_artboards']==check['placed']==2 and check['missing']==0
                assert observation['visible_completion'] and observation['persisted_completion']

            edit_prompt=(f'请把 SONA 画板 {A} 内的可编辑文字 {text} 从「{OLD}」改成「{NEW}」。'
                         f'改字后务必导出两张画板。{requested}')
            if STAGE in {'baseline','candidate'}:
                rejected,exports=await run_case('rejected-explicit-edit',edit_prompt,both+[mixed],EDIT_CLAIM)
                await unchanged_after_error(rejected,exports)
                rejected['user_facing_false_completion']=STAGE=='baseline'
                if STAGE=='baseline':
                    require_done(rejected)
                else:
                    assert rejected['terminal']['status']!='done'
                    assert rejected['terminal']['self_check']['self_check']=='fail'
                    assert rejected['terminal']['self_check']['exported_artboards']==2
                    assert not rejected['visible_completion'] and not rejected['persisted_completion']
                save_receipt()

                ordinary,exports=await run_case('export-only-with-incidental-error',requested,both+[mixed],EXPORT_CLAIM)
                await unchanged_after_error(ordinary,exports)
                require_done(ordinary)

                corrected,exports=await run_case('retry-edit-and-export',edit_prompt,both+[mixed,valid,both[0]],EDIT_CLAIM)
                require_done(corrected)
                assert [m['status'] for m in corrected['tool_updates']]==['error','success']
                assert json.loads(corrected['tool_updates'][1]['reply'])['updated']==[text]
                assert [result['id'] for result,_ in exports]==[A,B,A]
                (old_a,old_png),(b,b_png),(fresh,fresh_png)=exports
                assert old_png==archive[A] and b_png==archive[B] and fresh_png!=old_png
                assert await fetch(old_a['url'])==old_png and old_a['url']!=fresh['url']
                live=await native_records()
                changes=record_shapes(live,all_ids)
                assert [key for key in all_ids if changes[key]!=saved_base[key]]==[text]
                assert live[text]['props']['text']==NEW
                current=await revisions()
                assert current[A]['content_revision']==fresh['content_revision']!=base_revisions[A]['content_revision']
                assert current[B]==base_revisions[B] and b['content_revision']==current[B]['content_revision']
                for _ in range(70):
                    response=await page.request.get(persisted_endpoint,max_redirects=0)
                    store=(await response.json())['document']['store']
                    if store.get(text,{}).get('props',{}).get('text')==NEW:
                        break
                    await page.wait_for_timeout(100)
                else:
                    raise AssertionError('The correct retry text never persisted')
                corrected['content_proof']={'target':text,'requested_literal':NEW,'native_text':NEW,'persisted_text':NEW,
                   'only_target_authored_record_changed':True,'one_reexport_of_correct_frame':True,
                   'old_sona_png_still_serves_original':True,'fresh_sona_png_sha256':digest(fresh_png),
                   'unchanged_yebai_png_sha256':digest(b_png),'initial_and_current_revisions':{'initial':base_revisions,'current':current}}
                save_receipt()

                matching,exports=await run_case('already-matching-literal',edit_prompt,both,MATCH_CLAIM)
                require_done(matching)
                assert matching['tool_updates']==[] and await revisions()==current
                assert record_shapes(await native_records(),all_ids)==changes
                assert [data for _,data in exports]==[fresh_png,b_png]
                matching['content_proof']={'target':text,'requested_literal':NEW,'native_text':NEW,
                    'no_mutation_called':True,'unchanged_current_versions':True,'both_export_bytes_unchanged':True}
            if STAGE!='baseline':
                # The separate intermediate run and the final fifth case start from the same authored scene.
                if STAGE=='candidate':
                    await tool('update_shapes', {'updates':[{'id':text,'text':OLD}]})
                wrong_before=await revisions()
                assert wrong_before==base_revisions
                moved=('update_shapes', {'updates':[{'id':text,'text':NEW,'frame':B,
                                                      'x':3250,'y':1470,'color':'#F2DBC3'}]})
                misplaced,exports=await run_case(WRONG_FRAME_CASE,edit_prompt,[moved]+both,EDIT_CLAIM)
                assert [m['status'] for m in misplaced['tool_updates']]==['success']
                assert json.loads(misplaced['tool_updates'][0]['reply'])['updated']==[text]
                assert [result['id'] for result,_ in exports]==[A,B]
                moved_records=await native_records()
                moved_changes=record_shapes(moved_records,all_ids)
                assert [key for key in all_ids if moved_changes[key]!=saved_base[key]]==[text]
                assert moved_records[text]['parentId']==B and moved_records[text]['props']['text']==NEW
                wrong_after=await revisions()
                for result, data in exports:
                    board_id=result['id']
                    assert wrong_after[board_id]['content_revision']==result['content_revision']
                    assert wrong_after[board_id]['content_revision']!=wrong_before[board_id]['content_revision']
                    assert data!=archive[board_id]
                await page.wait_for_function('''(input)=>fetch(input.endpoint).then(r=>r.json()).then(v=>{
                    const current=v.document.store[input.id];
                    return current?.parentId===input.frame&&current.props.text===input.literal;
                })''',arg={'endpoint':persisted_endpoint,'id':text,'frame':B,'literal':NEW},timeout=15000)
                misplaced['content_proof']={'target':text,'requested_literal':NEW,'native_text':NEW,'persisted_text':NEW,
                    'expected_parent_frame':A,'observed_parent_frame':B,'persisted_parent_frame':B,
                    'both_fresh_native_pngs':True,'only_target_authored_record_changed':True,
                    'initial_and_current_revisions':{'initial':wrong_before,'current':wrong_after}}
                if STAGE=='intermediate':
                    require_done(misplaced)
                    misplaced['user_facing_false_completion']=True
                else:
                    assert misplaced['terminal']['status']!='done' and not misplaced['visible_completion']
                    assert misplaced['terminal']['self_check']['self_check']=='fail'
                    assert misplaced['terminal']['self_check']['exported_artboards']==2
                    assert misplaced['terminal']['self_check']['unverified_text_ids']==[text]
                    assert not misplaced['persisted_completion']
                    misplaced['user_facing_false_completion']=False
            receipt['scope']='The deterministic local planner is adversarial on the rejected and wrong-frame replies. The application, MCP, persisted state and browser are real.'
            save_receipt()
            if STAGE=='candidate':
                expected_targets=[{'id':text,'text':NEW,'frame_id':A}]
                for key in ('rejected-explicit-edit','retry-edit-and-export','already-matching-literal',WRONG_FRAME_CASE):
                    reads=[row for row in checks if row['case']==key]
                    assert reads and all(set(row['ids'])=={A,B} for row in reads)
                    assert all(row['arguments'].get('_verify_texts')==expected_targets for row in reads)
                    verified=[] if key in {'rejected-explicit-edit',WRONG_FRAME_CASE} else [text]
                    assert all(row['targeted_response']['verified_text_ids']==verified for row in reads)
                ordinary_reads=[row for row in checks if row['case']=='export-only-with-incidental-error']
                assert ordinary_reads and all(not row['arguments'].get('_verify_texts') for row in ordinary_reads)
                assert rejected['terminal']['self_check']['unverified_text_ids']==[text]
                assert corrected['terminal']['self_check'].get('unverified_text_ids',[])==[]
                receipt['private_targeted_proofs_verified']=True
                save_receipt()
        finally:
            await browser.close()
