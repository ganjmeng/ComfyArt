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
        if json_arguments_unparseable(_argument_text(call)):
            return True
    return False


def _argument_text(call: dict) -> Any:
    function = call.get("function")
    if isinstance(function, dict) and "arguments" in function:
        return function.get("arguments")
    return call.get("arguments")


# A stuck tool call repeats one clause back to back. Eight copies is already
# that failure: the billed runaways were one sentence about 1,300 times, and a
# normal ask_user does not lay the same clause down eight times in a row.
TOOL_ARG_REPEAT_TIMES = 8
# Longer than the JSON keys between option labels (`"label"`, `"options"`,
# `"arguments"`, `"description"`). Shorter than a short sentence, so one
# repeated sentence is still a single segment. Distinct option labels are
# separated by those keys, so they are not copies of one segment.
TOOL_ARG_REPEAT_MIN_CHARS = 16
# Nearest-rank 95th percentile. The top of the sample can be one runaway;
# the 95th is the high end of ordinary tool-argument sizes.
TOOL_ARG_LIMIT_PERCENTILE = 0.95
# Below this many recorded sizes the 95th nearest rank is just the maximum,
# so the length trigger stays off. A repeating argument, and a
# finish_reason=length reply with no tool call, are still cut.
TOOL_ARG_LIMIT_MIN_SAMPLES = 20
# Headroom over that percentile. The 95th is already a large legitimate tool
# call, so twice it leaves room for a card near the top of history. The
# product is the whole threshold: it is not raised to the 32768 chat cap,
# which would only stop tokens past that cap.
TOOL_ARG_LIMIT_MULTIPLIER = 2


def repeated_segment(text: str, *, min_chars: int = TOOL_ARG_REPEAT_MIN_CHARS,
                     times: int = TOOL_ARG_REPEAT_TIMES) -> bool:
    """True when the tail is the same segment, at least ``min_chars``, ``times`` in a row.

    A further partial copy of that same segment still matches the period, so
    the run is visible while the generator is still emitting it. The walk is
    the tail only: that is the live end of a stream.
    """
    n = len(text)
    if times < 2 or min_chars < 1 or n < min_chars * times:
        return False
    max_period = n // times
    if max_period < min_chars:
        return False
    for period in range(min_chars, max_period + 1):
        need = period * (times - 1)
        run = 0
        index = n - 1
        while run < need and index >= period and text[index] == text[index - period]:
            run += 1
            index -= 1
        if run >= need:
            return True
    return False


def tool_argument_tokens(data: Any) -> Optional[int]:
    """Token size of parseable tool arguments, or None when there is nothing to sample.

    Unparseable text is a truncated blob, not a size the next ceiling should learn.
    """
    message = _choice_message(data)
    calls = message.get("tool_calls") if isinstance(message, dict) else None
    if not isinstance(calls, list) or not calls:
        return None
    from .local_llm import count_tokens
    total = 0
    found = False
    for call in calls:
        if not isinstance(call, dict):
            continue
        raw = _argument_text(call)
        if isinstance(raw, dict):
            raw = json.dumps(raw, ensure_ascii=False, separators=(",", ":"))
        if not isinstance(raw, str) or json_arguments_unparseable(raw):
            continue
        total += count_tokens(raw)
        found = True
    return total if found else None


def _tool_arg_token_samples() -> list[int]:
    samples: list[int] = []
    for row in calls():
        if not isinstance(row, dict):
            continue
        size = _as_int(row.get("tool_arg_tokens"))
        if size is not None and size >= 0:
            samples.append(size)
    return samples


def _percentile_nearest_rank(samples: list[int], fraction: float) -> int:
    ordered = sorted(samples)
    rank = math.ceil(fraction * len(ordered)) - 1
    if rank < 0:
        rank = 0
    if rank >= len(ordered):
        rank = len(ordered) - 1
    return ordered[rank]


def tool_arg_stream_limit() -> Optional[int]:
    """Tool-argument tokens at which a live stream is cut, or None when off.

    The limit is the ledger's 95th percentile of parseable tool-argument
    sizes times ``TOOL_ARG_LIMIT_MULTIPLIER``. Fewer than
    ``TOOL_ARG_LIMIT_MIN_SAMPLES`` rows, or a non-positive percentile, leave
    the length trigger off. The chat output cap is not a floor.
    """
    samples = _tool_arg_token_samples()
    if len(samples) < TOOL_ARG_LIMIT_MIN_SAMPLES:
        return None
    percentile = _percentile_nearest_rank(samples, TOOL_ARG_LIMIT_PERCENTILE)
    if percentile <= 0:
        return None
    return percentile * TOOL_ARG_LIMIT_MULTIPLIER


def _as_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _observed_overrun_factor(extra_completion: Optional[int] = None, extra_cap: Optional[int] = None) -> float:
    """Largest completion/max_tokens ratio seen when completion exceeded the request.

    1 until an overrun is recorded. The ratio comes from the ledger (and from
    the call being priced, which is not stored yet). No fixed multiplier.
    """
    factor = 1.0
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

    The factor is 1 until a completion comes back above the requested cap.
    The provider is not assumed to stop at ``max_tokens``: a completion that
    already exceeded the request becomes the output base, and the same ratio
    scales it. Never zero for a positive cap.
    """
    cap = max(0, int(max_tokens))
    prompt = max(0, int(prompt_tokens or 0))
    completion = completion_tokens if isinstance(completion_tokens, int) and not isinstance(completion_tokens, bool) else None
    factor = _observed_overrun_factor(completion, cap)
    output_tokens = cap * factor
    if completion is not None and completion > cap:
        output_tokens = max(output_tokens, completion * factor)
    return round(
        (prompt * FLASH_INPUT_USD_PER_MILLION + output_tokens * FLASH_OUTPUT_USD_PER_MILLION) / 1_000_000,
        6,
    )


def _rate_card_usd(prompt: Optional[int], completion: Optional[int]) -> float:
    return round(
        ((prompt or 0) * FLASH_INPUT_USD_PER_MILLION + (completion or 0) * FLASH_OUTPUT_USD_PER_MILLION) / 1_000_000,
        6,
    )


def _cap_budget_fields(body: dict, cap: int) -> dict:
    out = body
    for parent, key in _BUDGET_FIELDS:
        node = out.get(parent)
        if not isinstance(node, dict):
            continue
        current = _as_int(node.get(key))
        if current is None or current <= cap:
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


def record_response(url: str, body: Any, data: Any) -> dict:
    """Book a finished chat call from the supplier payload.

    Missing usage is unknown and possibly billed, priced at the output cap.
    A supplier cost is kept. Tokens without a cost use the published flash
    rate card and are labeled as such, so a billed call is not stored as $0.
    """
    parsed = parse_provider_usage(data)
    cap = _max_tokens_of(body)
    if parsed is None:
        return record_unknown(url, body, "no_usage")
    cost = parsed["cost_usd"]
    source = "provider"
    if cost is None:
        cost = _rate_card_usd(parsed["prompt_tokens"], parsed["completion_tokens"])
        source = "rate_card"
    completion = parsed["completion_tokens"]
    prompt = parsed["prompt_tokens"] if isinstance(parsed["prompt_tokens"], int) else 0
    if isinstance(completion, int) and not isinstance(completion, bool) and completion > cap:
        _log.warning(
            "[ComfyArt/llm] completion_tokens %s exceeded requested max_tokens %s; "
            "booking the returned amount",
            completion, cap)
    row = {
        "model": _model_of(body),
        "host": _host(url),
        "max_tokens": cap,
        "status": "known",
        "possibly_billed": False,
        "prompt_tokens": parsed["prompt_tokens"],
        "completion_tokens": parsed["completion_tokens"],
        "reasoning_tokens": parsed["reasoning_tokens"],
        "cost_usd": cost,
        "cost_source": source,
        "worst_case_usd": worst_case_usd(
            cap, prompt, completion_tokens=completion if isinstance(completion, int) else None),
        "note": "",
        "reason": "ok",
    }
    sampled = tool_argument_tokens(data)
    if sampled is not None:
        row["tool_arg_tokens"] = sampled
    return _append(row)


def record_unknown(url: str, body: Any, reason: str) -> dict:
    """Timeout, cancel, or a body with no usage. Amount is the output-cap worst case, not $0."""
    cap = _max_tokens_of(body)
    return _append({
        "model": _model_of(body),
        "host": _host(url),
        "max_tokens": cap,
        "status": "unknown",
        "possibly_billed": True,
        "prompt_tokens": None,
        "completion_tokens": None,
        "reasoning_tokens": None,
        "cost_usd": None,
        "cost_source": None,
        "worst_case_usd": worst_case_usd(cap),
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
            amount = row.get("worst_case_usd")
            if isinstance(amount, (int, float)) and not isinstance(amount, bool):
                worst += float(amount)
            continue
        cost = row.get("cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            known_cost += float(cost)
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
