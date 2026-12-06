"""Exercise the registered ACP transports against the real MCP and browser-relay routes."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_wavespeed as supplier_fixture
from conftest import SENT, wait_bot_done
from server import PromptServer

from ComfyArt.api import bot_turns, chat_store, mcp_commands, providers, wavespeed
from ComfyArt.api.bot_turns import ACTIVE_TURNS, MCP_TURN_HEADER
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot import _acp_provider, deepseek_harness, hermes
from ComfyArt.bot.guide import HOST
from ComfyArt.bot.providers import BotEvent, TurnResult, _REGISTRY
from test_wavespeed import ws  # noqa: F401


_FAKE_ACP = r'''
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

base = Path(__file__).parent
mode = sys.argv[1]


def mcp(server, rid, method, params, *, include_turn=True):
    endpoint = urlsplit(server["url"])
    assert endpoint.scheme == "http" and endpoint.hostname == "127.0.0.1"
    assert endpoint.path == "/comfyart/mcp"
    headers = {"Content-Type": "application/json"}
    if include_turn:
        headers.update({row["name"]: row["value"] for row in server["headers"]})
    connection = http.client.HTTPConnection(endpoint.hostname, endpoint.port, timeout=5)
    try:
        connection.request(
            "POST", endpoint.path + "?" + endpoint.query,
            json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}), headers,
        )
        response = connection.getresponse()
        return response.status, json.load(response)
    finally:
        connection.close()


def tool(name, arguments):
    return {"name": name, "arguments": arguments}


def prompt(server):
    args = {"prompt": "A mock frame"}
    image = tool("generate_image", args)
    quote = tool("quote_plan", {"steps": [{"text": "A mock frame", "tool": "generate_image", "arguments": args}]})
    replies = [mcp(server, 1, "tools/list", {}, include_turn=False),
               mcp(server, 2, "initialize", {"protocolVersion": "2025-06-18"}),
               mcp(server, 3, "tools/list", {})]
    if mode == "parallel_cap":
        other = {"prompt": "A different frame"}
        quote["arguments"]["steps"].append({"text": "Other frame", "tool": "generate_image", "arguments": other})
        replies.append(mcp(server, 4, "tools/call", quote))
        with ThreadPoolExecutor(2) as executor:
            calls = (image, tool("generate_image", other))
            pending = [executor.submit(mcp, server, rid, "tools/call", call) for rid, call in enumerate(calls, 5)]
            replies.extend(reply.result() for reply in pending)
    else:
        calls = [image, image, quote, image, image] if mode == "retry" else [image, image]
        for rid, call in enumerate(calls, 4):
            replies.append(mcp(server, rid, "tools/call", call))
    (base / "replies.json").write_text(json.dumps(replies), encoding="utf-8")


for line in sys.stdin:
    request = json.loads(line)
    mid, method = request.get("id"), request.get("method")
    params = request.get("params") or {}
    if method == "initialize":
        result = {"protocolVersion": 1, "agentCapabilities": {
            "mcpCapabilities": {"http": True}, "sessionCapabilities": {"close": {}, "resume": {}}}}
    elif method in ("session/new", "session/resume"):
        server, = params["mcpServers"]
        result = {"sessionId": "fake-session", "configOptions": [{"id": "model", "category": "model",
                   "options": [{"group": "deepseek-account", "options": [
                       {"value": "deepseek-flash", "name": "Offline account"}]}]}]}
    elif method in ("session/set_config_option", "session/close"):
        result = {}
    elif method == "session/prompt":
        prompt(server)
        result = {"stopReason": "end_turn"}
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}), flush=True)
'''


@pytest.fixture(params=["hermes", "deepseek-harness"])
def acp_runtime(request, monkeypatch, tmp_path):
    script = tmp_path / "fake_acp.py"
    script.write_text(_FAKE_ACP, encoding="utf-8")
    monkeypatch.setattr(_acp_provider, "base_spawn_env", lambda: {})
    monkeypatch.setattr(deepseek_harness, "base_spawn_env", lambda: {})

    def configure(mode):
        argv = [sys.executable, str(script), mode]
        if request.param == "hermes":
            provider = hermes.HermesProvider(host=HOST, home_dir=str(tmp_path), ssh_host=lambda: "", profile=lambda: "")
            monkeypatch.setattr(provider, "_command", lambda: (argv, ""))
        else:
            provider = deepseek_harness.DeepSeekHarnessProvider(home_dir=str(tmp_path))
            monkeypatch.setattr(deepseek_harness, "resolve_command", lambda: (argv, ""))

            async def offline_profile(_argv):
                return ""

            monkeypatch.setattr(deepseek_harness, "ensure_profile", offline_profile)
        monkeypatch.setitem(_REGISTRY, request.param, provider)
        return provider, tmp_path / "replies.json"

    return configure


async def _event(channel, predicate):
    for _ in range(250):
        found = next((row for event, row in SENT if event == channel and predicate(row)), None)
        if found:
            return found
        await asyncio.sleep(0.01)
    pytest.fail(f"No expected {channel} event")


def _chat_events(chat_id, event):
    return [row for channel, row in SENT if channel == "comfyart-bot"
            and row.get("chat_id") == chat_id and row.get("event") == event]


def _commands(chat_id):
    return [row for channel, row in SENT if channel == mcp_commands.COMMAND_EVENT and row.get("chat") == chat_id]


async def _ask(client, chat_id, kind, choice, *, previous=None, before_answer=None):
    ask = await _event("comfyart-bot", lambda row: row.get("chat_id") == chat_id
                       and row.get("event") == "turn_ask" and row.get("kind") == kind
                       and row.get("ask_id") != previous)
    if before_answer is not None:
        await before_answer()
    response = await client.post(f"/comfyart/bot/chats/{chat_id}/asks/{ask['ask_id']}/answer",
                                 json={"selected": [choice]})
    assert response.status == 202, await response.text()
    return ask["ask_id"]


async def _browser_submit(client, chat_id, supplier, *, previous=None, lose_receipt=False):
    command = await _event(mcp_commands.COMMAND_EVENT, lambda row: row.get("chat") == chat_id
                           and row.get("action") == "generate_image" and row.get("id") != previous)
    args = command["args"]
    model, holder = args["approved_model"], "shape:offline"
    supplier["no_id"] = lose_receipt
    supplier["prices"][model] = 0.03
    response = await client.post("/comfyart/wavespeed/run", json={
        "inputs": {"model": model, "approved_model": model, "feature": "text_to_image", "prompt": args["prompt"]},
        "image_command_id": command["id"], "image_holder_id": holder,
    })
    body = await response.json()
    if lose_receipt:
        assert body["error"]["kind"] == "noTaskId", (model, body)
        result = {"status": "unknown", "possibly_billed": True}
    else:
        assert response.status == 200, body
        result = {"submitted": True, "ids": [holder], "task_id": body["prompt_id"]}
    return command, result


async def _browser_reply(client, command, result):
    response = await client.post("/comfyart/mcp_command_result", json={
        "command_id": command["id"], "client_id": command["_sid"], "project": command["project"],
        "action": command["action"], "ok": True, "result": result,
    })
    assert response.status == 200, await response.text()
    assert (await response.json())["ok"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["retry", "ask_run", "ask_cancel", "parallel_cap", "stop_quote", "stop_receipt"])
async def test_acp_submissions_require_live_turn_and_real_start(bot_client, acp_runtime, monkeypatch, mode, ws):
    server = PromptServer.instance
    monkeypatch.setattr(server, "port", bot_client.server.port)
    monkeypatch.setitem(server.sockets, "mock-acp-page", object())
    monkeypatch.setitem(mcp_commands._pages, "mock-acp-page", "mock-acp-project")
    catalog = json.loads((Path(__file__).parent / "fixtures/wavespeed_catalog_subset.json").read_text())
    available = {row["model_id"]: row for row in supplier_fixture.MODELS}
    monkeypatch.setattr(supplier_fixture, "MODELS", list({**catalog, **available}.values()))
    store = SqliteRunStore()
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)

    async def offline_price(_model, _inputs, *, fresh=False):
        return 0.03, "quote", ""

    monkeypatch.setattr(wavespeed, "quote_detail", offline_price)
    provider, replies_path = acp_runtime(mode)
    header = {}
    actual_send = provider.send

    async def capture_turn(turn, emit, handle):
        header.update(turn.mcp_headers)
        return await actual_send(turn, emit, handle)

    monkeypatch.setattr(provider, "send", capture_turn)
    ask_mode = mode in ("ask_run", "ask_cancel")
    response = await bot_client.post("/comfyart/bot/chats", json={
        "project": "mock-acp-project", "provider": provider.id,
        "run_mode": "ask" if ask_mode else "auto",
    })
    assert response.status == 200, await response.text()
    chat_id = (await response.json())["chat"]["id"]
    text = "Draw exactly 1 image" if mode == "parallel_cap" else "Draw an image"
    response = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={"text": text, "lang": "en"})
    assert response.status == 200, await response.text()

    if ask_mode:
        approval_ask = await _ask(bot_client, chat_id, "run_approval", "run" if mode == "ask_run" else "cancel")
        assert not _commands(chat_id)
    if mode == "parallel_cap":
        await _ask(bot_client, chat_id, "plan_quote", "start")
        command, result = await _browser_submit(bot_client, chat_id, ws)
        await _browser_reply(bot_client, command, result)
    elif mode == "stop_quote":
        await _event("comfyart-bot", lambda row: row.get("chat_id") == chat_id
                     and row.get("event") == "turn_ask" and row.get("kind") == "plan_quote")
        stopped = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/stop")
        assert stopped.status == 200, await stopped.text()
    elif mode != "ask_cancel":
        first_ask = await _ask(bot_client, chat_id, "plan_quote", "start")
        first_command, result = await _browser_submit(bot_client, chat_id, ws, lose_receipt=True)
        if mode == "stop_receipt":
            stopped_request = asyncio.create_task(bot_client.post(f"/comfyart/bot/chats/{chat_id}/stop"))
            for _ in range(250):
                if ACTIVE_TURNS[chat_id].handle.stop_requested:
                    break
                await asyncio.sleep(0.01)
            else:
                pytest.fail("Stop did not reach the active turn before the browser replied")
        await _browser_reply(bot_client, first_command, result)
        if mode == "stop_receipt":
            stopped = await stopped_request
            assert stopped.status == 200, await stopped.text()
        if mode == "retry":
            second_ask = await _ask(bot_client, chat_id, "plan_quote", "start", previous=first_ask)
            assert second_ask != first_ask
            command, result = await _browser_submit(bot_client, chat_id, ws, previous=first_command["id"])
            await _browser_reply(bot_client, command, result)
    await wait_bot_done(bot_client, chat_id)
    replies = json.loads(replies_path.read_text(encoding="utf-8"))
    if mode in ("stop_quote", "stop_receipt"):
        assert [code for code, _ in replies] == [403, 200, 200, 200, 403]
        assert _chat_events(chat_id, "turn_done")[-1]["status"] == "aborted"
    else:
        assert [code for code, _ in replies] == [403, *([200] * (len(replies) - 1))]
    assert {row["name"] for row in replies[2][1]["result"]["tools"]} >= {"generate_image", "quote_plan"}
    assert [row["kind"] for row in _chat_events(chat_id, "turn_ask")] == {
        "retry": ["plan_quote", "plan_quote"],
        "ask_run": ["run_approval", "plan_quote"],
        "ask_cancel": ["run_approval"],
        "parallel_cap": ["plan_quote"],
        "stop_quote": ["plan_quote"],
        "stop_receipt": ["plan_quote"],
    }[mode]
    expected_submits = {"retry": 2, "ask_run": 1, "ask_cancel": 0, "parallel_cap": 1,
                        "stop_quote": 0, "stop_receipt": 1}[mode]
    assert len(_commands(chat_id)) == expected_submits
    assert len(ws["submits"]) == expected_submits
    [run] = store.list_runs(chat_id=chat_id)
    assert run["lease_owner"] is None
    usage = store.list_usage_events(run_id=run["id"])
    assert [row["status"] for row in usage] == {
        "retry": ["unknown", "done"], "ask_run": ["unknown"], "ask_cancel": [], "parallel_cap": ["done"],
        "stop_quote": [], "stop_receipt": ["unknown"],
    }[mode]
    if usage and usage[0]["status"] == "unknown":
        assert usage[0]["amount_usd"] is None

    assert header.get(MCP_TURN_HEADER)
    previous_header = dict(header)

    async def reject_previous_turn():
        response = await bot_client.post(f"/comfyart/mcp?bot_chat={chat_id}", headers=previous_header, json={
            "jsonrpc": "2.0", "id": 20, "method": "tools/call", "params": {
                "name": "generate_image", "arguments": {"prompt": "A late image"},
            },
        })
        assert response.status == 403
        assert len(_commands(chat_id)) == expected_submits

    await reject_previous_turn()
    if mode == "ask_cancel":
        response = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={"text": "Draw a new image"})
        assert response.status == 200, await response.text()
        await _ask(bot_client, chat_id, "run_approval", "cancel", previous=approval_ask,
                   before_answer=reject_previous_turn)
        await wait_bot_done(bot_client, chat_id)
    if mode == "ask_run":
        # Give the real continue endpoint a paused checkpoint left after the ambiguous receipt.
        assert store.acquire_lease(run["id"], "fixture-pause", 10)
        assert store.save_checkpoint(run["id"], "fixture-pause", status="paused", step=run["step"], state=run["state"])
        store.release_lease(run["id"], "fixture-pause")
        response = await bot_client.post(f"/comfyart/bot/runs/{run['id']}/continue", json={"lang": "en"})
        assert response.status == 200, await response.text()
        assert (await response.json())["run_id"] == run["id"]
        await wait_bot_done(bot_client, chat_id)
        [resumed] = store.list_runs(chat_id=chat_id)
        assert resumed["id"] == run["id"] and resumed["lease_owner"] is None
        assert store.list_usage_events(run_id=run["id"]) == usage
        assert len(_chat_events(chat_id, "turn_ask")) == 2
        assert len(_commands(chat_id)) == expected_submits


@pytest.mark.parametrize("error_source", ["return", "raise"])
async def test_managed_turn_diagnostics_remove_the_current_header(bot_client, acp_runtime, monkeypatch, caplog,
                                                                 error_source):
    marker = "offline-test-acp-header-marker"
    monkeypatch.setattr(bot_turns, "secrets", SimpleNamespace(token_urlsafe=lambda _: marker))
    store = SqliteRunStore()
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    provider, _ = acp_runtime("diagnostic")

    async def fail_with_diagnostic(turn, emit, handle):
        assert turn.mcp_headers[MCP_TURN_HEADER] == marker
        diagnostic = f"Session startup failed ({marker}); adapter detail retained."
        if error_source == "raise":
            try:
                raise ValueError(f"Mock transport diagnostic ({marker})")
            except ValueError as cause:
                raise RuntimeError(diagnostic) from cause
        return TurnResult(error=diagnostic)

    monkeypatch.setattr(provider, "send", fail_with_diagnostic)
    created = await bot_client.post("/comfyart/bot/chats", json={"project": "mock-acp-project", "provider": provider.id})
    assert created.status == 200, await created.text()
    chat_id = (await created.json())["chat"]["id"]
    started = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={"text": "Hello", "lang": "en"})
    assert started.status == 200, await started.text()

    message = (await wait_bot_done(bot_client, chat_id))["messages"][-1]
    [done] = _chat_events(chat_id, "turn_done")
    [run] = store.list_runs(chat_id=chat_id)
    expected = "Session startup failed ([redacted]); adapter detail retained."
    assert message["status"] == done["status"] == run["status"] == "error"
    assert message["blocks"][-1]["text"] == done["error"] == run["status_detail"] == expected
    assert marker not in caplog.text
    if error_source == "raise":
        assert "ValueError: Mock transport diagnostic ([redacted])" in caplog.text
        assert f"RuntimeError: {expected}" in caplog.text


async def test_managed_acp_events_do_not_publish_the_turn_header(bot_client, acp_runtime, monkeypatch):
    marker = "offline-test-stream-boundary-marker"
    monkeypatch.setattr(bot_turns, "secrets", SimpleNamespace(token_urlsafe=lambda _: marker))
    monkeypatch.setattr(providers, "ensure_run_store", lambda: SqliteRunStore())
    provider, _ = acp_runtime("event-boundary")
    raw_input = {"nested": [{"diagnostic": marker, "ordinary": [True, 3]}]}
    resume = "ordinary-acp-session"
    live_resume = []
    flushed_before_match = []

    async def emit_from_decoder(turn, emit, _handle):
        assert turn.mcp_headers[MCP_TURN_HEADER] == marker
        await emit(BotEvent(t="session", id=resume))
        await emit(BotEvent(t="session", id=marker))
        live_resume.append(chat_store.get_chat(turn.chat_id)["resume_token"])
        names = {}
        updates = [
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": f"Before {marker[:14]}"}},
            {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": f"Thought {marker}."}},
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": f"{marker[14:]} after."}},
            {"sessionUpdate": "tool_call", "toolCallId": "fixture-call", "title": "read fixture", "rawInput": raw_input},
            {"sessionUpdate": "tool_call_update", "toolCallId": "fixture-call", "status": "failed",
             "content": [{"type": "text", "text": f"Output {marker}."}]},
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": " Ordinary o"}},
            {"sessionUpdate": "tool_call", "toolCallId": "ordinary-call", "title": "ordinary tool"},
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "f"}},
            {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "Ordinary thought."}},
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "kay."}},
        ]
        for update in updates:
            if isinstance(provider, _acp_provider.AcpProvider):
                await provider._on_update(update, emit, names, prompting=True)
            else:
                await provider._on_update(update, emit, names)
        assert raw_input["nested"][0]["diagnostic"] == marker
        await emit(BotEvent(t="delta", text=f" Overflow {marker[:14]}"))
        for i in range(18):
            await emit(BotEvent(t="notify", text=f"Notice {i}."))
        flushed_before_match.append(any(event["block"]["text"] == "Notice 0."
                                        for event in _chat_events(turn.chat_id, "turn_notify")))
        await emit(BotEvent(t="delta", text=f"{marker[14:]} masked."))
        await emit(BotEvent(t="delta", text=f" Large {marker[:14]}"))
        await emit(BotEvent(t="notify", text="Large notice.", input={"fixture": "x" * 66_000}))
        flushed_before_match.append(any(event["block"]["text"] == "Large notice."
                                        for event in _chat_events(turn.chat_id, "turn_notify")))
        await emit(BotEvent(t="delta", text=f"{marker[14:]} masked."))
        return TurnResult(resume_token=resume, error="Ordinary final error.")

    monkeypatch.setattr(provider, "send", emit_from_decoder)
    created = await bot_client.post("/comfyart/bot/chats", json={"project": "mock-acp-project", "provider": provider.id})
    assert created.status == 200, await created.text()
    chat_id = (await created.json())["chat"]["id"]
    started = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={"text": "Hello", "lang": "en"})
    assert started.status == 200, await started.text()

    message = (await wait_bot_done(bot_client, chat_id))["messages"][-1]
    live = [event for channel, event in SENT if channel == "comfyart-bot" and event.get("chat_id") == chat_id]
    public_json = json.dumps([message, live])
    assert marker not in public_json and marker[14:] not in public_json
    assert "".join(event["text"] for event in live if event["event"] == "turn_delta") == (
        "Before [redacted] after. Ordinary ofkay. Overflow [redacted] masked. Large [redacted] masked.")
    ordinary_start = next(index for index, event in enumerate(live) if event.get("text", "").startswith(" Ordinary"))
    assert [(event["event"], event.get("text", event.get("id"))) for event in live[ordinary_start:ordinary_start + 5]] == [
        ("turn_delta", " Ordinary o"), ("turn_tool_use", "ordinary-call"), ("turn_delta", "f"),
        ("turn_thinking", "Ordinary thought."), ("turn_delta", "kay."),
    ]
    [ordinary_index] = [index for index, block in enumerate(message["blocks"]) if block.get("text") == " Ordinary o"]
    ordinary = message["blocks"][ordinary_index:ordinary_index + 5]
    assert [block["type"] for block in ordinary] == ["text", "tool_use", "text", "thinking", "text"]
    assert ordinary[1]["id"] == "ordinary-call" and ordinary[2]["text"] == "f"
    assert ordinary[3]["text"] == "Ordinary thought." and ordinary[4]["text"].startswith("kay.")
    assert _chat_events(chat_id, "turn_thinking")[0]["text"] == "Thought [redacted]."
    tool_use = next(event for event in _chat_events(chat_id, "turn_tool_use") if event["id"] == "fixture-call")
    [tool_result] = _chat_events(chat_id, "turn_tool_result")
    assert tool_use["id"] == tool_result["id"] == "fixture-call"
    assert tool_use["input"] == {"nested": [{"diagnostic": "[redacted]", "ordinary": [True, 3]}]}
    assert tool_result["text"] == "Output [redacted]." and tool_result["status"] == "error"
    assert live_resume == [resume] and message["resume_token_after"] == resume
    assert flushed_before_match == [True, True]
