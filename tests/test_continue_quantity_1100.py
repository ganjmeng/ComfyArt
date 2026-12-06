"""The explicit paid quantity belongs to the leased run, including its uncertain work."""
from __future__ import annotations

import asyncio
import json

import pytest
from conftest import wait_bot_done, write_settings
from test_agent_budget_391 import Clock, Rig, calls, reply
from test_wavespeed import T2I, ws  # noqa: F401

from ComfyArt.api import bot_asks, chat_store, mcp, providers
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.agent_loop import RunContext, hard_quantity_refusal, paid_done, paid_gate, paid_void
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.providers import _REGISTRY, TurnRequest
from ComfyArt.bot.run_budget import resolve_policy

GOAL = "总共一张图。"


def _image(phase):
    return {"skill": "creator-identity", "prompt": f"Quantity fixture phase {phase}", "ratio": "16:9", "count": 1}


def _proposal(tool, args, call_id):
    answer = calls((tool, args))
    answer["choices"][0]["message"]["tool_calls"][0]["id"] = call_id
    return answer


async def _pending_ask(chat_id):
    asks = []
    for _ in range(240):
        asks = [ask for ask in bot_asks.PENDING.values() if ask.chat_id == chat_id]
        if asks:
            break
        await asyncio.sleep(0.01)
    [ask] = asks
    return ask


async def _start(client, chat_id):
    ask = await _pending_ask(chat_id)
    response = await client.post(f"/comfyart/bot/chats/{chat_id}/asks/{ask.id}/answer", json={"selected": ["start"]})
    assert response.status == 202, await response.text()
    return ask.id


async def test_owned_continue_keeps_a_used_quantity_and_new_send_starts_its_own(bot_client, ws, monkeypatch):
    write_settings(**{"enable-mcp": True, "enable-bot": True, "bot-model-local-llm": "scripted-fixture"})
    store = SqliteRunStore()
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    ws["prices"][T2I] = 0.07
    phase = "first"
    indices = {}
    prices = []

    def script(_messages, _index):
        args = _image(phase)
        i = indices.get(phase, 0)
        indices[phase] = i + 1
        if i == 0:
            return _proposal("quote_plan", {"steps": [
                {"tool": "generate_image", "text": args["prompt"], "arguments": args}
            ]}, f"{phase}-quote")
        if i == 1:
            return _proposal("generate_image", args, f"{phase}-submit")
        return reply("已检查交付记录。")

    rig = Rig(monkeypatch, script, store=store, prices={"generate_image": 0.07})
    monkeypatch.setitem(_REGISTRY, "local-llm", rig.p)
    monkeypatch.setattr(rig.p, "_run_policy", lambda: resolve_policy(
        user={"hard_cap_steps": 2 if phase == "first" else 12}, env={}))
    monkeypatch.setattr(rig.p, "_quote_route", lambda _name, args, position=0: (T2I, args))

    async def price(_model, _args):
        prices.append(phase)
        return 0.07, "quote", "loopback-fixture"

    async def mock_browser(args):
        response = await bot_client.post("/comfyart/wavespeed/run", json={"inputs": {
            "feature": "text_to_image", "model": T2I, "prompt": args["prompt"],
            "width": args["width"], "height": args["height"], "ratio": args["ratio"], "confirmed": True,
        }})
        assert response.status == 200, await response.text()
        body = await response.json()
        return {"ids": [f"shape:{body['prompt_id']}"], "submitted": True}

    async def guarded_dispatch(_session, _endpoint, name, args):
        assert name == "generate_image", name
        chat_token = BOT_CHAT_ID.set(chat_id)
        guard_token = GUARD_CHAT_ID.set(chat_id)
        try:
            result = await mcp._tools_call({"name": name, "arguments": args})
        finally:
            BOT_CHAT_ID.reset(chat_token)
            GUARD_CHAT_ID.reset(guard_token)
        prefix = "[tool error] " if result["isError"] else ""
        return prefix + result["content"][0]["text"], []

    monkeypatch.setattr(rig.p, "_price_one", price)
    monkeypatch.setattr(rig.p, "_mcp_call_tool", guarded_dispatch)
    monkeypatch.setitem(mcp.TOOLS, "generate_image", {**mcp.TOOLS["generate_image"], "handler": mock_browser})
    response = await bot_client.post("/comfyart/bot/chats", json={"provider": "local-llm", "project": "local"})
    assert response.status == 200, await response.text()
    chat_id = (await response.json())["chat"]["id"]
    response = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={"text": GOAL, "lang": "zh"})
    assert response.status == 200, await response.text()
    first_id = await _start(bot_client, chat_id)
    await wait_bot_done(bot_client, chat_id)
    [paused] = store.list_runs(chat_id=chat_id)
    assert paused["status"] == "paused" and paused["goal"] == GOAL
    assert paused["state"]["hard_quantity_limit"] == 1
    assert paused["state"]["count_table_sent"] == {first_id: 1}
    [first] = paused["state"]["paid"].values()
    assert first["status"] == "done" and first["quantity_units"] == 1 and first["ids"]
    assert len(ws["submits"]) == 1

    route = f"/comfyart/bot/runs/{paused['id']}/continue"
    stranger = await bot_client.post(route, json={"lang": "zh"}, headers={"comfy-user": "alice"})
    assert stranger.status == 404
    chat_store.update_chat(chat_id, project="other-project")
    wrong_project = await bot_client.post(route, json={"lang": "zh"})
    assert wrong_project.status == 404
    chat_store.update_chat(chat_id, project="local")
    assert store.get_run(paused["id"])["lease_owner"] is None

    phase = "continued"
    response = await bot_client.post(route, json={"lang": "zh"})
    assert response.status == 200 and (await response.json())["run_id"] == paused["id"]
    await wait_bot_done(bot_client, chat_id)
    assert "continued" not in prices and not bot_asks.PENDING
    assert [body["prompt"] for _, body in ws["submits"]] == [_image("first")["prompt"]]
    saved = store.get_run(paused["id"])
    assert saved["state"]["hard_quantity_limit"] == 1
    assert saved["state"]["count_table_sent"] == {first_id: 1}
    assert list(saved["state"]["paid"].values()) == [first]
    usage = [row for row in store.list_usage_events(run_id=saved["id"]) if row["kind"] == "paid_call"]
    assert [row["status"] for row in usage] == ["done"]

    phase = "fresh"
    response = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={
        "text": "总共一张图。这是新的独立任务。", "lang": "zh",
    })
    assert response.status == 200, await response.text()
    assert await _start(bot_client, chat_id) != first_id
    await wait_bot_done(bot_client, chat_id)
    assert [body["prompt"] for _, body in ws["submits"]] == [_image(p)["prompt"] for p in ("first", "fresh")]
    [new_run] = [r for r in store.list_runs(chat_id=chat_id) if r["id"] != saved["id"]]
    assert new_run["state"]["hard_quantity_limit"] == 1


@pytest.mark.parametrize("stop", [False, True])
async def test_run_lease_survives_long_quote_until_start_or_stop(bot_client, monkeypatch, stop):
    write_settings(**{"enable-mcp": True, "enable-bot": True, "bot-model-local-llm": "scripted-fixture"})
    clock = Clock()
    store = SqliteRunStore(clock=clock)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(RunContext, "heartbeat_s", lambda _run: 0.005)
    renewals = []
    renew_lease = store.renew_lease

    def record_renewal(*args):
        renewals.append(clock.t)
        return renew_lease(*args)

    monkeypatch.setattr(store, "renew_lease", record_renewal)
    args = _image("long-quote")
    quote = {"steps": [{"tool": "generate_image", "text": args["prompt"], "arguments": args}]}
    rig = Rig(monkeypatch, [_proposal("quote_plan", quote, "quote"),
                            _proposal("generate_image", args, "submit"), reply("完成。")],
              store=store, prices={"generate_image": 0.07})
    monkeypatch.setitem(_REGISTRY, "local-llm", rig.p)
    monkeypatch.setattr(rig.p, "_quote_route", lambda _name, inputs, position=0: (T2I, inputs))
    response = await bot_client.post("/comfyart/bot/chats", json={"provider": "local-llm", "project": "local"})
    assert response.status == 200, await response.text()
    chat_id = (await response.json())["chat"]["id"]
    route = f"/comfyart/bot/chats/{chat_id}"
    response = await bot_client.post(f"{route}/send", json={"text": "按这个计划进行。", "lang": "zh"})
    assert response.status == 200, await response.text()
    ask = await _pending_ask(chat_id)
    [awaiting] = store.list_runs(chat_id=chat_id)
    assert awaiting["status"] == "awaiting_confirm"
    expiry = awaiting["lease_expires_at"]
    while clock.t <= expiry:
        clock.t += 15
        await asyncio.sleep(0.03)
    after_wait = store.get_run(awaiting["id"])
    assert not rig.paid_mcp()
    if stop:
        response = await bot_client.post(f"{route}/stop")
        assert response.status == 200, await response.text()
    else:
        response = await bot_client.post(f"{route}/asks/{ask.id}/answer", json={"selected": ["start"]})
        assert response.status == 202, await response.text()
    await wait_bot_done(bot_client, chat_id)
    final = store.get_run(awaiting["id"])
    assert final["status"] == ("paused" if stop else "done"), final
    assert final["stop"]["reason"] == ("user_stop" if stop else "done")
    assert after_wait["lease_owner"] == awaiting["lease_owner"] and after_wait["lease_expires_at"] > clock.t
    assert final["lease_owner"] is None
    assert len(rig.paid_mcp()) == (0 if stop else 1)
    paid = [ev for ev in store.list_usage_events(run_id=final["id"]) if ev["kind"] == "paid_call"]
    assert [ev["status"] for ev in paid] == ([] if stop else ["done"])
    renewals_at_finish = len(renewals)
    await asyncio.sleep(0.02)
    assert len(renewals) == renewals_at_finish
    assert store.get_run(final["id"])["lease_owner"] is None


def _scoped_run(limit):
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/mock")
    turn = TurnRequest(chat_id="quantity-race", user_text="", goal_text=f"总共{limit}张图。", lang="zh")
    policy = resolve_policy(env={})
    run = provider._paid_run_context(turn, window=270_000, lang="zh", policy=policy)
    run.pricer = None
    run.store = SqliteRunStore()
    run.hard_quantity_limit = limit
    run.store.create_run(run_id=run.run_id, chat_id=turn.chat_id, message_id="", mode=run.mode,
                         goal=turn.goal_text, state=run.state())
    assert run.store.acquire_lease(run.run_id, run.lease_owner, policy["lease_s"])
    return run


@pytest.mark.parametrize("keys,cap", [("same", 3), ("distinct", 1)])
@pytest.mark.parametrize("awaited", ["pricing", "confirm"])
async def test_concurrent_reservation_deduplicates_and_never_consumes_a_second_approval(keys, cap, awaited):
    run = _scoped_run(cap)
    both_waiting = asyncio.Event()
    waiting = 0
    admitted = []

    async def barrier():
        nonlocal waiting
        waiting += 1
        if waiting == 2:
            both_waiting.set()
        await asyncio.wait_for(both_waiting.wait(), timeout=2)

    async def price(_name, _args):
        if awaited == "pricing":
            await barrier()
        return 0.01

    async def confirm(_name, _args, _price, _remaining):
        await barrier()
        return True

    def reserve():
        admitted.append(True)

    run.pricer = price
    if awaited == "confirm":
        run.budget.limits.credits = 0
    replies = await asyncio.gather(*[
        paid_gate(run, "generate_image", {"count": 1}, confirm, key, on_admitted=reserve)
        for key in ("first", "first" if keys == "same" else "second")
    ])
    assert sorted(reply[0] for reply in replies) == ["call", "skip"]
    assert waiting == 2
    assert admitted == [True]
    [pending] = run.store.get_run(run.run_id)["state"]["paid"].values()
    assert pending["status"] == "pending" and pending["quantity_units"] == 1
    assert len(run.store.list_usage_events(run_id=run.run_id)) == 1


@pytest.mark.parametrize("tool,result,failed,expected", [
    ("generate_image", {"cancelled": True, "status": "declined"}, False, "failed"),
    ("generate_image", {"cancelled": True, "ids": ["shape:contradiction"]}, False, "unknown"),
    ("edit_image", "[error] TimeoutError: transport timed out after handoff", True, "unknown"),
    ("edit_image", "[tool error] BrowserReplyUncertain: browser closed", True, "unknown"),
    ("edit_image", {"status": "failed", "submitted": False, "charged": False}, True, "failed"),
    ("generate_video", {"status": "failed", "submitted": False, "error": "no loose upload"}, False, "failed"),
])
async def test_paid_reservation_only_releases_for_known_no_submit(tool, result, failed, expected):
    run = _scoped_run(1)
    args = {"prompt": "mock", "count": 1}
    action, _, price = await paid_gate(run, tool, args, None, "call")
    assert action == "call"
    paid_done(run, tool, args, result if isinstance(result, str) else json.dumps(result), price, failed, call_id="call")
    run.checkpoint()
    [event] = run.store.list_usage_events(run_id=run.run_id)
    assert event["status"] == expected
    assert bool(hard_quantity_refusal(run)) is (expected == "unknown")
    assert bool(run.store.get_run(run.run_id)["state"]["paid"]) is (expected == "unknown")


async def test_refund_and_legacy_units_use_conservative_checkpoint_boundaries():
    run = _scoped_run(2)
    args = {"prompt": "mock", "count": 2}
    action, _, price = await paid_gate(run, "generate_image", args, None, "pair")
    assert action == "call"
    paid_done(run, "generate_image", args, '{"ids":["shape:first","shape:second"]}', price, False, call_id="pair")
    assert hard_quantity_refusal(run)
    paid_void(run, ["shape:first", "shape:first", "shape:unrelated"])
    assert not hard_quantity_refusal(run) and hard_quantity_refusal(run, 2)
    saved = run.store.get_run(run.run_id)
    resumed = _scoped_run(2)
    resumed.paid = saved["state"]["paid"]
    resumed.load_persisted_counters(saved["state"])
    assert not hard_quantity_refusal(resumed) and hard_quantity_refusal(resumed, 2)
    resumed.goal = GOAL
    resumed.paid = {"legacy": {"status": "done", "ids": ["shape:known"]}}
    resumed.load_persisted_counters({})
    assert resumed.hard_quantity_limit == 1 and hard_quantity_refusal(resumed)
