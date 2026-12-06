"""Continue a paid board wait with the original registered browser and the real run store."""

import asyncio
from hashlib import sha256
from urllib.parse import urlencode

import pytest
from server import PromptServer

from conftest import SENT, wait_bot_done, write_settings
from ComfyArt.api import bot_turns, mcp, mcp_commands, providers
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.providers import TurnHandle, _REGISTRY
from ComfyArt.bot.run_budget import resolve_policy
from test_agent_budget_391 import Rig, reply
from test_continue_quantity_1100 import _proposal, _start
from test_mcp import _open, _rpc
from test_wavespeed import T2I, ws  # noqa: F401


@pytest.mark.parametrize("case", ["original", "gone", "foreign", "wrong-project", "missing-paid", "legacy", "stopped", "replaced"])
async def test_continue_wait_requires_the_saved_submission_and_original_page(bot_client, ws, monkeypatch, case):
    write_settings(**{"enable-mcp": True, "enable-bot": True, "bot-model-local-llm": "scripted-fixture"})
    project, client, holder = "producer-project", "producer-tab", "shape:producer-job"
    store = SqliteRunStore()
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    args = {"prompt": "Fixture direction board", "ratio": "16:9", "stage": 1, "count": 1,
            "skill": "creator-identity", "model": T2I}
    ws["prices"][T2I] = 0.04
    phase = "initial"
    index = 0

    def script(_messages, _index):
        nonlocal index
        index += 1
        if phase == "initial" and index == 1:
            return _proposal("quote_plan", {"steps": [{"tool": "generate_image", "text": "Board", "arguments": args}]}, "quote")
        if phase == "initial":
            assert index == 2
            return _proposal("generate_image", args, "generate")
        if index == 1:
            return _proposal("wait_generation", {"ids": [holder], "timeout_s": 1}, "wait")
        return reply("I checked the direction board.")

    rig = Rig(monkeypatch, script, store=store, prices={"generate_image": 0.04})
    monkeypatch.setitem(_REGISTRY, "local-llm", rig.p)
    monkeypatch.setattr(rig.p, "_run_policy", lambda: resolve_policy(
        user={"hard_cap_steps": 2 if phase == "initial" else 12}, env={}))
    monkeypatch.setattr(rig.p, "_quote_route", lambda _name, arguments, position=0: (T2I, arguments))

    async def price(_model, _args):
        return 0.04, "quote", "loopback-fixture"

    async def dispatch(_session, _endpoint, name, arguments):
        response = await bot_client.post(f"/comfyart/mcp?bot_chat={chat}", json=_rpc("tools/call", {
            "name": name, "arguments": arguments,
        }), headers={mcp.INTERNAL_HEADER: mcp.INTERNAL_TOKEN})
        item = (await response.json())["result"]
        return ("[tool error] " if item["isError"] else "") + item["content"][0]["text"], []

    monkeypatch.setattr(rig.p, "_price_one", price)
    monkeypatch.setattr(rig.p, "_mcp_call_tool", dispatch)

    async def command(action):
        for _ in range(100):
            for i, (event, payload) in enumerate(SENT):
                if event == mcp_commands.COMMAND_EVENT and payload["action"] == action:
                    SENT.pop(i)
                    return payload
            await asyncio.sleep(0.01)
        pytest.fail(f"No browser command for {action}")

    async def browser_reply(sent, data):
        return await bot_client.post("/comfyart/mcp_command_result", json={
            "command_id": sent["id"], "client_id": sent["_sid"], "project": project, "action": sent["action"],
            "ok": True, "result": data,
        })

    await _open(bot_client, project, client)
    opened = await bot_client.post("/comfyart/bot/chats", json={"provider": "local-llm", "project": project})
    chat = (await opened.json())["chat"]["id"]
    sent = await bot_client.post(f"/comfyart/bot/chats/{chat}/send", json={
        "text": "Make a creator identity board.", "lang": "en", "skill": "creator-identity",
    })
    assert sent.status == 200, await sent.text()
    await _start(bot_client, chat)
    generate = await command("generate_image")
    assert generate["_sid"] == client
    submission = await bot_client.post("/comfyart/wavespeed/run", json={
        "image_command_id": generate["id"], "image_holder_id": holder,
        "inputs": {"feature": "text_to_image", "model": T2I, "prompt": args["prompt"], "ratio": "16:9"},
    })
    assert submission.status == 200, await submission.text()
    task = (await submission.json())["prompt_id"]
    accepted = await browser_reply(generate, {"ids": [holder], "task_id": task, "submitted": True})
    assert accepted.status == 200 and (await accepted.json())["ok"]
    await wait_bot_done(bot_client, chat)
    [paused] = store.list_runs(chat_id=chat)
    assert paused["status"] == "paused" and len(ws["submits"]) == 1
    state = paused["state"]
    assert "placement" not in state["generated_choice"]["rows"][0]
    [row] = state["confirmed_image_rows"]
    assert (row["choice_holder"], row["choice_task"]) == (holder, task)
    assert "choice_client" not in row
    [paid] = state["paid"].values()
    assert paid["status"] == "done" and paid["ids"] == [holder]

    history = await bot_client.get(f"/comfyart/wavespeed/history/{task[3:]}")
    [ref] = (await history.json())[task]["outputs"]["ws"]["images"]
    src = "/api/view?" + urlencode({key: ref[key] for key in ("filename", "subfolder", "type")})
    await _open(bot_client, project, "later-owner-tab")
    if case == "gone":
        PromptServer.instance.sockets.pop(client)
    if case == "foreign":
        registration = await bot_client.post("/comfyart/mcp_page", json={"project": project, "client_id": client},
                                             headers={"Comfy-User": "alice"})
        assert registration.status == 200
    if case == "wrong-project":
        await _open(bot_client, "other-project", client)
    if case in ("missing-paid", "legacy"):
        assert store.acquire_lease(paused["id"], "fixture-checkpoint", 60)
        if case == "missing-paid":
            state["paid"].clear()
        else:
            row.pop("choice_client")
        assert store.save_checkpoint(paused["id"], "fixture-checkpoint", status="paused", step=paused["step"], state=state)
        store.release_lease(paused["id"], "fixture-checkpoint")

    phase, index = "continue", 0
    continued = await bot_client.post(f"/comfyart/bot/runs/{paused['id']}/continue", json={"lang": "en"})
    assert continued.status == 200, await continued.text()
    if case in ("original", "stopped", "replaced"):
        waiting = await command("wait_generation")
        assert waiting["_sid"] == client
        assert waiting["args"]["ids"] == [holder] and waiting["args"]["_approved_receipt"] is True
        state_before_reply = bot_turns.ACTIVE_TURNS[chat]
        if case == "stopped":
            state_before_reply.handle.stop_requested = True
        if case == "replaced":
            replacement = bot_turns._TurnState(TurnHandle(), chat, "next-message")
            bot_turns.ACTIVE_TURNS[chat] = replacement
        try:
            receipt = await browser_reply(waiting, {"status": "done", "results": [{
                "id": holder, "placed_task_id": task, "status": "done", "placed": True, "generation_succeeded": True,
                "delivered": 1, "urls": [src], "shapes": ["shape:placed-board"],
                "placed_output": {"shape_id": "shape:placed-board", "asset_id": "asset:placed-board", "kind": "image", "src": src},
            }]})
            assert receipt.status == (200 if case == "original" else 409)
            if case == "replaced":
                assert not replacement.approved_image_receipts
        finally:
            if case == "replaced":
                bot_turns.ACTIVE_TURNS[chat] = state_before_reply
    await wait_bot_done(bot_client, chat)
    updated = store.get_run(paused["id"])["state"]["generated_choice"]["rows"][0]
    if case == "original":
        assert updated["placement"]["task_id"] == task and updated["placement"]["holder_id"] == holder
        assert updated["placement"]["src"] == src and updated["placement"]["digest"] == sha256(b"PNGDATA").hexdigest()
    else:
        assert "placement" not in updated
    assert not any(event == mcp_commands.COMMAND_EVENT for event, _command in SENT)
    assert len(ws["submits"]) == 1 and ws["uploads"] == 0
