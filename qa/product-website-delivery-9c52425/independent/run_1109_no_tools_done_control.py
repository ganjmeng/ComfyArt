"""Replay a real no-tools Local runner from a durable prerequisite checkpoint."""
import asyncio
import json
import socket
from unittest.mock import patch

import conftest
from pytest import MonkeyPatch
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from test_agent_budget_391 import Rig, calls, reply

HOLDER='shape:source-holder'
SHAPE='shape:source'

def mock_mcp(name,args,index):
    choices={'generate_image':{'ids':[HOLDER],'submitted':True},
             'wait_generation':{'results':[{'id':HOLDER,'status':'done','placed':True,
                                           'generation_succeeded':True,'shapes':[SHAPE]}]},
             'get_canvas':{'shapes':[{'id':SHAPE}]}}
    return json.dumps(choices[name])

def show(goal,rig,run,events):
    stop=run.run['stop']
    info=[ev.input for ev in events if ev.t=='run_stop'][-1]['self_check']
    print(goal, 'status',run.run['status'],'stop',stop.get('reason'),stop.get('sub'),
          'actual',info,'model steps',rig.n,'MCP',rig.mcp)
    return stop,info

async def main():
    with MonkeyPatch.context() as mon,patch.object(socket.socket,'connect',side_effect=AssertionError('network forbidden')),patch.object(socket.socket,'connect_ex',side_effect=AssertionError('network forbidden')):
        store=SqliteRunStore()
        seed=Rig(mon,[calls(('generate_image',{'prompt':'Simple source image'})),
                      calls(('wait_generation',{'ids':[HOLDER]})),
                      reply('Done.')],store=store,mcp=mock_mcp)
        ordinary,events=await seed.send('Generate one source image')
        stop, info=show('ordinary standalone source',seed,ordinary,events)
        assert stop['reason']=='done' and info['placed']==1
        initial=store.get_run(ordinary.run['run_id'])['state']
        initial['budget']['used']['steps']=2
        initial['blocks']=[*initial['blocks']]
        initial['blocks'][:0]=[{'type':'tool_use','name':'quote_plan','id':'only-source-quote',
                                'input':{'steps':[{'tool':'generate_image','arguments':{'stage':1,'count':1}}]}},
                               {'type':'tool_result','name':'quote_plan','id':'only-source-quote','status':'success',
                                'text':json.dumps({'ok':True,'start':True})}]
        initial['generated_choice']={'version':1,'mode':'single','status':'bound','batch_id':'only-source-quote',
            'producer_stage':1,'user_refs':[],'rows':[{'row_id':'1','option_id':'A','label':'Base photo',
                'placement':{'holder_id':HOLDER,'task_id':'ws:fixture-accepted','shape_id':SHAPE,
                             'asset_id':'asset:source','src':'/api/view?filename=source.png&type=output','digest':'a'*64}}]}
        initial['confirmed_image_rows']=[{'choice_role':'producer','choice_status':'accepted','choice_holder':HOLDER,
                                          'choice_task':'ws:fixture-accepted','remaining':0}]
        outcomes=[]
        for index,goal in enumerate(('Generate one product website hero image','Design the product website hero, benefits and comparison')):
            rid=f'run-candidate-source-only-{index}'
            store.create_run(run_id=rid,chat_id='c',message_id='',mode='interactive',goal=goal,owner_id='local',
                             workspace_id='local',project_id='local',state=initial)
            rig=Rig(mon,[reply('Done.'),reply('Done.')],store=store,mcp=mock_mcp)
            resumed,events=await rig.send('',resume=rid)
            stop,info=show(goal,rig,resumed,events)
            outcomes.append((stop,info))
            assert not rig.paid_mcp()
        assert all(stop['reason']=='stuck' and stop['sub']=='self_check_failed' and info['placed']==0
                   for stop,info in outcomes), 'board-only replies must not mark dependent website delivery done'

asyncio.run(main())
