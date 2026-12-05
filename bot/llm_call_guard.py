"""Output cap and call ledger for chat completions.

WaveSpeed chat requests were sent with no ``max_tokens``. The supplier then ran
generation up to its own ceiling (measured at 131072 output tokens). This module
puts an explicit ceiling on every chat body the official USD gate does not
already price, caps numeric thinking/reasoning budgets, and records either the
supplier's usage or an unknown worst-case amount.

No network. No provider secrets.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from typing import Any, Optional
from urllib.parse import urlparse

_log = logging.getLogger("comfyart.llm_call_guard")

# Same number as the official non-thinking default (llm_usd_gate.NON_THINKING_DEFAULT).
# A post-skill turn emits one assistant message (text and/or tool calls), not a 128k
# completion. 8192 output tokens at the published flash output rate is about $0.01,
# against the measured $0.157 for an uncapped 131072-token completion.
DEFAULT_CONVERSATION_MAX_TOKENS = 8192
MAX_CONFIGURABLE_OUTPUT = 131_072  # the ceiling that showed up on the bill; do not configure past it
ENV_MAX_TOKENS = "COMFYART_LLM_MAX_TOKENS"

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


def conversation_max_tokens() -> int:
    """Env override, else 8192. Invalid values fall back. Never above 131072."""
    raw = os.environ.get(ENV_MAX_TOKENS, "").strip()
    if not raw:
        return DEFAULT_CONVERSATION_MAX_TOKENS
    try:
        n = int(raw)
    except ValueError:
        return DEFAULT_CONVERSATION_MAX_TOKENS
    if n < 1:
        return DEFAULT_CONVERSATION_MAX_TOKENS
    return min(n, MAX_CONFIGURABLE_OUTPUT)


def official_gate_owns(url: str) -> bool:
    """True when the official USD gate will write its own documented max_tokens.

    That path already puts an explicit ceiling on the body and prices the hold
    from it. Clamping it here would make the reservation and the wire disagree.
    """
    try:
        from ..api.provider_admin import _llm_lock
        from .llm_usd_gate import route_requires_gate
        return bool(route_requires_gate("POST", url, _llm_lock.get()))
    except Exception:
        return False


def _as_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def worst_case_usd(max_tokens: int) -> float:
    """Output-only ceiling at the published flash output rate. Never zero for a positive cap."""
    tokens = max(0, int(max_tokens))
    return round(tokens * FLASH_OUTPUT_USD_PER_MILLION / 1_000_000, 6)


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


def prepare_chat_body(url: str, body: Any) -> Any:
    """Copy a chat body onto the conversation ceiling.

    Non-chat and non-dict bodies pass through. When the official gate owns the
    URL, max_tokens is left for that gate; numeric thinking/reasoning budgets
    that already exceed the ceiling are still clamped.
    """
    if not isinstance(body, dict):
        return body
    if not str(url or "").rstrip("/").endswith("/chat/completions"):
        return body
    cap = conversation_max_tokens()
    out = _cap_budget_fields(body, cap)
    if official_gate_owns(url):
        return out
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
    return conversation_max_tokens()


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
    return _append({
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
        "worst_case_usd": worst_case_usd(cap),
        "note": "",
        "reason": "ok",
    })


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
