"""User-visible closing copy: short model names and the delivered file size.

The Done line is model prose. A provider path such as
``openai/gpt-image-2.6-flare/text-to-image`` must not reach the chat, and a
planned lock size must not be stated as the file when the wait result measured
a different canvas. $0 — rewrites text only.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable

_MODEL_ID = re.compile(
    r"\b(?:openai|wavespeed-ai|google|minimax|bytedance|black-forest-labs|"
    r"fal-ai|stability-ai|recraft-ai|ideogram-ai)/"
    r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+){0,3}\b"
)
_PIXELS = re.compile(r"(?<!\d)\d{3,5}\s*[×xX*]\s*\d{3,5}(?!\d)")
_DONE_LINE = re.compile(
    r"^(?P<head>[ \t]*(?:(?:[-+*]|#{1,6})[ \t]+)?(?:✅[ \t]*)?(?P<mark>\*\*|__)?"
    r"(?P<title>已生成完成|Generation complete))"
    r"(?P<colon>(?P=mark)[ \t]*[:：]|[ \t]*[:：](?P=mark)?)"
    r"(?P<body>[^\r\n]*)", re.I | re.M,
)
_NEXT_STEP = re.compile(r"(?:\*\*|__)?(?:下一步建议|\bNext steps?)(?:\*\*|__)?[ \t]*[:：]", re.I)
# A summary can compare the brief with the actual file or mention a product's
# physical dimensions. Keep those spans out of both replacement and omission.
_CONTEXT_SIZE = re.compile(
    rf"(?:\b(?:requested|planned|target)(?:\s+(?:size|resolution|dimensions?))?"
    rf"|(?:要求|请求|计划|目标)(?:尺寸|分辨率)?)\s*[:：]?\s*{_PIXELS.pattern}"
    rf"|{_PIXELS.pattern}(?:\s*[×x*]\s*\d+)?\s*"
    r"(?:(?:mm|cm|inches|inch|ft|m)(?![a-z])|毫米|厘米|英寸|英尺|米)", re.I,
)
_WITH_UNITS = _PIXELS.pattern + r"(?:\s*(?:像素|px\b|pixels?\b))?"
_SIZE_TEXT = (
    r"(?:(?:分辨率|输出尺寸|文件尺寸|尺寸|交付)\s*(?:为|[:：])?\s*|"
    r"\b(?:resolution|dimensions?|size|delivered)\s*(?:is\b|[:：])?\s*|\bat\s+)?"
    rf"(?:\*\*{_WITH_UNITS}\*\*|__{_WITH_UNITS}__|{_WITH_UNITS})"
)
_UNVERIFIED_SIZE = re.compile(
    rf"[（(]\s*{_SIZE_TEXT}\s*[）)]|[,，、—–/／]\s*{_SIZE_TEXT}|{_SIZE_TEXT}\s*[,，、/／]\s*|{_SIZE_TEXT}",
    re.IGNORECASE,
)


def _pair(box: object) -> tuple[int, int] | None:
    if not isinstance(box, dict):
        return None
    w, h = box.get("width"), box.get("height")
    if type(w) is int and type(h) is int and w > 0 and h > 0:
        return w, h
    return None


def _wait_rows(blob: object) -> list[dict] | None:
    if isinstance(blob, str):
        try:
            blob = json.loads(blob)
        except (json.JSONDecodeError, TypeError):
            return None
    if not isinstance(blob, dict) or blob.get("status") not in (None, "done", "completed", "running"):
        return None
    results = blob.get("results")
    return results if isinstance(results, list) and all(isinstance(row, dict) for row in results) else None


def _shared_pixels(results: Iterable[dict]) -> tuple[int, int] | None:
    sizes: set[tuple[int, int]] = set()
    for row in results:
        if (row.get("status") not in ("done", "completed")
                or row.get("placed") is False or row.get("generation_succeeded") is False
                or row.get("delivered") == 0):
            return None
        measured = _pair(row.get("delivered_size"))
        if measured is None:
            return None
        sizes.add(measured)
    return next(iter(sizes)) if len(sizes) == 1 else None


def delivered_pixels_from_blob(blob: object) -> tuple[int, int] | None:
    """A shared, measured file size for every delivered image in a wait receipt."""
    return _shared_pixels(_wait_rows(blob) or ())


def delivered_pixels_from_blocks(blocks: list[dict] | None) -> tuple[int, int] | None:
    latest: dict[str, dict] = {}
    anonymous: list[dict] = []
    for block in blocks or []:
        if (not isinstance(block, dict) or block.get("type") != "tool_result"
                or str(block.get("name") or "").rsplit("__", 1)[-1] != "wait_generation"):
            continue
        rows = _wait_rows(block.get("text"))
        if not rows:
            return None
        for row in rows:
            if block.get("status") in ("error", "cancelled"):
                row = {**row, "status": block["status"]}
            job_id = row.get("id") or row.get("job_id")
            if isinstance(job_id, str) and job_id:
                latest[job_id] = row
            else:
                anonymous.append(row)
    return _shared_pixels([*anonymous, *latest.values()])


def scrub_closing_copy(text: str, delivered: tuple[int, int] | None = None) -> str:
    """Rewrite only the Done line. Other chat text keeps model ids it was written to show."""
    from ..api.auto_models import short_name

    def _name(match: re.Match[str]) -> str:
        return short_name(match.group(0)) or match.group(0)

    def _sizes(part: str) -> str:
        if delivered:
            w, h = delivered
            return _PIXELS.sub(f"{w}×{h}", part)
        return _UNVERIFIED_SIZE.sub("", part)

    def _line(match: re.Match[str]) -> str:
        body = match["body"]
        suggestion = _NEXT_STEP.search(body)
        end = len(body[:suggestion.start()].rstrip()) if suggestion else len(body)
        line = _MODEL_ID.sub(_name, body[:end])
        parts: list[str] = []
        start = 0
        for keep in _CONTEXT_SIZE.finditer(line):
            parts.extend((_sizes(line[start:keep.start()]), keep.group()))
            start = keep.end()
        parts.append(_sizes(line[start:]))
        clean = "".join(parts)
        if not delivered and clean != line:
            clean = re.sub(r"[ \t]+(?=[,，。.;；：)）])", "", clean).rstrip()
            if clean.strip() in ("", "。", "."):
                closing = match["mark"] or ""
                stop = "。" if match["title"] == "已生成完成" else "."
                return match["head"] + closing + stop + body[end:]
        return match["head"] + match["colon"] + clean + body[end:]

    return _DONE_LINE.sub(_line, str(text or ""))
