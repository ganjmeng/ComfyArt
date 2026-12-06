"""Offline actual-route probe for the one visible cost per managed ACP task."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from server import PromptServer

from ComfyArt.api import bot_turns, chat_store, db, mcp, mcp_commands, paid_guard, providers, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot import agent_loop
from ComfyArt.bot.mcp_image_run import McpImageRun
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from test_wavespeed import T2I, ws  # noqa: F401


@pytest.mark.parametrize("at_relay, outcome", [
    (0.03, "done"), (0.04, "done"), (0.0, "done"), (0.03, "local-void"), (0.03, "late"),
])
async def test_managed_image_has_one_usage_estimate(bot_client, ws, monkeypatch, at_relay, outcome):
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
    store_recording = asyncio.Event()
    finish_recording = asyncio.Event()
    if outcome == "late":
        original_record = wavespeed._record_submit_usage
        original_command = canvas.submit_command

        async def record_after_timeout(*args, **kwargs):
            store_recording.set()
            await finish_recording.wait()
            await original_record(*args, **kwargs)

        async def short_command(action, payload, project, _timeout, chat=""):
            return await original_command(action, payload, project, timeout=0.2, chat=chat)

        monkeypatch.setattr(wavespeed, "_record_submit_usage", record_after_timeout)
        monkeypatch.setattr(canvas, "submit_command", short_command)

    async def usage(query=""):
        response = await bot_client.get(f"/comfyart/usage{query}")
        assert response.status == 200, await response.text()
        return await response.json()

    request = {"jsonrpc": "2.0", "id": "make-image", "method": "tools/call",
               "params": {"name": "generate_image", "arguments": args}}
    call = asyncio.create_task(bot_client.post(f"/comfyart/mcp?bot_chat={chat_id}", json=request,
                                     headers={bot_turns.MCP_TURN_HEADER: token}))
    operation = None
    try:
        command = await asyncio.wait_for(mailbox.get(), 3)
        [row] = adapter.run.confirmed_image_rows
        assert row["unit_price"] == 0.04
        ws["prices"][T2I] = at_relay
        body = {"inputs": {"feature": "text_to_image", "model": T2I, "approved_model": T2I,
                           "prompt": brief, "ratio": "1:1", "confirmed": True},
                "image_command_id": command["id"], "image_holder_id": holder}
        operation = asyncio.create_task(bot_client.post("/comfyart/wavespeed/run", json=body))
        if outcome == "late":
            await asyncio.wait_for(store_recording.wait(), 3)
            assert await usage() == {"items": [], "total": 0, "page": 1, "page_size": 10}
            await asyncio.wait_for(asyncio.shield(call), 3)
            assert store.list_usage_events()[0]["status"] == "unknown"
            finish_recording.set()
        run = await operation
        assert run.status == 200, await run.text()
        task = (await run.json())["prompt_id"]
        if outcome != "late":
            pending = await usage("?include_unknown=1")
            assert [item["amount_usd"] for item in pending["items"]] == ([at_relay] if at_relay else [])
        receipt = {"command_id": command["id"], "client_id": browser, "project": project,
                   "action": command["action"], "ok": True,
                   "result": {"submitted": True, "ids": [holder], "task_id": task}}
        response = await bot_client.post("/comfyart/mcp_command_result", json=receipt)
        assert (await response.json())["ok"] == (outcome != "late")
        tool_result = (await (await call).json())["result"]
        assert not tool_result["isError"]
        result = json.loads(tool_result["content"][0]["text"])
        if outcome == "late":
            assert result["status"] == "unknown" and result["possibly_billed"]
        else:
            assert result["ids"] == [holder]
        assert len(ws["submits"]) == 1
        # A repeated receipt cannot add a new quote, link or budget event.
        repeated = await bot_client.post("/comfyart/mcp_command_result", json=receipt)
        assert not (await repeated.json())["ok"]
        if outcome == "local-void":
            agent_loop.paid_void(adapter.run, [holder])
            assert store.list_usage_events()[0]["status"] == "void"
        if outcome != "late":
            assert len(ws["quotes"]) == 2

        db._engine().dispose()  # Reopen the database before querying the projection.
        reopened = SqliteRunStore()
        monkeypatch.setattr(providers, "ensure_run_store", lambda: reopened)
        visible = await usage("?include_unknown=1&page_size=1")
        expected = [None] if outcome == "late" else [at_relay] if at_relay else []
        assert visible["total"] == len(expected)
        assert [item["amount_usd"] for item in visible["items"]] == expected
        assert (await usage())["total"] == (0 if outcome == "late" else len(expected))
        agent, provider = reopened.list_usage_events()
        assert agent["run_id"] == adapter.run.run_id
        expected_agent_price = {"late": None, "local-void": 0.0}.get(outcome, 0.04)
        assert agent["amount_usd"] == expected_agent_price
        assert provider["run_id"] == provider["call_id"] == task
        assert provider["amount_usd"] == at_relay and provider["linked_admission_id"] == agent["id"]
        print(json.dumps({"at_relay": at_relay, "outcome": outcome, "submits": len(ws["submits"]),
                          "raw_events": reopened.list_usage_events(), "display": visible}))
    finally:
        finish_recording.set()
        for pending_call in (call, operation):
            if pending_call is not None and not pending_call.done():
                pending_call.cancel()
                await asyncio.gather(pending_call, return_exceptions=True)
        adapter.close("done")
        paid_guard.end_turn(chat_id)


def _agent_row(store, run_id, workspace_id="local", owner_id="local"):
    store.add_usage_event(run_id=run_id, kind="paid_call", tool="generate_image", reason="approved estimate",
                          amount_usd=0.04, owner_id=owner_id, workspace_id=workspace_id)
    return store.list_usage_events(run_id=run_id)[0]["id"]


def _provider_quote(store, task, link=None):
    store.add_usage_event(run_id=task, call_id=task, kind="paid_call", tool="text_to_image",
                          reason="provider quote", amount_usd=0.03, linked_admission=link)


async def test_usage_keeps_unlinked_and_separate_submissions_across_scopes(bot_client, monkeypatch):
    store = SqliteRunStore(clock=lambda: 100)  # timestamps and amounts cannot distinguish these rows
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    first = ("run-acp-first", _agent_row(store, "run-acp-first", workspace_id="a"))
    second = ("run-acp-second", _agent_row(store, "run-acp-second", workspace_id="b"))
    other_owner = ("run-acp-other", _agent_row(store, "run-acp-other", workspace_id="a", owner_id="other"))
    _provider_quote(store, "ws:one", first)
    _provider_quote(store, "ws:one", first)  # idempotent repeat for one verified admission/task
    _provider_quote(store, "ws:two", second)
    _provider_quote(store, "ws:one", other_owner)  # supplier ID must not link across owners
    _provider_quote(store, "ws:studio")
    _agent_row(store, "run-acp-legacy")
    store.add_usage_event(run_id="run-acp-unknown", kind="paid_call", tool="generate_image", reason="unlinked unknown",
                          status="unknown")

    first_raw = store.list_usage_events(run_id="ws:one")
    assert [(row["owner_id"], row["workspace_id"], row["linked_admission_id"])
            for row in first_raw] == [("local", "a", first[1]), ("other", "a", other_owner[1])]
    assert len(store.list_usage_events()) == 9
    response = await bot_client.get("/comfyart/usage?include_unknown=1")
    payload = await response.json()
    assert payload["total"] == 5
    assert sorted(row["amount_usd"] for row in payload["items"] if row["amount_usd"] is not None) == [0.03] * 3 + [0.04]
    assert sum(row["amount_usd"] is None for row in payload["items"]) == 1


async def test_link_failure_keeps_the_provider_quote_and_legacy_rows(bot_client, monkeypatch):
    store = SqliteRunStore()
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    run_id = "run-acp-kept"
    admission = _agent_row(store, run_id)
    with db._engine().begin() as conn:
        conn.exec_driver_sql("DROP TABLE agent_usage_links")
    # Startup over a DB that predates pairing neither rewrites nor deletes existing events.
    store = SqliteRunStore()
    assert store.list_usage_events()[0]["id"] == admission
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    with db._engine().begin() as conn:
        conn.exec_driver_sql("""
            CREATE TRIGGER reject_fixture_usage_link BEFORE INSERT ON agent_usage_links
            BEGIN SELECT RAISE(ABORT, 'fixture link write failed'); END
        """)
    _provider_quote(store, "ws:kept", (run_id, admission))
    agent, provider = store.list_usage_events()
    assert agent["id"] == admission and provider["run_id"] == "ws:kept"
    assert "linked_admission_id" not in provider
    response = await bot_client.get("/comfyart/usage")
    data = await response.json()
    assert sorted(row["amount_usd"] for row in data["items"]) == [0.03, 0.04]
