"""Cut a runaway tool-argument stream before the provider finishes it.

The chat body is read as HTTP chunks. Only that socket is fake. No WaveSpeed,
DeepSeek, Replicate, or kie call.
"""
from __future__ import annotations

import json

import pytest

from ComfyArt.bot import llm_call_guard as guard
from ComfyArt.bot.llm_call_guard import (
    TOOL_ARG_LIMIT_MIN_SAMPLES,
    TOOL_ARG_LIMIT_MULTIPLIER,
    TRUNCATED_TOOL_ARGUMENTS,
    conversation_max_tokens,
    repeated_segment,
    tool_arg_stream_limit,
    truncated_text,
)
from ComfyArt.bot import local_llm as local_llm_mod
from ComfyArt.bot.local_llm import LocalLlmProvider, _ToolArgWatch, _split_utf8, count_tokens

_REAL_ABORT = local_llm_mod.abort_upstream
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from ComfyArt.bot.run_store import set_run_store


SENTENCE = "RUNAWAY8F3这一句被原样重复了很多次。"
SENTINEL = "STOPREADING"
HOSTS = ("wavespeed.ai", "api.deepseek.com", "replicate.com", "kie.ai")


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.delenv("COMFYART_LLM_MAX_TOKENS_CHAT", raising=False)
    monkeypatch.setattr(guard, "ledger_path", lambda: str(tmp_path / "llm_call_ledger.json"))
    return tmp_path / "llm_call_ledger.json"


@pytest.fixture
def store():
    from ComfyArt.api.run_store_sqlite import SqliteRunStore
    saved = SqliteRunStore()
    set_run_store(saved)
    yield saved
    set_run_store(None)


def _seed(path, values) -> None:
    path.write_text(json.dumps({"calls": [
        {"tool_arg_tokens": value, "status": "known"} for value in values
    ]}), encoding="utf-8")


def _unique_text(tokens: int) -> str:
    """Non-periodic text of exactly ``tokens`` tokens. A short cycle would look like a repeat.

    The rounding in ``count_tokens`` is on the whole string, so the piece count
    is grown until the total reaches ``tokens`` and then trimmed.
    """
    parts = []
    cjk = other = 0
    index = 0
    while cjk + (other + 3) // 4 < tokens:
        parts.append(f"项{index:05d}")
        cjk += 1
        other += 5
        index += 1
    text = "".join(parts)
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi) // 2
        if count_tokens(text[:mid]) < tokens:
            lo = mid + 1
        else:
            hi = mid
    return text[:lo]


def _long_card() -> dict:
    questions = []
    for q in range(4):
        options = []
        for o in range(12):
            label = (
                f"第{q + 1}问第{o + 1}个方向"
                + "".join(f"款式{q:02d}{o:02d}{k:02d}构图配色材质都不同" for k in range(8))
            )
            options.append({
                "id": f"q{q}o{o}",
                "label": label,
                "description": label + f"补充说明{q:02d}{o:02d}不与其它选项相同",
            })
        questions.append({
            "id": f"q{q}",
            "prompt": f"请从第{q + 1}组里选一个方向，每一项的文案都是单独写的。",
            "options": options,
        })
    return {"questions": questions}


def _completion(name: str, arguments: str, *, finish: str = "tool_calls", usage: dict | None = None) -> str:
    payload = {
        "choices": [{
            "finish_reason": finish,
            "message": {
                "role": "assistant",
                "content": "" if finish == "tool_calls" else "好",
                "tool_calls": [] if finish != "tool_calls" else [{
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }],
            },
        }],
    }
    if usage is not None:
        payload["usage"] = usage
    return json.dumps(payload, ensure_ascii=False)


class _Chunks:
    def __init__(self, pieces: list[bytes]):
        self.pieces = pieces
        self.yielded = 0
        self.data = b""

    def iter_chunked(self, _n):
        return self._gen()

    async def _gen(self):
        for piece in self.pieces:
            self.yielded += 1
            self.data += piece
            yield piece


def _chunks(text: str, size: int = 48) -> _Chunks:
    raw = text.encode("utf-8")
    pieces = [raw[i:i + size] for i in range(0, len(raw), size)] or [b""]
    return _Chunks(pieces)


class _Resp:
    def __init__(self, status: int, body: bytes | None = None, chunks: _Chunks | None = None):
        self.status = status
        self.headers = {}
        self._body = body
        self.content = chunks

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def text(self):
        if self._body is None:
            raise AssertionError("chunked body was read with text()")
        return self._body.decode()


class _Session:
    def __init__(self, chats: list):
        self.chats = list(chats)
        self.tools = []
        self.chat_bodies = []
        self.closed = 0
        self.urls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    def request(self, method, url, **kwargs):
        target = str(url)
        self.urls.append(target)
        for host in HOSTS:
            if host in target:
                raise AssertionError(f"real provider host reached: {target}")
        if method == "GET" or target.endswith("/models"):
            return _Resp(200, json.dumps({"data": [{"id": "m"}]}).encode())
        if target.endswith("/chat/completions"):
            self.chat_bodies.append(kwargs.get("json"))
            if not self.chats:
                raise AssertionError("unexpected chat completion")
            nxt = self.chats.pop(0)
            if isinstance(nxt, (bytes, str)):
                raw = nxt.encode() if isinstance(nxt, str) else nxt
                return _Resp(200, raw)
            return _Resp(200, chunks=nxt)
        payload = kwargs.get("json") or {}
        if payload.get("method") == "tools/list":
            return _Resp(200, json.dumps({"result": {"tools": [
                {"name": "ask_user", "description": "ask", "inputSchema": {"type": "object"}},
                {"name": "update_plan", "description": "plan", "inputSchema": {"type": "object"}},
            ]}}).encode())
        if payload.get("method") == "tools/call":
            params = payload.get("params") or {}
            self.tools.append(params)
            return _Resp(200, json.dumps({
                "jsonrpc": "2.0", "id": payload.get("id"),
                "result": {"content": [{"type": "text", "text": "ok"}]},
            }).encode())
        raise AssertionError(f"unexpected HTTP {method} {target} {payload.get('method')}")

    async def close(self):
        self.closed += 1


def _feed(body: str, limit: int, step: int = 9) -> tuple[_ToolArgWatch, str]:
    watch = _ToolArgWatch(limit)
    pending = b""
    raw = body.encode("utf-8")
    reason = ""
    for index in range(0, len(raw), step):
        complete, pending = _split_utf8(pending + raw[index:index + step])
        if not complete:
            continue
        reason = watch.feed(complete.decode("utf-8"))
        if reason:
            return watch, reason
    if pending:
        reason = watch.feed(pending.decode("utf-8", "replace"))
    return watch, reason


def _provider(monkeypatch, session, aborts: list):
    monkeypatch.delenv("COMFYART_LLM_USD_GATE", raising=False)
    monkeypatch.delenv("COMFYART_AGENT_BUDGET_LOOP", raising=False)
    monkeypatch.delenv("COMFYART_LOCAL_LLM_API_KEY", raising=False)
    monkeypatch.delenv("WAVESPEED_API_KEY", raising=False)

    async def no_plan(*_args, **_kwargs):
        return None

    monkeypatch.setattr("ComfyArt.bot.shot_plan.run_plan_card", no_plan)
    monkeypatch.setattr(local_llm_mod.aiohttp, "ClientSession", lambda *_a, **_k: session)

    async def wrapped(sess, reason, *, final=True):
        aborts.append((reason, final))
        await _REAL_ABORT(sess, reason, final=final)

    monkeypatch.setattr(local_llm_mod, "abort_upstream", wrapped)
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1:9/v1")

    async def price(_model, _inputs):
        return (0.0, "quote", "test-offline")

    monkeypatch.setattr(provider, "_price_one", price)
    return provider


async def _send(provider):
    events = []

    async def emit(event):
        events.append(event)

    result = await provider.send(
        TurnRequest(chat_id="cut", user_text="继续这一步", lang="zh", model="m",
                    mcp_endpoint="http://127.0.0.1:9/mcp"),
        emit,
        TurnHandle(),
    )
    return result, events


def _flat_state(store, result) -> str:
    state = store.get_run(result.run["run_id"])["state"]
    return json.dumps(state, ensure_ascii=False, default=str)


def _stored_arguments(store, result) -> list:
    state = store.get_run(result.run["run_id"])["state"]
    found = []
    for message in state["messages_compact"]:
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            if "arguments" in function:
                found.append(function["arguments"])
    return found


def test_repeated_sentence_is_detected_and_a_chinese_option_list_is_not():
    prefix = '{"questions":[{"id":"q1","prompt":"'
    assert repeated_segment(prefix + SENTENCE * 7) is False
    assert repeated_segment(prefix + SENTENCE * 8) is True
    assert repeated_segment(prefix + SENTENCE * 8 + SENTENCE[:6]) is True
    card = json.dumps(_long_card(), ensure_ascii=False)
    assert count_tokens(card) > 2_000
    assert repeated_segment(card) is False
    # A 15-character block is under the minimum segment, and eight copies are
    # too short for a longer period to fit eight times.
    assert repeated_segment("abcdefghijklmno" * 8) is False
    assert repeated_segment("abcdefghijklmnop" * 8) is True


def test_limit_is_percentile_times_multiplier_and_off_below_twenty_samples(ledger):
    assert tool_arg_stream_limit() is None
    _seed(ledger, [1_000] * (TOOL_ARG_LIMIT_MIN_SAMPLES - 1))
    assert tool_arg_stream_limit() is None
    _seed(ledger, [0] * TOOL_ARG_LIMIT_MIN_SAMPLES)
    assert tool_arg_stream_limit() is None
    p95 = 1_000
    _seed(ledger, [p95] * (TOOL_ARG_LIMIT_MIN_SAMPLES - 1) + [80_000])
    limit = p95 * TOOL_ARG_LIMIT_MULTIPLIER
    assert tool_arg_stream_limit() == limit
    assert limit != 80_000 * TOOL_ARG_LIMIT_MULTIPLIER
    assert limit < 32_768
    assert limit != conversation_max_tokens()


def test_parseable_tool_args_are_sampled_and_a_blob_is_not(ledger):
    args = '{"prompt":"你好世界"}'
    guard.record_response(
        "http://127.0.0.1:9/v1/chat/completions",
        {"model": "m", "max_tokens": 100},
        {"choices": [{"message": {"tool_calls": [
            {"function": {"name": "ask_user", "arguments": args}},
        ]}}], "usage": {"prompt_tokens": 2, "completion_tokens": 4}},
    )
    assert guard.calls()[-1]["tool_arg_tokens"] == count_tokens(args)
    guard.record_response(
        "http://127.0.0.1:9/v1/chat/completions",
        {"model": "m", "max_tokens": 100},
        {"choices": [{"message": {"tool_calls": [
            {"function": {"name": "ask_user", "arguments": '{"prompt":'}},
        ]}}], "usage": {"prompt_tokens": 2, "completion_tokens": 4}},
    )
    assert "tool_arg_tokens" not in guard.calls()[-1]


def test_chunked_argument_text_survives_a_split_multibyte_sequence():
    raw_args = "你好，选项各不相同。" * 6
    escaped = json.dumps(raw_args, ensure_ascii=False)[1:-1]
    body = (
        '{"choices":[{"message":{"tool_calls":[{"id":"c1","type":"function",'
        '"function":{"name":"ask_user","arguments":"' + escaped
    )
    watch, reason = _feed(body, limit=10**9, step=5)
    assert reason == ""
    assert watch.tool_name == "ask_user"
    assert watch.tool_id == "c1"
    assert "".join(watch.decoded) == raw_args


@pytest.mark.parametrize("tool_name", ["ask_user", "update_plan"])
async def test_repeating_tool_args_abort_early_and_stay_out_of_history(
        ledger, store, monkeypatch, caplog, tool_name):
    caplog.set_level("WARNING")
    aborts = []
    argument = '{"questions":[{"id":"q1","prompt":"' + SENTENCE * 1300
    body = _completion(tool_name, argument, usage={
        "prompt_tokens": 17_584, "completion_tokens": 40_960, "cost": 0.06,
    })
    chunks = _chunks(body)
    assert len(chunks.pieces) > 500
    session = _Session([chunks])
    provider = _provider(monkeypatch, session, aborts)
    result, events = await _send(provider)

    assert aborts == [("tool_arg_repeat", True)]
    assert chunks.yielded < len(chunks.pieces) / 10
    assert session.closed >= 1
    assert len(session.chat_bodies) == 1
    assert session.chat_bodies[0].get("stream") is not True
    assert session.chat_bodies[0]["max_tokens"] == conversation_max_tokens()
    assert session.tools == []
    assert not any(event.t == "tool_use" for event in events)
    assert result.error == truncated_text("zh")
    assert result.run is not None
    assert result.run["stop"]["reason"] == "error"
    assert result.run["stop"]["sub"] == "output_truncated"
    assert "not retrying" in caplog.text
    assert SENTENCE not in caplog.text

    flat = _flat_state(store, result)
    assert SENTENCE not in flat
    assert _stored_arguments(store, result) == [TRUNCATED_TOOL_ARGUMENTS]
    row = guard.calls()[-1]
    assert row["status"] == "known"
    assert 0 < row["completion_tokens"] < 2_000
    assert row["completion_tokens"] < 32_768
    assert row["completion_tokens"] != 40_960
    assert "tool_arg_tokens" not in row


async def test_long_chinese_ask_user_is_not_aborted(ledger, store, monkeypatch):
    aborts = []
    argument = json.dumps(_long_card(), ensure_ascii=False)
    assert tool_arg_stream_limit() is None
    assert count_tokens(argument) > 2_000
    assert repeated_segment(argument) is False
    first = _chunks(_completion("ask_user", argument, usage={"prompt_tokens": 20, "completion_tokens": 30}))
    second = _chunks(_completion(
        "ask_user", "", finish="stop", usage={"prompt_tokens": 8, "completion_tokens": 2}))
    session = _Session([first, second])
    provider = _provider(monkeypatch, session, aborts)
    result, events = await _send(provider)

    assert aborts == []
    assert first.yielded == len(first.pieces)
    assert [call.get("name") for call in session.tools] == ["ask_user"]
    assert any(event.t == "tool_use" and event.name == "ask_user" for event in events)
    assert result.error == ""
    assert result.run is not None
    assert result.run["stop"]["reason"] == "done"
    assert len(session.chat_bodies) == 2


async def test_p95_overrun_aborts_well_below_the_chat_cap(ledger, store, monkeypatch):
    p95 = 800
    _seed(ledger, [p95] * (TOOL_ARG_LIMIT_MIN_SAMPLES - 1) + [50_000])
    limit = p95 * TOOL_ARG_LIMIT_MULTIPLIER
    assert tool_arg_stream_limit() == limit
    assert limit < 32_768

    aborts = []
    under_text = _unique_text(limit - 200)
    assert count_tokens(under_text) < limit
    assert repeated_segment(under_text) is False
    under = _chunks(_completion("ask_user", under_text, usage={
        "prompt_tokens": 10, "completion_tokens": count_tokens(under_text),
    }))
    session = _Session([under])
    provider = _provider(monkeypatch, session, aborts)
    under_result, _events = await _send(provider)
    assert aborts == []
    assert under.yielded == len(under.pieces)
    assert under_result.run is not None

    aborts.clear()
    over_text = _unique_text(limit + 80)
    assert limit < count_tokens(over_text) < 32_768
    assert repeated_segment(over_text) is False
    blob = over_text + (SENTINEL * 40)
    over = _chunks(_completion("update_plan", blob, usage={
        "prompt_tokens": 1_200, "completion_tokens": 40_960, "cost": 0.06,
    }))
    session = _Session([over])
    provider = _provider(monkeypatch, session, aborts)
    result, events = await _send(provider)

    assert aborts == [("tool_arg_length", True)]
    assert over.yielded < len(over.pieces)
    assert SENTINEL.encode() not in over.data
    assert session.tools == []
    assert not any(event.t == "tool_use" for event in events)
    assert result.error == truncated_text("zh")
    assert result.run["stop"]["sub"] == "output_truncated"
    flat = _flat_state(store, result)
    assert over_text[:40] not in flat
    assert SENTINEL not in flat
    assert _stored_arguments(store, result) == [TRUNCATED_TOOL_ARGUMENTS]
    row = guard.calls()[-1]
    assert row["status"] == "known"
    assert limit < row["completion_tokens"] < limit + 150
    assert row["completion_tokens"] < 32_768
    assert row["completion_tokens"] != 40_960


async def test_length_finish_without_a_tool_call_books_actual_and_skips_history(
        ledger, store, monkeypatch, caplog):
    """finish_reason=length, about 5,000 completion tokens, no tool call.

    Same stop as a truncated tool call: one request, the returned count is
    booked, and the cut text is not stored.
    """
    caplog.set_level("WARNING")
    marker = "LENGTH5K这一段是被截断的正文，不能进历史。"
    content = marker + "后面还有一些没有写完的话。"
    body = json.dumps({
        "choices": [{
            "finish_reason": "length",
            "message": {"role": "assistant", "content": content},
        }],
        "usage": {"prompt_tokens": 1_200, "completion_tokens": 5_000, "cost": 0.0072},
    }, ensure_ascii=False)
    chunks = _chunks(body)
    aborts = []
    session = _Session([chunks])
    provider = _provider(monkeypatch, session, aborts)
    result, events = await _send(provider)

    assert aborts == []
    assert chunks.yielded == len(chunks.pieces)
    assert len(session.chat_bodies) == 1
    assert session.tools == []
    assert not any(event.t == "tool_use" or event.t == "delta" for event in events)
    assert result.error == truncated_text("zh")
    assert marker not in (result.error or "")
    assert result.run is not None
    assert result.run["stop"]["reason"] == "error"
    assert result.run["stop"]["sub"] == "output_truncated"
    assert "not retrying" in caplog.text
    assert marker not in caplog.text

    state = store.get_run(result.run["run_id"])["state"]
    flat = json.dumps(state, ensure_ascii=False, default=str)
    assert marker not in flat
    assert content not in flat
    assert not any(message.get("role") == "assistant" for message in state["messages_compact"])
    row = guard.calls()[-1]
    assert row["status"] == "known"
    assert row["prompt_tokens"] == 1_200
    assert row["completion_tokens"] == 5_000
    assert row["completion_tokens"] < 32_768
    assert row["cost_usd"] == 0.0072
    assert row["cost_source"] == "provider"
    assert row["completion_tokens"] != conversation_max_tokens()
