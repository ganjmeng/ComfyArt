"""Two registered browser pages with a recovered board available only on the original."""
import asyncio
import socket
from types import SimpleNamespace as NS
from unittest.mock import patch

import conftest
from server import PromptServer
from ComfyArt.api import bot_turns, chat_store, mcp_commands as m, wavespeed
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.providers import TurnHandle, TurnRequest


async def request(body):
    return body


async def main():
    project, old, new, owner = 'review-project', 'original-tab', 'later-tab', 'default'
    holder, task = 'shape:holder', 'ws:accepted'
    src = '/api/view?filename=proof.png&subfolder=&type=output'
    chat = chat_store.create_chat(user=owner, project=project, provider='local-llm')['id']
    handle = TurnHandle()
    bot_turns.ACTIVE_TURNS[chat] = bot_turns._TurnState(handle, chat, 'resumed-message')
    PromptServer.instance.sockets.update({old: object(), new: object()})
    for client in (old, new):
        payload = {'client_id': client, 'project': project}
        await m.register_page(NS(headers={}, json=lambda payload=payload: request(payload)))
    placement = {'holder_id': holder, 'task_id': task, 'shape_id': 'shape:board', 'asset_id': 'asset:board',
                 'src': src, 'digest': 'a' * 64}
    waitrow = {'id': holder, 'status': 'done', 'placed': True, 'generation_succeeded': True,
               'delivered': 1, 'shapes': [placement['shape_id']], 'urls': [src], 'placed_task_id': task,
               'placed_output': {**placement, 'kind': 'image'}}
    observed = []

    async def reply(payload, client):
        result = {'results': [waitrow]} if payload['action'] == 'wait_generation' else {'current': client == old}
        body = {'command_id': payload['id'], 'client_id': client, 'project': project,
                'action': payload['action'], 'ok': True, 'result': result}
        response = await m.post_command_result(NS(headers={}, json=lambda: request(body)))
        assert response.status == 200

    def wire(event, payload, client):
        observed.append((payload['action'], client))
        asyncio.create_task(reply(payload, client))

    async def valid(_placement):
        return True

    token = BOT_CHAT_ID.set(chat)
    try:
        with patch.object(socket.socket, 'connect', side_effect=AssertionError('network forbidden')), patch.object(socket.socket, 'connect_ex', side_effect=AssertionError('network forbidden')), patch.object(PromptServer.instance, 'send_sync', side_effect=wire), patch.object(wavespeed, 'image_source_matches_digest', side_effect=valid), patch.object(wavespeed, 'completed_image_ref', return_value=({'filename': 'proof.png', 'subfolder': '', 'type': 'output'}, placement['digest'])):
            assert m.restore_accepted_image_receipts(chat, project, {holder: m.ApprovedImageReceipt(old, task)},
                                                     user=owner, active=lambda: True)
            await m.submit_command('wait_generation', {'ids': [holder], '_approved_receipt': True},
                                   project, chat=chat, timeout=1)
            receipt = m.placed_image_receipt(chat, project, holder, user=owner)
            assert receipt.placement.shape_id == placement['shape_id']
            placement['client'] = old
            run = NS(chat_id=chat, project_id=project, owns_lease=lambda: True, pending_stop=None,
                     confirmed_image_rows=[{'choice_role': 'producer', 'choice_holder': holder, 'choice_task': task,
                                            'choice_client': old, 'remaining': 0}],
                     generated_choice={'status': 'selected', 'selected': 'B',
                                       'rows': [{'option_id': 'B', 'placement': placement}]})
            turn = TurnRequest(chat_id=chat, project_id=project, user_text='Continue using the chosen direction')
            result = await LocalLlmProvider(base_url='http://localhost.invalid')._verify_chosen_image(run, turn, handle)
            print('observed', observed, 'verified', result is not None)
            assert observed[0] == ('wait_generation', old)
            assert observed[-1] == ('verify_approved_image_source', old) and result is not None
    finally:
        BOT_CHAT_ID.reset(token)


asyncio.run(main())
