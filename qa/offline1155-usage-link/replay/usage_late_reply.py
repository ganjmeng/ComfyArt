"""Exercise the real routes with a delayed loopback supplier response."""
import asyncio
import json
from types import SimpleNamespace

from server import PromptServer
from ComfyArt.api import bot_turns, chat_store, mcp, mcp_commands, paid_guard, providers, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.mcp_image_run import McpImageRun
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from test_wavespeed import T2I, ws


async def exercise_late_provider_reply(client, supplier, patch, expected_count):
    page, project, token = "fixture-tab", "fixture-project", "fixture-token"
    chat = chat_store.create_chat(user="default", project=project, provider="hermes")["id"]
    turn = TurnRequest(chat_id=chat, user_text="Draw one navy square", lang="en", project_id=project)
    handle, store = TurnHandle(), SqliteRunStore()
    adapter = McpImageRun.open(turn, handle, store, "fixture-message")
    patch.setattr(providers, "ensure_run_store", lambda: store)
    patch.setattr(mcp, "mcp_enabled", lambda: True)
    patch.setitem(bot_turns.ACTIVE_TURNS, chat, SimpleNamespace(
        handle=handle, mcp_turn_token=token, mcp_image_run=adapter, blocks=[]))
    patch.setitem(mcp_commands._pages, page, project)
    patch.setitem(PromptServer.instance.sockets, page, object())
    paid_guard.begin_turn(chat, text=turn.user_text, provider_text=turn.user_text, lang="en")
    mailbox = asyncio.Queue()
    supplier["prices"][T2I] = 0.04

    def send(event, payload, sid=None):
        if event == mcp_commands.COMMAND_EVENT:
            assert sid == page
            mailbox.put_nowait(payload)

    async def confirm(spec, *_args, **_kwargs):
        spec["confirmation_id"] = "fixture-start"
        return "start"

    async def approve(_label):
        return None

    downstream_command = canvas.submit_command

    async def expiring_command(action, payload, project, _timeout, chat=""):
        return await downstream_command(action, payload, project, timeout=0.7, chat=chat)

    at_supplier_response, release = asyncio.Event(), asyncio.Event()
    decode = wavespeed._json

    async def delayed_decode(response):
        if response.method == "POST" and response.url.path == f"/api/v3/{T2I}":
            at_supplier_response.set()
            await release.wait()
        return await decode(response)

    patch.setattr(PromptServer.instance, "send_sync", send)
    patch.setattr(adapter.provider, "_confirm_plan", confirm)
    patch.setattr(canvas, "maybe_ask_run_approval", approve)
    patch.setattr(canvas, "submit_command", expiring_command)
    patch.setattr(wavespeed, "_json", delayed_decode)
    request = {"jsonrpc": "2.0", "id": "price-race", "method": "tools/call",
               "params": {"name": "generate_image", "arguments": {
                   "prompt": turn.user_text, "ratio": "1:1", "model": T2I}}}
    call = asyncio.create_task(client.post(f"/comfyart/mcp?bot_chat={chat}", json=request,
                                          headers={bot_turns.MCP_TURN_HEADER: token}))
    operation = None
    try:
        msg = await asyncio.wait_for(mailbox.get(), 2)
        supplier["prices"][T2I] = 0.03
        operation = asyncio.create_task(client.post("/comfyart/wavespeed/run", json={
            "image_command_id": msg["id"], "image_holder_id": "shape:fixture-image",
            "inputs": {"feature": "text_to_image", "model": T2I, "approved_model": T2I,
                       "prompt": turn.user_text, "ratio": "1:1", "confirmed": True},
        }))
        await asyncio.wait_for(at_supplier_response.wait(), 2)
        assert len(supplier["submits"]) == 1 and not operation.done()
        result = (await (await asyncio.wait_for(call, 2)).json())["result"]
        assert result["isError"] is False
        outcome = json.loads(result["content"][0]["text"])
        assert outcome["status"] == "unknown" and outcome["possibly_billed"] is True
        [admission] = store.list_usage_events(run_id=adapter.run.run_id)
        assert admission["status"] == "unknown" and admission["amount_usd"] is None
        before = await (await client.get("/comfyart/usage?include_unknown=1&page_size=1")).json()
        assert before["total"] == 1 and before["items"][0]["amount_usd"] is None
        release.set()
        accepted = await asyncio.wait_for(operation, 2)
        assert accepted.status == 200
        task = (await accepted.json())["prompt_id"]
        [provider] = store.list_usage_events(run_id=task)
        assert provider["amount_usd"] == 0.03 and len(supplier["submits"]) == 1
        view = await (await client.get("/comfyart/usage?include_unknown=1&page_size=10")).json()
        assert view["total"] == expected_count
        if expected_count == 1:
            assert view["items"][0]["amount_usd"] is None and view["items"][0]["status"] == "unknown"
        default = await (await client.get("/comfyart/usage")).json()
        assert default["total"] == expected_count - 1
        return {
            "mock_supplier_posts": len(supplier["submits"]),
            "run_status": admission["status"],
            "provider_estimate_usd": provider["amount_usd"],
            "amounts_before_reply": [row["amount_usd"] for row in before["items"]],
            "amounts_after_reply": [row["amount_usd"] for row in view["items"]],
            "default_view_total": default["total"],
            "real_supplier_spend_usd": 0,
        }
    finally:
        release.set()
        for task in (call, operation):
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        adapter.close("done")
        paid_guard.end_turn(chat)

