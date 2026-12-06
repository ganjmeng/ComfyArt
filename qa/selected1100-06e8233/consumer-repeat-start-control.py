import asyncio, json, socket
import conftest
from types import SimpleNamespace as NS
from unittest.mock import patch
from ComfyArt.bot import local_llm as ll
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from ComfyArt.api import multi_angle

async def probe():
    args={'prompt':'Final channel cover', 'ratio':'16:9', 'count':1, 'stage':2, 'refs':['shape:board-b'], 'ref_modes':['content']}
    step={'tool':'generate_image','text':'Final cover','arguments':args}
    turn=TurnRequest(chat_id='review-chat',project_id='review-project',user_text='Create a cover from the selected direction')
    selected={'status':'selected','selected':'B','user_refs':[],'producer_stage':1,'rows':[{'option_id':'B','placement':{'shape_id':'shape:board-b'}}]}
    run=NS(current_skill='creator-identity',current_preset='',generated_choice=selected,mode='interactive',owns_lease=lambda:True,checkpoint=lambda *_a,**_k:None,tracker=NS(gen_calls=0,planned_images=8,confirmed_generates=0),paid={},single_image_gens=0,quote_submit_charge={},confirmed_image_rows=[],confirmed_image_quote=None)
    provider=ll.LocalLlmProvider(base_url='http://localhost.invalid')
    handle=TurnHandle()
    cards=[]
    async def yes(spec,*_a,**_k):
        cards.append([row['price'] for row in spec['lines']])
        spec['confirmation_id']=f'start-{len(cards)}'
        return 'start'
    async def price(*_a,**_k): return 0.05 if not cards else 0.09
    async def placed(*_a,**_k): return object()
    async def emit(_event): pass
    gate=ll._PlanGate()
    loop={'run':run,'repeat':0,'last_key':'','cache_hits':0}
    def quote(call_id):
        return [{'id':call_id,'function':{'name':'quote_plan','arguments':json.dumps({'steps':[step]})}}]
    with patch.object(socket.socket,'connect',side_effect=AssertionError('network forbidden')), patch.object(socket.socket,'connect_ex',side_effect=AssertionError('network forbidden')), patch.object(ll,'_choice_owner',return_value=('fixture-owner',lambda:True)), patch.object(multi_angle,'load_confirmed_plan',return_value=None), patch.object(provider,'_threshold',return_value=0), patch.object(provider,'_quote_route',return_value=('fixture/edit',{})), patch.object(provider,'_price_one',side_effect=price), patch.object(provider,'_confirm_plan',side_effect=yes), patch.object(provider,'_verify_chosen_image',side_effect=placed):
        for call_id in ('first','second'):
            result=await provider._dispatch_tools(quote(call_id),session=None,turn=turn,emit=emit,handle=handle,messages=[],done=[],lang='en',skill_cache={},loop=loop,gate=gate,usage=None,llm_model='fixture')
            assert result is None
        active=ll._approved_image_row(run,args,args,turn.chat_id,1)
    print(json.dumps({'starts':cards,'current_approval':run.confirmed_image_quote,'rows':[(row['remaining'],row['unit_price']) for row in run.confirmed_image_rows],'picked_usd':active['unit_price'] if active else None},indent=2))
    assert active['unit_price'] == 0.09, 'the second Start must own the active price bound'

asyncio.run(probe())
