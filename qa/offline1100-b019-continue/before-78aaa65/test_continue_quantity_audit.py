"""Offline audit of a saved hard total through the actual Continue HTTP endpoint."""
import asyncio
import json

from ComfyArt.api import bot_asks, mcp, paid_guard, providers
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.providers import _REGISTRY
from ComfyArt.bot.run_budget import resolve_policy
from conftest import wait_bot_done, write_settings
from test_agent_budget_391 import Rig, calls, reply
from test_wavespeed import T2I, ws  # noqa: F401

GOAL = "总共一张图。"


def image(phase):
    return {"skill": "creator-identity", "prompt": f"Quantity audit phase {phase}", "ratio": "16:9", "count": 1}


def proposal(tool, args, call_id):
    value = calls((tool, args))
    value["choices"][0]["message"]["tool_calls"][0]["id"] = call_id
    return value


async def answer_start(client, chat_id):
    for _ in range(240):
        eligible = [ask for ask in bot_asks.PENDING.values() if ask.chat_id == chat_id]
        if eligible:
            break
        await asyncio.sleep(0.01)
    assert eligible, "quote did not arrive"
    [ask] = eligible
    result = await client.post(f"/comfyart/bot/chats/{chat_id}/asks/{ask.id}/answer", json={"selected": ["start"]})
    assert result.status == 202, await result.text()
    return ask.id


async def test_continue_reopens_empty_quantity_guard_after_a_paid_checkpoint(bot_client, ws, monkeypatch):
    write_settings(**{"enable-mcp": True, "enable-bot": True, "bot-model-local-llm": "scripted-fixture"})
    store = SqliteRunStore()
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    ws["prices"][T2I] = 0.07
    phase = {"resume": False, "calls": 0, "chat": ""}
    guard_observations = []

    def script(messages, index):
        route = image(2 if phase["resume"] else 1)
        i = phase["calls"]
        phase["calls"] += 1
        prefix = "after" if phase["resume"] else "before"
        if i == 0:
            return proposal("quote_plan", {"steps": [
                {"tool": "generate_image", "text": route["prompt"], "arguments": route}
            ]}, f"{prefix}-quote")
        if i == 1:
            return proposal("generate_image", route, f"{prefix}-submit")
        return reply("已检查交付记录。")

    rig = Rig(monkeypatch, script, store=store, prices={"generate_image": 0.07})
    monkeypatch.setitem(_REGISTRY, "local-llm", rig.p)
    monkeypatch.setattr(rig.p, "_run_policy", lambda: resolve_policy(
        user={"hard_cap_steps": 12 if phase["resume"] else 2}, env={}))
    monkeypatch.setattr(rig.p, "_quote_route", lambda _name, args, position=0: (T2I, args))

    async def price(_model, _args):
        return 0.07, "quote", "loopback-fixture"

    async def mock_paid_browser(args):
        guard = paid_guard.TURNS[phase["chat"]]
        guard_observations.append({"resume": phase["resume"], "cap": guard.cap,
                                   "explicit": guard.limit_is_total, "used_before": guard.used_units()})
        response = await bot_client.post("/comfyart/wavespeed/run", json={"inputs": {
            "feature": "text_to_image", "model": T2I, "prompt": args["prompt"],
            "width": args["width"], "height": args["height"], "ratio": args["ratio"],
            "confirmed": True,
        }})
        assert response.status == 200, await response.text()
        body = await response.json()
        return {"ids": [f"shape:{body['prompt_id']}"], "submitted": True}

    async def guarded_dispatch(_session, _endpoint, name, args):
        assert name == "generate_image", name
        chat_token = BOT_CHAT_ID.set(phase["chat"])
        guard_token = GUARD_CHAT_ID.set(phase["chat"])
        try:
            result = await mcp._tools_call({"name": name, "arguments": args})
        finally:
            BOT_CHAT_ID.reset(chat_token)
            GUARD_CHAT_ID.reset(guard_token)
        prefix = "[tool error] " if result["isError"] else ""
        return prefix + result["content"][0]["text"], []

    monkeypatch.setattr(rig.p, "_price_one", price)
    monkeypatch.setattr(rig.p, "_mcp_call_tool", guarded_dispatch)
    monkeypatch.setitem(mcp.TOOLS, "generate_image", {**mcp.TOOLS["generate_image"], "handler": mock_paid_browser})
    response = await bot_client.post("/comfyart/bot/chats", json={"provider": "local-llm", "project": "local"})
    assert response.status == 200, await response.text()
    phase["chat"] = chat_id = (await response.json())["chat"]["id"]
    response = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={"text": GOAL, "lang": "zh"})
    assert response.status == 200, await response.text()
    first_id = await answer_start(bot_client, chat_id)
    await wait_bot_done(bot_client, chat_id)
    [paused] = store.list_runs(chat_id=chat_id)
    assert paused["status"] == "paused" and paused["goal"] == GOAL, paused
    state = paused["state"]
    assert state["count_table_sent"] == {first_id: 1}, state["count_table_sent"]
    assert state["confirmed_image_rows"][0]["remaining"] == 0
    [first] = state["paid"].values()
    assert first["status"] == "done" and first["tool"] == "generate_image" and first["ids"]
    assert len(ws["submits"]) == 1
    phase.update(resume=True, calls=0)
    continued = await bot_client.post(f"/comfyart/bot/runs/{paused['id']}/continue", json={"lang": "zh"})
    assert continued.status == 200 and (await continued.json())["run_id"] == paused["id"]
    second_id = await answer_start(bot_client, chat_id)
    await wait_bot_done(bot_client, chat_id)
    [saved] = store.list_runs(chat_id=chat_id)
    usage = [row for row in store.list_usage_events(run_id=saved["id"]) if row["kind"] == "paid_call"]
    assert [row["status"] for row in usage] == ["done", "done"]
    assert saved["state"]["count_table_sent"] == {first_id: 1, second_id: 1}
    assert [body["prompt"] for _, body in ws["submits"]] == [image(1)["prompt"], image(2)["prompt"]]
    assert guard_observations[0] == {"resume": False, "cap": 1, "explicit": True, "used_before": 0}
    assert guard_observations[1] == {"resume": True, "cap": 4, "explicit": False, "used_before": 0}
    print("AUDIT", json.dumps({"goal": saved["goal"], "run_id": saved["id"], "pause_paid": first,
                               "guards": guard_observations, "posts": ws["submits"],
                               "checkpoints_by_quote": saved["state"]["count_table_sent"],
                               "usage": [{"status": row["status"], "tool": row["tool"]} for row in usage]},
                              ensure_ascii=False))
