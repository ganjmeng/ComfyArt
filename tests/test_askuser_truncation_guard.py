"""Unparseable tool arguments are a truncation, not an empty ask_user retry.

The provider HTTP client is replaced. No WaveSpeed, DeepSeek, Replicate, or kie call.
"""
from __future__ import annotations

import json
import logging
import pathlib

import pytest

from ComfyArt.api import bot_asks
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
from ComfyArt.bot import llm_call_guard as guard
from ComfyArt.bot.llm_call_guard import (
    FLASH_INPUT_USD_PER_MILLION,
    FLASH_OUTPUT_USD_PER_MILLION,
    TRUNCATED_TOOL_ARGUMENTS,
    conversation_max_tokens,
    truncated_text,
)
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from ComfyArt.bot.run_store import set_run_store


SENTENCE = "ASKTRUNC6B90这一步的卡片参数被同一句写满了。"
PROMPT_TOKENS = 17_584
COMPLETION_TOKENS = 40_960
ACTUAL_USD = 0.0617


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "ledger_path", lambda: str(tmp_path / "llm_call_ledger.json"))
    return tmp_path / "llm_call_ledger.json"


@pytest.fixture
def store():
    from ComfyArt.api.run_store_sqlite import SqliteRunStore
    saved = SqliteRunStore()
    set_run_store(saved)
    yield saved
    set_run_store(None)


def _rate(prompt: int, completion: int) -> float:
    return round((prompt * FLASH_INPUT_USD_PER_MILLION + completion * FLASH_OUTPUT_USD_PER_MILLION) / 1_000_000, 6)


def _blob() -> str:
    return SENTENCE * 1300


def _unterminated(blob: str) -> str:
    return '{"questions":[{"id":"q1","prompt":"' + blob


def _flat(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


class _Http:
    def __init__(self, script, *, execute_tools: bool):
        self.script = list(script)
        self.execute_tools = execute_tools
        self.chat = []
        self.tools = []

    async def __call__(self, session, method, url, *, headers, json_body=None, timeout=120):
        target = str(url)
        if "wavespeed.ai" in target or "api.deepseek.com" in target or "replicate.com" in target or "kie.ai" in target:
            raise AssertionError(f"real provider host reached: {target}")
        if target.endswith("/chat/completions"):
            self.chat.append(json_body)
            if not self.script:
                raise AssertionError("unexpected extra chat completion")
            step = self.script.pop(0)
            if isinstance(step, BaseException):
                raise step
            return step
        if method == "GET" or target.endswith("/models"):
            return {"data": [{"id": "m"}]}
        body = json_body or {}
        if body.get("method") == "tools/list":
            return {"result": {"tools": [{
                "name": "ask_user",
                "description": "ask",
                "inputSchema": {"type": "object"},
            }]}}
        if body.get("method") == "tools/call":
            params = body.get("params") or {}
            self.tools.append(params)
            if not self.execute_tools:
                raise AssertionError(f"tool executed: {params.get('name')}")
            from ComfyArt.api.mcp import _tools_call
            outcome = await _tools_call(params)
            return {"jsonrpc": "2.0", "id": body.get("id"), "result": outcome}
        raise AssertionError(f"unexpected HTTP {method} {target}")


def _provider(monkeypatch, http: _Http) -> LocalLlmProvider:
    monkeypatch.delenv("COMFYART_LLM_USD_GATE", raising=False)
    monkeypatch.delenv("COMFYART_AGENT_BUDGET_LOOP", raising=False)

    async def no_plan(*_args, **_kwargs):
        return None

    monkeypatch.setattr("ComfyArt.bot.shot_plan.run_plan_card", no_plan)
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1:9/v1")
    provider._request_json = http

    async def price(_model, _inputs):
        return (0.0, "quote", "test-offline")

    monkeypatch.setattr(provider, "_price_one", price)
    return provider


async def _send(provider, *, resume_run_id=None):
    events = []

    async def emit(event):
        events.append(event)

    result = await provider.send(
        TurnRequest(chat_id="trunc", user_text="继续这一步", lang="zh", model="m",
                    mcp_endpoint="http://127.0.0.1:9/mcp", resume_run_id=resume_run_id),
        emit,
        TurnHandle(),
    )
    return result, events


def _usage(prompt: int, completion: int, *, cost=None) -> dict:
    usage = {"prompt_tokens": prompt, "completion_tokens": completion}
    if cost is not None:
        usage["cost"] = cost
    return usage


def _tool_message(arguments: str, *, finish: str = "tool_calls") -> dict:
    return {
        "choices": [{
            "finish_reason": finish,
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "ask-1",
                    "type": "function",
                    "function": {"name": "ask_user", "arguments": arguments},
                }],
            },
        }],
        "usage": _usage(PROMPT_TOKENS, COMPLETION_TOKENS, cost=ACTUAL_USD),
    }


def test_recovery_retry_sentence_is_only_for_parsed_specs(monkeypatch):
    monkeypatch.setattr(bot_asks, "card_lang", lambda: "zh")
    parsed = bot_asks.ask_user_recovery_text(parsed=True)
    raw = bot_asks.ask_user_recovery_text(parsed=False)
    assert "同一个回合" in parsed and "重新调用 ask_user" in parsed
    assert "同一个回合" not in raw and "重新调用 ask_user" not in raw
    assert "没有渲染卡片" in raw
    with pytest.raises(ValueError) as caught:
        bot_asks.validate_spec({"allow_skip": True})
    assert "重新调用 ask_user" in str(caught.value)
    monkeypatch.setattr(bot_asks, "card_lang", lambda: "en")
    assert "same turn" in bot_asks.ask_user_recovery_text(parsed=True)
    assert "same turn" not in bot_asks.ask_user_recovery_text(parsed=False)


def test_cold_ledger_worst_case_uses_the_measured_overrun_floor(ledger):
    cap = conversation_max_tokens()
    assert guard.worst_case_usd(cap) == round(cap * guard._OVERRUN_FLOOR * FLASH_OUTPUT_USD_PER_MILLION / 1_000_000, 6)


async def test_unterminated_tool_args_stop_without_retry_or_ask_user(ledger, store, monkeypatch, caplog):
    """(a) (c) (d) (e): one chat call, no ask_user, marker in history, estimate covers $0.0617."""
    caplog.set_level(logging.WARNING)
    blob = _blob()
    assert blob not in truncated_text("zh")
    cap = conversation_max_tokens()
    assert guard.worst_case_usd(cap) == round(cap * guard._OVERRUN_FLOOR * FLASH_OUTPUT_USD_PER_MILLION / 1_000_000, 6)
    http = _Http([_tool_message(_unterminated(blob))], execute_tools=False)
    provider = _provider(monkeypatch, http)
    result, events = await _send(provider)

    assert len(http.chat) == 1
    assert http.tools == []
    assert not any(event.t == "tool_use" and event.name == "ask_user" for event in events)
    assert result.error == truncated_text("zh")
    assert "同一个回合" not in (result.error or "")
    assert "same turn" not in (result.error or "")
    assert result.run is not None
    assert result.run["stop"]["reason"] == "error"
    assert result.run["stop"]["sub"] == "output_truncated"
    assert "not retrying" in caplog.text
    assert "unparseable tool arguments" in caplog.text

    state = store.get_run(result.run["run_id"])["state"]
    history = _flat(state)
    prompts = _flat(http.chat)
    assert blob not in history
    assert blob not in prompts
    assert SENTENCE not in history
    assert SENTENCE not in prompts
    arguments = []
    for message in state["messages_compact"]:
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            if "arguments" in function:
                arguments.append(function["arguments"])
    assert arguments == [TRUNCATED_TOOL_ARGUMENTS]
    tool_rows = [message for message in state["messages_compact"] if message.get("role") == "tool"]
    assert tool_rows and tool_rows[0]["content"] == truncated_text("zh")
    assert "同一个回合" not in tool_rows[0]["content"]
    assert blob not in caplog.text

    row = guard.calls()[-1]
    assert row["status"] == "known"
    assert row["prompt_tokens"] == PROMPT_TOKENS
    assert row["completion_tokens"] == COMPLETION_TOKENS
    assert row["max_tokens"] == cap
    assert row["cost_usd"] == ACTUAL_USD
    assert row["cost_source"] == "provider"
    factor = COMPLETION_TOKENS / cap
    estimate = round(
        (PROMPT_TOKENS * FLASH_INPUT_USD_PER_MILLION
         + COMPLETION_TOKENS * factor * FLASH_OUTPUT_USD_PER_MILLION) / 1_000_000,
        6,
    )
    assert row["worst_case_usd"] == estimate
    assert row["worst_case_usd"] >= ACTUAL_USD
    assert "exceeded requested max_tokens" in caplog.text
    assert str(COMPLETION_TOKENS) in caplog.text
    # The recorded overrun, not a constant, scales the next cap-only estimate.
    assert guard.worst_case_usd(cap) == round(COMPLETION_TOKENS * FLASH_OUTPUT_USD_PER_MILLION / 1_000_000, 6)


@pytest.mark.parametrize(("usage", "reported", "cost", "source"), [
    ({"prompt_tokens": 2096, "completion_tokens": 600, "cost": 0.001234},
     (2096, 600), 0.001234, "provider"),
    ({"cost_usd": 0}, (None, None), 0.0, "provider"),
    ({"prompt_tokens": False, "input_tokens": 0, "output_tokens": 0, "cost": float("nan")},
     (0, 0), 0.0, "rate_card"),
    ({"prompt_tokens": 2096, "completion_tokens": False, "cost": -1},
     (2096, None), None, None),
    ({"prompt_tokens": -1, "completion_tokens": 10**1000, "cost": float("inf"), "cost_usd": True},
     (None, None), None, None),
], ids=["provider-cost", "zero-cost-only", "zero-token-usage", "partial-usage", "invalid-usage"])
async def test_malformed_tool_arguments_keep_available_billing(ledger, store, monkeypatch, usage, reported, cost, source):
    response = _tool_message('{"questions":[')
    response["usage"] = usage
    http = _Http([response], execute_tools=False)
    provider = _provider(monkeypatch, http)
    result, _events = await _send(provider)
    assert result.run["stop"]["sub"] == "output_truncated"
    assert len(http.chat) == 1 and http.tools == []

    (row,) = guard.calls()
    prompt, completion = reported
    assert (row["prompt_tokens"], row["completion_tokens"]) == reported
    assert row["reason"] == "length"
    assert row["status"] == ("unknown" if cost is None else "known")
    assert row["cost_usd"] == cost and row["cost_source"] == source
    assert result.run["log"]["llm_prompt_tokens"] == (prompt or 0)
    assert result.run["log"]["llm_completion_tokens"] == (completion or 0)
    assert result.run["log"]["llm_unknown_calls"] == int(cost is None)
    if cost is None:
        estimated_prompt = guard.prompt_tokens_of(http.chat[0]) if prompt is None else prompt
        assert row["worst_case_usd"] == guard.worst_case_usd(conversation_max_tokens(), estimated_prompt)
    else:
        assert result.run["log"]["llm_cost_usd"] == cost


@pytest.mark.parametrize("legacy_checkpoint", [False, True])
async def test_resume_never_dispatches_a_truncated_batch(ledger, store, monkeypatch, legacy_checkpoint):
    response = _tool_message('{"questions":[')
    response["choices"][0]["message"]["tool_calls"].insert(0, {
        "id": "canvas-1",
        "type": "function",
        "function": {"name": "get_canvas", "arguments": "{}"},
    })
    done = {
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "继续完成"}}],
        "usage": _usage(20, 10),
    }
    http = _Http([response, done], execute_tools=False)
    provider = _provider(monkeypatch, http)
    dispatched = []

    async def record_call(_session, _endpoint, name, arguments):
        dispatched.append((name, arguments))
        return "unexpected", []

    monkeypatch.setattr(provider, "_mcp_call_tool", record_call)
    first, _ = await _send(provider)
    assert first.run["stop"]["sub"] == "output_truncated"
    assert len(http.chat) == 1
    assert dispatched == []

    run_id = first.run["run_id"]
    saved = store.get_run(run_id)
    state = saved["state"]
    messages = state["messages_compact"]
    results = {row["tool_call_id"]: row["content"] for row in messages if row["role"] == "tool"}
    assert results["ask-1"] == truncated_text("zh")
    assert "已跳过此工具调用" in results["canvas-1"]
    if legacy_checkpoint:
        # The previous build closed only the malformed call before persisting the turn.
        state["messages_compact"] = [row for row in messages if row.get("tool_call_id") != "canvas-1"]
        assert store.acquire_lease(run_id, "test-old-checkpoint", 30)
        assert store.save_checkpoint(run_id, "test-old-checkpoint", status="paused", step=saved["step"],
                                     state=state, stop=saved["stop"])
        store.release_lease(run_id, "test-old-checkpoint")

    continued, _ = await _send(provider, resume_run_id=run_id)
    assert continued.run["stop"]["reason"] == "done"
    assert len(http.chat) == 2
    assert dispatched == []
    replayed = {row["tool_call_id"]: row["content"] for row in http.chat[-1]["messages"] if row["role"] == "tool"}
    assert replayed == results


async def test_parsed_ask_user_rejection_retries_once_in_the_same_turn(ledger, store, monkeypatch):
    """(b): valid JSON that fails field checks still gets exactly one same-turn retry."""
    monkeypatch.setattr(bot_asks, "card_lang", lambda: "zh")
    bot_asks.PENDING.clear()
    chat_id = "trunc"
    ACTIVE_TURNS[chat_id] = _TurnState(TurnHandle(), chat_id, "m1")
    token = BOT_CHAT_ID.set(chat_id)
    http = _Http([
        {
            "choices": [{
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{
                        "id": "ask-1",
                        "type": "function",
                        "function": {"name": "ask_user", "arguments": json.dumps({"allow_skip": True})},
                    }],
                },
            }],
            "usage": _usage(20, 30),
        },
        {
            "choices": [{
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": "先停在这里", "tool_calls": []},
            }],
            "usage": _usage(40, 8),
        },
    ], execute_tools=True)
    provider = _provider(monkeypatch, http)
    try:
        result, events = await _send(provider)
    finally:
        BOT_CHAT_ID.reset(token)
        ACTIVE_TURNS.pop(chat_id, None)
        bot_asks.PENDING.clear()

    assert len(http.chat) == 2
    assert [call.get("name") for call in http.tools] == ["ask_user"]
    assert http.tools[0]["arguments"] == {"allow_skip": True}
    second = _flat(http.chat[1])
    assert "重新调用 ask_user" in second
    assert "同一个回合" in second
    assert result.error == ""
    assert result.run is not None
    assert result.run["stop"]["reason"] == "done"
    assert bot_asks.PENDING == {}
    assert any(event.t == "tool_use" and event.name == "ask_user" for event in events)


async def test_completion_over_max_tokens_is_logged_and_booked(ledger, store, monkeypatch, caplog):
    """(e): a parseable completion above the cap is booked at the returned size and is not a truncation."""
    caplog.set_level(logging.WARNING)
    http = _Http([{
        "choices": [{
            "finish_reason": "stop",
            "message": {"role": "assistant", "content": "好", "tool_calls": []},
        }],
        "usage": _usage(PROMPT_TOKENS, COMPLETION_TOKENS),
    }], execute_tools=False)
    provider = _provider(monkeypatch, http)
    result, _events = await _send(provider)
    assert len(http.chat) == 1
    assert result.error == ""
    assert result.run is not None
    assert result.run["stop"]["reason"] == "done"
    row = guard.calls()[-1]
    assert row["completion_tokens"] == COMPLETION_TOKENS
    assert row["prompt_tokens"] == PROMPT_TOKENS
    assert row["max_tokens"] == conversation_max_tokens()
    assert row["cost_usd"] == _rate(PROMPT_TOKENS, COMPLETION_TOKENS)
    assert row["cost_usd"] > _rate(PROMPT_TOKENS, conversation_max_tokens())
    assert row["cost_source"] == "rate_card"
    assert "exceeded requested max_tokens" in caplog.text
    assert str(COMPLETION_TOKENS) in caplog.text
    assert "booking the returned amount" in caplog.text


def _body_with_prompt_tokens(tokens: int) -> dict:
    return {
        "model": "m",
        "max_tokens": conversation_max_tokens(),
        "messages": [{"role": "user", "content": "word " * (tokens * 4 // 5 + 1)}],
    }


def test_record_unknown_prices_the_prompt_and_covers_the_runaway_bill(ledger):
    """Unknown calls use prompt + cap x the overrun factor, not output-at-cap alone."""
    cap = conversation_max_tokens()
    cap_only = round(cap * FLASH_OUTPUT_USD_PER_MILLION / 1_000_000, 6)
    row = guard.record_unknown(
        "http://127.0.0.1:9/v1/chat/completions", _body_with_prompt_tokens(58_760), "timeout")
    assert row["worst_case_usd"] >= ACTUAL_USD
    assert row["worst_case_usd"] > cap_only
    prompt_tokens = 30_000
    sized = guard.record_unknown(
        "http://127.0.0.1:9/v1/chat/completions", _body_with_prompt_tokens(prompt_tokens), "timeout")
    floor = (prompt_tokens * 0.8 * FLASH_INPUT_USD_PER_MILLION
             + cap * guard._OVERRUN_FLOOR * FLASH_OUTPUT_USD_PER_MILLION) / 1_000_000
    assert sized["worst_case_usd"] >= floor
    small = guard.record_unknown(
        "http://127.0.0.1:9/v1/chat/completions", _body_with_prompt_tokens(1_000), "timeout")
    assert sized["worst_case_usd"] > small["worst_case_usd"]


def test_a_higher_ledger_overrun_raises_the_factor_above_the_floor(ledger):
    """A recorded completion/cap ratio above 40,960/32,768 replaces the cold floor."""
    cap = 1_000
    completion = 4_000
    assert completion / cap > guard._OVERRUN_FLOOR
    guard.record_response(
        "http://127.0.0.1:9/v1/chat/completions",
        {"model": "m", "max_tokens": cap, "messages": [{"role": "user", "content": "hi"}]},
        {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}],
         "usage": {"prompt_tokens": 10, "completion_tokens": completion}},
    )
    assert guard._observed_overrun_factor() == completion / cap
    assert guard._observed_overrun_factor() > guard._OVERRUN_FLOOR
    floor_only = round(
        conversation_max_tokens() * guard._OVERRUN_FLOOR * FLASH_OUTPUT_USD_PER_MILLION / 1_000_000, 6)
    assert guard.worst_case_usd(conversation_max_tokens()) > floor_only


_PLAN_FIXTURE = json.loads(
    (pathlib.Path(__file__).resolve().parent / "askuser_fixtures" / "runaway_update_plan_response.json").read_text())
_PLAN_SENTENCE = _PLAN_FIXTURE["_meta"]["repeat_sentence"]
_PLAN_USAGE = _PLAN_FIXTURE["_meta"]["usage"]


async def test_update_plan_unterminated_args_do_not_retry_or_store_the_blob(ledger, store, monkeypatch):
    """A non-ask_user tool with unterminated arguments takes the same truncation path."""
    http = _Http([json.loads(json.dumps(_PLAN_FIXTURE["response"]))], execute_tools=False)
    provider = _provider(monkeypatch, http)
    result, events = await _send(provider)
    assert len(http.chat) == 1
    assert http.tools == []
    assert not any(event.t == "tool_use" for event in events)
    assert result.error == truncated_text("zh")
    assert result.run is not None
    assert result.run["stop"]["sub"] == "output_truncated"
    state = store.get_run(result.run["run_id"])["state"]
    flat = _flat(state)
    assert flat.count(_PLAN_SENTENCE) <= 3
    arguments = [
        (call.get("function") or {}).get("arguments")
        for message in state["messages_compact"]
        for call in (message.get("tool_calls") or [])
    ]
    assert arguments == [TRUNCATED_TOOL_ARGUMENTS]
    row = guard.calls()[-1]
    assert row["completion_tokens"] == _PLAN_USAGE["completion_tokens"]
    assert row["prompt_tokens"] == _PLAN_USAGE["prompt_tokens"]
    assert row["cost_usd"] == pytest.approx(_PLAN_USAGE["cost"])
    assert row["worst_case_usd"] >= ACTUAL_USD
