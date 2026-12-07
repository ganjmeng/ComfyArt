"""Diagnostic fixture for the existing loopback-only paid-guard CLI test."""
import asyncio
import json
import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def trace_stopped_cli(monkeypatch, request):
    if "test_s8_replay_claude_code_fifth_paid_submit_is_zero" not in request.node.name:
        yield
        return

    from ComfyArt.api import mcp, paid_guard
    from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID

    test_module = request.module
    dispatch = mcp._dispatch
    end_turn = paid_guard.end_turn
    wait_done = test_module.wait_bot_done
    released = asyncio.Event()
    stale_finished = asyncio.Event()
    tracer = []

    def end(chat_id):
        state = paid_guard.TURNS.get(chat_id)
        if state and state.stopped:
            tracer.append({"event": "stop_turn_end", "used": dict(state.used)})
        result = end_turn(chat_id)
        if result:
            released.set()
        return result

    async def intercept(msg, *, external=False):
        chat_id = BOT_CHAT_ID.get()
        params = msg.get("params") or {}
        args = params.get("arguments") or {}
        text = args.get("prompt", "")
        if params.get("name") == "generate_image" and text.startswith("E-commerce shot "):
            shot = int(text.split()[2].rstrip(":"))
            if shot == 5 and paid_guard.TURNS[chat_id].stopped:
                tracer.append({"event": "request_received_after_stop", "shot": shot,
                               "guard_present": chat_id in paid_guard.TURNS})
                async def queued_server_dispatch():
                    await asyncio.wait_for(released.wait(), 5)
                    tracer.append({"event": "request_dispatch_after_end_turn", "shot": shot,
                                   "guard_present": chat_id in paid_guard.TURNS})
                    result = await dispatch(msg, external=external)
                    packet = (result or {}).get("result") or {}
                    reply = (packet.get("content") or [{}])[0].get("text", "{}")
                    try:
                        holder_ids = json.loads(reply).get("ids") or []
                    except (AttributeError, ValueError):
                        holder_ids = []
                    tracer.append({"event": "mock_relay_outcome", "shot": shot,
                                   "accepted_holder": bool(holder_ids), "tool_error": packet.get("isError")})
                    stale_finished.set()
                    return result

                # In this characterization insist that the already-received
                # request outlives the mock client, modeling a late dispatch.
                # The actual tool dispatch, guard and submit fixture are unchanged.
                return await asyncio.shield(queued_server_dispatch())
        return await dispatch(msg, external=external)

    async def observed_done(*args, **kwargs):
        result = await wait_done(*args, **kwargs)
        await asyncio.wait_for(stale_finished.wait(), 5)
        return result

    monkeypatch.setattr(paid_guard, "end_turn", end)
    monkeypatch.setattr(mcp, "_dispatch", intercept)
    monkeypatch.setattr(test_module, "wait_bot_done", observed_done)
    yield
    trace_file = Path(os.environ["COMFYART_PAID_CAP_TRACE"])
    with trace_file.open("a", encoding="utf-8") as out:
        print(json.dumps({"test": request.node.name, "events": tracer}), file=out)
