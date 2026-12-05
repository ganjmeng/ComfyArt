"""Output cap, attempt budget, and call ledger for chat completions.

``LLM_CALL_CONFIG`` is the only place the ceilings, the per-step request cap,
and the client timeout are written. Every chat POST reads them from here.
The official USD gate is not required. No network and no provider secrets.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
from typing import Any, Optional
from urllib.parse import urlparse

_log = logging.getLogger("comfyart.llm_call_guard")

# Single config for every chat POST. Call sites read this dict (via the
# helpers below) and do not write the numbers themselves. DeepSeek reasoning
# counts toward chat_max_tokens; it is not a second budget.
# chat_max_tokens fits a 4-question ask_user (12 options, ~14.9k tokens) plus
# quote_plan, and still has room for DeepSeek reasoning (~17k) inside the same cap.
LLM_CALL_CONFIG = {
    "chat_max_tokens": 32_768,
    "summary_max_tokens": 1_024,
    "route_max_tokens": 2_048,
    "max_attempts": 3,
    "chat_timeout_s": 180,
}
MAX_CONFIGURABLE_OUTPUT = 131_072
ENV_CHAT_MAX_TOKENS = "COMFYART_LLM_MAX_TOKENS_CHAT"
ENV_SUMMARY_MAX_TOKENS = "COMFYART_LLM_MAX_TOKENS_SUMMARY"
ENV_ROUTE_MAX_TOKENS = "COMFYART_LLM_MAX_TOKENS_ROUTE"
ENV_MAX_ATTEMPTS = "COMFYART_LLM_MAX_ATTEMPTS"
ENV_CHAT_TIMEOUT_S = "COMFYART_LLM_CHAT_TIMEOUT_S"
_TIERS = {
    "chat": (ENV_CHAT_MAX_TOKENS, "chat_max_tokens"),
    "summary": (ENV_SUMMARY_MAX_TOKENS, "summary_max_tokens"),
    "route": (ENV_ROUTE_MAX_TOKENS, "route_max_tokens"),
}

# Published DeepSeek-V4.1-Flash peak rates, USD per 1M tokens. 131072 * $1.20 / 1M
# = $0.1572864, which matches the measured ~$0.157 WaveSpeed lines. Used only when
# the supplier omits cost, and for the timeout worst case. Not a live quote.
FLASH_INPUT_USD_PER_MILLION = 0.30
FLASH_OUTPUT_USD_PER_MILLION = 1.20

_LEDGER_NAME = "llm_call_ledger.json"
_MAX_CALLS = 500
_lock = threading.Lock()

# Numeric budgets only. reasoning_effort is an enum and is left unchanged.
_BUDGET_FIELDS = (
    ("thinking", "budget_tokens"),
    ("reasoning", "max_tokens"),
    ("reasoning", "budget_tokens"),
)


class LlmCallAborted(TimeoutError):
    """A chat POST was given up. ``account`` is the ledger row (unknown cost)."""

    def __init__(self, account: dict) -> None:
        self.account = account
        super().__init__(str(account.get("reason") or "aborted"))


class LlmOutputTruncated(Exception):
    """Output was cut off. Not retried.

    That is ``finish_reason=length``, or tool-call arguments that are not JSON.
    ``response`` is the supplier payload when there is one, so the caller can
    store a short marker instead of the broken arguments. The message says how
    to repair the step.
    """

    def __init__(self, account: dict, response: Any = None) -> None:
        self.account = account
        self.response = response
        super().__init__(truncated_text("zh"))


def truncated_text(lang: str) -> str:
    if lang == "en":
        return ("The model output was truncated at the output cap. This is repairable: "
                "split this step or return less in one reply. It was not retried automatically.")
    return ("模型输出被截断了（达到输出上限）。这是可修复的：请把这一步拆小，或减少一次返回的内容后再试。"
            "没有自动重试。")


def _configured_int(env: str, default: int, lo: int, hi: int) -> int:
    raw = os.environ.get(env, "").strip()
    if not raw:
        return default
    try:
        n = int(raw)
    except ValueError:
        return default
    if n < lo:
        return default
    return min(n, hi)


def max_tokens_for(tier: str) -> int:
    """Cap for one call tier, from LLM_CALL_CONFIG. Invalid env values fall back."""
    env, key = _TIERS[tier]
    return _configured_int(env, int(LLM_CALL_CONFIG[key]), 1, MAX_CONFIGURABLE_OUTPUT)


def conversation_max_tokens() -> int:
    """Chat-tier cap (main loop and the legacy loop)."""
    return max_tokens_for("chat")


def summary_max_tokens() -> int:
    return max_tokens_for("summary")


def route_max_tokens() -> int:
    return max_tokens_for("route")


def max_attempts() -> int:
    """Total chat POSTs allowed inside one step, including the first send."""
    return _configured_int(ENV_MAX_ATTEMPTS, int(LLM_CALL_CONFIG["max_attempts"]), 1, 20)


def chat_timeout_s() -> float:
    """Client timeout for a chat POST. The summary call keeps its own shorter timeout."""
    return float(_configured_int(ENV_CHAT_TIMEOUT_S, int(LLM_CALL_CONFIG["chat_timeout_s"]), 1, 600))


class AttemptBudget:
    """One step's shared POST budget: timeouts, 429, 5xx, overflow, and reasoning resends."""

    def __init__(self, limit: Optional[int] = None) -> None:
        self.limit = max_attempts() if limit is None else int(limit)
        self.used = 0

    def allow(self) -> bool:
        return self.used < self.limit

    def take(self) -> int:
        if not self.allow():
            raise RuntimeError("attempt cap already used")
        self.used += 1
        return self.used


def output_truncated(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return False
    return choices[0].get("finish_reason") == "length"


# Stored in place of tool arguments that are not JSON. Valid JSON, so a later
# parse does not look truncated again, and short, so the blob is not replayed.
TRUNCATED_TOOL_ARGUMENTS = '{"truncated":true}'


def json_arguments_unparseable(raw: Any) -> bool:
    """True when tool arguments were sent as text that is not JSON.

    A missing or blank value is not truncation: callers already treat that as
    ``{}``. A dict was already parsed by the provider.
    """
    if isinstance(raw, dict) or raw is None or not isinstance(raw, str):
        return False
    if not raw.strip():
        return False
    try:
        json.loads(raw)
    except ValueError:
        return True
    return False


def _choice_message(data: Any) -> dict:
    if not isinstance(data, dict):
        return {}
    if isinstance(data.get("tool_calls"), list):
        return data
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return {}
    message = choices[0].get("message")
    return message if isinstance(message, dict) else {}


def response_tool_args_unparseable(data: Any) -> bool:
    """True when any tool call in this supplier payload has non-JSON arguments."""
    message = _choice_message(data)
    calls = message.get("tool_calls") if isinstance(message, dict) else None
    if not isinstance(calls, list):
        return False
    for call in calls:
        if not isinstance(call, dict):
            continue
        function = call.get("function")
        if isinstance(function, dict) and "arguments" in function:
            raw = function.get("arguments")
        else:
            raw = call.get("arguments")
        if json_arguments_unparseable(raw):
            return True
    return False


def _as_int(value: Any) -> Optional[int]:
    # JSON integers above this range cannot be represented losslessly across clients.
    return value if type(value) is int and 0 <= value <= (1 << 53) - 1 else None


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) and number >= 0 else None


# The two runaways on 2026-12-05 each returned 40,960 completion tokens against
# the chat cap of 32,768, and 40,960 / 32,768 = 1.25. Ledger rows can only raise it.
_OVERRUN_FLOOR = 40_960 / 32_768


def _observed_overrun_factor(extra_completion: Optional[int] = None, extra_cap: Optional[int] = None) -> float:
    """Largest completion/max_tokens ratio seen when completion exceeded the request.

    Starts at the measured floor, not 1: a cold ledger has not yet recorded a
    ratio, and the provider is not assumed to stop at max_tokens. A later row,
    or the call being priced, can only raise the factor. No dollar amount.
    """
    factor = _OVERRUN_FLOOR
    for row in calls():
        if not isinstance(row, dict):
            continue
        cap = _as_int(row.get("max_tokens"))
        completion = _as_int(row.get("completion_tokens"))
        if cap and completion and cap > 0 and completion > cap:
            factor = max(factor, completion / cap)
    if extra_cap and extra_completion and extra_cap > 0 and extra_completion > extra_cap:
        factor = max(factor, extra_completion / extra_cap)
    return factor


def worst_case_usd(max_tokens: int, prompt_tokens: int = 0, *, completion_tokens: Optional[int] = None) -> float:
    """Prompt-token cost plus output-at-cap cost times the observed overrun factor.

    The factor is the measured floor until a completion comes back above the
    requested cap, and a recorded overrun can only raise it. A completion that
    already exceeded the request is priced at least at that size times the same
    ratio. Never zero for a positive cap.
    """
    cap = max(0, int(max_tokens))
    prompt = max(0, int(prompt_tokens or 0))
    completion = _as_int(completion_tokens)
    factor = _observed_overrun_factor(completion, cap)
    output_tokens = cap * factor
    if completion is not None and completion > cap:
        output_tokens = max(output_tokens, completion * factor)
    return round(
        (prompt * FLASH_INPUT_USD_PER_MILLION + output_tokens * FLASH_OUTPUT_USD_PER_MILLION) / 1_000_000,
        6,
    )


def _rate_card_usd(prompt: int, completion: int) -> float:
    return round(
        (prompt * FLASH_INPUT_USD_PER_MILLION + completion * FLASH_OUTPUT_USD_PER_MILLION) / 1_000_000,
        6,
    )


def _cap_budget_fields(body: dict, cap: int) -> dict:
    out = body
    for parent, key in _BUDGET_FIELDS:
        node = out.get(parent)
        if not isinstance(node, dict):
            continue
        current = node.get(key)
        if type(current) is not int or current <= cap:
            continue
        if out is body:
            out = dict(body)
        cloned = dict(node)
        cloned[key] = cap
        out[parent] = cloned
    return out


def _apply_max_tokens(body: dict, cap: int) -> dict:
    current = _as_int(body.get("max_tokens")) if "max_tokens" in body else None
    if current is not None and 1 <= current <= cap:
        return body
    out = dict(body)
    out["max_tokens"] = cap
    return out


def prepare_chat_body(url: str, body: Any, *, tier: str = "chat") -> Any:
    """Copy a chat body onto that tier's ceiling.

    The cap is applied even when the official USD gate is on. On DeepSeek that
    ceiling is the whole completion, reasoning included: a separate thinking
    budget is clamped to the same number and is not added on top. Call sites
    pass the tier; they do not write the number.
    """
    if not isinstance(body, dict):
        return body
    if not str(url or "").rstrip("/").endswith("/chat/completions"):
        return body
    cap = max_tokens_for(tier)
    out = _cap_budget_fields(body, cap)
    return _apply_max_tokens(out, cap)


def parse_provider_usage(data: Any) -> Optional[dict]:
    """prompt / completion / reasoning tokens and cost from a supplier payload.

    Returns None when none of those fields are present. A present numeric zero
    is real usage, not "missing".
    """
    if not isinstance(data, dict):
        return None
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return None
    prompt = _as_int(usage.get("prompt_tokens"))
    if prompt is None:
        prompt = _as_int(usage.get("input_tokens"))
    completion = _as_int(usage.get("completion_tokens"))
    if completion is None:
        completion = _as_int(usage.get("output_tokens"))
    details = usage.get("completion_tokens_details")
    reasoning = None
    if isinstance(details, dict):
        reasoning = _as_int(details.get("reasoning_tokens"))
    if reasoning is None:
        reasoning = _as_int(usage.get("reasoning_tokens"))
    cost = _as_float(usage.get("cost"))
    if cost is None:
        cost = _as_float(usage.get("cost_usd"))
    if cost is None:
        cost = _as_float(usage.get("total_cost"))
    if prompt is None and completion is None and reasoning is None and cost is None:
        return None
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "reasoning_tokens": reasoning,
        "cost_usd": cost,
    }


def _host(url: str) -> str:
    return (urlparse(str(url or "")).hostname or "").lower()


def _max_tokens_of(body: Any) -> int:
    if isinstance(body, dict):
        current = _as_int(body.get("max_tokens"))
        if current is not None and current >= 1:
            return current
    return max_tokens_for("chat")


def _model_of(body: Any) -> str:
    if isinstance(body, dict) and isinstance(body.get("model"), str):
        return body["model"]
    return ""


def ledger_path() -> str:
    from ..api._common import app_path
    return app_path(_LEDGER_NAME)


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError):
        doc = {}
    if not isinstance(doc, dict):
        doc = {}
    calls = doc.get("calls") if isinstance(doc.get("calls"), list) else []
    return {"calls": calls}


def _save(path: str, doc: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    doc["calls"] = doc["calls"][-_MAX_CALLS:]
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(doc, handle, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _append(row: dict) -> dict:
    """Persist one call. Failures are logged and the row is still returned."""
    import time
    row.setdefault("at", time.time())
    try:
        with _lock:
            path = ledger_path()
            doc = _load(path)
            doc["calls"].append(row)
            _save(path, doc)
    except Exception:
        _log.exception("llm call ledger write failed")
    return row


def record_response(url: str, body: Any, data: Any, *, reason: str = "ok") -> dict:
    """Book returned amounts, even when the response could not be used.

    A valid provider cost wins. Complete token usage can be priced at the
    published flash rate. With partial usage or no usage, keep valid counts
    and estimate the possible charge.
    """
    parsed = parse_provider_usage(data)
    missing_reason = "no_usage" if reason == "ok" else reason
    if parsed is None:
        return record_unknown(url, body, missing_reason)

    cap = _max_tokens_of(body)
    prompt, completion = parsed["prompt_tokens"], parsed["completion_tokens"]
    if completion is not None and completion > cap:
        _log.warning(
            "[ComfyArt/llm] completion_tokens %s exceeded requested max_tokens %s; "
            "booking the returned amount",
            completion, cap)

    cost = parsed["cost_usd"]
    source = "provider"
    if cost is None:
        if prompt is None or completion is None:
            return record_unknown(url, body, missing_reason, usage=parsed)
        cost = _rate_card_usd(prompt, completion)
        source = "rate_card"
    return _append({
        "model": _model_of(body),
        "host": _host(url),
        "max_tokens": cap,
        "status": "known",
        "possibly_billed": False,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "reasoning_tokens": parsed["reasoning_tokens"],
        "cost_usd": cost,
        "cost_source": source,
        "worst_case_usd": worst_case_usd(
            cap, prompt if prompt is not None else prompt_tokens_of(body), completion_tokens=completion),
        "note": "",
        "reason": reason,
    })


def _message_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") if isinstance(item.get("text"), str) else item.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(parts)
    return ""


def prompt_tokens_of(body: Any) -> int:
    """Estimate the textual input of the chat body that was sent.

    Apply the chat window's character rule to text and serialized tool context.
    Image data is billed by the provider's media rules and is not counted as
    text here.
    """
    if not isinstance(body, dict):
        return 0
    from .local_llm import count_tokens

    def structured_tokens(value: Any) -> int:
        if not isinstance(value, (dict, list)) or not value:
            return 0
        try:
            serialized = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError, OverflowError, RecursionError):
            return 0
        return count_tokens(serialized)

    total = structured_tokens(body.get("tools")) + structured_tokens(body.get("functions"))
    messages = body.get("messages")
    if not isinstance(messages, list):
        return total
    for message in messages:
        if not isinstance(message, dict):
            continue
        for key in ("content", "reasoning_content", "reasoning"):
            total += count_tokens(_message_text(message.get(key)))
        total += structured_tokens(message.get("tool_calls")) + structured_tokens(message.get("function_call"))
    return total


def record_unknown(url: str, body: Any, reason: str, *, usage: Optional[dict] = None) -> dict:
    """Estimate a possibly billed call when its charge could not be determined."""
    cap = _max_tokens_of(body)
    usage = usage or {}
    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    return _append({
        "model": _model_of(body),
        "host": _host(url),
        "max_tokens": cap,
        "status": "unknown",
        "possibly_billed": True,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "reasoning_tokens": usage.get("reasoning_tokens"),
        "cost_usd": None,
        "cost_source": None,
        "worst_case_usd": worst_case_usd(
            cap, prompt if prompt is not None else prompt_tokens_of(body), completion_tokens=completion),
        "note": "未知、可能已计费",
        "reason": reason,
    })


def calls() -> list[dict]:
    try:
        return list(_load(ledger_path())["calls"])
    except Exception:
        return []


def summarize_accounts(rows: Optional[list]) -> dict:
    """Totals for the run log. Unknown calls contribute worst_case_usd, never a silent zero."""
    items = list(rows or [])
    known_cost = 0.0
    worst = 0.0
    prompt = 0
    completion = 0
    reasoning = 0
    unknown = 0
    for row in items:
        if not isinstance(row, dict):
            continue
        if row.get("status") == "unknown":
            unknown += 1
            worst += _as_float(row.get("worst_case_usd")) or 0.0
        else:
            known_cost += _as_float(row.get("cost_usd")) or 0.0
        for key, bucket in (("prompt_tokens", "prompt"), ("completion_tokens", "completion"),
                            ("reasoning_tokens", "reasoning")):
            value = _as_int(row.get(key))
            if value is None:
                continue
            if bucket == "prompt":
                prompt += value
            elif bucket == "completion":
                completion += value
            else:
                reasoning += value
    return {
        "llm_cost_usd": round(known_cost, 6),
        "llm_worst_case_usd": round(worst, 6),
        "llm_unknown_calls": unknown,
        "llm_prompt_tokens": prompt,
        "llm_completion_tokens": completion,
        "llm_reasoning_tokens": reasoning,
    }
