"""A protected submit with billing unresolved must never start a second turn."""

import json
from types import SimpleNamespace

import pytest

from ComfyArt.api import bot, bot_turns, providers
from ComfyArt.bot import agent_loop
from ComfyArt.bot.run_budget import BudgetLimits, ProgressTracker, RunBudget, resolve_policy
from test_agent_budget_391 import Rig, reply, store  # noqa: F401 (pytest fixture)


UNKNOWN = json.dumps({"status": "unknown", "possibly_billed": True, "fallback_blocked": True})
CALL_ID = "fb-primary-3"
LEDGER_KEY = f"s0:{CALL_ID}"


async def test_protected_receipt_is_durable_at_reservation_and_stops_on_unknown(store):
    policy = resolve_policy(env={})
    ctx = agent_loop.RunContext(
        run_id="run", store=store, lease_owner="first", policy=policy,
        budget=RunBudget(BudgetLimits.from_policy(policy, window=32000)),
        tracker=ProgressTracker(), mode="interactive", goal="", lang="zh",
        owner_id="local", workspace_id="local", window=32000,
    )
    store.create_run(run_id=ctx.run_id, chat_id="c", message_id="", mode="interactive", goal="")
    assert store.acquire_lease(ctx.run_id, ctx.lease_owner, policy["lease_s"])
    action, _, price = await agent_loop.paid_gate(
        ctx, "edit_region", {}, None, call_id=CALL_ID, protected_handoff=True)
    assert action == "call"
    pending = store.get_run(ctx.run_id)["state"]["paid"][LEDGER_KEY]
    assert pending["status"] == "pending" and pending["protected_handoff"] is True

    agent_loop.paid_done(ctx, "edit_region", {}, UNKNOWN, price, False,
                         call_id=CALL_ID, billing_unknown=True)
    assert ctx.pending_stop.code == "error:paid_unconfirmed"
    card = agent_loop._summary_card(ctx, ctx.pending_stop)
    assert card["can_continue"] is False
    for lang in ("zh", "en"):
        assert card["copy"][lang]["primary"] is None
        assert card["copy"][lang]["body"] == agent_loop.paid_unconfirmed_text(lang)
    ctx.checkpoint(status="paused", stop=ctx.pending_stop)
    protected = store.get_run(ctx.run_id)["state"]["paid"][LEDGER_KEY]
    assert protected["status"] == "unknown" and protected["protected_handoff"] is True


@pytest.mark.parametrize("prior_receipt", [
    {"tool": "edit_region", "status": "unknown", "result": UNKNOWN},
    {"status": "pending", "protected_handoff": True},
])
async def test_continue_blocks_persisted_handoff_before_admission(monkeypatch, store, prior_receipt):
    _paused_run(store, {LEDGER_KEY: prior_receipt})

    def must_not_start(*args, **kwargs):
        pytest.fail("unresolved handoff reached chat or lease admission")

    monkeypatch.setattr(store, "acquire_lease", must_not_start)
    monkeypatch.setattr(bot.chat_store, "get_chat", lambda chat_id: {"id": chat_id})
    monkeypatch.setattr(bot.chat_store, "create_message", must_not_start)
    monkeypatch.setattr(bot_turns, "begin_turn", must_not_start)
    response = await _continue(monkeypatch, store)
    assert response.status == 409
    payload = json.loads(response.text)
    assert payload == {"code": "paid_unconfirmed", "error": agent_loop.paid_unconfirmed_text("en")}

    # Direct entry into the same run loop must apply the same durable check.
    rig = Rig(monkeypatch, [reply("must not request this")], store=store)
    result, _ = await rig.send("", resume="run")
    assert result.error == agent_loop.paid_unconfirmed_text("zh")
    assert rig.requests == rig.mcp == []


@pytest.mark.parametrize("unblocked", [
    {LEDGER_KEY: {"status": "done", "protected_handoff": True}},
    {"s0:ordinary": {"status": "unknown", "tool": "generate_image", "result": UNKNOWN}},
    {"s0:ordinary": {"status": "pending"}},
])
async def test_continue_admits_other_paused_receipts(monkeypatch, store, unblocked):
    _paused_run(store, unblocked)
    turns = []
    monkeypatch.setattr(bot.chat_store, "get_chat", lambda chat_id: {"id": chat_id})
    monkeypatch.setattr(bot.chat_store, "create_message", lambda **msg: msg)
    monkeypatch.setattr(bot_turns, "begin_turn", lambda chat, **kwargs: turns.append(kwargs) or {"role": "assistant"})
    response = await _continue(monkeypatch, store)
    assert response.status == 200
    assert len(turns) == 1 and turns[0]["resume_run_id"] == "run"
    assert store.get_run("run")["lease_owner"] == turns[0]["lease_owner"]


def _paused_run(store, paid):
    store.create_run(run_id="run", chat_id="c", message_id="", mode="interactive", goal="")
    assert store.acquire_lease("run", "first", 60)
    assert store.save_checkpoint("run", "first", status="paused", step=0, state={"paid": paid})
    store.release_lease("run", "first")


async def _continue(monkeypatch, store):
    async def body(_):
        return {"lang": "en"}

    monkeypatch.setattr(bot, "json_body", body)
    monkeypatch.setattr(bot, "bot_enabled", lambda: True)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    request = SimpleNamespace(match_info={"rid": "run"}, get=lambda _: None)
    return await bot.bot_run_continue(request)
