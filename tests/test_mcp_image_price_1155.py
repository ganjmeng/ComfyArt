"""Drive the real managed MCP command bus and WaveSpeed route against loopback."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from aiohttp import web
from server import PromptServer

from ComfyArt.api import _common, bot_turns, chat_store, mcp, mcp_commands, paid_guard, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.mcp_image_run import McpImageRun
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from test_wavespeed import T2I, ws  # noqa: F401


@pytest.mark.parametrize("mode", [
    "increased", "unchanged", "unpriced", "forged", "early-success",
    "stop-during-price", "expire-during-price", "stop-during-prepare",
    "false-zero-after-handoff", "lost-after-handoff", "rejected-user", "invalid-preparation",
    "wrong-holder", "wrong-task", "wrong-origin",
])
async def test_managed_image_rechecks_approved_price_before_submit(bot_client, ws, monkeypatch, mode):
    client, project = "browser-fixture", "price-fixture"
    chat = chat_store.create_chat(user="default", project=project, provider="hermes")
    chat_id = chat["id"]
    args = {"prompt": "A navy square on a plain background", "ratio": "1:1", "model": T2I,
            "approved_image_max_usd": 88.0}
    handle, store = TurnHandle(), SqliteRunStore()
    turn = TurnRequest(chat_id=chat_id, user_text="Draw a navy square", lang="en", project_id=project)
    token = "fixture-turn-token-not-real"
    adapter = McpImageRun.open(turn, handle, store, "message-fixture")
    guard = paid_guard.begin_turn(chat_id, text=turn.user_text, provider_text=turn.user_text, lang="en")
    state = SimpleNamespace(handle=handle, mcp_turn_token=token, mcp_image_run=adapter, blocks=[])
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat_id, state)
    monkeypatch.setattr(mcp, "mcp_enabled", lambda: True)
    monkeypatch.setitem(mcp_commands._pages, client, project)
    monkeypatch.setitem(PromptServer.instance.sockets, client, object())
    messages = asyncio.Queue()
    sent, cards, fresh_checks = [], [], []
    ws["prices"][T2I] = 0.04

    def send(event, payload, sid=None):
        if event == mcp_commands.COMMAND_EVENT:
            assert sid == client
            sent.append(payload)
            messages.put_nowait(payload)

    monkeypatch.setattr(PromptServer.instance, "send_sync", send)

    async def confirm(spec, *_args, **_kwargs):
        cards.append(spec["lines"])
        spec["confirmation_id"] = "fixture-start"
        return "start"

    async def approve_tool(_label):
        return None

    monkeypatch.setattr(adapter.provider, "_confirm_plan", confirm)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approve_tool)

    async def tool_call():
        req = {"jsonrpc": "2.0", "id": "image", "method": "tools/call",
               "params": {"name": "generate_image", "arguments": args}}
        response = await bot_client.post(f"/comfyart/mcp?bot_chat={chat_id}", json=req,
                                         headers={bot_turns.MCP_TURN_HEADER: token})
        assert response.status == 200
        envelope = (await response.json())["result"]
        assert envelope["isError"] is False, envelope
        return json.loads(envelope["content"][0]["text"])

    async def reply(command, result, **origin):
        response = await bot_client.post("/comfyart/mcp_command_result", json={
            "command_id": command["id"], "ok": True, "result": result,
            "client_id": client, "project": command["project"], "action": command["action"],
            **origin,
        })
        return response.status, (await response.json())["ok"]

    held_price = asyncio.Event()
    release_price = asyncio.Event()
    during_price = mode in ("stop-during-price", "expire-during-price", "false-zero-after-handoff", "lost-after-handoff")
    stopping = mode in ("stop-during-price", "stop-during-prepare")
    finishes = mode in ("unchanged", "rejected-user", "wrong-holder", "wrong-task", "wrong-origin")
    if during_price:
        quote = wavespeed.quote_detail

        async def slow_quote(model, inputs, *, fresh=False):
            if fresh:
                held_price.set()
                await release_price.wait()
            return await quote(model, inputs, fresh=fresh)

        monkeypatch.setattr(wavespeed, "quote_detail", slow_quote)
    if mode == "stop-during-prepare":
        prepare = wavespeed._prepare

        async def slow_prepare(session, model, inputs):
            held_price.set()
            await release_price.wait()
            return await prepare(session, model, inputs)

        monkeypatch.setattr(wavespeed, "_prepare", slow_prepare)
    if mode == "lost-after-handoff":
        ws["no_id"] = True
    if mode == "invalid-preparation":
        async def invalid_prepare(_session, _model, _inputs):
            raise wavespeed.WaveSpeedError("Fixture request could not prepare an input.", 400)

        monkeypatch.setattr(wavespeed, "_prepare", invalid_prepare)
    if mode == "expire-during-price":
        real_command = canvas.submit_command

        async def expiring_command(action, payload, project, _timeout, chat=""):
            return await real_command(action, payload, project, timeout=0.2, chat=chat)

        monkeypatch.setattr(canvas, "submit_command", expiring_command)

    call = asyncio.create_task(tool_call())
    try:
        msg = await asyncio.wait_for(messages.get(), 5)
        assert msg["args"]["approved_model"] == T2I and "approved_image_max_usd" not in msg["args"]
        assert msg["args"]["model_choice"]["model"] == T2I
        assert not msg["args"]["model_choice"].get("hidden")
        [row] = adapter.run.confirmed_image_rows
        assert row["unit_price"] == 0.04
        command = msg["id"]
        result = {"kind": "approved_price_changed", "status": "price_changed", "submitted": False, "charged": False}
        route_kind = None
        inputs = {"feature": "text_to_image", "model": T2I, "approved_model": T2I,
                  "prompt": args["prompt"], "ratio": "1:1", "confirmed": True,
                  "approved_image_max_usd": 99.0}
        holder = "shape:fixture-image"
        req = {"inputs": inputs, "image_command_id": command, "image_holder_id": holder}
        if mode == "early-success":
            result = {"ids": ["shape:phantom"], "submitted": True}
        elif during_price or stopping:
            operation = asyncio.create_task(bot_client.post("/comfyart/wavespeed/run", json=req))
            await asyncio.wait_for(held_price.wait(), 3)
            zero = {"kind": "approved_model_changed", "submitted": False, "charged": False}
            assert await reply(msg, zero) == (409, False)
            assert not call.done()
            if stopping:
                handle.stop_requested = True
            if mode == "expire-during-price":
                assert (await asyncio.wait_for(asyncio.shield(call), 2))["kind"] == "approved_image_cancelled"
            release_price.set()
            response = await operation
            body = await response.json()
            if mode == "false-zero-after-handoff":
                assert response.status == 200 and body["prompt_id"]
                result = zero
            elif mode == "lost-after-handoff":
                assert body["error"]["kind"] == "noTaskId"
                result = zero
            else:
                assert response.status == 409 and body["error"]["kind"] == "approved_image_cancelled"
                assert body["error"]["charged_usd"] == 0
        elif mode != "forged":
            def fresh_price(_inputs):
                fresh_checks.append(len(ws["submits"]))
                return 0.27 if mode == "increased" else 0.04

            ws["prices"][T2I] = fresh_price if mode != "unpriced" else None
            # Neither a raw tool nor its browser relay is authoritative for the amount.
            old = await bot_client.post("/comfyart/wavespeed/run", json={"inputs": inputs})
            assert old.status == 409 and ws["submits"] == []
            if mode == "rejected-user":
                request_user = _common.request_user

                def verify_user(request):
                    if request.headers.get("X-Fixture-Reject-User"):
                        raise web.HTTPForbidden()
                    return request_user(request)

                monkeypatch.setattr(_common, "request_user", verify_user)
                denied = await bot_client.post("/comfyart/wavespeed/run", json=req,
                                               headers={"X-Fixture-Reject-User": "yes"})
                assert denied.status == 403 and mcp_commands._image_submissions[command].phase == "ready"
            first, second = await asyncio.gather(
                bot_client.post("/comfyart/wavespeed/run", json=req),
                bot_client.post("/comfyart/wavespeed/run", json=req),
            )
            responses = [(r.status, await r.json()) for r in (first, second)]
            assert sum((body.get("error") or {}).get("kind") == "approved_submission_unavailable"
                       for _, body in responses) == 1
            if finishes:
                [task] = [body["prompt_id"] for status, body in responses if status == 200]
                assert task.startswith("ws:")
                result = {"ids": [holder if mode != "wrong-holder" else "shape:other"], "submitted": True,
                          "task_id": task if mode != "wrong-task" else "ws:other"}
            elif mode == "invalid-preparation":
                assert any(status == 400 for status, _ in responses)
            else:
                assert any(status == 409 and body["error"]["kind"] == "approved_price_changed"
                           and body["error"]["charged_usd"] == 0 for status, body in responses
                           if "error" in body)
                route_kind = "approved_price_changed"

        if mode == "wrong-origin":
            for origin in ({"client_id": "other-page"}, {"project": "other-project"},
                           {"action": "wait_generation"}):
                assert await reply(msg, result, **origin) == (403, False)
                assert not call.done() and len(ws["submits"]) == 1

        # The server verifies the receipt's origin and its own submission result.
        if mode != "expire-during-price":
            assert await reply(msg, result) == (200, True)
        outcome = await call
        [usage] = store.list_usage_events(run_id=adapter.run.run_id)
        if mode in ("unchanged", "rejected-user", "wrong-origin"):
            assert len(ws["submits"]) == 1 and fresh_checks[0] == 0
            assert outcome["submitted"] and usage["amount_usd"] == 0.04
            assert outcome["model_choice"]["model"] == T2I and not outcome["model_choice"].get("hidden")
            assert (await tool_call()).get("replayed") is True
        elif mode in ("forged", "early-success", "invalid-preparation"):
            late = await bot_client.post("/comfyart/wavespeed/run", json=req)
            assert late.status == 409 and ws["submits"] == []
            assert outcome["kind"] == "approved_image_unsubmitted" and "ids" not in outcome
            assert outcome["submitted"] is outcome["charged"] is False
            assert usage["status"] == "failed" and usage["amount_usd"] == 0 and guard.done == []
        elif mode in ("false-zero-after-handoff", "lost-after-handoff", "wrong-holder", "wrong-task"):
            assert len(ws["submits"]) == 1 and outcome["status"] == "unknown" and outcome["possibly_billed"]
            assert usage["status"] == "unknown" and usage["amount_usd"] is None
        elif during_price or stopping:
            assert ws["submits"] == [] and outcome["kind"] == "approved_image_cancelled"
            assert outcome["submitted"] is outcome["charged"] is False
            assert guard.done == [] and guard.used == {} and usage["amount_usd"] == 0
        else:
            assert ws["submits"] == [] and outcome["kind"] == "approved_price_changed"
            assert outcome["submitted"] is outcome["charged"] is False
            assert "possibly_billed" not in outcome and guard.done == [] and guard.used == {}
            assert usage["status"] == "failed" and usage["amount_usd"] == 0
            assert not (await tool_call())["submitted"]
        assert len(sent) == len(cards) == 1
        print(json.dumps({"mode": mode, "approved_usd": row["unit_price"], "route_kind": route_kind,
                          "fresh_price_submit_counts": fresh_checks, "supplier_submits": len(ws["submits"]),
                          "done": guard.done, "used": guard.used, "result": outcome, "status": usage["status"],
                          "usage_usd": usage["amount_usd"]}, ensure_ascii=False))
    finally:
        release_price.set()
        if not call.done():
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)
        adapter.close("done")
        paid_guard.end_turn(chat_id)
