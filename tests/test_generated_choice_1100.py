"""Real authenticated Ask route and SQLite for the run-owned source selection."""
from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from conftest import write_settings
from test_agent_budget_391 import Clock

from ComfyArt.api import bot_asks, chat_store
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot import generated_choice
from ComfyArt.bot.local_llm import LocalLlmProvider, _choice_source_refusal
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from ComfyArt.bot.run_budget import resolve_policy


async def _run(client, monkeypatch):
    write_settings(**{"enable-bot": True})
    response = await client.post("/comfyart/bot/chats", json={"provider": "local-llm", "project": "local"})
    assert response.status == 200
    chat_id = (await response.json())["chat"]["id"]
    message = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[])
    turn = TurnRequest(chat_id, "", lang="en")
    handle = TurnHandle()
    state = _TurnState(handle, chat_id, message["id"])
    monkeypatch.setitem(ACTIVE_TURNS, chat_id, state)
    policy = resolve_policy(env={})
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/test")
    run = provider._paid_run_context(turn, window=32000, lang="en", policy=policy)
    clock = Clock()
    run.store = SqliteRunStore(clock=clock)
    run.chat_id = chat_id
    run.store.create_run(run_id=run.run_id, chat_id=chat_id, message_id=message["id"],
                         mode=run.mode, goal="", state=run.state())
    assert run.store.acquire_lease(run.run_id, run.lease_owner, 60)
    return run, turn, handle, clock


def _rows(*ids):
    return [{"row_id": key, "label": f"Direction {key}"} for key in ids]


def _placement(key):
    return {"holder_id": f"shape:holder-{key}", "task_id": f"ws:verified-{key}",
            "shape_id": f"shape:placed-{key}", "asset_id": f"asset:{key}",
            "src": f"/api/view?filename={key}.png&type=output&subfolder=fixture", "digest": key.lower() * 64}


async def _offer(run, turn, handle):
    waiter = asyncio.create_task(generated_choice.ask(run, turn, handle))
    for _ in range(40):
        pending = [ask for ask in bot_asks.list_pending_for_chat(turn.chat_id)
                   if getattr(ask.generated_choice_owner, "handle", None) is handle]
        if pending:
            [ask] = pending
            return waiter, ask, f"/comfyart/bot/chats/{turn.chat_id}/asks/{ask.id}/answer"
        if waiter.done():
            pytest.fail(f"choice not offered: {waiter.result()}")
        await asyncio.sleep(0)
    pytest.fail("choice not offered")


async def test_prepared_choice_commits_exact_live_answer_before_resolving_it(bot_client, monkeypatch):
    run, turn, handle, _ = await _run(bot_client, monkeypatch)
    assert not generated_choice.configure(run, "approved-boards", _rows("a", "b"), producer_stage=True)
    assert generated_choice.configure(run, "approved-boards", _rows("a", "b"), user_refs=["shape:user-logo"],
                                      producer_stage=2)
    before_start = run.store.get_run(run.run_id)["state"]
    assert before_start["generated_choice"] is None and before_start["confirmed_image_quote"] is None
    run.confirmed_image_quote = ("approved-boards", 2)
    run.confirmed_image_rows = [{"choice_role": "producer", "choice_row_id": key} for key in ("a", "b")]
    run.checkpoint()
    after_start = run.store.get_run(run.run_id)["state"]
    assert after_start["generated_choice"]["batch_id"] == after_start["confirmed_image_quote"][0]
    assert [row["row_id"] for row in after_start["generated_choice"]["rows"]] == [
        row["choice_row_id"] for row in after_start["confirmed_image_rows"]]
    assert generated_choice.record_placement(run, "approved-boards", "a", **_placement("A"))
    assert await generated_choice.ask(run, turn, handle) == {"status": "unavailable"}
    assert not generated_choice.record_placement(run, "approved-boards", "b", **_placement("A"))
    assert generated_choice.record_placement(run, "approved-boards", "b", **_placement("B"))
    waiter, ask, route = await _offer(run, turn, handle)
    saved = run.store.get_run(run.run_id)
    assert saved["status"] == "awaiting_confirm"
    assert saved["state"]["generated_choice"]["ask_id"] == ask.id
    assert [(opt["id"], opt["image_url"]) for opt in ask.spec["options"]] == [
        (letter, _placement(letter)["src"]) for letter in ("A", "B")]
    await_response = await bot_client.post(route, json={"selected": ["B"]}, headers={"comfy-user": "alice"})
    assert await_response.status == 404
    inconsistent = await bot_client.post(route, json={"selected": ["B"], "answers": {"_": {"selected": ["A"]}}})
    assert inconsistent.status == 422 and generated_choice.selected_source(run) is None
    observed = []
    ask.future.add_done_callback(lambda _future: observed.append(run.store.get_run(run.run_id)["state"]["generated_choice"]))
    ok = await bot_client.post(route, json={"selected": ["B"], "answers": {"_": {"selected": ["B"]}}})
    assert ok.status == 202
    assert await waiter == {"status": "answered", "selected": ["B"],
                           "source": {key: _placement("B")[key] for key in ("shape_id", "asset_id", "src")}}
    assert [choice["selected"] for choice in observed] == ["B"]
    board = _placement("B")["shape_id"]
    alternate = _placement("A")["shape_id"]
    assert not _choice_source_refusal(run, {"refs": [board, "shape:user-logo"], "ref_modes": ["content", "style"]}, "en")
    assert _choice_source_refusal(run, {"refs": [board, alternate], "ref_modes": ["content", "style"]}, "en")
    assert _choice_source_refusal(run, {"refs": [board], "ref_modes": ["style"]}, "en")
    replay = await bot_client.post(route, json={"selected": ["A"]})
    assert replay.status == 409
    assert generated_choice.selected_source(run) == _placement("B")

    saved = run.store.get_run(run.run_id)
    run.store.release_lease(run.run_id, run.lease_owner)
    resumed = replace(run, lease_owner="continue-owner", generated_choice=None)
    assert run.store.acquire_lease(run.run_id, resumed.lease_owner, 60)
    resumed.load_persisted_counters(saved["state"])
    assert resumed.owns_lease() and not run.owns_lease()
    assert generated_choice.selected_source(resumed) == _placement("B")
    assert resumed.generated_choice["user_refs"] == ["shape:user-logo"]
    assert resumed.generated_choice["producer_stage"] == 2
    assert not generated_choice.configure(resumed, "consumer-start", _rows("a", "b"))


@pytest.mark.parametrize("changed", ["lease", "step", "turn", "project", "ask_deadline", "restored"])
async def test_stale_choice_answer_never_grants_a_source(bot_client, monkeypatch, changed):
    run, turn, handle, clock = await _run(bot_client, monkeypatch)
    assert generated_choice.configure(run, "approved-boards", _rows("a"))
    assert generated_choice.record_placement(run, "approved-boards", "a", **_placement("A"))
    waiter, ask, route = await _offer(run, turn, handle)
    if changed == "lease":
        clock.t = run.store.get_run(run.run_id)["lease_expires_at"]
    elif changed == "step":
        assert run.store.save_checkpoint(run.run_id, run.lease_owner, status="awaiting_confirm",
                                         status_detail="generated_choice", step=1, state=run.state())
    elif changed == "turn":
        monkeypatch.setitem(ACTIVE_TURNS, turn.chat_id, _TurnState(TurnHandle(), turn.chat_id, ask.message_id))
    elif changed == "project":
        chat_store.update_chat(turn.chat_id, project="switched-project")
    elif changed == "ask_deadline":
        ask.spec["expires_at"] = 0
    else:
        monkeypatch.setitem(bot_asks.PENDING, ask.id, bot_asks.PendingAsk.from_record(ask.to_record()))
    response = await bot_client.post(route, json={"selected": ["A"]})
    assert response.status == 409
    assert generated_choice.selected_source(run) is None
    assert run.store.get_run(run.run_id)["state"]["generated_choice"]["status"] == "offered"
    if not ask.future_done():
        ask.future.set_result({"status": "cancelled"})
    await waiter


async def test_one_source_revise_keeps_no_authority_and_requires_a_fresh_batch(bot_client, monkeypatch):
    run, turn, handle, _ = await _run(bot_client, monkeypatch)
    assert generated_choice.configure(run, "first", _rows("a"))
    assert generated_choice.record_placement(run, "first", "a", **_placement("A"))
    waiter, _ask, route = await _offer(run, turn, handle)
    response = await bot_client.post(route, json={"selected": ["revise"]})
    assert response.status == 202
    assert await waiter == {"status": "revise", "selected": []}
    assert run.store.get_run(run.run_id)["state"]["generated_choice"]["status"] == "revise"
    assert generated_choice.selected_source(run) is None
    assert not generated_choice.configure(run, "first", _rows("a"))
    assert generated_choice.configure(run, "second", _rows("a"))
    assert not generated_choice.record_placement(run, "first", "a", **_placement("A"))


async def test_resumed_offer_invalidates_previous_message_while_preserving_candidates(bot_client, monkeypatch):
    run, turn, handle, clock = await _run(bot_client, monkeypatch)
    assert generated_choice.configure(run, "preserved-boards", _rows("a", "b"))
    for key in ("a", "b"):
        assert generated_choice.record_placement(run, "preserved-boards", key, **_placement(key.upper()))
    old_waiter, old_ask, old_route = await _offer(run, turn, handle)
    saved = run.store.get_run(run.run_id)
    clock.t = saved["lease_expires_at"]
    assert run.store.acquire_lease(run.run_id, "continue-owner", 60)
    resumed = replace(run, lease_owner="continue-owner", generated_choice=None)
    resumed.load_persisted_counters(saved["state"])
    new_handle = TurnHandle()
    message = chat_store.create_message(chat_id=turn.chat_id, role="assistant", blocks=[])
    monkeypatch.setitem(ACTIVE_TURNS, turn.chat_id, _TurnState(new_handle, turn.chat_id, message["id"]))
    prior = await bot_client.post(old_route, json={"selected": ["A"]})
    assert prior.status == 409
    new_waiter, new_ask, new_route = await _offer(resumed, turn, new_handle)
    assert new_ask.id != old_ask.id and new_ask.message_id != old_ask.message_id
    assert new_ask.spec["options"] == old_ask.spec["options"]
    assert await old_waiter == {"status": "cancelled"}
    assert (await bot_client.post(old_route, json={"selected": ["A"]})).status == 409
    assert (await bot_client.post(new_route, json={"selected": ["B"]})).status == 202
    assert (await new_waiter)["selected"] == ["B"]
    assert generated_choice.selected_source(resumed) == _placement("B")
