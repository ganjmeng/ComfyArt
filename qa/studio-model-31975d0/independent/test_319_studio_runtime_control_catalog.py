"""Benign local Studio-model eligibility probes through real Send, Start and MCP relay."""
import asyncio
import json
from pathlib import Path

import pytest
from PIL import Image
from conftest import SENT, wait_bot_done, write_settings
from ComfyArt.api import bot_asks, mcp, mcp_commands, providers
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.providers import _REGISTRY
from test_agent_budget_391 import Rig, calls, reply
from test_mcp import _open, _rpc
from test_studio_model_911 import SUNBURST_EDIT, SUNBURST_T2I
from test_wavespeed import MODELS, ws  # noqa: F401


async def until(predicate):
    for _ in range(240):
        result=predicate()
        if result:
            return result
        await asyncio.sleep(0.01)
    assert False, 'expected local server event did not occur'


@pytest.mark.parametrize('case',['no-garment','different-picture'])
async def test_studio_run_can_quote_before_both_intake_cards(bot_client,monkeypatch,ws,fresh_user_dir,case):
    write_settings(**{'enable-mcp':True,'enable-bot':True,'bot-model-local-llm':'scripted-studio'})
    project='studio-check'
    await _open(bot_client,project,'mock-studio-page')
    db=SqliteRunStore()
    monkeypatch.setattr(providers,'ensure_run_store',lambda:db)
    garment='/api/view?filename=garment.png&type=input'
    other='/api/view?filename=other.png&type=input'
    folder=fresh_user_dir/'input'
    folder.mkdir(parents=True,exist_ok=True)
    for f,color in [('garment.png','navy'),('other.png','red')]:
        Image.new('RGB',(64,48),color).save(folder/f)
    actual_model=SUNBURST_EDIT if case=='different-picture' else SUNBURST_T2I
    cat=json.loads((Path('tests')/'fixtures'/'wavespeed_catalog_subset.json').read_text())
    if actual_model in cat and not any(m.get('model_id')==actual_model for m in MODELS):
        monkeypatch.setattr('test_wavespeed.MODELS',[*MODELS,cat[actual_model]])
    ws['prices'][actual_model]=0.04
    state={'steps':0}
    args={'prompt':'Simple studio lookbook sample','ratio':'3:4','count':1}
    if case=='different-picture':
        args.update(refs=[other],ref_modes=['content'])
    def script(messages,index):
        state['steps']+=1
        if index==0:
            return calls(('quote_plan',{'steps':[{'tool':'generate_image','text':'Studio still','arguments':args}]}))
        if index==1:
            return calls(('generate_image',args))
        return reply('Finished the local fixture.')
    rig=Rig(monkeypatch,script,store=db,prices={'generate_image':0.04})
    monkeypatch.setitem(_REGISTRY,'local-llm',rig.p)
    quote_route=[]
    async def price(model,inputs):
        quote_route.append((model,inputs.get('images')))
        return 0.04,'quote','local-fixture'
    monkeypatch.setattr(rig.p,'_price_one',price)
    async def relay(_session,_endpoint,name,arguments):
        if name=='get_canvas':
            return '{"shapes":[]}',[]
        reply=await bot_client.post(f'/comfyart/mcp?bot_chat={chat}',json=_rpc(
            'tools/call',{'name':name,'arguments':arguments}),headers={mcp.INTERNAL_HEADER:mcp.INTERNAL_TOKEN})
        result=(await reply.json())['result']
        return ('[tool error] ' if result['isError'] else '')+result['content'][0]['text'],[]
    monkeypatch.setattr(rig.p,'_mcp_call_tool',relay)
    opened=await bot_client.post('/comfyart/bot/chats',json={'project':project,'provider':'local-llm'})
    chat=(await opened.json())['chat']['id']
    payload={'text':'Create a studio apparel lookbook still.','lang':'en','skill':'studio-model',
             'refs':([] if case=='no-garment' else [{'id':'loose:0','src':garment,'kind':'image'}])}
    sent=await bot_client.post(f'/comfyart/bot/chats/{chat}/send',json=payload)
    assert sent.status==200,await sent.text()
    def pending():
        return [ask for ask in bot_asks.PENDING.values() if ask.chat_id==chat and not ask.future_done()]
    [ask]=await until(pending)
    print(case,'first visible card',ask.spec.get('kind'),'model and refs priced',quote_route)
    assert ask.spec.get('kind')=='plan_quote' and quote_route[0][0]==actual_model
    assert not ws['submits']
    started=await bot_client.post(f'/comfyart/bot/chats/{chat}/asks/{ask.id}/answer',json={'selected':['start']})
    assert started.status==202,await started.text()
    def command():
        return next((p for e,p in SENT if e==mcp_commands.COMMAND_EVENT and p['action']=='generate_image'),None)
    dispatched=await until(command)
    data=dispatched['args']
    assert (data.get('edit_model') or data.get('model'))==actual_model
    assert (data.get('refs') or [])==([other] if case=='different-picture' else [])
    inputs={'model':actual_model,'prompt':data['prompt'],'width':data['width'],'height':data['height'],
            'feature':'image_edit' if case=='different-picture' else 'text_to_image','confirmed':True}
    if case=='different-picture':
        inputs['images']=data['refs']
    response=await bot_client.post('/comfyart/wavespeed/run',json={'inputs':inputs})
    assert response.status==200,await response.text()
    [submitted]=ws['submits']
    print(case,'actual local provider POST',submitted)
    assert submitted[0]==actual_model and submitted[1]['prompt']==data['prompt']
    assert submitted[1].get('images') == (['https://cdn.test/up1.png'] if case=='different-picture' else None)
    assert ws['uploads']==int(case=='different-picture')
    accepted=await bot_client.post('/comfyart/mcp_command_result',json={'command_id':dispatched['id'],
        'project':project,'client_id':dispatched['_sid'],'action':'generate_image','ok':True,
        'result':{'ids':['shape:mock-studio-holder'],'submitted':True}})
    assert accepted.status==200
    await wait_bot_done(bot_client,chat)
