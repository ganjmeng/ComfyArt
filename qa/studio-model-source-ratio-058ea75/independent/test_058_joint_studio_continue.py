"""Bring original Studio garment and 1:1 sentence through actual Start and Continue."""
import asyncio
import json
from hashlib import sha256
from pathlib import Path

from PIL import Image
from conftest import SENT, wait_bot_done, write_settings
from ComfyArt.api import bot_asks, chat_store, mcp, mcp_commands, providers, wavespeed
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.providers import _REGISTRY
from ComfyArt.bot.run_budget import resolve_policy
from test_agent_budget_391 import Rig, calls, reply
from test_mcp import _open, _rpc
from test_studio_model_911 import SUNBURST_EDIT
from test_wavespeed import MODELS, ws  # noqa: F401


async def until(predicate):
    for _ in range(260):
        result=predicate()
        if result:
            return result
        await asyncio.sleep(0.01)
    assert False, 'expected an authenticated local command or confirmation'


async def test_english_period_and_original_garment_stay_bound_on_continue(bot_client, monkeypatch, ws, fresh_user_dir):
    write_settings(**{'enable-mcp':True,'enable-bot':True,'bot-model-local-llm':'scripted-studio'})
    project='continued-apparel-project'
    await _open(bot_client,project,'studio-owner-page')
    store=SqliteRunStore()
    monkeypatch.setattr(providers,'ensure_run_store',lambda:store)
    catalog=json.loads((Path('tests')/'fixtures'/'wavespeed_catalog_subset.json').read_text())
    monkeypatch.setattr('test_wavespeed.MODELS',[catalog[SUNBURST_EDIT], *[row for row in MODELS if row['model_id']!=SUNBURST_EDIT]])
    ws['prices'][SUNBURST_EDIT]=0.04
    goal='Use this garment for a studio portrait at 1:1.'
    original='/api/view?filename=original.png&type=input'
    later='/api/view?filename=later.png&type=input'
    folder=fresh_user_dir/'input'
    folder.mkdir(parents=True,exist_ok=True)
    for f,color in [('original.png','navy'),('later.png','red')]:
        Image.new('RGB',(64,48),color).save(folder/f)
    original_bytes=(folder/'original.png').read_bytes()
    args={'prompt':'A studio garment photograph','ratio':'16:9','count':1,'refs':['loose:0'],
          'ref_modes':['content']}
    phase={'resume':False,'continued':0}
    def script(messages,index):
        if not phase['resume']:
            assert index==0
            return calls(('quote_plan',{'steps':[{'tool':'generate_image','text':'Studio still','arguments':args}]}))
        phase['continued']+=1
        if phase['continued']==1:
            return calls(('generate_image',args))
        return reply('Checked the local fixture.')
    rig=Rig(monkeypatch,script,store=store,prices={'generate_image':0.04})
    monkeypatch.setitem(_REGISTRY,'local-llm',rig.p)
    monkeypatch.setattr(rig.p,'_price_one',LocalLlmProvider._price_one.__get__(rig.p))
    monkeypatch.setattr(rig.p,'_run_policy',lambda:resolve_policy(
        user={'hard_cap_steps':12 if phase['resume'] else 1},env={}))
    async def relay(_session,_endpoint,name,arguments):
        if name=='get_canvas':
            return '{"shapes":[]}',[]
        response=await bot_client.post(f'/comfyart/mcp?bot_chat={chat}',json=_rpc(
            'tools/call',{'name':name,'arguments':arguments}),headers={mcp.INTERNAL_HEADER:mcp.INTERNAL_TOKEN})
        result=(await response.json())['result']
        return ('[tool error] ' if result['isError'] else '')+result['content'][0]['text'],[]
    monkeypatch.setattr(rig.p,'_mcp_call_tool',relay)
    response=await bot_client.post('/comfyart/bot/chats',json={'project':project,'provider':'local-llm'})
    chat=(await response.json())['chat']['id']
    response=await bot_client.post(f'/comfyart/bot/chats/{chat}/send',json={
        'text':goal,'lang':'en','skill':'studio-model','refs':[{'id':'loose:0','src':original,'kind':'image'}]})
    assert response.status==200
    [ask]=await until(lambda:[value for value in bot_asks.PENDING.values() if value.chat_id==chat and not value.future_done()])
    assert ask.spec['kind']=='plan_quote' and not ws['submits']
    started=await bot_client.post(f'/comfyart/bot/chats/{chat}/asks/{ask.id}/answer',json={'selected':['start']})
    assert started.status==202
    await wait_bot_done(bot_client,chat)
    [paused]=store.list_runs(chat_id=chat)
    assert paused['status']=='paused' and paused['goal']==goal
    [approved]=paused['state']['confirmed_image_rows']
    canonical=json.loads(approved['key'][2])
    assert (canonical['ratio'],canonical['width'],canonical['height'])==('1:1',1024,1024)
    assert paused['state']['input_image_source']['digest']==sha256(original_bytes).hexdigest()
    assert not ws['submits'] and not ws['uploads']
    chat_store.create_message(chat_id=chat,role='user',blocks=[
        {'type':'image','shape':'loose:0','url':later}])
    upload=wavespeed._upload
    seen=[]
    async def capture(session,path,*args,**kwargs):
        seen.append((Path(path).name,kwargs.get('data')))
        return await upload(session,path,*args,**kwargs)
    monkeypatch.setattr(wavespeed,'_upload',capture)
    phase['resume']=True
    continued=await bot_client.post(f'/comfyart/bot/runs/{paused["id"]}/continue',json={'lang':'en'})
    assert continued.status==200 and (await continued.json())['run_id']==paused['id']
    command=await until(lambda:next((body for event,body in SENT
        if event==mcp_commands.COMMAND_EVENT and body['action']=='generate_image'),None))
    data=command['args']
    assert command['_sid']=='studio-owner-page'
    assert (data['refs'],data['ratio'],data['width'],data['height'])==([original],'1:1',1024,1024)
    assert data['approved_model']==SUNBURST_EDIT
    holder='shape:fixture-delivery-holder'
    submitted=await bot_client.post('/comfyart/wavespeed/run',json={
        'image_command_id':command['id'],'image_holder_id':holder,'inputs':{
            'model':SUNBURST_EDIT,'prompt':data['prompt'],'ratio':data['ratio'],'width':data['width'],
            'height':data['height'],'feature':'image_edit','images':data['refs']}})
    assert submitted.status==200,await submitted.text()
    body=await submitted.json()
    [(model,provider_payload)]=ws['submits']
    assert model==SUNBURST_EDIT and provider_payload['aspect_ratio']=='1:1'
    assert provider_payload['images']==['https://cdn.test/up1.png']
    assert seen==[('original.png',original_bytes)] and ws['uploads']==1
    acknowledged=await bot_client.post('/comfyart/mcp_command_result',json={
        'command_id':command['id'],'client_id':command['_sid'],'project':project,'action':command['action'],
        'ok':True,'result':{'ids':[holder],'submitted':True,'task_id':body['prompt_id']}})
    assert acknowledged.status==200 and (await acknowledged.json())['ok']
    await wait_bot_done(bot_client,chat)
    print('actual Continue: source',seen[0][0],'same SHA256',sha256(seen[0][1]).hexdigest(),
          'relay',data['ratio'],[data['width'],data['height']],'one model POST',provider_payload['aspect_ratio'])
