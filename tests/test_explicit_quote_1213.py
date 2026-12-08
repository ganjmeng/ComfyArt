"""A quote explicitly requested by the user uses the native card under the default limit."""
import json

import pytest

from ComfyArt.bot.local_llm import LocalLlmProvider, _PLAN_QUOTE_RULE, _PlanGate, _QUOTE_PLAN_TOOL
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from test_plan_quote_235 import _tc

MODEL = "alibaba/qwen-image-3.0/text-to-image"
IMAGE = {"model": MODEL, "prompt": "A square pen sketch of someone carrying a sugar cube", "ratio": "1:1", "count": 1}
STEP = {"text": "Square sketch", "tool": "generate_image", "arguments": IMAGE}


@pytest.fixture
def quote_dispatch(monkeypatch, fresh_user_dir):
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn = TurnRequest(chat_id="quote-1213", user_text="One square sketch", lang="en", model="scripted",
                       mcp_endpoint="http://127.0.0.1/mcp")
    run = provider._paid_run_context(turn, window=32_000, lang="en", policy=provider._run_policy())
    state = {"cards": [], "choices": [], "events": [], "submits": [], "prices": []}
    loop = {"run": run, "repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}}
    gate = _PlanGate(turn.chat_id)
    handle = TurnHandle()

    async def price(model, _inputs):
        assert model == MODEL
        amount = 0.10 if not state["cards"] else 0.12
        state["prices"].append(amount)
        return amount, "quote", "live"

    async def confirm(spec, _turn, _handle, **_kwargs):
        assert not state["submits"]
        state["cards"].append(spec)
        answer = state["choices"].pop(0)
        if answer == "start" and not state.get("without_card_id"):
            spec["confirmation_id"] = "native-card-start"
        return answer

    async def submit(_session, _endpoint, name, args):
        assert name == "generate_image"
        state["submits"].append(dict(args))
        return '{"ids":["shape:paid-result"],"submitted":true}', []

    async def emit(event):
        state["events"].append(event)

    async def dispatch(*calls, restored_gate=None):
        return await provider._dispatch_tools(
            list(calls), session=None, turn=turn, emit=emit, handle=handle, messages=[], done=[], lang="en",
            skill_cache={}, loop=loop, gate=gate if restored_gate is None else restored_gate, usage=None, llm_model="scripted",
        )

    monkeypatch.setattr(provider, "_threshold", lambda: 0.50)
    monkeypatch.setattr(provider, "_quote_route", lambda _tool, _args, _position=0: None)
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", submit)
    run.pricer = provider._price_call
    return state, dispatch, run, turn


def test_user_requested_price_is_a_boolean_tool_option():
    properties = _QUOTE_PLAN_TOOL["function"]["parameters"]["properties"]
    assert properties["require_confirmation"]["type"] == "boolean"
    assert "require_confirmation" in _PLAN_QUOTE_RULE


async def test_explicit_single_quote_waits_and_requotes_before_matching_start(quote_dispatch):
    state, dispatch, run, turn = quote_dispatch
    state["choices"][:] = ["expired", "start"]
    await dispatch(_tc(1, "quote_plan", {"steps": [STEP], "require_confirmation": True}))
    assert [card["total"] for card in state["cards"]] == ["10 credits", "12 credits"]
    assert all("confirm limit" not in card["prompt"] for card in state["cards"])
    assert state["prices"] == [0.10, 0.12]
    assert state["submits"] == [] and run.confirmed_image_quote == ("native-card-start", 1)
    assert run.confirmed_plan_scope

    restored_gate = _PlanGate(turn.chat_id, run.confirmed_plan_scope)
    await dispatch(_tc(2, "generate_image", {**IMAGE, "prompt": "Unquoted replacement"}), restored_gate=restored_gate)
    assert state["submits"] == []
    await dispatch(_tc(3, "generate_image", IMAGE), restored_gate=restored_gate)
    await dispatch(_tc(4, "generate_image", IMAGE), restored_gate=restored_gate)
    assert len(state["submits"]) == 1 and state["submits"][0]["prompt"] == IMAGE["prompt"]
    assert len(state["cards"]) == 2


async def test_explicit_single_quote_cancel_withholds_a_batched_generate(quote_dispatch):
    state, dispatch, run, _turn = quote_dispatch
    state["choices"][:] = ["cancel"]
    result = await dispatch(_tc(1, "quote_plan", {"steps": [STEP], "require_confirmation": True}),
                            _tc(2, "generate_image", IMAGE))
    assert [card["total"] for card in state["cards"]] == ["10 credits"]
    assert state["submits"] == [] and run.confirmed_plan_scope is None
    assert result is not None and not result.error
    assert run.pending_stop and run.pending_stop.code == "user_stop:quote_declined"


async def test_explicit_start_requires_the_native_confirmation_id(quote_dispatch):
    state, dispatch, run, _turn = quote_dispatch
    state["choices"][:] = ["start"]
    state["without_card_id"] = True
    result = await dispatch(_tc(1, "quote_plan", {"steps": [STEP], "require_confirmation": True}),
                            _tc(2, "generate_image", IMAGE))
    assert len(state["cards"]) == 1 and not state["submits"]
    assert result is not None and result.error and run.confirmed_plan_scope is None


@pytest.mark.parametrize("flag", [{}, {"require_confirmation": False}, {"require_confirmation": "true"}])
async def test_absent_false_and_non_boolean_flags_keep_the_stock_threshold(quote_dispatch, flag):
    state, dispatch, run, _turn = quote_dispatch
    await dispatch(_tc(1, "quote_plan", {"steps": [STEP], **flag}))
    [quote] = [event for event in state["events"] if event.t == "tool_result" and event.name == "quote_plan"]
    assert json.loads(quote.text) == {"ok": True, "start": True}
    assert not state["cards"] and not state["submits"] and run.confirmed_plan_scope is None


async def test_non_paid_steps_cannot_authorize_an_unquoted_paid_call(quote_dispatch):
    state, dispatch, run, _turn = quote_dispatch
    free = {"tool": "add_text", "text": "Label", "arguments": {"text": "hello"}}
    await dispatch(_tc(1, "quote_plan", {"steps": [free], "require_confirmation": True}), _tc(2, "generate_image", IMAGE))
    assert not state["cards"] and not state["prices"] and not state["submits"]
    assert run.confirmed_plan_scope is None
