"""User-visible closing copy: short model names and the delivered file size.

The Done line is model prose. A provider path such as
``openai/gpt-image-2.6-flare/text-to-image`` must not reach the chat, and a
planned lock size must not be stated as the file when the wait result measured
a different canvas. $0 — rewrites text only.
"""
from __future__ import annotations

import json
import re

_MODEL_ID = re.compile(
    r"\b(?:openai|wavespeed-ai|google|minimax|bytedance|black-forest-labs|"
    r"fal-ai|stability-ai|recraft-ai|ideogram-ai)/"
    r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+){0,3}\b"
)
_PIXELS = re.compile(r"(\d{3,5})\s*[×xX*]\s*(\d{3,5})")
_DONE_LINE = re.compile(r"(?:已生成完成|Generation complete)[:：][^\n]*")


def _pair(box: object) -> tuple[int, int] | None:
    if not isinstance(box, dict):
        return None
    try:
        w, h = int(box.get("width") or 0), int(box.get("height") or 0)
    except (TypeError, ValueError):
        return None
    if w > 0 and h > 0:
        return w, h
    return None


def _sizes(obj: object, delivered: list[tuple[int, int]], provider: list[tuple[int, int]], meta: list[tuple[int, int]]) -> None:
    if isinstance(obj, dict):
        got = _pair(obj.get("delivered_size"))
        if got:
            delivered.append(got)
        got = _pair(obj.get("provider_output"))
        if got:
            provider.append(got)
        got = _pair(obj.get("metadata"))
        if got:
            meta.append(got)
        for value in obj.values():
            _sizes(value, delivered, provider, meta)
    elif isinstance(obj, list):
        for value in obj:
            _sizes(value, delivered, provider, meta)


def delivered_pixels_from_blob(blob: object) -> tuple[int, int] | None:
    """Last measured file size in a wait/generate payload. Planned sizes are ignored.

    ``delivered_size`` is the canvas that was saved. ``provider_output`` is the
    raw file before a cover fit, so it is used only when no delivered size exists.
    """
    if isinstance(blob, str):
        try:
            blob = json.loads(blob)
        except (json.JSONDecodeError, TypeError):
            return None
    delivered: list[tuple[int, int]] = []
    provider: list[tuple[int, int]] = []
    meta: list[tuple[int, int]] = []
    _sizes(blob, delivered, provider, meta)
    if delivered:
        return delivered[-1]
    if provider:
        return provider[-1]
    return meta[-1] if meta else None


def delivered_pixels_from_blocks(blocks: list[dict] | None) -> tuple[int, int] | None:
    found: tuple[int, int] | None = None
    for block in blocks or []:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        got = delivered_pixels_from_blob(str(block.get("text") or ""))
        if got:
            found = got
    return found


def scrub_closing_copy(text: str, delivered: tuple[int, int] | None = None) -> str:
    """Rewrite only the Done line. Other chat text keeps model ids it was written to show."""
    from ..api.auto_models import short_name

    def _name(match: re.Match[str]) -> str:
        return short_name(match.group(0)) or match.group(0)

    def _line(match: re.Match[str]) -> str:
        line = _MODEL_ID.sub(_name, match.group(0))
        if delivered:
            w, h = delivered
            line = _PIXELS.sub(f"{w}×{h}", line)
        return line

    return _DONE_LINE.sub(_line, str(text or ""))
