"""Package-specific real HTTP replay of the existing paid Usage bridge."""
import asyncio
import json
from types import SimpleNamespace

from server import PromptServer

from ComfyArt.api import bot_turns, chat_store, mcp, mcp_commands, paid_guard, providers
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.mcp_image_run import McpImageRun
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from test_wavespeed import T2I, ws  # noqa: F401


async def test_linked_still_uses_the_reserved_event_through_submission_and_usage(bot_client, ws, monkeypatch):
    project, tab = 'usage-poster-project', 'usage-poster-tab'
    chat_id = chat_store.create_chat(user='default', project=project, provider='hermes')['id']
    brief = '请做一张竖版动态海报，先和我确认动效。'
    handle, store = TurnHandle(), SqliteRunStore()
    turn = TurnRequest(chat_id=chat_id, user_text=brief, lang='en', project_id=project)
    adapter = McpImageRun.open(turn, handle, store, 'linked-usage-message')
    adapter.run.current_skill = 'animated-poster'
    token = 'loopback-usage-test-authorization'
    monkeypatch.setattr(providers, 'ensure_run_store', lambda:store)
    monkeypatch.setattr(mcp, 'mcp_enabled', lambda:True)
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat_id, SimpleNamespace(
        handle=handle, mcp_turn_token=token, mcp_image_run=adapter, blocks=[]))
    monkeypatch.setitem(mcp_commands._pages, tab, project)
    monkeypatch.setitem(PromptServer.instance.sockets, tab, object())
    paid_guard.begin_turn(chat_id, text=brief, provider_text=brief, lang='en')
    mailbox=asyncio.Queue()
    confirmation=[]
    linked_prices={'generate_image':.04,'animate_image':.15}
    test_video='alibaba/wan-3.0/image-to-video'
    ws['prices'][T2I]=.04

    def send(event,payload,sid=None):
        if event==mcp_commands.COMMAND_EVENT:
            assert sid==tab
            mailbox.put_nowait(payload)

    async def confirm(spec,*_args,**_kwargs):
        confirmation.append(spec['lines'])
        spec['confirmation_id']='linked-usage-start'
        return 'start'

    async def require_no_second(*_args):
        raise AssertionError('the existing package must not show a second approval')

    async def package_price(model,_inputs):
        return linked_prices['generate_image' if model==T2I else 'animate_image'], 'quote', ''

    def package_route(tool,args,position=0):
        return (T2I if tool=='generate_image' else test_video, args)

    monkeypatch.setattr(PromptServer.instance,'send_sync',send)
    monkeypatch.setattr(adapter.provider,'_confirm_plan',confirm)
    monkeypatch.setattr(adapter.provider,'_quote_route',package_route)
    monkeypatch.setattr(adapter.provider,'_price_one',package_price)
    monkeypatch.setattr(canvas,'request_run_approval',require_no_second)
    still={'prompt':'Centered amber glass bottle with soft warm fog','skill':'animated-poster',
           'ratio':'3:4','count':1,'model':T2I}
    motion={'prompt':'Move the mist and return to the first frame','ratio':'3:4','duration':4,
            'loop':True,'generate_audio':False}

    async def tool(name,args,call_id):
        request={'jsonrpc':'2.0','id':call_id,'method':'tools/call','params':{'name':name,'arguments':args}}
        response=await bot_client.post(f'/comfyart/mcp?bot_chat={chat_id}',json=request,
                                       headers={bot_turns.MCP_TURN_HEADER:token})
        assert response.status==200, await response.text()
        result=(await response.json())['result']
        assert not result['isError'],result
        return json.loads(result['content'][0]['text'])

    pending=None
    try:
        initial=await tool('quote_plan',{'steps':[{'tool':'generate_image','arguments':still},
                    {'tool':'animate_image','source_step':1,'arguments':motion}]},'linked-plan')
        assert initial['start'] and len(confirmation)==1 and len(confirmation[0])==2
        assert not ws['submits']
        pending=asyncio.create_task(tool('generate_image',still,'linked-still-call'))
        command=await asyncio.wait_for(mailbox.get(),3)
        assert command['action']=='generate_image' and command['args']['model_choice']=={'hidden':True}
        [admitted]=store.list_usage_events(run_id=adapter.run.run_id)
        [key]=adapter.run.paid
        assert adapter.run.paid[key]['event_id']==admitted['id'] and admitted['status']=='pending'
        trusted=mcp_commands._image_submissions[command['id']]
        assert trusted.usage_admission==(adapter.run.run_id,admitted['id'])
        assert not any('usage' in key for key in command['args'])
        ws['prices'][T2I]=.03
        holder='shape:linked-usage-still'
        # The browser sends only ordinary generation input plus its assigned command and holder.
        browser={'inputs':{'feature':'text_to_image','model':T2I,'approved_model':T2I,
                           'prompt':still['prompt'],'ratio':'3:4','confirmed':True},
                 'image_command_id':command['id'],'image_holder_id':holder}
        run=await bot_client.post('/comfyart/wavespeed/run',json=browser)
        assert run.status==200,await run.text()
        task=(await run.json())['prompt_id']
        receipt=await bot_client.post('/comfyart/mcp_command_result',json={
                'command_id':command['id'],'client_id':tab,'project':project,'action':command['action'],
                'ok':True,'result':{'submitted':True,'ids':[holder],'task_id':task}})
        assert (await receipt.json())['ok']
        completed=await pending
        assert completed['ids']==[holder]
        assert (await tool('generate_image',still,'linked-still-replay'))['replayed']
        assert len(ws['submits'])==1 and len(confirmation)==1
        agent, provider=store.list_usage_events()
        assert agent['id']==admitted['id'] and agent['status']=='done' and agent['amount_usd']==.04
        assert provider['run_id']==task and provider['linked_admission_id']==agent['id'] and provider['amount_usd']==.03
        response=await bot_client.get('/comfyart/usage')
        display=await response.json()
        assert display['total']==1 and display['items'][0]['amount_usd']==.03
        print(json.dumps({'lane':'linked-still','exact_paid_key':key,'admission_id':admitted['id'],
                          'usage_admission':trusted.usage_admission,'holder':holder,'task':task,
                          'mock_provider_submits':len(ws['submits']),'raw':store.list_usage_events(),
                          'visible':display,'live_spend_usd':0},ensure_ascii=False))
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
            await asyncio.gather(pending,return_exceptions=True)
        adapter.close('done')
        paid_guard.end_turn(chat_id)
