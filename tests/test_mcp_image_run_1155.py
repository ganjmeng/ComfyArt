"""Shared MCP image authority using the real SQLite reservation ledger."""

import asyncio
from dataclasses import replace

import pytest

from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.mcp_image_run import McpImageRun
from ComfyArt.bot.providers import TurnHandle, TurnRequest


IMAGE = {"prompt": "A navy square on a plain background", "ratio": "1:1"}


@pytest.fixture
def image_run():
    store = SqliteRunStore()
    turn = TurnRequest(chat_id="mcp-test-chat", user_text="Draw one square", lang="en", project_id="mcp-test-project")
    return McpImageRun.open(turn, TurnHandle(), store, "message"), store


def set_pricing(monkeypatch, adapter, get_price):
    async def price(_model, _inputs):
        return get_price()

    monkeypatch.setattr(adapter.provider, "_quote_route", lambda _name, args, position=0: ("test/image", args))
    monkeypatch.setattr(adapter.provider, "_price_one", price)


@pytest.mark.asyncio
async def test_concurrent_request_sees_pending_and_resume_replays_without_another_charge(image_run, monkeypatch):
    adapter, store = image_run
    set_pricing(monkeypatch, adapter, lambda: 0.09)
    confirmations, attempts = [], []
    sent, settle = asyncio.Event(), asyncio.Event()

    async def confirm(spec, *_args, **_kwargs):
        confirmations.append(spec)
        spec["confirmation_id"] = "ask-1"
        return "start"

    async def dispatch(args):
        attempts.append(args)
        saved = store.get_run(adapter.run.run_id)["state"]
        assert saved["confirmed_image_rows"][0]["remaining"] == 0
        assert list(saved["paid"].values())[0]["status"] == "pending"
        sent.set()
        await settle.wait()
        return {"ids": ["task-1"], "submitted": True}

    monkeypatch.setattr(adapter.provider, "_confirm_plan", confirm)
    first = asyncio.create_task(adapter.generate(IMAGE, dispatch))
    try:
        await asyncio.wait_for(sent.wait(), timeout=2)
        retry = asyncio.create_task(adapter.generate(IMAGE, dispatch))
        await asyncio.sleep(0)
        assert not retry.done()
        assert [row["status"] for row in store.list_usage_events(run_id=adapter.run.run_id)] == ["pending"]
    finally:
        settle.set()
        await first
    assert await asyncio.wait_for(retry, timeout=2) == {"ids": ["task-1"], "submitted": True, "replayed": True}
    assert len(attempts) == len(confirmations) == 1
    assert first.result()["ids"] == ["task-1"]
    adapter.close("paused")

    resumed = McpImageRun.open(replace(adapter.turn, resume_run_id=adapter.run.run_id),
                              TurnHandle(), store, "resumed-message")
    try:
        assert await resumed.generate(IMAGE, dispatch) == {"ids": ["task-1"], "submitted": True, "replayed": True}
        [event] = store.list_usage_events(run_id=resumed.run.run_id)
        assert (event["status"], event["amount_usd"], len(attempts)) == ("done", 0.09, 1)
    finally:
        resumed.close("done")


@pytest.mark.parametrize("outcome", ["cancel", "expired", "stop"])
@pytest.mark.asyncio
async def test_cancel_expiry_and_stop_do_not_create_an_approval_or_usage_row(image_run, monkeypatch, outcome):
    adapter, store = image_run
    set_pricing(monkeypatch, adapter, lambda: 0.09)

    async def confirm(spec, *_args, **_kwargs):
        if outcome == "stop":
            adapter.handle.stop_requested = True
            spec["confirmation_id"] = "late-start"
            return "start"
        return outcome

    async def dispatch(_args):
        pytest.fail("No provider call is authorized")

    monkeypatch.setattr(adapter.provider, "_confirm_plan", confirm)
    try:
        result = await adapter.generate(IMAGE, dispatch)
        assert result["status"] == ("expired" if outcome == "expired" else "cancelled")
        assert adapter.run.confirmed_image_quote is None
        assert store.list_usage_events(run_id=adapter.run.run_id) == []
    finally:
        adapter.close("aborted")


@pytest.mark.asyncio
async def test_higher_price_and_unquoted_frame_do_not_consume_a_confirmed_line(image_run, monkeypatch):
    adapter, store = image_run
    price = 0.09
    set_pricing(monkeypatch, adapter, lambda: price)

    async def confirm(spec, *_args, **_kwargs):
        spec["confirmation_id"] = "ask-1"
        return "start"

    async def dispatch(_args):
        pytest.fail("Nothing new is authorized at the changed price")

    monkeypatch.setattr(adapter.provider, "_confirm_plan", confirm)
    try:
        assert (await adapter.quote({"steps": [{"tool": "generate_image", "arguments": IMAGE}]}))["start"]
        price = 0.12
        assert (await adapter.generate(IMAGE, dispatch))["status"] == "price_changed"
        assert (await adapter.generate({**IMAGE, "prompt": "Another image"}, dispatch))["status"] == "refused"
        assert adapter.run.confirmed_image_rows[0]["remaining"] == 1
        assert store.list_usage_events(run_id=adapter.run.run_id) == []
    finally:
        adapter.close("done")


@pytest.mark.asyncio
async def test_identical_quoted_rows_must_use_one_count(image_run, monkeypatch):
    adapter, store = image_run
    set_pricing(monkeypatch, adapter, lambda: 0.09)
    confirmations = []

    async def confirm(spec, *_args, **_kwargs):
        confirmations.append(spec)
        spec["confirmation_id"] = "batch-start"
        return "start"

    monkeypatch.setattr(adapter.provider, "_confirm_plan", confirm)
    step = {"tool": "generate_image", "arguments": IMAGE}
    try:
        refused = await adapter.quote({"steps": [step, step]})
        assert "single quoted step with a count" in refused["error"]
        assert adapter.run.confirmed_image_quote is None and not confirmations
        grouped = {**step, "arguments": {**IMAGE, "count": 2}}
        assert (await adapter.quote({"steps": [grouped]}))["start"]
        assert [row["remaining"] for row in adapter.run.confirmed_image_rows] == [2]
        assert store.list_usage_events(run_id=adapter.run.run_id) == []
    finally:
        adapter.close("done")


@pytest.mark.asyncio
async def test_late_receipt_settles_old_sqlite_run_not_the_new_chat_guard(image_run, monkeypatch):
    from ComfyArt.api import mcp, paid_guard
    from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID

    adapter, store = image_run
    set_pricing(monkeypatch, adapter, lambda: 0.09)
    entered, reply = asyncio.Event(), asyncio.Event()

    async def confirm(spec, *_args, **_kwargs):
        spec["confirmation_id"] = "old-start"
        return "start"

    async def dispatch(_args, *, approval_checked):
        assert approval_checked
        entered.set()
        await reply.wait()
        return {"submitted": True, "ids": ["task-from-old-turn"]}

    monkeypatch.setattr(adapter.provider, "_confirm_plan", confirm)
    monkeypatch.setitem(mcp.TOOLS, "generate_image", {**mcp.TOOLS["generate_image"], "handler": dispatch})
    chat_id = adapter.turn.chat_id
    chat_token = BOT_CHAT_ID.set(chat_id)
    run_token = mcp._MCP_IMAGE_RUN.set(adapter)
    paid_guard.begin_turn(chat_id, text="Draw one image", provider_text="Draw one image", lang="en")
    operation = asyncio.create_task(mcp._tools_call({"name": "generate_image", "arguments": IMAGE}, external=True))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        adapter.close("aborted")
        paid_guard.end_turn(chat_id)
        paid_guard.begin_turn(chat_id, text="Draw one new image", provider_text="Draw one new image", lang="en")
        new_guard = paid_guard.TURNS[chat_id]
        reply.set()
        response = await asyncio.wait_for(operation, timeout=2)
        assert not response["isError"]
        assert new_guard.used == {} and new_guard.declined_items == set()
        [usage] = store.list_usage_events(run_id=adapter.run.run_id)
        assert (usage["status"], usage["amount_usd"]) == ("done", 0.09)
        saved = store.get_run(adapter.run.run_id)
        assert saved["lease_owner"] is None and saved["status"] == "aborted"
        assert list(saved["state"]["paid"].values())[0]["ids"] == ["task-from-old-turn"]
    finally:
        reply.set()
        await operation
        adapter.close("done")
        paid_guard.end_turn(chat_id)
        mcp._MCP_IMAGE_RUN.reset(run_token)
        BOT_CHAT_ID.reset(chat_token)
