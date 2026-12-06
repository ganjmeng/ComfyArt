"""Real protected MCP/Chromium image submission receipts, with loopback providers only."""
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import aiohttp
import pytest
from playwright.async_api import async_playwright
from server import PromptServer

from ComfyArt.api import bot_turns, chat_store, mcp_commands, paid_guard
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.mcp_image_run import McpImageRun
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from conftest import write_settings
from test_e2e_skill_canvas_707 import _boot, _png, app_url
from test_wavespeed import T2I, ws

FIXTURES = Path(__file__).resolve().parent
OUT = Path(os.environ.get("POSTER_ARTIFACTS", FIXTURES)).resolve()
OUT.mkdir(parents=True, exist_ok=True)


@pytest.fixture
async def mock_ws(ws):
    ws['prices'][T2I] = .04
    ws['cdn'] = _png(1024,1024,(26,52,100),'SYNTHETIC ACP IMAGE')
    yield ws


def current_pins():
    head,tree,dist=subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}','HEAD:dist'], text=True).splitlines()
    return {'head':head,'tree':tree,'dist':dist}


async def mcp_image(origin, chat_id, token, args, request_id='image'):
    payload={'jsonrpc':'2.0','id':request_id,'method':'tools/call',
             'params':{'name':'generate_image','arguments':args}}
    async with aiohttp.ClientSession() as session:
        async with session.post(f'{origin}/comfyart/mcp?bot_chat={chat_id}',json=payload,
                                headers={bot_turns.MCP_TURN_HEADER:token}) as response:
            assert response.status==200
            result=(await response.json())['result']
    assert not result['isError'],result
    return json.loads(result['content'][0]['text'])


@pytest.mark.parametrize('mode',['same-price','price-increased','stop-during-reprice','missing-browser-receipt'])
async def test_protected_image_receipt_in_built_browser(app_url,mock_ws,monkeypatch,mode):
    write_settings(**{'enable-mcp':True,'enable-bot':True})
    origin=app_url.removesuffix('/comfyart/')
    scope=urlsplit(origin).netloc
    data={**current_pins(),'mode':mode,'cost_usd':0,'managed_start':'deterministic in-process fixture'}
    receipts,requests,sockets,cards,events=[],[],[],[],[]
    browser_submit_entered=asyncio.Event()
    refresh_started=asyncio.Event()
    allow_refresh=asyncio.Event()
    browser_receipt_seen=asyncio.Event()
    browser_receipt_forwarded=asyncio.Event()
    original_http=aiohttp.ClientSession._request

    async def held_refresh(session,method,url,*args,**kwargs):
        address=urlsplit(str(url))
        if mode=='stop-during-reprice' and browser_submit_entered.is_set() and address.path=='/api/v3/model/price':
            events.append('fresh-price-request-held')
            refresh_started.set()
            await allow_refresh.wait()
        return await original_http(session,method,url,*args,**kwargs)

    monkeypatch.setattr(aiohttp.ClientSession,'_request',held_refresh)
    if mode=='missing-browser-receipt':
        original_submit=canvas.submit_command

        async def shorter(action,args,project,timeout,**kwargs):
            return await original_submit(action,args,project,timeout=3.5 if action=='generate_image' else timeout,**kwargs)

        monkeypatch.setattr(canvas,'submit_command',shorter)

    chat_id=None
    raw_dropped_receipts=[]
    async with async_playwright() as playwright:
        browser=await playwright.chromium.launch()
        context=await browser.new_context(viewport={'width':1280,'height':820})
        await context.route_web_socket(re.compile(r'/ws(\?|$)'),lambda sock:sockets.append(sock))
        page=await context.new_page()

        async def browser_route(route):
            url=urlsplit(route.request.url)
            if url.netloc != scope:
                return await route.abort()
            if url.path.endswith('/comfyart/wavespeed/run'):
                body=route.request.post_data_json
                if mode=='price-increased':
                    mock_ws['prices'][T2I]=.27
                browser_submit_entered.set()
                events.append('browser-submit-handler-entered')
                response=await route.fetch()
                payload=await response.json()
                requests.append({'command':body.get('image_command_id'),'holder':body.get('image_holder_id'),
                                 'model':body['inputs']['model'],'browser_supplied_cap':'approved_image_max_usd' in body['inputs'],
                                 'status':response.status,'prompt_id':payload.get('prompt_id'),'error':payload.get('error')})
                events.append('browser-provider-http-reply')
                return await route.fulfill(response=response)
            if url.path.endswith('/comfyart/mcp_command_result'):
                body=route.request.post_data_json
                if (mode=='missing-browser-receipt' and requests
                        and body['command_id']==requests[0]['command']):
                    raw_dropped_receipts.append(body)
                    browser_receipt_seen.set()
                    events.append('actual-browser-success-receipt-dropped')
                    return await route.abort()
                response=await route.fetch()
                receipts.append({'sent':body,'returned':await response.json(),'status':response.status})
                browser_receipt_forwarded.set()
                return await route.fulfill(response=response)
            return await route.continue_()

        await page.route('**/*',browser_route)
        adapter=None
        reply=None
        try:
            await _boot(page,app_url)
            assert sockets
            project_id=await page.evaluate("() => new URL(location.href).searchParams.get('project')")
            for _ in range(75):
                opened=[(tab,project) for tab,project in mcp_commands._pages.items() if project==project_id]
                if opened:
                    break
                await asyncio.sleep(.06)
            assert opened
            client_id,project=opened[-1]
            monkeypatch.setitem(PromptServer.instance.sockets,client_id,object())

            def send(event,payload,sid=None):
                if event==mcp_commands.COMMAND_EVENT:
                    assert sid==client_id
                    events.append({'relay_action':payload.get('action'),'command':payload['id']})
                    sockets[-1].send(json.dumps({'type':event,'data':payload}))

            monkeypatch.setattr(PromptServer.instance,'send_sync',send)
            chat=chat_store.create_chat(user='default',project=project,provider='hermes')
            handle,store=TurnHandle(),SqliteRunStore()
            chat_id=chat['id']
            brief='Draw a navy square on a plain background'
            turn=TurnRequest(chat_id=chat_id,user_text=brief,lang='en',project_id=project)
            adapter=McpImageRun.open(turn,handle,store,'loopback-evidence-holder')
            token='local-synthetic-turn-token'
            monkeypatch.setitem(bot_turns.ACTIVE_TURNS,chat_id,SimpleNamespace(
                handle=handle,mcp_turn_token=token,mcp_image_run=adapter,blocks=[]))
            guard=paid_guard.begin_turn(chat_id,text=brief,provider_text=brief,lang='en')

            async def confirm(spec,*_args,**_kwargs):
                assert not mock_ws['submits']
                cards.append({'lines':spec['lines'],'before_submits':len(mock_ws['submits'])})
                spec['confirmation_id']='synthetic-user-start'
                return 'start'

            async def approved(_label):
                return None

            monkeypatch.setattr(adapter.provider,'_confirm_plan',confirm)
            monkeypatch.setattr(canvas,'maybe_ask_run_approval',approved)
            args={'prompt':brief,'ratio':'1:1','model':T2I}
            reply=asyncio.create_task(mcp_image(origin,chat_id,token,args))
            if mode=='stop-during-reprice':
                await asyncio.wait_for(refresh_started.wait(),10)
                assert len(mock_ws['submits'])==0
                stop=await page.request.post(f'{origin}/api/comfyart/bot/chats/{chat_id}/stop')
                data['stop_http']={'status':stop.status,'body':await stop.json(),'handle_stopped':handle.stop_requested}
                events.append('real-stop-http-returned')
                assert stop.status==200 and handle.stop_requested
                allow_refresh.set()
            if mode=='missing-browser-receipt':
                await asyncio.wait_for(browser_receipt_seen.wait(),10)
                assert len(mock_ws['submits'])==1
            outcome=await reply
            data['mcp_outcome']=outcome
            [request_info]=requests
            if mode != 'missing-browser-receipt':
                await asyncio.wait_for(browser_receipt_forwarded.wait(),5)
            [card]=cards
            [usage]=store.list_usage_events(run_id=adapter.run.run_id)
            data['managed_usage']=usage
            assert request_info['model']==T2I and request_info['command'] and not request_info['browser_supplied_cap']
            assert request_info['holder'].startswith('shape:') and len(card['lines'])==1
            if mode=='same-price':
                [receipt]=receipts
                assert request_info['status']==200 and request_info['prompt_id']=='ws:task1'
                assert receipt['sent']['ok'] and receipt['returned']['ok']
                assert receipt['sent']['result']['task_id']==request_info['prompt_id']
                assert receipt['sent']['result']['ids']==outcome['ids']==[request_info['holder']]
                assert usage['amount_usd']==.04 and len(mock_ws['submits'])==1
                placed=await page.evaluate("async (ids) => window.__comfyartE2E.command('wait_generation', {ids,timeout_s:12})",outcome['ids'])
                assert placed['ok'] and placed['result']['results'][0]['placed'] is True,placed
                data['placed']=placed['result']
                await page.evaluate('() => { const ed=window.__caEditor; ed.selectNone(); ed.zoomToFit(); }')
                await page.wait_for_function('''() => [...document.querySelectorAll('.tl-shape[data-shape-type="image"] img')]
                    .some(img => img.complete && img.naturalWidth && img.getBoundingClientRect().width>100)''',timeout=8000)
                await page.evaluate('() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
            elif mode in {'price-increased','stop-during-reprice'}:
                [receipt]=receipts
                reason='approved_price_changed' if mode=='price-increased' else 'approved_image_cancelled'
                assert request_info['status']==409 and request_info['error']['kind']==reason,request_info
                assert receipt['sent']['ok'] and receipt['returned']['ok'],receipt
                browser_result=receipt['sent']['result']
                if mode=='stop-during-reprice':
                    assert browser_result['cancelled'] and browser_result['status']=='declined',browser_result
                    assert 'nothing was charged' in browser_result['note'] and 'possibly_billed' not in browser_result
                else:
                    assert browser_result['kind']==reason,browser_result
                assert outcome['kind']==reason and outcome.get('submitted') is False and outcome.get('charged') is False,outcome
                assert not outcome.get('possibly_billed') and usage['amount_usd']==0 and not mock_ws['submits']
                assert guard.done==[],guard.done
            else:
                [dropped]=raw_dropped_receipts
                assert dropped['ok'] and dropped['result']['task_id']==request_info['prompt_id']=='ws:task1'
                assert dropped['result']['ids']==[request_info['holder']]
                assert outcome['status']=='unknown' and outcome.get('possibly_billed') is True,outcome
                assert usage['status']=='unknown' and usage['amount_usd'] is None,usage
                before_retry_quotes=len(mock_ws['quotes'])
                repeated=await mcp_image(origin,chat_id,token,args,request_id='same-image-after-lost-receipt')
                assert len(mock_ws['submits'])==1 and len(cards)==1
                assert len(requests)==1 and len(mock_ws['quotes'])==before_retry_quotes
                data['same_call_replay']=repeated
                # Re-submit the authentic receipt after its owning command expired.
                late=await page.request.post(f'{origin}/api/comfyart/mcp_command_result',data=dropped)
                data['late_receipt']={'status':late.status,'body':await late.json()}
                assert not data['late_receipt']['body']['ok'] and 'expired' in data['late_receipt']['body']['reason']
                assert len(store.list_usage_events(run_id=adapter.run.run_id))==1
            await page.screenshot(path=str(OUT/f'managed-{mode}.png'))
            data['verified']=True
        finally:
            allow_refresh.set()
            if reply is not None and not reply.done():
                handle.stop_requested=True
                reply.cancel()
                await asyncio.gather(reply,return_exceptions=True)
            data.update({'offers':cards,'browser_http':requests,'browser_receipts':receipts,'dropped_receipts':raw_dropped_receipts,
                         'events':events,'supplier_quotes':mock_ws['quotes'],'supplier_submits':mock_ws['submits']})
            (OUT/f'managed-{mode}.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str)+'\n')
            print('MANAGED RECEIPT',mode,'verified',data.get('verified',False),'supplier_posts',len(mock_ws['submits']),flush=True)
            if adapter:
                adapter.close('done')
            if chat_id:
                paid_guard.end_turn(chat_id)
                bot_turns.ACTIVE_TURNS.pop(chat_id,None)
            await browser.close()
