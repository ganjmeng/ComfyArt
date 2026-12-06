from __future__ import annotations

import asyncio
import json

import pytest
from conftest import SENT, write_settings
from server import PromptServer

from ComfyArt.api import chat_store, mcp_commands, paid_guard, product_packaging
from ComfyArt.api.mcp_tools import bot_tools, canvas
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


async def test_generation_asks_first_when_the_chat_runs_in_ask_mode(bot_client):
    chat = chat_store.create_chat(user="default", project="p", provider="codex", run_mode="ask")
    msg = chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[], status="streaming")
    ACTIVE_TURNS[chat["id"]] = _TurnState(TurnHandle(), chat["id"], msg["id"])
    paid_guard.begin_turn(chat["id"], text="", provider_text="")
    try:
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
    finally:
        paid_guard.end_turn(chat["id"])
        ACTIVE_TURNS.pop(chat["id"], None)


@pytest.mark.parametrize("replaced", [False, True])
async def test_paid_command_cannot_reach_browser_after_turn_stops_while_awaiting_approval(
        bot_client, monkeypatch, replaced):
    await _open(bot_client)
    chat_id = chat_store.create_chat(user="default", project="p", provider="codex")["id"]
    current = paid_guard.begin_turn(chat_id, text="", provider_text="")
    entered, resume = asyncio.Event(), asyncio.Event()
    submits = []

    async def approval(_label):
        entered.set()
        await asyncio.wait_for(resume.wait(), 4)

    async def submit(*args, **kwargs):
        submits.append(args)
        return {"ids": ["mock-holder"]}

    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approval)
    monkeypatch.setattr(canvas, "submit_command", submit)
    call = asyncio.create_task(bot_client.post(f"/comfyart/mcp?bot_chat={chat_id}", json=_rpc(
        "tools/call", {"name": "generate_image", "arguments": {"prompt": "mock image"}})))
    try:
        await asyncio.wait_for(entered.wait(), 4)
        if replaced:
            paid_guard.end_turn(chat_id)
            current = paid_guard.begin_turn(chat_id, text="", provider_text="")
            expected = "Nothing was submitted or charged"
        else:
            current.stopped = current.summary()
            expected = current.stopped
    finally:
        resume.set()
    try:
        result = (await (await call).json())["result"]
        assert result["isError"] is True
        assert expected in result["content"][0]["text"]
        assert not submits and not current.used
    finally:
        paid_guard.end_turn(chat_id)


async def test_late_paid_result_does_not_count_against_replacement_turn(bot_client, monkeypatch):
    await _open(bot_client)
    chat_id = chat_store.create_chat(user="default", project="p", provider="codex")["id"]
    paid_guard.begin_turn(chat_id, text="", provider_text="")
    sent, receipt = asyncio.Event(), asyncio.Event()
    packaging_receipts = []

    async def approve(_label):
        return None

    async def submit(*args, **kwargs):
        sent.set()
        await asyncio.wait_for(receipt.wait(), 4)
        return {"ids": ["mock-holder"]}

    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approve)
    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(product_packaging, "record_submitted", packaging_receipts.append)
    call = asyncio.create_task(bot_client.post(f"/comfyart/mcp?bot_chat={chat_id}", json=_rpc(
        "tools/call", {"name": "generate_image", "arguments": {
            "prompt": "mock image", "skill": "product-to-packaging", "refs": ["shape:product"],
        }})))
    try:
        await asyncio.wait_for(sent.wait(), 4)
        paid_guard.end_turn(chat_id)
        current = paid_guard.begin_turn(chat_id, text="", provider_text="")
    finally:
        receipt.set()
    try:
        result = (await (await call).json())["result"]
        assert result["isError"] is False
        assert "mock-holder" in result["content"][0]["text"]
        assert not current.used and not current.submitted and not packaging_receipts
    finally:
        paid_guard.end_turn(chat_id)


@pytest.mark.parametrize("refund", [False, True])
async def test_packaging_late_wait_cannot_bind_or_refund_the_replacement_turn(bot_client, monkeypatch, refund):
    await _open(bot_client)
    chat_id = chat_store.create_chat(user="default", project="p", provider="codex")["id"]
    attachment = "/view?filename=fixture.png"
    text = f"Product packaging\n[Attached image 1: shape id shape:product — {attachment}. Use the shape id.]"
    paid_guard.begin_turn(chat_id, text="", provider_text=text, message_id="old-message")

    sent, receipt = asyncio.Event(), asyncio.Event()
    holder = "shape:holder"
    stale = {"id": holder, "status": "done", "placed": True, "shapes": ["shape:old-placement"]}
    if refund:
        stale = {"id": holder, "status": "failed", "refunded": True, "charged": False}
    requests = []
    waiting = 0

    async def approve(_label):
        return None

    async def submit(action, args, *_positional, **_kwargs):
        nonlocal waiting
        if action == "generate_image":
            requests.append(args)
            return {"ids": [holder]}
        waiting += 1
        if waiting == 1:
            sent.set()
            await asyncio.wait_for(receipt.wait(), 4)
            return {"results": [stale]}
        return {"results": [{"id": holder, "status": "done", "placed": True,
                             "shapes": ["shape:current-placement"]}]}

    async def tool(message, name, **arguments):
        endpoint = f"/comfyart/mcp?bot_chat={chat_id}&bot_turn={message}"
        return (await (await bot_client.post(endpoint, json=_rpc(
            "tools/call", {"name": name, "arguments": arguments}))).json())["result"]

    args = {"prompt": "product packaging", "skill": product_packaging.SKILL, "refs": [attachment]}
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approve)
    monkeypatch.setattr(canvas, "submit_command", submit)
    old = await tool("old-message", "generate_image", **args)
    assert not old["isError"]
    late_wait = asyncio.create_task(tool("old-message", "wait_generation", ids=[holder]))
    try:
        await asyncio.wait_for(sent.wait(), 4)
        paid_guard.end_turn(chat_id)
        current = paid_guard.begin_turn(chat_id, text="", provider_text=text, message_id="new-message")
        assert current.ref_aliases == {"shape:product": {attachment}}
        stale_url = await tool("old-message", "generate_image", **args)
        assert stale_url["isError"] and "Nothing was submitted or charged" in stale_url["content"][0]["text"]
        new = await tool("new-message", "generate_image", **args)
        assert not new["isError"] and json.loads(new["content"][0]["text"])["ids"] == [holder]
        assert [request["ratio"] for request in requests] == ["3:4", "3:4"]
    finally:
        receipt.set()
    try:
        assert not (await late_wait)["isError"]
        assert product_packaging.anchor_for(chat_id) == ""
        assert current.used == {"": 1} and not current.voided
        assert not (await tool("new-message", "wait_generation", ids=[holder]))["isError"]
        assert product_packaging.anchor_for(chat_id) == "shape:current-placement"
        assert current.used == {"": 1} and not current.voided
    finally:
        paid_guard.end_turn(chat_id)


async def test_packaging_stop_after_awaited_approval_leaves_role_and_ledger_untouched(bot_client, monkeypatch):
    await _open(bot_client)
    chat_id = chat_store.create_chat(user="default", project="p", provider="codex")["id"]
    guard = paid_guard.begin_turn(chat_id, text="", provider_text="", message_id="message")
    entered, released = asyncio.Event(), asyncio.Event()

    async def approval(_label):
        entered.set()
        await asyncio.wait_for(released.wait(), 4)
        return {"started": False, "pending_approval": True, "ask_id": "pending"}

    async def submit(*_args, **_kwargs):
        pytest.fail("a stopped approval must not reach the browser")

    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approval)
    monkeypatch.setattr(canvas, "submit_command", submit)
    request = asyncio.create_task(bot_client.post(f"/comfyart/mcp?bot_chat={chat_id}&bot_turn=message", json=_rpc(
        "tools/call", {"name": "generate_image", "arguments": {
            "prompt": "anchor", "skill": product_packaging.SKILL, "refs": ["shape:product"],
        }})))
    try:
        await asyncio.wait_for(entered.wait(), 4)
        guard.stopped = guard.summary()
    finally:
        released.set()
    try:
        result = (await (await request).json())["result"]
        assert result["isError"] and guard.stopped in result["content"][0]["text"]
        assert not guard.used and not guard.submitted
        assert product_packaging._live_lock(chat_id)["n"] == 0
    finally:
        paid_guard.end_turn(chat_id)
