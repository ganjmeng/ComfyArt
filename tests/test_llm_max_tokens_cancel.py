"""Chat output cap, timeout cancel, and usage ledger. Mock HTTP only.

No WaveSpeed, DeepSeek, Replicate, or kie call, and no provider secret is read.
"""
from __future__ import annotations

import asyncio
import logging

import pytest

from ComfyArt.api import provider_admin
from ComfyArt.bot import llm_call_guard as guard
from ComfyArt.bot.llm_call_guard import (
    FLASH_INPUT_USD_PER_MILLION,
    FLASH_OUTPUT_USD_PER_MILLION,
    conversation_max_tokens,
    prepare_chat_body,
    summarize_accounts,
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


def test_prepare_sets_cap_and_clamps_thinking_budgets():
    body = _user_body(
        thinking={"type": "enabled", "budget_tokens": 100_000},
        reasoning={"effort": "low", "max_tokens": 50_000, "budget_tokens": 40_000},
    )
    out = prepare_chat_body(WAVESPEED, body)
    assert out["max_tokens"] == 8192
    assert out["thinking"]["budget_tokens"] == 8192
    assert out["thinking"]["type"] == "enabled"
    assert out["reasoning"]["max_tokens"] == 8192
    assert out["reasoning"]["budget_tokens"] == 8192
    assert out["reasoning"]["effort"] == "low"
    assert body["thinking"]["budget_tokens"] == 100_000
    assert "max_tokens" not in body


def test_prepare_keeps_a_lower_explicit_cap_and_reads_the_env(monkeypatch):
    kept = prepare_chat_body(WAVESPEED, _user_body(max_tokens=1000))
    assert kept["max_tokens"] == 1000
    monkeypatch.setenv("COMFYART_LLM_MAX_TOKENS", "4096")
    assert conversation_max_tokens() == 4096
    assert prepare_chat_body(WAVESPEED, _user_body())["max_tokens"] == 4096
    monkeypatch.setenv("COMFYART_LLM_MAX_TOKENS", "nope")
    assert conversation_max_tokens() == 8192
    monkeypatch.setenv("COMFYART_LLM_MAX_TOKENS", "999999")
    assert conversation_max_tokens() == 131072


def test_prepare_does_not_rewrite_a_gated_official_max_tokens(monkeypatch):
    monkeypatch.setenv("COMFYART_LLM_USD_GATE", "1")
    token = provider_admin._llm_lock.set(_route())
    try:
        out = prepare_chat_body(OFFICIAL, {"model": "deepseek-flash", "messages": [{"role": "user", "content": "hi"}]})
    finally:
        provider_admin._llm_lock.reset(token)
    assert "max_tokens" not in out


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
        assert body["max_tokens"] == 8192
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
    bodies = []

    async def fake(session, method, url, *, headers, json_body=None, timeout=120):
        bodies.append(json_body)
        return {"choices": [{"message": {"content": "short"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2, "reasoning_tokens": 1}}

    provider = LocalLlmProvider(base_url=lambda: "https://llm.wavespeed.ai/v1")
    provider._request_json = fake
    text = await provider._summarize_llm(None, "https://llm.wavespeed.ai/v1", "deepseek/deepseek-v4.1-flash-1017", "", "old")
    assert text == "short"
    assert bodies[0]["max_tokens"] == 8192
    assert "tools" not in bodies[0]
    row = guard.calls()[-1]
    expected = round((4 * FLASH_INPUT_USD_PER_MILLION + 2 * FLASH_OUTPUT_USD_PER_MILLION) / 1_000_000, 6)
    assert row["status"] == "known"
    assert row["cost_source"] == "rate_card"
    assert row["cost_usd"] == expected
    assert row["cost_usd"] > 0
    assert row["reasoning_tokens"] == 1


async def test_oneshot_wavespeed_body_has_max_tokens(ledger):
    seen = []

    async def transport(session, method, url, *, headers, json_body=None, timeout=120):
        seen.append(json_body)
        return {"choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 3, "cost_usd": 0.004}}

    await provider_admin.gated_llm_http(
        None, "POST", WAVESPEED, headers={},
        json_body={"model": "deepseek/deepseek-v4.1-flash-1017", "messages": [{"role": "user", "content": "hi"}],
                   "stream": False},
        transport=transport,
    )
    assert seen[0]["max_tokens"] == 8192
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


async def test_timeout_closes_the_connection_and_is_not_retried(ledger, caplog):
    caplog.set_level(logging.WARNING)

    async def hang():
        raise asyncio.TimeoutError()

    session = _Session(hang)
    provider = LocalLlmProvider(base_url=lambda: "https://llm.wavespeed.ai/v1")
    events = []

    async def emit(event):
        events.append(event)

    with pytest.raises(asyncio.TimeoutError):
        await provider._llm_request(session, WAVESPEED, _user_body(), emit, TurnHandle())
    assert session.entered == 1
    assert session.exited == 1
    assert session.closed == 1
    assert events == []
    assert "timeout retry cap is 0" in caplog.text
    row = guard.calls()[-1]
    assert row["status"] == "unknown"
    assert row["possibly_billed"] is True
    assert row["reason"] == "timeout"
    assert row["note"] == "未知、可能已计费"
    assert row["cost_usd"] is None
    assert row["max_tokens"] == 8192
    assert row["worst_case_usd"] == worst_case_usd(8192)
    assert row["worst_case_usd"] > 0
    totals = summarize_accounts(provider.llm_call_accounts)
    assert totals["llm_worst_case_usd"] == row["worst_case_usd"]
    assert totals["llm_unknown_calls"] == 1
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
    assert row["worst_case_usd"] == worst_case_usd(8192)


async def test_retry_cap_is_two_and_logged(ledger, monkeypatch, caplog):
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr("ComfyArt.bot.local_llm._RETRY_BACKOFF_S", (0.0, 0.0))
    monkeypatch.setattr("ComfyArt.bot.local_llm._RATE_LIMIT_WAIT_S", (0.0, 0.0))
    bodies = []
    provider = _provider(bodies, faults=[LlmHttpError(429, "slow", 0.0), LlmHttpError(503, "busy")])
    await provider._llm_request(None, WAVESPEED, _user_body(), lambda _event: _async_none(), TurnHandle())
    assert len(bodies) == 3
    assert all(body["max_tokens"] == 8192 for body in bodies)
    assert "retry 1/2" in caplog.text
    assert "retry 2/2" in caplog.text
    assert "retry 3/" not in caplog.text
