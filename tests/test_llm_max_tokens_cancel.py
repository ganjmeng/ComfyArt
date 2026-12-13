"""Chat output cap, timeout cancel, and usage ledger. Mock HTTP only.

No WaveSpeed, DeepSeek, Replicate, or kie call, and no provider secret is read.
"""
from __future__ import annotations

import asyncio
import json
import logging

import pytest

from ComfyArt.api import provider_admin
from ComfyArt.bot import llm_call_guard as guard
from ComfyArt.bot.llm_call_guard import (
    FLASH_INPUT_USD_PER_MILLION,
    FLASH_OUTPUT_USD_PER_MILLION,
    conversation_max_tokens,
    max_attempts,
    prepare_chat_body,
    route_max_tokens,
    summarize_accounts,
    summary_max_tokens,
    worst_case_usd,
)
from ComfyArt.bot.local_llm import LlmHttpError, LocalLlmProvider
from ComfyArt.bot.providers import TurnHandle, TurnRequest


WAVESPEED = "https://llm.wavespeed.ai/v1/chat/completions"
OFFICIAL = "https://api.deepseek.com/chat/completions"


def _route():
    return {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "adapter": "deepseek_official",
        "passthrough": False,
        "base_url": "https://api.deepseek.com",
    }


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "ledger_path", lambda: str(tmp_path / "llm_call_ledger.json"))
    return tmp_path / "llm_call_ledger.json"


def _user_body(**extra):
    body = {"model": "deepseek/deepseek-v4.1-flash-1017", "messages": [{"role": "user", "content": "hi"}]}
    body.update(extra)
    return body


def test_config_is_the_single_source():
    from ComfyArt.bot import local_llm
    from ComfyArt.bot.llm_call_guard import LLM_CALL_CONFIG
    assert LLM_CALL_CONFIG == {
        "chat_max_tokens": 32768,
        "summary_max_tokens": 1024,
        "route_max_tokens": 2048,
        "max_attempts": 3,
        "chat_timeout_s": 180,
    }
    assert local_llm._LLM_TIMEOUT_S == LLM_CALL_CONFIG["chat_timeout_s"]


@pytest.mark.parametrize("thinking_budget", [100_000, 1 << 53])
def test_prepare_sets_cap_and_clamps_thinking_budgets(thinking_budget):
    body = _user_body(
        thinking={"type": "enabled", "budget_tokens": thinking_budget},
        reasoning={"effort": "low", "max_tokens": 50_000, "budget_tokens": 40_000},
    )
    out = prepare_chat_body(WAVESPEED, body)
    assert out["max_tokens"] == conversation_max_tokens()
    assert out["thinking"]["budget_tokens"] == conversation_max_tokens()
    assert out["thinking"]["type"] == "enabled"
    assert out["reasoning"]["max_tokens"] == conversation_max_tokens()
    assert out["reasoning"]["budget_tokens"] == conversation_max_tokens()
    assert out["reasoning"]["effort"] == "low"
    assert body["thinking"]["budget_tokens"] == thinking_budget
    assert "max_tokens" not in body


def test_prepare_keeps_a_lower_explicit_cap_and_reads_the_env(monkeypatch):
    kept = prepare_chat_body(WAVESPEED, _user_body(max_tokens=1000))
    assert kept["max_tokens"] == 1000
    monkeypatch.setenv("COMFYART_LLM_MAX_TOKENS_CHAT", "4096")
    assert conversation_max_tokens() == 4096
    assert prepare_chat_body(WAVESPEED, _user_body())["max_tokens"] == 4096
    monkeypatch.setenv("COMFYART_LLM_MAX_TOKENS_SUMMARY", "512")
    assert summary_max_tokens() == 512
    monkeypatch.setenv("COMFYART_LLM_MAX_TOKENS_ROUTE", "1024")
    assert route_max_tokens() == 1024
    monkeypatch.setenv("COMFYART_LLM_MAX_ATTEMPTS", "4")
    assert max_attempts() == 4
    monkeypatch.setenv("COMFYART_LLM_MAX_TOKENS_CHAT", "nope")
    assert conversation_max_tokens() == 32768
    monkeypatch.setenv("COMFYART_LLM_MAX_TOKENS_CHAT", "999999")
    assert conversation_max_tokens() == 131072


def test_cap_applies_on_official_deepseek_even_when_the_usd_gate_is_on(monkeypatch):
    """Reasoning is inside the same ceiling. The gate must not be required to set it."""
    monkeypatch.setenv("COMFYART_LLM_USD_GATE", "1")
    token = provider_admin._llm_lock.set(_route())
    try:
        out = prepare_chat_body(OFFICIAL, {
            "model": "deepseek-flash",
            "messages": [{"role": "user", "content": "hi"}],
            "reasoning_effort": "low",
            "thinking": {"type": "enabled", "budget_tokens": 100_000},
        })
    finally:
        provider_admin._llm_lock.reset(token)
    assert out["max_tokens"] == conversation_max_tokens()
    assert out["thinking"]["budget_tokens"] == conversation_max_tokens()
    assert out["reasoning_effort"] == "low"


def _provider(bodies, *, usage=None, faults=None):
    provider = LocalLlmProvider(base_url=lambda: "https://llm.wavespeed.ai/v1")
    script = list(faults or [])

    async def fake(session, method, url, *, headers, json_body=None, timeout=120):
        if not str(url).endswith("/chat/completions"):
            return {"data": [{"id": "deepseek/deepseek-v4.1-flash-1017"}]}
        bodies.append(json_body)
        if script:
            step = script.pop(0)
            if isinstance(step, BaseException):
                raise step
        payload = {"choices": [{"message": {"role": "assistant", "content": "ok", "tool_calls": []}}]}
        if usage is not None:
            payload["usage"] = usage
        return payload

    provider._request_json = fake
    return provider


async def _send(provider, monkeypatch, *, legacy=False):
    monkeypatch.delenv("COMFYART_LLM_USD_GATE", raising=False)
    if legacy:
        monkeypatch.setenv("COMFYART_AGENT_BUDGET_LOOP", "0")
    else:
        monkeypatch.delenv("COMFYART_AGENT_BUDGET_LOOP", raising=False)

    async def no_plan(*_args, **_kwargs):
        return None

    monkeypatch.setattr("ComfyArt.bot.shot_plan.run_plan_card", no_plan)
    from test_agent_budget_391 import pin_offline_plan_quote
    pin_offline_plan_quote(monkeypatch, provider)
    return await provider.send(
        TurnRequest(chat_id="cap", user_text="读完技能后继续", lang="zh", model="deepseek/deepseek-v4.1-flash-1017"),
        lambda _event: _async_none(),
        TurnHandle(),
    )


async def _async_none():
    return None


@pytest.mark.parametrize("legacy", [False, True])
async def test_chat_loop_bodies_carry_max_tokens(monkeypatch, ledger, legacy):
    bodies = []
    usage = {
        "prompt_tokens": 17000,
        "completion_tokens": 120,
        "completion_tokens_details": {"reasoning_tokens": 30},
        "cost": 0.02,
    }
    provider = _provider(bodies, usage=usage)
    result = await _send(provider, monkeypatch, legacy=legacy)
    assert bodies
    for body in bodies:
        assert body["max_tokens"] == conversation_max_tokens()
        assert body["model"] == "deepseek/deepseek-v4.1-flash-1017"
        assert body.get("stream") is not True
        assert "thinking" not in body
        assert "reasoning_effort" not in body
    rows = guard.calls()
    assert rows[-1]["status"] == "known"
    assert rows[-1]["prompt_tokens"] == 17000
    assert rows[-1]["completion_tokens"] == 120
    assert rows[-1]["reasoning_tokens"] == 30
    assert rows[-1]["cost_usd"] == 0.02
    assert rows[-1]["cost_source"] == "provider"
    assert "messages" not in rows[-1]
    if not legacy:
        log = result.run["log"]
        assert log["llm_cost_usd"] == 0.02
        assert log["llm_worst_case_usd"] == 0
        assert log["llm_prompt_tokens"] == 17000
        assert log["llm_completion_tokens"] == 120
        assert log["llm_reasoning_tokens"] == 30
        assert log["credits_usd"] == 0


async def test_summary_body_has_max_tokens_and_rate_card_cost(monkeypatch, ledger):
    monkeypatch.delenv("COMFYART_LLM_USD_GATE", raising=False)
    bodies = []

    async def fake(session, method, url, *, headers, json_body=None, timeout=120):
        bodies.append(json_body)
        return {"choices": [{"message": {"content": "short"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2, "reasoning_tokens": 1}}

    provider = LocalLlmProvider(base_url=lambda: "https://llm.wavespeed.ai/v1")
    provider._request_json = fake
    text = await provider._summarize_llm(None, "https://llm.wavespeed.ai/v1", "deepseek/deepseek-v4.1-flash-1017", "", "old")
    assert text == "short"
    assert bodies[0]["max_tokens"] == summary_max_tokens()
    assert "tools" not in bodies[0]
    row = guard.calls()[-1]
    expected = round((4 * FLASH_INPUT_USD_PER_MILLION + 2 * FLASH_OUTPUT_USD_PER_MILLION) / 1_000_000, 6)
    assert row["status"] == "known"
    assert row["cost_source"] == "rate_card"
    assert row["cost_usd"] == expected
    assert row["cost_usd"] > 0
    assert row["reasoning_tokens"] == 1


async def test_oneshot_wavespeed_body_has_max_tokens(ledger, monkeypatch):
    monkeypatch.delenv("COMFYART_LLM_USD_GATE", raising=False)
    seen = []

    async def transport(session, method, url, *, headers, json_body=None, timeout=120):
        seen.append(json_body)
        return {"choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 3, "cost_usd": 0.004}}

    body = prepare_chat_body(
        WAVESPEED,
        {"model": "deepseek/deepseek-v4.1-flash-1017", "messages": [{"role": "user", "content": "hi"}],
         "stream": False},
        tier="route",
    )
    await provider_admin.gated_llm_http(
        None, "POST", WAVESPEED, headers={}, json_body=body, transport=transport,
    )
    assert seen[0]["max_tokens"] == route_max_tokens()
    assert seen[0]["stream"] is False
    assert seen[0]["model"] == "deepseek/deepseek-v4.1-flash-1017"


class _Resp:
    def __init__(self, session, action):
        self.session = session
        self.action = action

    async def __aenter__(self):
        self.session.entered += 1
        return self

    async def __aexit__(self, *_args):
        self.session.exited += 1
        return False

    async def text(self):
        await self.action()


class _Session:
    def __init__(self, action):
        self.action = action
        self.entered = 0
        self.exited = 0
        self.closed = 0

    def request(self, *_args, **_kwargs):
        return _Resp(self, self.action)

    async def close(self):
        self.closed += 1


async def test_timeout_stays_inside_the_attempt_cap_and_is_unknown(ledger, caplog, monkeypatch):
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr("ComfyArt.bot.local_llm._RETRY_BACKOFF_S", (0.0, 0.0))

    async def hang():
        raise asyncio.TimeoutError()

    session = _Session(hang)
    provider = LocalLlmProvider(base_url=lambda: "https://llm.wavespeed.ai/v1")
    events = []

    async def emit(event):
        events.append(event)

    with pytest.raises(asyncio.TimeoutError):
        await provider._llm_request(session, WAVESPEED, _user_body(), emit, TurnHandle())
    assert session.entered == max_attempts()
    assert session.exited == max_attempts()
    assert session.closed == 1
    assert len(events) == max_attempts() - 1
    assert "not sending this step again" in caplog.text
    rows = guard.calls()
    assert len(rows) == max_attempts()
    for row in rows:
        assert row["status"] == "unknown"
        assert row["possibly_billed"] is True
        assert row["reason"] == "timeout"
        assert row["note"] == "未知、可能已计费"
        assert row["cost_usd"] is None
        assert row["max_tokens"] == conversation_max_tokens()
        assert row["worst_case_usd"] == worst_case_usd(conversation_max_tokens())
        assert row["worst_case_usd"] > 0
    totals = summarize_accounts(provider.llm_call_accounts)
    assert totals["llm_unknown_calls"] == max_attempts()
    assert totals["llm_worst_case_usd"] == round(worst_case_usd(conversation_max_tokens()) * max_attempts(), 6)
    assert totals["llm_cost_usd"] == 0


async def test_turn_cancel_closes_the_connection(ledger):
    started = asyncio.Event()

    async def hang():
        started.set()
        await asyncio.sleep(30)

    session = _Session(hang)
    provider = LocalLlmProvider(base_url=lambda: "https://llm.wavespeed.ai/v1")
    handle = TurnHandle()

    async def cancel():
        await started.wait()
        handle.stop_requested = True

    asyncio.create_task(cancel())
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(
            provider._llm_request(session, WAVESPEED, _user_body(), lambda _event: _async_none(), handle),
            timeout=2,
        )
    assert session.exited == 1
    assert session.closed == 1
    row = guard.calls()[-1]
    assert row["status"] == "unknown"
    assert row["reason"] == "cancelled"
    assert row["possibly_billed"] is True
    assert row["worst_case_usd"] == worst_case_usd(conversation_max_tokens())


async def test_finish_reason_length_is_not_retried_and_books_returned_usage(ledger, caplog):
    caplog.set_level(logging.WARNING)
    bodies = []

    async def fake(session, method, url, *, headers, json_body=None, timeout=120):
        bodies.append(json_body)
        return {"choices": [{"message": {"role": "assistant", "content": "cut"}, "finish_reason": "length"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 8192, "cost": 0.01}}

    provider = LocalLlmProvider(base_url=lambda: "https://llm.wavespeed.ai/v1")
    provider._request_json = fake
    with pytest.raises(Exception) as caught:
        await provider._llm_request(None, WAVESPEED, _user_body(), lambda _event: _async_none(), TurnHandle())
    assert "截断" in str(caught.value)
    assert len(bodies) == 1
    assert bodies[0]["max_tokens"] == conversation_max_tokens()
    assert "not retrying" in caplog.text
    row = guard.calls()[-1]
    assert row["status"] == "known"
    assert row["reason"] == "length"
    assert row["prompt_tokens"] == 10
    assert row["completion_tokens"] == 8192
    assert row["cost_usd"] == 0.01
    assert row["cost_source"] == "provider"


@pytest.mark.parametrize("context", ["tools", "reasoning", "nested_args", "flat_args", "function_call", "image"])
async def test_timeout_prices_text_and_tools_from_the_sent_body(ledger, context):
    bodies = []

    async def no_usage(session, method, url, *, headers, json_body=None, timeout=120):
        bodies.append(json_body)
        raise asyncio.TimeoutError

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1:9/v1")
    provider._request_json = no_usage
    endpoint = "http://127.0.0.1:9/v1/chat/completions"
    baseline = _user_body(max_tokens=1000)
    text = "计划" * 2500  # 5000 CJK tokens by the application's character rule.
    if context == "tools":
        expanded = {**baseline, "tools": [{"type": "function", "function": {
            "name": "update_plan", "description": text, "parameters": {"type": "object"},
        }}]}
    elif context == "image":
        expanded = _user_body(max_tokens=1000, messages=[{"role": "user", "content": [
            {"type": "text", "text": "hi"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "a" * 20000}},
        ]}])
    else:
        previous = {"role": "assistant", "content": None}
        if context == "reasoning":
            previous["reasoning_content"] = text
        elif context == "nested_args":
            previous["tool_calls"] = [{"function": {"arguments": json.dumps({"plan": text}, ensure_ascii=False)}}]
        elif context == "flat_args":
            previous["tool_calls"] = [{"function": {"name": "update_plan"}, "arguments": {"plan": text}}]
        else:
            previous["function_call"] = {"name": "update_plan", "arguments": {"plan": text}}
        expanded = {**baseline, "messages": [previous, *baseline["messages"]]}

    for body in (baseline, expanded):
        with pytest.raises(guard.LlmCallAborted):
            await provider._llm_request(None, endpoint, body, lambda _event: _async_none(),
                                        TurnHandle(), guard.AttemptBudget(limit=1))
    assert bodies == [baseline, expanded]
    original, changed = guard.calls()
    assert changed["status"] == "unknown" and changed["cost_usd"] is None
    if context == "image":
        assert changed["worst_case_usd"] == original["worst_case_usd"]
    else:
        text_cost = len(text) * guard.FLASH_INPUT_USD_PER_MILLION / 1_000_000
        assert changed["worst_case_usd"] >= round(original["worst_case_usd"] + text_cost, 6)


def test_unknown_prompt_estimate_ignores_invalid_request_containers(ledger):
    row = guard.record_unknown("http://127.0.0.1:9/v1/chat/completions", {
        "model": "m",
        "messages": [True, {"content": None, "reasoning_content": False, "tool_calls": [{"arguments": {1, 2}}]}],
        "tools": [{"name": float("nan")}],
    }, "timeout")
    assert row["worst_case_usd"] == worst_case_usd(conversation_max_tokens())
    assert row["status"] == "unknown"


async def test_overflow_and_timeout_share_one_attempt_cap(ledger, monkeypatch):
    monkeypatch.setattr("ComfyArt.bot.local_llm._RETRY_BACKOFF_S", (0.0, 0.0))
    bodies = []
    script = [
        LlmHttpError(400, "maximum context length is 100000 tokens. prompt is too long"),
        asyncio.TimeoutError(),
        asyncio.TimeoutError(),
        asyncio.TimeoutError(),
    ]

    async def fake(session, method, url, *, headers, json_body=None, timeout=120):
        bodies.append(json_body)
        raise script.pop(0)

    provider = LocalLlmProvider(base_url=lambda: "https://llm.wavespeed.ai/v1")
    provider._request_json = fake
    with pytest.raises(asyncio.TimeoutError):
        await provider._llm_request_fit(
            None, WAVESPEED, _user_body(), lambda _event: _async_none(), TurnHandle(),
            model="deepseek/deepseek-v4.1-flash-1017", window=200_000, refit=lambda messages, _w: messages)
    assert len(bodies) <= max_attempts()
    assert len(bodies) == max_attempts()
    assert all(body["max_tokens"] == conversation_max_tokens() for body in bodies)


def _largest_tool_payload():
    """4 questions x 12 options plus one quote_plan, padded to about 14.9k tokens."""
    from ComfyArt.api.bot_asks import validate_spec
    from ComfyArt.bot.local_llm import count_tokens

    questions = []
    for i in range(4):
        options = []
        for j in range(12):
            options.append({
                "id": f"q{i}o{j}",
                "label": f"方向 {i}-{j} 棚拍正面三分之四",
                "description": "保留服装轮廓和主色，换背景光线，不要改身份。",
                "recommended": j == 0,
                "image_url": f"https://cdn.example.invalid/thumb-{i}-{j}.jpg",
            })
        questions.append({
            "id": f"q{i}",
            "prompt": f"第 {i + 1} 题：这一组图接下来用哪种方向？",
            "options": options,
            "min_selections": 1,
            "max_selections": 12,
            "multi_select": True,
            "allow_other": True,
            "defaults": [f"q{i}o0"],
            "page": i + 1,
            "placeholder": "以上都不是，我自己写",
            "preselect": False,
        })
    ask = {"questions": questions, "page": 1, "page_count": 4, "allow_skip": True}
    validate_spec(ask)
    quote = {"steps": [
        {"text": "主图", "tool": "generate_image", "model": "wavespeed-ai/z-image/turbo",
         "arguments": {"prompt": "产品主图，白底，正面，保留标签文字", "ratio": "1:1", "count": 1}},
    ]}

    def dump():
        return json.dumps({
            "tool_calls": [
                {"function": {"name": "ask_user", "arguments": json.dumps(ask, ensure_ascii=False)}},
                {"function": {"name": "quote_plan", "arguments": json.dumps(quote, ensure_ascii=False)}},
            ]
        }, ensure_ascii=False)

    # CJK counts as one token. Pad until the legal args are about 14.9k tokens.
    while count_tokens(dump()) < 14_900:
        quote["steps"][0]["arguments"]["prompt"] += "景"
    payload = dump()
    return ask, quote, payload, count_tokens(payload)


def test_chat_cap_fits_four_question_ask_user_plus_quote_plan():
    _ask, _quote, _payload, tool_tokens = _largest_tool_payload()
    assert 14_500 <= tool_tokens <= 15_500
    assert tool_tokens <= conversation_max_tokens()


async def test_large_tools_plus_reasoning_does_not_hit_length(ledger, monkeypatch):
    """~14.9k tool args plus ~17k reasoning tokens still fit in the chat cap.

    There is no separate reasoning budget. The fake model stops normally.
    """
    monkeypatch.delenv("COMFYART_LLM_USD_GATE", raising=False)
    ask, quote, _payload, tool_tokens = _largest_tool_payload()
    reasoning_tokens = 17_000
    assert tool_tokens + reasoning_tokens > 16_384
    assert tool_tokens + reasoning_tokens <= conversation_max_tokens()
    bodies = []

    async def fake(session, method, url, *, headers, json_body=None, timeout=120):
        bodies.append(json_body)
        cap = int(json_body["max_tokens"])
        needed = tool_tokens + reasoning_tokens
        # Truncate at the cap the request actually sent. 16384 would cut this call.
        if needed > cap:
            return {
                "choices": [{"finish_reason": "length", "message": {"role": "assistant", "content": ""}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": cap,
                          "completion_tokens_details": {"reasoning_tokens": min(reasoning_tokens, cap)}},
            }
        return {
            "choices": [{
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"id": "ask", "type": "function", "function": {
                            "name": "ask_user", "arguments": json.dumps(ask, ensure_ascii=False)}},
                        {"id": "quote", "type": "function", "function": {
                            "name": "quote_plan", "arguments": json.dumps(quote, ensure_ascii=False)}},
                    ],
                },
            }],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": needed,
                "completion_tokens_details": {"reasoning_tokens": reasoning_tokens},
            },
        }

    provider = LocalLlmProvider(base_url=lambda: "https://llm.wavespeed.ai/v1")
    provider._request_json = fake
    data = await provider._llm_request(None, WAVESPEED, _user_body(), lambda _event: _async_none(), TurnHandle())
    assert len(bodies) == 1
    assert bodies[0]["max_tokens"] == 32768
    assert "budget_tokens" not in json.dumps(bodies[0])
    assert data["choices"][0]["finish_reason"] != "length"
    usage = data["usage"]
    assert usage["completion_tokens_details"]["reasoning_tokens"] == reasoning_tokens
    assert usage["completion_tokens"] <= bodies[0]["max_tokens"]


async def test_usage_charge_is_prompt_plus_completion(ledger, monkeypatch):
    """Real finish() path. Stop is not mocked. 12345 + 5000 is 17345, not 16546."""
    from ComfyArt.bot.local_llm import count_tokens
    monkeypatch.delenv("COMFYART_LLM_USD_GATE", raising=False)
    bodies = []
    provider = _provider(bodies, usage={"prompt_tokens": 12345, "completion_tokens": 5000,
                                        "completion_tokens_details": {"reasoning_tokens": 100}})
    result = await _send(provider, monkeypatch, legacy=False)
    assert result.run is not None
    assert result.run["stop"]["reason"] == "done"
    logged = result.run["log"]["tokens"]
    assert logged == 12345 + 5000
    assert logged == 17345
    assert logged != 16546
    assert logged != 12345 + count_tokens("ok")
    assert result.run["log"]["llm_prompt_tokens"] == 12345
    assert result.run["log"]["llm_completion_tokens"] == 5000


async def test_agent_loop_length_reaches_the_ledger(ledger, monkeypatch):
    """Real finish() path. Stop / StopReason are the production classes, not fakes."""
    from ComfyArt.bot.llm_call_guard import truncated_text
    monkeypatch.delenv("COMFYART_LLM_USD_GATE", raising=False)
    bodies = []

    async def fake(session, method, url, *, headers, json_body=None, timeout=120):
        if not str(url).endswith("/chat/completions"):
            return {"data": [{"id": "deepseek/deepseek-v4.1-flash-1017"}]}
        bodies.append(json_body)
        return {"choices": [{"finish_reason": "length", "message": {"role": "assistant", "content": "cut"}}]}

    provider = LocalLlmProvider(base_url=lambda: "https://llm.wavespeed.ai/v1")
    provider._request_json = fake
    result = await _send(provider, monkeypatch, legacy=False)
    message = result.error or ""
    assert message == truncated_text("zh")
    assert "可修复" in message and "拆小" in message
    assert "invalid sub-reason" not in message
    assert "error:output_truncated" not in message
    assert result.run is not None
    assert result.run["stop"]["reason"] == "error"
    assert result.run["stop"]["sub"] == "output_truncated"
    assert result.run["stop"]["code"] == "error:output_truncated"
    assert len(bodies) == 1
    cap_amount = worst_case_usd(bodies[0]["max_tokens"], guard.prompt_tokens_of(bodies[0]))
    row = guard.calls()[-1]
    assert row["status"] == "unknown"
    assert row["possibly_billed"] is True
    assert row["note"] == "未知、可能已计费"
    assert row["reason"] == "length"
    assert row["worst_case_usd"] == cap_amount
    assert row["worst_case_usd"] > 0
    assert row["cost_usd"] is None
    assert result.run["log"]["llm_worst_case_usd"] == cap_amount
    assert result.run["log"]["llm_unknown_calls"] >= 1


async def test_retry_cap_is_shared_and_logged(ledger, monkeypatch, caplog):
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr("ComfyArt.bot.local_llm._RETRY_BACKOFF_S", (0.0, 0.0))
    monkeypatch.setattr("ComfyArt.bot.local_llm._RATE_LIMIT_WAIT_S", (0.0, 0.0))
    bodies = []
    provider = _provider(bodies, faults=[LlmHttpError(429, "slow", 0.0), LlmHttpError(503, "busy")])
    await provider._llm_request(None, WAVESPEED, _user_body(), lambda _event: _async_none(), TurnHandle())
    assert len(bodies) == 3
    assert len(bodies) <= max_attempts()
    assert all(body["max_tokens"] == conversation_max_tokens() for body in bodies)
    assert "retry 1/3" in caplog.text
    assert "retry 2/3" in caplog.text
    assert "retry 3/" not in caplog.text
