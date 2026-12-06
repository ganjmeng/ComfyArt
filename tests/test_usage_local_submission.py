"""Offline request and ledger tests for WaveSpeed jobs submitted by Local."""

import asyncio
import json
import socket
from types import SimpleNamespace

import pytest
from server import PromptServer

from ComfyArt.api import bot_turns, chat_store, gen_ledger, mcp_commands, provider_admin, providers, wavespeed
from ComfyArt.api.mcp_tools._context import APPROVED_LOCAL_USAGE
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.api.tool_routing import FLARE, SUNBURST
from ComfyArt.bot.providers import TurnHandle
from test_wavespeed import T2I, ws  # noqa: F401


@pytest.mark.parametrize("outcome", [
    "accepted", "confirm", "stopped", "lost-id", "lost-browser-receipt", "ambiguous-route",
])
async def test_local_command_pairs_exactly_one_provider_task(bot_client, ws, monkeypatch, outcome):
    store = SqliteRunStore()
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    run_id, project, tab = "local-usage-fixture", "usage-project", "usage-tab"
    store.add_usage_event(run_id=run_id, kind="paid_call", tool="generate_image",
                          reason="agent reservation", amount_usd=0.20)
    [admission] = store.list_usage_events()
    chat = chat_store.create_chat(user="default", project=project, provider="local-llm")
    state = SimpleNamespace(handle=TurnHandle())
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat["id"], state)
    monkeypatch.setitem(mcp_commands._pages, tab, project)
    monkeypatch.setitem(PromptServer.instance.sockets, tab, object())
    commands = asyncio.Queue()
    monkeypatch.setattr(PromptServer.instance, "send_sync", lambda _, cmd, _tab: commands.put_nowait(cmd))
    ws["prices"][T2I] = 0.12
    ws["no_id"] = outcome == "lost-id"
    monkeypatch.setattr(wavespeed, "needs_confirm", lambda _price: True)

    relay = APPROVED_LOCAL_USAGE.set((run_id, admission["id"]))
    try:
        command = asyncio.create_task(mcp_commands.submit_command("generate_image", {}, project, chat=chat["id"]))
    finally:
        APPROVED_LOCAL_USAGE.reset(relay)
    try:
        envelope = await asyncio.wait_for(commands.get(), 3)
        assert envelope["usage_linked"] is True and envelope["args"] == {}
        body = {"usage_command_id": envelope["id"], "usage_holder_id": "shape:still",
                "inputs": {"feature": "text_to_image", "model": T2I, "prompt": "Blue graphic",
                           "confirmed": outcome != "confirm"}}
        receipt = {"command_id": envelope["id"], "client_id": tab, "action": "generate_image",
                   "project": project, "ok": True, "result": {"ids": ["shape:still"]}}

        async def submit(payload=None, **kw):
            return await bot_client.post("/comfyart/wavespeed/run", json=payload or body, **kw)

        assert (await submit(headers={"comfy-user": "alice"})).status == 409
        wrong_feature = {**body, "inputs": {**body["inputs"], "feature": "image_to_video"}}
        assert (await submit(wrong_feature)).status == 409
        assert (await bot_client.post("/comfyart/mcp_command_result",
                                      json={**receipt, "client_id": "another-tab"})).status == 403
        assert ws["submits"] == []

        if outcome == "stopped":
            prepare = wavespeed._prepare

            async def stop_during_prepare(*args):
                result = await prepare(*args)
                # A replacement turn must invalidate the old command even if neither was manually stopped.
                bot_turns.ACTIVE_TURNS[chat["id"]] = SimpleNamespace(handle=TurnHandle())
                return result

            monkeypatch.setattr(wavespeed, "_prepare", stop_during_prepare)
            assert (await submit()).status == 409
            assert ws["submits"] == []
        elif outcome == "confirm":
            ask = await submit()
            assert ask.status == 409 and (await ask.json())["error"]["confirm_usd"] == 0.12
            assert ws["submits"] == []
            assert (await submit()).status == 409
            body["inputs"]["confirmed"] = True
            assert (await submit({**body, "usage_holder_id": "shape:other"})).status == 409
            assert (await submit()).status == 200
        elif outcome == "ambiguous-route":
            async def ambiguous_submit(_inputs):
                raise wavespeed.WaveSpeedError("Provider submit status is unknown.", 502, kind="unknown")

            monkeypatch.setattr(wavespeed, "submit", ambiguous_submit)
            assert (await submit()).status == 502
        else:
            first, second = await asyncio.gather(submit(), submit())
            expected_statuses = [409, 502] if outcome == "lost-id" else [200, 409]
            assert sorted((first.status, second.status)) == expected_statuses

        assert (await submit()).status == 409
        if outcome == "lost-browser-receipt":
            receipt.update(ok=False, error="network interrupted")
        assert (await bot_client.post("/comfyart/mcp_command_result", json=receipt)).status == 200
        if outcome in ("lost-id", "lost-browser-receipt", "ambiguous-route"):
            with pytest.raises(mcp_commands.BrowserReplyUncertain):
                await command
        else:
            assert await command == receipt["result"]
        assert len(ws["submits"]) == (0 if outcome in ("stopped", "ambiguous-route") else 1)
        rows = store.list_usage_events()
        if outcome in ("accepted", "confirm", "lost-browser-receipt"):
            assert len(rows) == 2
            assert rows[1]["run_id"] == "ws:task1" and rows[1]["linked_admission_id"] == admission["id"]
            assert rows[1]["amount_usd"] == 0.12
        else:
            assert rows == [admission]
    finally:
        if not command.done():
            command.cancel()
        await asyncio.gather(command, return_exceptions=True)


@pytest.mark.parametrize(("outcome", "expected_status", "expected_calls", "phase"), [
    ("stop", 409, 0, "refused"),
    ("accepted", 200, 1, "accepted"),
    ("fallback", 200, 2, "accepted"),
    ("stop-before-backup", 409, 1, "refused"),
    ("unknown", 503, 1, "unknown"),
    ("unknown-with-backup", 400, 1, "unknown"),
])
async def test_configured_replicate_uses_local_handoff(
        monkeypatch, outcome, expected_status, expected_calls, phase):
    def forbid_connect(*_args, **_kwargs):
        raise AssertionError("No network connections in configured route tests")

    monkeypatch.setattr(socket.socket, "connect", forbid_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", forbid_connect)
    project, tab = "usage-project", "usage-tab"
    chat = chat_store.create_chat(user="default", project=project, provider="local-llm")
    state = SimpleNamespace(handle=TurnHandle())
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat["id"], state)
    monkeypatch.setitem(mcp_commands._pages, tab, project)
    monkeypatch.setitem(PromptServer.instance.sockets, tab, object())
    commands = asyncio.Queue()
    monkeypatch.setattr(PromptServer.instance, "send_sync", lambda _, cmd, _tab: commands.put_nowait(cmd))
    monkeypatch.setattr(provider_admin, "_env_configured", lambda _name: True)
    provider_admin._write_tool("generate_image", {
        "revision": 1, "previous": None,
        "active": {"primary": {"provider": "replicate", "model": FLARE},
                   "backup": {"provider": "replicate", "model": SUNBURST}, "fallback": outcome != "unknown"},
    })
    calls = []

    async def quote(model, _capability, _inputs):
        if outcome == "stop" or (outcome == "stop-before-backup" and model == SUNBURST):
            state.handle.stop_requested = True
        return 0.04, "quote"

    async def post(url, _body, _token):
        calls.append(url)
        if outcome in ("unknown", "unknown-with-backup"):
            raise wavespeed.WaveSpeedError("Offline provider response", 503, kind="failed")
        if outcome in ("fallback", "stop-before-backup") and len(calls) == 1:
            raise wavespeed.WaveSpeedError("Offline provider explicitly refused", 429, kind="rate_limit")
        return "offline-configured-task"

    monkeypatch.setattr(provider_admin, "_quote_override", quote)
    monkeypatch.setattr(provider_admin, "_post_prediction", post)
    relay = APPROVED_LOCAL_USAGE.set(("local-usage-fixture", 1))
    try:
        command = asyncio.create_task(mcp_commands.submit_command("generate_image", {}, project, chat=chat["id"]))
    finally:
        APPROVED_LOCAL_USAGE.reset(relay)
    try:
        envelope = await asyncio.wait_for(commands.get(), 3)
        assert envelope["usage_linked"]
        payload = {"usage_command_id": envelope["id"], "usage_holder_id": "shape:still",
                   "inputs": {"tool": "generate_image", "feature": "text_to_image",
                              "prompt": "Blue graphic", "confirmed": True}}

        async def submit():
            return payload

        response = await wavespeed.wavespeed_run(SimpleNamespace(json=submit, headers={}))
        assert len(calls) == expected_calls
        assert response.status == expected_status
        assert mcp_commands._local_usage_submissions[envelope["id"]].phase == phase
        task = gen_ledger.run("offline-configured-task")
        if phase == "accepted":
            assert json.loads(response.body) == {"prompt_id": "ws:offline-configured-task"}
            assert task["provider"] == "replicate"
            assert task["model"] == (SUNBURST if outcome == "fallback" else FLARE)
        else:
            assert task is None
        receipt = {"command_id": envelope["id"], "client_id": tab, "project": project,
                   "action": "generate_image", "ok": phase == "accepted",
                   "result": {"ids": ["shape:still"]}, "error": "Offline provider response"}

        async def reply():
            return receipt

        result = await mcp_commands.post_command_result(SimpleNamespace(json=reply, headers={}))
        assert result.status == 200
        if phase == "unknown":
            with pytest.raises(mcp_commands.BrowserReplyUncertain):
                await command
        elif phase == "refused":
            with pytest.raises(ValueError, match="Offline provider response"):
                await command
        else:
            assert await command == receipt["result"]
    finally:
        if not command.done():
            command.cancel()
        await asyncio.gather(command, return_exceptions=True)


def test_usage_link_respects_image_to_video_reservation_kind():
    store = SqliteRunStore()
    store.add_usage_event(run_id="animation", kind="paid_call", tool="animate_image", reason="video reservation")
    [admission] = store.list_usage_events()
    for feature in ("text_to_image", "image_to_video", "image_to_video"):
        task = f"ws:{feature}"
        store.add_usage_event(run_id=task, call_id=task, kind="paid_call", tool=feature, reason="quote",
                              amount_usd=0.12, linked_admission=("animation", admission["id"]))
    agent, unrelated, video = store.list_usage_events()
    assert agent == admission
    assert "linked_admission_id" not in unrelated
    assert video["linked_admission_id"] == admission["id"]
