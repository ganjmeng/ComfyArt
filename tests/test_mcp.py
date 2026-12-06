from __future__ import annotations

import asyncio
import json

import pytest

from conftest import SENT, write_settings
from server import PromptServer

from ComfyArt.api import chat_store, mcp, mcp_commands, paid_guard
from ComfyArt.api.mcp_tools import bot_tools
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState
from ComfyArt.bot.guide import CORE_MCP_TOOLS
from ComfyArt.bot.providers import TurnHandle


async def _open(client, project="p", tab="tab-1"):
    PromptServer.instance.sockets[tab] = object()
    await client.post("/comfyart/mcp_page", json={"client_id": tab, "project": project})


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


async def test_paid_source_receipt_requires_the_dispatched_page(bot_client):
    await _open(bot_client, "other", "tab-other")
    await _open(bot_client, "p", "tab-owner")
    pending = asyncio.create_task(mcp_commands.submit_command(
        "wait_generation", {"ids": ["shape:holder"], "_approved_receipt": True}, "p", timeout=2))
    try:
        for _ in range(100):
            if SENT:
                break
            await asyncio.sleep(0.01)
        assert SENT
        _, command = SENT[-1]
        result = {"results": [{"id": "shape:holder", "status": "done"}]}
        envelope = {"command_id": command["id"], "action": "wait_generation", "ok": True, "result": result}
        rejected = await bot_client.post("/comfyart/mcp_command_result", json={
            **envelope, "client_id": "tab-other", "project": "p"})
        assert rejected.status == 403 and not pending.done()
        accepted = await bot_client.post("/comfyart/mcp_command_result", json={
            **envelope, "client_id": "tab-owner", "project": "p"})
        assert accepted.status == 200 and await pending == result
    finally:
        if not pending.done():
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)


@pytest.mark.parametrize("replace_turn", [False, True], ids=["current-turn", "older-turn"])
async def test_only_requested_approved_holder_can_refund_a_paid_unit(bot_client, replace_turn):
    await _open(bot_client)
    chat = chat_store.create_chat(user="default", project="p", provider="local-llm")
    chat_id = chat["id"]
    requested = "shape:requested"
    other = "shape:other-paid-row"
    full = {"requested-row": 1, "other-row": 1}
    refunded = {"requested-row": 0, "other-row": 1}
    calls = []

    def start_turn():
        guard = paid_guard.begin_turn(chat_id, text="Draw two images", provider_text="", lang="en")
        for item, holder in (("requested-row", requested), ("other-row", other)):
            guard.plan_item = item
            paid_guard.after_call(chat_id, "generate_image", {"count": 1}, {"ids": [holder]}, True)
        assert guard.used == full
        return guard

    async def start_wait():
        call = asyncio.create_task(bot_client.post(
            f"/comfyart/mcp?bot_chat={chat_id}",
            headers={mcp.INTERNAL_HEADER: mcp.INTERNAL_TOKEN},
            json=_rpc("tools/call", {
                "name": "wait_generation",
                "arguments": {"ids": [requested], "timeout_s": 1, "_approved_receipt": True},
            }),
        ))
        calls.append(call)
        for _ in range(100):
            commands = [command for event, command in SENT if event == mcp_commands.COMMAND_EVENT]
            if commands:
                SENT.clear()
                command, = commands
                assert (command["action"], command["project"], command["_sid"], command["args"]["ids"]) == (
                    "wait_generation", "p", "tab-1", [requested],
                )
                return call, command
            await asyncio.sleep(0.01)
        pytest.fail("the real wait handler did not send a command to the browser")

    async def reply(command, holder):
        return await bot_client.post("/comfyart/mcp_command_result", json={
            "command_id": command["id"],
            "client_id": command["_sid"],
            "project": command["project"],
            "action": command["action"],
            "ok": True,
            "result": {"status": "done", "results": [
                {"id": holder, "status": "error", "refunded": True, "charged": False},
            ]},
        })

    async def tool_result(call):
        response = await asyncio.wait_for(call, timeout=2)
        assert response.ok
        return (await response.json())["result"]

    async def finish_wait(call, command):
        correct = await reply(command, requested)
        assert correct.ok and (await correct.json())["ok"]
        result = await tool_result(call)
        assert not result["isError"]
        [row] = json.loads(result["content"][0]["text"])["results"]
        assert row["id"] == requested and row["refunded"] is True

    original = start_turn()
    initial_summary = original.done[:]
    try:
        pending, first_command = await start_wait()
        wrong = await reply(first_command, other)
        wrong_receipt = await wrong.json()
        if wrong_receipt.get("ok"):
            await tool_result(pending)
        assert original.used == full and not original.voided and original.done == initial_summary
        assert wrong.status == 403 and wrong_receipt == {"ok": False, "reason": "command holders changed"}
        assert not pending.done()

        current = original
        if replace_turn:
            paid_guard.end_turn(chat_id)
            current = start_turn()
        await finish_wait(pending, first_command)
        if replace_turn:
            assert original.used == current.used == full
            assert original.done == current.done == initial_summary
            assert not original.voided and not current.voided
            fresh, new_command = await start_wait()
            await finish_wait(fresh, new_command)
        assert current.used == refunded and current.voided == {requested}
        assert len(current.done) == len(initial_summary) + 1

        duplicate, duplicate_command = await start_wait()
        await finish_wait(duplicate, duplicate_command)
        assert duplicate_command["id"] != first_command["id"]
        assert current.used == refunded and current.voided == {requested}
    finally:
        for task in calls:
            task.cancel()
        await asyncio.gather(*calls, return_exceptions=True)
        paid_guard.end_turn(chat_id)

async def test_external_mcp_cannot_inject_dependent_approval(bot_client):
    await _open(bot_client)
    reply = await bot_client.post("/comfyart/mcp", json=_rpc("tools/call", {"name": "animate_image", "arguments": {
        "id": "shape:existing", "prompt": "Drift", "_approved_source": {"shape_id": "shape:existing"},
        "_approved_animation": {"model": "test/video", "max_usd": 1.0},
    }}))
    outcome = (await reply.json())["result"]
    assert outcome["isError"] and "Invalid approval parameters" in outcome["content"][0]["text"]
    assert not SENT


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


async def test_generation_asks_first_when_the_chat_runs_in_ask_mode(bot_client, monkeypatch):
    chat = chat_store.create_chat(user="default", project="p", provider="codex", run_mode="ask")
    msg = chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[], status="streaming")
    ACTIVE_TURNS[chat["id"]] = _TurnState(TurnHandle(), chat["id"], msg["id"])
    monkeypatch.setitem(paid_guard.TURNS, chat["id"], paid_guard.TurnGuard(lang="en", cap=4, refs=[]))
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
