"""The built-in agent binds one durable admission across its private MCP HTTP request."""

import asyncio
import contextvars
import json

import pytest

from ComfyArt.api import auto_models, bot_turns, chat_store, mcp, paid_guard, providers
from ComfyArt.api.mcp_tools import _context, canvas
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot import agent_loop
from ComfyArt.bot.llm_scope_activation import no_auxiliary_redirects
from ComfyArt.bot.mcp_image_run import McpImageRun
from ComfyArt.bot.providers import TurnHandle, TurnRequest


@pytest.fixture
def usage_context(monkeypatch):
    """Use the shared command seam when present, or probe it on the isolated MCP patch."""
    context = getattr(_context, "APPROVED_LOCAL_USAGE", None)
    if context is None:
        context = contextvars.ContextVar("test_approved_local_usage", default=None)
        monkeypatch.setattr(_context, "APPROVED_LOCAL_USAGE", context, raising=False)
    return context


@pytest.fixture
def provider():
    return providers.AgentLlmProvider(base_url=lambda: "")


@pytest.fixture
def local_run(bot_client, monkeypatch):
    project = "local-usage-project"
    chat = chat_store.create_chat(user="default", project=project, provider="local-llm")
    chat_id = chat["id"]
    handle, store = TurnHandle(), SqliteRunStore()
    turn = TurnRequest(chat_id=chat_id, user_text="Create a visual", lang="en", project_id=project,
                       mcp_endpoint=str(bot_client.make_url(f"/comfyart/mcp?bot_chat={chat_id}")))
    context = McpImageRun.open(turn, handle, store, "local-admission-message")
    state = bot_turns._TurnState(handle, chat_id, "local-admission-message")
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat_id, state)
    paid_guard.begin_turn(chat_id, text=turn.user_text, provider_text=turn.user_text, lang="en")

    async def price(_name, _args):
        return .04

    context.run.pricer = price
    yield turn, handle, context.run, store
    context.close("done")
    paid_guard.end_turn(chat_id)


def rpc(name, args):
    return {"jsonrpc": "2.0", "id": f"call-{name}", "method": "tools/call",
            "params": {"name": name, "arguments": args}}


def install_tool(monkeypatch, name, usage_context):
    calls = []

    async def submit(args):
        calls.append((args, usage_context.get()))
        return {"ids": ["shape:local-paid"], "submitted": True}

    monkeypatch.setitem(mcp.TOOLS[name], "handler", submit)
    return calls


async def emit_paid(provider, bot_client, local_run, tool, args, model_call_id):
    turn, handle, run, _store = local_run

    async def discard(_event):
        pass

    return await provider._emit_mcp(
        {"name": tool, "args": args, "id": model_call_id, "cached": False, "skill_key": None},
        session=bot_client.session, turn=turn, emit=discard, handle=handle, done=[], lang="en",
        skill_cache={}, llm_model="test-model", run=run,
    )


@pytest.mark.parametrize("tool", ["generate_image", "animate_image"])
async def test_local_admission_reaches_tool_and_reuses_one_paid_key(
        bot_client, local_run, usage_context, provider, monkeypatch, tool):
    turn, _handle, run, store = local_run
    calls = install_tool(monkeypatch, tool, usage_context)
    args = {"prompt": "A still source", **({"id": "shape:source"} if tool == "animate_image" else {})}
    normal_post = provider._request_auxiliary_json
    request_count = 0

    async def observe_http(purpose, session, method, url, *, headers, json_body, timeout):
        nonlocal request_count
        request_count += 1
        assert purpose == "mcp_call" and method == "POST" and url == turn.mcp_endpoint
        assert headers[mcp.INTERNAL_HEADER] == mcp.INTERNAL_TOKEN
        assert headers[mcp.LOCAL_ADMISSION_HEADER] not in json.dumps(json_body)
        assert no_auxiliary_redirects()
        assert json_body == rpc(tool, args)
        assert len(store.list_usage_events(run_id=run.run_id)) == 1
        return await normal_post(purpose, session, method, url, headers=headers, json_body=json_body, timeout=timeout)

    monkeypatch.setattr(provider, "_request_auxiliary_json", observe_http)
    [message] = await emit_paid(provider, bot_client, local_run, tool, args, "one-paid-call")
    [persisted] = store.list_usage_events(run_id=run.run_id)
    assert json.loads(message["content"])["ids"] == ["shape:local-paid"]
    assert persisted["status"] == "done"
    assert calls == [(args, (run.run_id, persisted["id"]))]
    await emit_paid(provider, bot_client, local_run, tool, args, "one-paid-call")
    assert request_count == 1 and len(calls) == 1

    # An ordinary internal MCP call carries no receipt from the previous request.
    plain = await bot_client.post(f"/comfyart/mcp?bot_chat={turn.chat_id}", json=rpc(tool, args),
                                  headers=provider._mcp_headers())
    assert plain.status == 200
    assert calls[-1] == (args, None)


async def test_local_admission_rejects_wrong_scope_lease_payload_and_replay(
        bot_client, local_run, usage_context, provider, monkeypatch):
    turn, handle, run, store = local_run
    tool, args, call_id = "generate_image", {"prompt": "same prompt"}, "paid-scope"
    calls = install_tool(monkeypatch, tool, usage_context)
    [decision, *_] = await agent_loop.paid_gate(run, tool, args, None, call_id=call_id)
    assert decision == "call"
    key = agent_loop.paid_key(run, tool, args, call_id)
    endpoint = f"/comfyart/mcp?bot_chat={turn.chat_id}"
    expected = rpc(tool, args)
    other = chat_store.create_chat(user="default", project=turn.project_id, provider="local-llm")

    async def denied(path, request, headers):
        response = await bot_client.post(path, json=request, headers=headers)
        assert response.status == 403

    with mcp.local_paid_admission(run, turn, handle, tool, args, key) as receipt:
        headers = mcp.with_local_admission(provider._mcp_headers())
        await denied(endpoint, expected, {mcp.LOCAL_ADMISSION_HEADER: headers[mcp.LOCAL_ADMISSION_HEADER]})
        await denied("/comfyart/mcp", expected, headers)
        await denied(f"/comfyart/mcp?bot_chat={other['id']}", expected, headers)
        await denied(endpoint, rpc("animate_image", args), headers)
        await denied(endpoint, rpc(tool, {"prompt": "changed prompt"}), headers)
        with monkeypatch.context() as state_patch:
            state_patch.setattr(handle, "stop_requested", True)
            await denied(endpoint, expected, headers)
        with monkeypatch.context() as state_patch:
            state_patch.setitem(bot_turns.ACTIVE_TURNS, turn.chat_id,
                                bot_turns._TurnState(TurnHandle(), turn.chat_id, "new-message"))
            await denied(endpoint, expected, headers)
        store.release_lease(run.run_id, run.lease_owner)
        await denied(endpoint, expected, headers)
        assert not receipt.claimed and calls == []
        assert store.acquire_lease(run.run_id, run.lease_owner, 30)
        result = await bot_client.post(endpoint, json=expected, headers=headers)
        assert result.status == 200 and not (await result.json())["result"]["isError"]
        assert receipt.claimed and calls == [(args, (run.run_id, receipt.event_id))]
        await denied(endpoint, expected, headers)
    assert len(calls) == 1 and not mcp._local_admissions


@pytest.mark.parametrize("tool", ["generate_image", "animate_image"])
async def test_lost_authenticated_reply_debits_unknown_without_second_dispatch(
        bot_client, local_run, usage_context, provider, monkeypatch, tool):
    _turn, _handle, run, store = local_run
    calls = install_tool(monkeypatch, tool, usage_context)
    request = provider._request_auxiliary_json

    async def disconnect(*args, **kwargs):
        await request(*args, **kwargs)
        raise asyncio.TimeoutError

    monkeypatch.setattr(provider, "_request_auxiliary_json", disconnect)
    args = {"prompt": "Potentially accepted", **({"id": "shape:source"} if tool == "animate_image" else {})}
    [message] = await emit_paid(provider, bot_client, local_run, tool, args, "lost-transport")
    assert "unknown" in message["content"].lower()
    [event] = store.list_usage_events(run_id=run.run_id)
    assert event["status"] == "unknown" and event["amount_usd"] is None
    assert run.pending_stop is not None
    await emit_paid(provider, bot_client, local_run, tool, args, "lost-transport")
    await emit_paid(provider, bot_client, local_run, tool, args, "retry-with-new-model-call-id")
    assert len(calls) == len(store.list_usage_events(run_id=run.run_id)) == 1


async def test_confirmed_fallback_carries_only_its_own_paid_admission(
        bot_client, local_run, usage_context, provider, monkeypatch):
    turn, handle, run, store = local_run
    calls = install_tool(monkeypatch, "generate_image", usage_context)

    async def confirm(*_args, **_kwargs):
        return True

    async def discard(_event):
        pass

    monkeypatch.setattr(paid_guard, "fallback_allowed", lambda *_: True)
    monkeypatch.setattr(auto_models, "fallback_kind_eligible", lambda _kind: True)
    monkeypatch.setattr(canvas, "_fallback_choice", lambda *_: {"model": "fallback-image"})
    monkeypatch.setattr(provider, "_confirm_fallback", confirm)
    monkeypatch.setattr(provider, "_confirm_fallback_quote", confirm)
    args = {"prompt": "A fallback with a new confirmation", "model": "failed-image"}
    failure = json.dumps({"status": "failed", "kind": "http", "model": "failed-image", "error": "500"})
    await provider._maybe_model_fallback(
        bot_client.session, turn.mcp_endpoint, handle, discard, "en", [], [], turn.chat_id,
        "generate_image", args, failure, {}, run=run, turn=turn,
    )

    [event] = store.list_usage_events(run_id=run.run_id)
    assert event["status"] == "done" and event["call_id"].endswith("fb-failed-image-0")
    assert calls == [({**args, "fallback_for": "failed-image"}, (run.run_id, event["id"]))]


async def test_local_animation_keeps_billing_unknown_after_browser_reply_is_lost(
        bot_client, local_run, provider, monkeypatch):
    from ComfyArt.api.mcp_commands import BrowserReplyUncertain

    _turn, _handle, run, store = local_run
    attempts = []

    async def browser_timeout(action, args, project, timeout, **kw):
        attempts.append(action)
        raise BrowserReplyUncertain("The browser did not confirm the media task.")

    monkeypatch.setattr(canvas, "submit_command", browser_timeout)
    args = {"id": "shape:source", "prompt": "The approved still moves"}
    [message] = await emit_paid(provider, bot_client, local_run, "animate_image", args, "lost-browser")
    assert json.loads(message["content"].removeprefix("[tool error] "))["possibly_billed"] is True
    [event] = store.list_usage_events(run_id=run.run_id)
    assert event["status"] == "unknown" and event["amount_usd"] is None
    assert run.pending_stop is not None and attempts == ["animate_image"]
