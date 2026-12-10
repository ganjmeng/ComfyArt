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
_PIXELS = re.compile(r"(\d{3,5})\s*[×xX*]\s*(\d{3,5})")
_DONE_LINE = re.compile(r"(?:已生成完成|Generation complete)[:：][^\n]*")
_SIZE_TEXT = (
    r"(?:(?:分辨率|输出尺寸|文件尺寸|尺寸|交付)\s*(?:为|[:：])?\s*|"
    r"\b(?:resolution|dimensions?|size)\s*(?:is\b|[:：])?\s*|\bat\s+)?"
    + _PIXELS.pattern + r"(?:\s*(?:像素|px\b|pixels?\b))?"
)
_UNVERIFIED_SIZE = re.compile(
    rf"[（(]\s*{_SIZE_TEXT}\s*[）)]|[,，、—–]\s*{_SIZE_TEXT}|{_SIZE_TEXT}\s*[,，、]\s*|{_SIZE_TEXT}",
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
        measured = _pair(row.get("delivered_size")) or _pair(row.get("provider_output"))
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

    def _line(match: re.Match[str]) -> str:
        line = _MODEL_ID.sub(_name, match.group(0))
        if delivered:
            w, h = delivered
            return _PIXELS.sub(f"{w}×{h}", line)
        line, omitted = _UNVERIFIED_SIZE.subn("", line)
        if not omitted:
            return line
        line = re.sub(r"[ \t]+(?=[,，。.;；：)）])", "", line).rstrip()
        return re.sub(r"^(已生成完成|Generation complete)[:：]\s*([。.])?$",
                      lambda match: match[1] + ("。" if match[1] == "已生成完成" else "."), line)

    return _DONE_LINE.sub(_line, str(text or ""))
