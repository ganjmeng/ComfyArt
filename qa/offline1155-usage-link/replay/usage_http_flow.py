"""Offline actual-route probe for the provider/ACP dual quote rows."""

import asyncio
import json
import os
from types import SimpleNamespace

from server import PromptServer

from ComfyArt.api import bot_turns, chat_store, mcp, mcp_commands, paid_guard, providers
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.mcp_image_run import McpImageRun
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from test_wavespeed import T2I, ws  # noqa: F401


async def exercise_managed_usage(bot_client, ws, monkeypatch, at_relay):
    expected_count = int(os.environ["USAGE_EXPECTED_ROWS"])
    browser, project = "usage-fixture-tab", "usage-fixture-project"
    chat = chat_store.create_chat(user="default", project=project, provider="hermes")
    chat_id = chat["id"]
    token = "synthetic-usage-run-token"
    holder = "shape:usage-fixture"
    brief = "Draw one navy square"
    args = {"prompt": brief, "ratio": "1:1", "model": T2I}
    turn = TurnRequest(chat_id=chat_id, user_text=brief, lang="en", project_id=project)
    handle, store = TurnHandle(), SqliteRunStore()
    adapter = McpImageRun.open(turn, handle, store, "usage-fixture-message")
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(mcp, "mcp_enabled", lambda: True)
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat_id, SimpleNamespace(
        handle=handle, mcp_turn_token=token, mcp_image_run=adapter, blocks=[]))
    monkeypatch.setitem(mcp_commands._pages, browser, project)
    monkeypatch.setitem(PromptServer.instance.sockets, browser, object())
    paid_guard.begin_turn(chat_id, text=brief, provider_text=brief, lang="en")
    mailbox = asyncio.Queue()
    ws["prices"][T2I] = 0.04

    def send(event, payload, sid=None):
        if event == mcp_commands.COMMAND_EVENT:
            assert sid == browser
            mailbox.put_nowait(payload)

    async def confirm(spec, *_args, **_kwargs):
        spec["confirmation_id"] = "fixture-usage-start"
        return "start"

    async def approve(_label):
        return None

    monkeypatch.setattr(PromptServer.instance, "send_sync", send)
    monkeypatch.setattr(adapter.provider, "_confirm_plan", confirm)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approve)
    request = {"jsonrpc": "2.0", "id": "make-image", "method": "tools/call",
               "params": {"name": "generate_image", "arguments": args}}
    call = asyncio.create_task(bot_client.post(f"/comfyart/mcp?bot_chat={chat_id}", json=request,
                                     headers={bot_turns.MCP_TURN_HEADER: token}))

    try:
        command = await asyncio.wait_for(mailbox.get(), 3)
        [row] = adapter.run.confirmed_image_rows
        assert row["unit_price"] == 0.04
        ws["prices"][T2I] = at_relay
        body = {"inputs": {"feature": "text_to_image", "model": T2I, "approved_model": T2I,
                           "prompt": brief, "ratio": "1:1", "confirmed": True},
                "image_command_id": command["id"], "image_holder_id": holder}
        # b25 predates the server-side image claim contract.
        branch = "one-shot" if hasattr(mcp_commands, "ImageSubmission") else "previous"
        if branch == "previous":
            body.pop("image_command_id")
            body.pop("image_holder_id")
        run = await bot_client.post("/comfyart/wavespeed/run", json=body)
        assert run.status == 200, await run.text()
        task = (await run.json())["prompt_id"]
        acknowledged = await bot_client.post("/comfyart/mcp_command_result", json={
            "command_id": command["id"], "ok": True,
            "result": {"submitted": True, "ids": [holder], "task_id": task},
        })
        assert (await acknowledged.json())["ok"]
        tool_result = (await (await call).json())["result"]
        assert not tool_result["isError"]
        outcome = json.loads(tool_result["content"][0]["text"])
        assert outcome["ids"] == [holder]
        assert len(ws["submits"]) == 1

        entries = store.list_usage_events()
        assert len(entries) == 2
        views = {}
        for path in (
            "/comfyart/usage", "/comfyart/usage?include_unknown=1",
            "/comfyart/usage?page_size=1", "/comfyart/usage?page=2&page_size=1",
        ):
            response = await bot_client.get(path)
            assert response.status == 200, await response.text()
            views[path] = await response.json()
            assert views[path]["total"] == expected_count
        agent, provider = entries
        assert agent["run_id"] == adapter.run.run_id and agent["amount_usd"] == 0.04
        assert provider["run_id"] == provider["call_id"] == task
        assert provider["amount_usd"] == (at_relay if branch == "one-shot" else 0.04)
        assert agent["status"] == provider["status"] == "done"
        assert agent["artifact_ids"] == [holder] and not provider["artifact_ids"]
        expected = sorted([agent["amount_usd"], provider["amount_usd"]]) if expected_count == 2 else [provider["amount_usd"]]
        paged = views["/comfyart/usage?page_size=1"]["items"]
        assert len(paged) == 1 and paged[0]["amount_usd"] == provider["amount_usd"]
        second_page = views["/comfyart/usage?page=2&page_size=1"]["items"]
        assert [row["amount_usd"] for row in second_page] == ([agent["amount_usd"]] if expected_count == 2 else [])
        assert sorted(row["amount_usd"] for row in views["/comfyart/usage"]["items"]) == expected
        assert len(ws["quotes"]) == (2 if branch == "one-shot" else 1)
        return {"admission_usd": agent["amount_usd"], "submit_estimate_usd": provider["amount_usd"],
                "mock_supplier_posts": len(ws["submits"]), "price_rpcs": len(ws["quotes"]),
                "durable_paid_rows": len(entries), "totals": {path: view["total"] for path, view in views.items()},
                "usage_amounts_usd": expected, "real_supplier_spend_usd": 0}
    finally:
        if not call.done():
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)
        adapter.close("done")
        paid_guard.end_turn(chat_id)
