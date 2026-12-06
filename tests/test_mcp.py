from __future__ import annotations

import asyncio
import json

import pytest

from conftest import SENT, write_settings
from server import PromptServer

from ComfyArt.api import chat_store, mcp, mcp_commands
from ComfyArt.api.mcp_tools import bot_tools
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState
from ComfyArt.bot.guide import CORE_MCP_TOOLS
from ComfyArt.bot.providers import TurnHandle


async def _open(client, project="p", tab="tab-1", *, wait_reattach=False):
    PromptServer.instance.sockets[tab] = object()
    page = {"client_id": tab, "project": project}
    if wait_reattach:
        page["wait_reattach"] = True
    await client.post("/comfyart/mcp_page", json=page)


def _rpc(method, params=None, rid=1):
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}


async def _answer_commands(client, reply):
    for _ in range(200):
        commands = [d for e, d in SENT if e == "comfyart-mcp-command"]
        if commands:
            SENT.clear()
            for c in commands:
                await client.post("/comfyart/mcp_command_result", json={"command_id": c["id"], **reply(c)})
            return commands
        await asyncio.sleep(0.01)
    raise AssertionError("no command was sent")


async def test_mcp_is_off_by_default(bot_client):
    write_settings(**{"enable-mcp": False})
    resp = await bot_client.post("/comfyart/mcp", json=_rpc("tools/list"))
    assert resp.status == 403


async def test_original_agent_tools_are_kept(bot_client):
    # #74: every upstream agent tool stays; sound effects and the ComfyUI workflow tools are kept
    from ComfyArt.bot.guide import AGENT_GUIDE, COMFY_MCP_ALLOWED_TOOLS
    tools = (await (await bot_client.post("/comfyart/mcp", json=_rpc("tools/list"))).json())["result"]["tools"]
    by_name = {t["name"]: t for t in tools}
    assert "generate_sound_effect" in by_name and "generate_sound_effect" in CORE_MCP_TOOLS
    assert "generate_sound_effect" in AGENT_GUIDE
    assert "Comfy Cloud" not in by_name["text_to_speech"]["description"]
    kept = {"validate_workflow", "search_templates", "get_template", "list_workflow_slots", "list_workflow_notes", "workflow_deps", "node_dependencies"}
    assert kept <= set(COMFY_MCP_ALLOWED_TOOLS)


async def test_tools_list_matches_the_core_list(bot_client):
    tools = (await (await bot_client.post("/comfyart/mcp", json=_rpc("tools/list"))).json())["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == set(CORE_MCP_TOOLS) - set(bot_tools.TOOLS)
    chat = chat_store.create_chat(user="default", project="p", provider="codex")
    with_chat = await (await bot_client.post(f"/comfyart/mcp?bot_chat={chat['id']}", json=_rpc("tools/list"))).json()
    assert set(bot_tools.TOOLS) <= {t["name"] for t in with_chat["result"]["tools"]}


async def test_canvas_tool_is_relayed_to_the_project_page(bot_client):
    await _open(bot_client, "other", "tab-0")
    await _open(bot_client, "proj-7")
    chat = chat_store.create_chat(user="default", project="proj-7", provider="codex")
    call = asyncio.create_task(bot_client.post(f"/comfyart/mcp?bot_chat={chat['id']}",
                                               json=_rpc("tools/call", {"name": "get_canvas", "arguments": {}})))
    commands = await _answer_commands(bot_client, lambda c: {"ok": True, "result": {"shapes": [], "page": "page:1"}})
    data = await (await call).json()
    assert commands[0]["action"] == "get_canvas" and commands[0]["project"] == "proj-7" and commands[0]["_sid"] == "tab-1"
    assert data["result"]["isError"] is False
    assert '"page": "page:1"' in data["result"]["content"][0]["text"]


async def test_view_canvas_png_becomes_an_image_block(bot_client):
    await _open(bot_client)
    call = asyncio.create_task(bot_client.post("/comfyart/mcp", json=_rpc("tools/call", {"name": "view_canvas", "arguments": {}})))
    await _answer_commands(bot_client, lambda c: {"ok": True, "result": {"width": 4, "png": "QUJD"}})
    content = (await (await call).json())["result"]["content"]
    assert content[1] == {"type": "image", "data": "QUJD", "mimeType": "image/png"}
    assert "png" not in content[0]["text"]


async def test_list_models_is_served_by_the_backend(bot_client, monkeypatch):
    from ComfyArt.api import wavespeed

    async def no_catalog(refresh=False):
        raise wavespeed.WaveSpeedError("offline")

    monkeypatch.setattr(wavespeed, "catalog", no_catalog)
    await _open(bot_client)
    res = await bot_client.post("/comfyart/mcp", json=_rpc("tools/call", {"name": "list_models", "arguments": {}}))
    content = (await res.json())["result"]["content"]
    assert len(content) == 1 and '"text_to_image"' in content[0]["text"]


async def test_page_errors_come_back_as_tool_errors(bot_client):
    await _open(bot_client)
    call = asyncio.create_task(bot_client.post("/comfyart/mcp", json=_rpc("tools/call", {"name": "focus", "arguments": {"ids": ["x"]}})))
    await _answer_commands(bot_client, lambda c: {"ok": False, "error": "no shape x"})
    result = (await (await call).json())["result"]
    assert result["isError"] is True and "no shape x" in result["content"][0]["text"]


async def _wait_command():
    for _ in range(100):
        commands = [data for event, data in SENT if event == mcp_commands.COMMAND_EVENT]
        if commands:
            assert len(commands) == 1 and commands[0]["action"] == "wait_generation"
            SENT.clear()
            return commands[0]
        await asyncio.sleep(0.01)
    pytest.fail("no wait command was sent")


async def _wait_from_chat(client, chat_id, *, internal=True, timeout=4):
    response = await client.post(f"/comfyart/mcp?bot_chat={chat_id}",
                                 headers={mcp.INTERNAL_HEADER: mcp.INTERNAL_TOKEN} if internal else {},
                                 json=_rpc("tools/call", {"name": "wait_generation", "arguments": {
                                     "ids": ["shape:held"], "timeout_s": timeout}}))
    return (await response.json())["result"]


async def _announce_wait(client, tab, project, command, user="default", token=None, *, wait_reattach=True):
    PromptServer.instance.sockets[tab] = object()
    claim = {"command_id": command["id"], "token": command["wait_continuation"] if token is None else token}
    response = await client.post("/comfyart/mcp_page", headers={"Comfy-User": user}, json={
        "client_id": tab, "project": project, "continue_waits": [claim], "wait_reattach": wait_reattach,
    })
    assert response.ok
    return (await response.json())["waiting_for_disconnect"]


def _wait_result(command, tab, status="done"):
    return {"command_id": command["id"], "client_id": tab, "project": command["project"],
            "action": "wait_generation", "ok": True, "result": {"status": "done", "results": [
                {"id": "shape:held", "status": status},
            ]}}


@pytest.mark.parametrize("outcome", ["done", "unavailable-holder", "stop", "new-turn"])
async def test_wait_only_reattaches_to_verified_live_reload(bot_client, outcome):
    chat = chat_store.create_chat(user="default", project="p", provider="local-llm")
    cid = chat["id"]
    handle = TurnHandle()
    ACTIVE_TURNS[cid] = _TurnState(handle, cid, "original-message")
    await _open(bot_client, "p", "origin", wait_reattach=True)
    PromptServer.instance.sockets["alice"] = object()
    await bot_client.post("/comfyart/mcp_page", headers={"Comfy-User": "alice"},
                          json={"client_id": "alice", "project": "p"})
    call = asyncio.create_task(_wait_from_chat(bot_client, cid))
    try:
        old = await _wait_command()
        assert old["_sid"] == "origin" and old["chat"] == cid
        assert await _announce_wait(bot_client, "replacement", "p", old) == [old["id"]]
        assert not SENT
        PromptServer.instance.sockets.pop("origin")
        assert not await _announce_wait(bot_client, "different-project", "other", old)
        assert not await _announce_wait(bot_client, "alice", "p", old, user="alice")
        assert not await _announce_wait(bot_client, "sibling", "p", old, token="wrong-token")
        assert not await _announce_wait(bot_client, "legacy", "p", old, wait_reattach=False)
        assert not SENT
        assert not await _announce_wait(bot_client, "replacement", "p", old)
        resumed = await _wait_command()
        assert resumed["id"] != old["id"] and resumed["_sid"] == "replacement" and resumed["chat"] == cid
        assert resumed["args"]["ids"] == old["args"]["ids"] == ["shape:held"]
        assert "wait_continuation" not in resumed
        assert not await _announce_wait(bot_client, "sibling", "p", old)
        assert not SENT
        expired = await bot_client.post("/comfyart/mcp_command_result", json=_wait_result(old, "origin"))
        assert (await expired.json())["reason"] == "unknown or expired command"
        denied = await bot_client.post("/comfyart/mcp_command_result", json=_wait_result(resumed, "sibling"))
        assert denied.status == 403
        if outcome == "stop":
            handle.stop_requested = True
        elif outcome == "new-turn":
            ACTIVE_TURNS[cid] = _TurnState(TurnHandle(), cid, "replacement-message")
        result = _wait_result(resumed, "replacement", "unknown id" if outcome == "unavailable-holder" else "done")
        response = await bot_client.post("/comfyart/mcp_command_result", json=result)
        if outcome in {"done", "unavailable-holder"}:
            assert (await response.json())["ok"]
        else:
            assert response.status == 403
        actual = await asyncio.wait_for(call, timeout=2)
        assert actual["isError"] is (outcome != "done")
        if outcome == "done":
            assert json.loads(actual["content"][0]["text"])["results"][0]["id"] == "shape:held"
        else:
            assert mcp_commands.mandatory_browser_stop(actual["content"][0]["text"])
        duplicate = await bot_client.post("/comfyart/mcp_command_result", json=result)
        assert (await duplicate.json())["reason"] == "unknown or expired command"
        assert not SENT
    finally:
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)
        ACTIVE_TURNS.pop(cid, None)


@pytest.mark.parametrize("internal, wait_reattach", [(False, True), (True, False)], ids=["unmanaged", "legacy-page"])
async def test_unmanaged_or_legacy_wait_keeps_its_original_envelope(bot_client, internal, wait_reattach):
    chat = chat_store.create_chat(user="default", project="p", provider="local-llm")
    cid = chat["id"]
    ACTIVE_TURNS[cid] = _TurnState(TurnHandle(), cid, "message")
    await _open(bot_client, "p", "origin", wait_reattach=wait_reattach)
    call = asyncio.create_task(_wait_from_chat(bot_client, cid, internal=internal))
    try:
        cmd = await _wait_command()
        assert "wait_continuation" not in cmd
        result = _wait_result(cmd, "origin")["result"]
        response = await bot_client.post("/comfyart/mcp_command_result", json={
            "command_id": cmd["id"], "ok": True, "result": result,
        })
        assert (await response.json())["ok"]
        assert not (await call)["isError"]
    finally:
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)
        ACTIVE_TURNS.pop(cid, None)


@pytest.mark.parametrize("stop", [True, False], ids=["stop", "new-turn"])
async def test_original_wait_stops_without_a_replacement(bot_client, stop):
    chat = chat_store.create_chat(user="default", project="p", provider="local-llm")
    cid = chat["id"]
    handle = TurnHandle()
    ACTIVE_TURNS[cid] = _TurnState(handle, cid, "message")
    await _open(bot_client, "p", "origin", wait_reattach=True)
    call = asyncio.create_task(_wait_from_chat(bot_client, cid))
    try:
        original = await _wait_command()
        if stop:
            handle.stop_requested = True
        else:
            ACTIVE_TURNS[cid] = _TurnState(TurnHandle(), cid, "replacement-message")
        denied = await bot_client.post("/comfyart/mcp_command_result", json=_wait_result(original, "origin"))
        assert not (await denied.json())["ok"]
        result = await asyncio.wait_for(call, timeout=2)
        assert result["isError"] and mcp_commands.mandatory_browser_stop(result["content"][0]["text"])
        PromptServer.instance.sockets.pop("origin")
        assert not await _announce_wait(bot_client, "replacement", "p", original)
        assert not SENT
    finally:
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)
        ACTIVE_TURNS.pop(cid, None)


@pytest.mark.parametrize("matching", [True, False], ids=["unknown-holder", "different-holder"])
async def test_original_wait_receipt_checks_requested_holder(bot_client, matching):
    chat = chat_store.create_chat(user="default", project="p", provider="local-llm")
    cid = chat["id"]
    ACTIVE_TURNS[cid] = _TurnState(TurnHandle(), cid, "message")
    await _open(bot_client, "p", "origin", wait_reattach=True)
    call = asyncio.create_task(_wait_from_chat(bot_client, cid))
    try:
        original = await _wait_command()
        result = _wait_result(original, "origin", "unknown id" if matching else "done")
        if not matching:
            result["result"]["results"][0]["id"] = "shape:other"
        await bot_client.post("/comfyart/mcp_command_result", json=result)
        actual = await asyncio.wait_for(call, timeout=2)
        assert actual["isError"] is (not matching)
        if matching:
            (row,) = json.loads(actual["content"][0]["text"])["results"]
            assert row["id"] == row["job_id"] == "shape:held" and row["status"] == "unknown id"
    finally:
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)
        ACTIVE_TURNS.pop(cid, None)


async def test_wait_reattaches_with_the_original_deadline(bot_client, monkeypatch):
    monkeypatch.setattr(mcp_commands, "WAIT_REPLY_GRACE_S", 1)
    chat = chat_store.create_chat(user="default", project="p", provider="local-llm")
    cid = chat["id"]
    ACTIVE_TURNS[cid] = _TurnState(TurnHandle(), cid, "message")
    await _open(bot_client, "p", "origin", wait_reattach=True)
    call = asyncio.create_task(_wait_from_chat(bot_client, cid, timeout=2))
    try:
        original = await _wait_command()
        await asyncio.sleep(1.45)
        PromptServer.instance.sockets.pop("origin")
        assert not await _announce_wait(bot_client, "replacement", "p", original)
        resumed = await _wait_command()
        assert resumed["args"]["timeout_s"] == 1
        result = await asyncio.wait_for(call, timeout=2.1)
        assert result["isError"] and mcp_commands.mandatory_browser_stop(result["content"][0]["text"])
        expired = await bot_client.post("/comfyart/mcp_command_result", json=_wait_result(resumed, "replacement"))
        assert (await expired.json())["reason"] == "unknown or expired command"
    finally:
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)
        ACTIVE_TURNS.pop(cid, None)


async def test_paid_browser_command_is_not_repeated_on_reload(bot_client):
    await _open(bot_client, "p", "origin")
    command = asyncio.create_task(mcp_commands.submit_command("generate_image", {"prompt": "test"}, "p", timeout=0.4))
    try:
        await asyncio.sleep(0)
        (original,) = [data for event, data in SENT if event == mcp_commands.COMMAND_EVENT]
        assert original["action"] == "generate_image" and "wait_continuation" not in original
        PromptServer.instance.sockets.pop("origin")
        assert not await _announce_wait(bot_client, "replacement", "p", original, token="unissued")
        with pytest.raises(mcp_commands.BrowserReplyUncertain, match="closed before"):
            await command
        assert [data for event, data in SENT if event == mcp_commands.COMMAND_EVENT] == [original]
    finally:
        command.cancel()
        await asyncio.gather(command, return_exceptions=True)


async def test_no_open_page_fails_at_once():
    try:
        await mcp_commands.submit_command("get_canvas", {}, "p", timeout=5)
    except ValueError as e:
        assert "not open in any browser tab" in str(e)
    else:
        raise AssertionError("expected an error")


async def test_without_a_project_several_open_projects_are_ambiguous(bot_client):
    await _open(bot_client, "a", "tab-a")
    await _open(bot_client, "b", "tab-b")
    try:
        await mcp_commands.submit_command("get_canvas", {}, "", timeout=5)
    except ValueError as e:
        assert "several ComfyArt projects" in str(e)
    else:
        raise AssertionError("expected an error")


async def test_slow_page_times_out_without_claiming_it_is_closed(bot_client):
    await _open(bot_client)
    try:
        await mcp_commands.submit_command("get_canvas", {}, "p", timeout=0.05)
    except mcp_commands.BrowserReplyUncertain as e:
        assert "may still complete" in str(e)
    else:
        raise AssertionError("expected a timeout")


async def test_missing_page_returns_a_prerequisite_error_without_a_send(bot_client):
    response = await bot_client.post("/comfyart/mcp?project=absent", json=_rpc(
        "tools/call", {"name": "generate_image", "arguments": {"prompt": "a test image"}}))
    outcome = (await response.json())["result"]
    assert outcome["isError"] is True
    assert mcp_commands.mandatory_browser_stop(outcome["content"][0]["text"])
    assert not [data for event, data in SENT if event == mcp_commands.COMMAND_EVENT]


async def test_generation_asks_first_when_the_chat_runs_in_ask_mode(bot_client):
    chat = chat_store.create_chat(user="default", project="p", provider="codex", run_mode="ask")
    msg = chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[], status="streaming")
    ACTIVE_TURNS[chat["id"]] = _TurnState(TurnHandle(), chat["id"], msg["id"])
    call = asyncio.create_task(bot_client.post(f"/comfyart/mcp?bot_chat={chat['id']}", json=_rpc(
        "tools/call", {"name": "generate_image", "arguments": {"prompt": "a cat"}})))
    for _ in range(200):
        asks = [d for e, d in SENT if e == "comfyart-bot" and d["event"] == "turn_ask"]
        if asks:
            break
        await asyncio.sleep(0.01)
    assert asks[0]["kind"] == "run_approval" and "a cat" in asks[0]["prompt"]
    await bot_client.post(f"/comfyart/bot/chats/{chat['id']}/asks/{asks[0]['ask_id']}/answer", json={"selected": ["cancel"]})
    result = (await (await call).json())["result"]
    assert '"declined"' in result["content"][0]["text"]
    assert not [d for e, d in SENT if e == "comfyart-mcp-command"]
    ACTIVE_TURNS.clear()
