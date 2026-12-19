"""#1072: keep generate_* job ids bound to the prompt / label that created them.

wait_generation used to return only `{id, urls, shapes}` in submission order, with
no prompt or style label. Concurrent completion (or a positional remap) made it
easy to put the wrong thumbnail on a 4-choose-1 ask_user option. Annotate each
result with the unambiguous (job_id, shape_id, prompt, label) pair from this
turn's generate_* tool_use / tool_result and the matching quote_plan step.
"""
from __future__ import annotations

from typing import Optional


_PAID_GEN = {"generate_image", "generate_video", "edit_video", "edit_image", "animate_image"}


def _base(name: object) -> str:
    from .local_llm import _tool_base
    return _tool_base(str(name or ""))


def _json_obj(text: object) -> dict:
    from .local_llm import _json_obj as _loads
    data = _loads(str(text or ""))
    return data if isinstance(data, dict) else {}


def _shape_ids(value: object) -> list[str]:
    from .local_llm import _shape_ids as _ids
    return [str(i) for i in _ids(value) if i]


def unique_wait_placements(rows: list) -> dict[str, str]:
    """Infer a single canvas target per job, independent of receipt and copy order."""
    placements = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("status") == "running":
            continue
        job = row.get("id") or row.get("job_id")
        if not isinstance(job, str) or not job:
            continue
        shapes = set(_shape_ids(row.get("shapes")))
        urls = row.get("urls", [])
        # Older receipts omit URLs. When present, the file must also be unambiguous.
        candidate = None
        if (len(shapes) == 1 and row.get("delivered", 1) == 1
                and row.get("status", "done") == "done" and row.get("job_id", job) == job
                and isinstance(urls, list) and len(urls) <= 1
                and not row.get("error") and row.get("placed") is not False
                and row.get("generation_succeeded") is not False):
            candidate = (shapes.pop(), urls[0] if urls else None)
        if placements.setdefault(job, candidate) != candidate:
            placements[job] = None
    return {job: value[0] for job, value in placements.items() if value is not None}


def job_descriptors_from_blocks(blocks: list[dict]) -> dict[str, dict]:
    """Map each submitted generate_* job id to `{prompt, label, tool}`.

    `label` comes from the quote_plan step whose arguments.prompt matches, else
    the step text is left empty (the prompt alone still identifies the style).
    """
    labels_by_prompt: dict[str, str] = {}
    pending: list[dict] = []
    out: dict[str, dict] = {}
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        kind = b.get("type")
        name = _base(b.get("name"))
        if kind == "tool_use" and name == "quote_plan":
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            for step in inp.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                args = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
                prompt = str(args.get("prompt") or "").strip()
                label = str(step.get("text") or "").strip()
                if prompt and label:
                    labels_by_prompt[prompt] = label
            continue
        if kind == "tool_use" and name in _PAID_GEN:
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            prompt = str(inp.get("prompt") or inp.get("text") or "").strip()
            pending.append({"tool": name, "prompt": prompt, "label": labels_by_prompt.get(prompt, "")})
            continue
        if kind != "tool_result" or name not in _PAID_GEN:
            continue
        data = _json_obj(b.get("text"))
        ids = [str(i) for i in (data.get("ids") or []) if i]
        slot = pending.pop(0) if pending else {"tool": name, "prompt": "", "label": ""}
        # If prompts were recorded out of pending order, still prefer an exact prompt match later.
        for job_id in ids:
            out[job_id] = {
                "job_id": job_id,
                "tool": slot.get("tool") or name,
                "prompt": slot.get("prompt") or "",
                "label": slot.get("label") or labels_by_prompt.get(slot.get("prompt") or "", ""),
            }
    return out


def annotate_wait_generation_results(payload: dict, blocks: list[dict]) -> dict:
    """Add job_id / shape_id / prompt / label to each wait_generation result (in place)."""
    if not isinstance(payload, dict):
        return payload
    jobs = job_descriptors_from_blocks(blocks)
    results = payload.get("results")
    if not isinstance(results, list):
        return payload
    placements = unique_wait_placements(results)
    for item in results:
        if not isinstance(item, dict):
            continue
        job_id = str(item.get("id") or item.get("job_id") or "")
        meta = jobs.get(job_id) or {}
        if job_id and not item.get("job_id"):
            item["job_id"] = job_id
        prompt = meta.get("prompt") or item.get("prompt") or ""
        if prompt:
            item["prompt"] = prompt
        label = meta.get("label") or item.get("label") or ""
        if label:
            item["label"] = label
        shape_id = item.get("shape_id")
        if not shape_id and item.get("status") != "running":
            shape_id = placements.get(job_id)
        if shape_id:
            item["shape_id"] = str(shape_id)
    return payload


def current_turn_blocks() -> list[dict]:
    """Live Agent turn blocks (this turn's tool_use / tool_result), or []."""
    blocks: list[dict] = []
    try:
        from ..api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID
        from ..api.bot_turns import ACTIVE_TURNS
        chat_id = ""
        for raw in (BOT_CHAT_ID.get(), GUARD_CHAT_ID.get()):
            got = str(raw or "").strip()
            if got and not got.startswith("noturn:"):
                chat_id = got
                break
        state = ACTIVE_TURNS.get(chat_id) if chat_id else None
        if state is not None:
            for block in getattr(state, "blocks", None) or []:
                if isinstance(block, dict):
                    blocks.append(block)
    except Exception:  # noqa: BLE001 — annotation is best-effort
        return blocks
    return blocks
