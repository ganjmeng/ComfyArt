"""Browser-to-provider fallback approval checks using the loopback WaveSpeed fixture."""
import asyncio
import json

from aiohttp.test_utils import make_mocked_request
import pytest

from ComfyArt.api import bot_turns, chat_store, paid_guard, paid_handoff, provider_admin, wavespeed
from ComfyArt.bot.providers import TurnHandle
from test_wavespeed import T2I, uncurated, ws  # noqa: F401

FAILED_MODEL = "bytedance/seedream-v5.0-pro"
INPUTS = {
    "feature": "text_to_image", "model": T2I, "prompt": "Fallback model handoff",
    "width": 1024, "height": 1024, "confirmed": True,
}


@pytest.fixture
def approved():
    chat_id = chat_store.create_chat(user="default", project="p", provider="local-llm")["id"]
    handle = TurnHandle()
    state = bot_turns._TurnState(handle, chat_id, "turn-original")
    bot_turns.ACTIVE_TURNS[chat_id] = state
    paid_guard.begin_turn(chat_id, text="Make a sample", provider_text="Make a sample",
                          message_id=state.message_id, lang="en")
    issued = []

    def approve(amount=.17):
        key = paid_handoff.issue(chat_id, handle, FAILED_MODEL, T2I, amount)
        issued.append(key)
        args = {"width": 1024, "height": 1024, "count": 1}
        handoff = paid_handoff.forward(key, chat_id, "generate_image", FAILED_MODEL, T2I, args)
        return handoff["token"]

    try:
        yield approve, handle, state
    finally:
        for key in issued:
            paid_handoff.finish(key)
        bot_turns.ACTIVE_TURNS.pop(chat_id, None)
        paid_guard.end_turn(chat_id)


async def run(key, inputs=INPUTS):
    request = make_mocked_request("POST", "/comfyart/wavespeed/run")
    async def body():
        return {"inputs": inputs, "_paid_handoff": key}

    request.json = body
    return await wavespeed.wavespeed_run(request)


@pytest.mark.parametrize("amount, current", [(.17, .25), (0, .03), (.17, None)])
async def test_changed_or_missing_live_price_refuses_and_consumes_quote(ws, approved, amount, current):
    approve, _, _ = approved
    ws["prices"][T2I] = amount
    assert await wavespeed.quote(T2I, INPUTS) == (amount, "quote")
    key = approve(amount)
    ws["prices"][T2I] = current
    denied, replay = await run(key), await run(key)
    assert denied.status == replay.status == 400
    assert json.loads(denied.body)["error"]["kind"] == "fallbackQuoteChanged"
    assert len(ws["quotes"]) == 2  # one cached-card fixture and one fresh handoff, no replay quote
    assert not ws["submits"] and ws["uploads"] == 0


async def test_same_handoff_concurrent_requests_post_once_with_the_fresh_payload(ws, approved):
    approve, _, _ = approved
    ws["prices"][T2I] = .16
    key = approve()
    a, b = await asyncio.gather(run(key), run(key))
    assert sorted((a.status, b.status)) == [200, 400]
    [(model, payload)] = ws["submits"]
    assert ws["quotes"] == [{"model_id": model, "input": payload}]
    assert wavespeed._jobs["task1"]["quoted"] == .16


@pytest.mark.parametrize("edit", [
    {"model": "wavespeed-ai/z-image/turbo"},
    {"custom": "generate"},
    {"width": 1280},
    {"images": ["/api/view?filename=fixture.png"]},
    {"scenes": [{"prompt": "A storyboard"}]},
])
async def test_browser_substitution_does_not_reach_pricing_or_submit(ws, approved, edit):
    key = approved[0]()
    response = await run(key, {**INPUTS, **edit})
    assert response.status == 400
    assert not ws["quotes"] and not ws["submits"] and ws["uploads"] == 0


@pytest.mark.parametrize("interrupt", ["stop", "lease", "turn", "revoke", "provider"])
async def test_inflight_late_price_cannot_post_after_active_scope_changes(ws, approved, monkeypatch, interrupt):
    approve, handle, state = approved
    entered = asyncio.Event()
    release = asyncio.Event()

    async def price(*args):
        entered.set()
        await release.wait()
        return .17

    monkeypatch.setattr(wavespeed, "_quote_provider_payload", price)
    key = approve()
    pending = asyncio.create_task(run(key))
    await asyncio.wait_for(entered.wait(), 3)
    if interrupt == "stop":
        handle.stop_requested = True
    elif interrupt == "lease":
        state.run_lease_check = lambda: False
    elif interrupt == "turn":
        bot_turns.ACTIVE_TURNS.pop(state.chat_id)
    elif interrupt == "revoke":
        paid_handoff.finish(key)
    else:
        monkeypatch.setattr(provider_admin, "_tool_record", lambda tool: {
            "revision": 1, "active": {"primary": {"provider": "replicate"}},
        })
    release.set()
    assert (await pending).status == 400
    assert not ws["submits"] and ws["uploads"] == 0


async def test_provider_settings_cannot_redirect_a_wave_approval(ws, approved, monkeypatch):
    key = approved[0]()
    monkeypatch.setattr(provider_admin, "_snapshot", lambda inputs: {
        "passthrough": False, "primary": {"provider": "replicate"},
    })
    response = await run(key)
    assert response.status == 400
    assert json.loads(response.body)["error"]["kind"] == "fallbackQuoteChanged"
    assert not ws["submits"] and not ws["quotes"]


async def test_expired_handoff_or_wrong_user_cannot_trigger_pricing(ws, approved, monkeypatch):
    from ComfyArt.api import _common
    key = approved[0]()
    monkeypatch.setattr(_common, "request_user", lambda request: "another-user")
    assert (await run(key)).status == 400
    monkeypatch.setattr(_common, "request_user", lambda request: "default")
    monkeypatch.setattr(paid_handoff, "time", type("ExpiredClock", (), {"monotonic": lambda: float("inf")}))
    assert (await run(key)).status == 400
    assert not ws["quotes"] and not ws["submits"]


async def test_missing_provider_task_id_does_not_make_the_handoff_reusable(ws, approved):
    key = approved[0]()
    ws["prices"][T2I] = .17
    ws["no_id"] = True
    failed = await run(key)
    assert json.loads(failed.body)["error"]["kind"] == "noTaskId"
    assert (await run(key)).status == 400
    assert len(ws["submits"]) == len(ws["quotes"]) == 1
