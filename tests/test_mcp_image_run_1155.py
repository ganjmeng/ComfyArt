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
