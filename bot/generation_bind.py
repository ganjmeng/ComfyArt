"""#1072: keep generate_* job ids bound to the prompt / label that created them.

wait_generation used to return only `{id, urls, shapes}` in submission order, with
no prompt or style label. Concurrent completion (or a positional remap) made it
easy to put the wrong thumbnail on a 4-choose-1 ask_user option. Annotate each
result with the unambiguous (job_id, shape_id, prompt, label) pair from this
turn's generate_* tool_use / tool_result and the matching quote_plan step.
"""
from __future__ import annotations

from collections import defaultdict, deque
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


def _step_label(steps: list, name: str, inp: dict, prompt: str) -> str:
    """Use only evidence present in both records, never the step position."""
    if not prompt:
        return ""
    labels = set()
    for step in steps:
        if not isinstance(step, dict) or step.get("fallback") is True:
            continue
        if step.get("tool") and _base(step["tool"]) != name:
            continue
        args = step.get("arguments")
        if not isinstance(args, dict) or str(args.get("prompt") or "").strip() != prompt:
            continue
        # Older calls can omit defaults such as ref_modes. Missing fields
        # cannot break a tie. List equality preserves reference order.
        if any(args[k] != inp[k] for k in args.keys() & inp.keys() if k != "prompt"):
            continue
        if step.get("model") and inp.get("model") and step["model"] != inp["model"]:
            continue
        labels.add(str(step.get("text") or "").strip())
    return labels.pop() if len(labels) == 1 else ""


def job_descriptors_from_blocks(blocks: list[dict]) -> dict[str, dict]:
    """Map job ids to the prompt and unambiguous label at submission time."""
    steps: list = []
    plan_id: Optional[str] = None
    plan: list = []
    # Match the call before mapping its returned job ids to the later wait rows.
    # Legacy events without ids share a FIFO only with the same unnamed tool calls.
    pending: dict[tuple[str, str], deque[dict]] = defaultdict(deque)
    out: dict[str, dict] = {}
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        kind = b.get("type")
        name = _base(b.get("name"))
        call_id = str(b.get("id") or "")
        if name == "quote_plan":
            if kind == "tool_use":
                inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                plan_id = call_id
                plan = inp["steps"] if isinstance(inp.get("steps"), list) else []
                # Historical anonymous plans sometimes have no result block.
                steps = [] if call_id else plan
            elif kind == "tool_result" and call_id == plan_id:
                plan_id = None
                data = _json_obj(b.get("text"))
                accepted = (b.get("status") not in ("error", "cancelled")
                            and not data.get("cancelled") and data.get("start") is not False
                            and (data.get("start") or data.get("ok")))
                steps = plan if accepted else []
            continue
        key = (name, call_id)
        if kind == "tool_use" and name in _PAID_GEN:
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            prompt = str(inp.get("prompt") or inp.get("text") or "").strip()
            label = _step_label(steps, name, inp, prompt)
            pending[key].append({"tool": name, "prompt": prompt, "label": label})
            continue
        if kind != "tool_result" or name not in _PAID_GEN:
            continue
        data = _json_obj(b.get("text"))
        ids = [str(i) for i in (data.get("ids") or []) if i]
        slot = pending[key].popleft() if pending.get(key) else {}
        for job_id in ids:
            out[job_id] = {
                "job_id": job_id,
                "tool": slot.get("tool") or name,
                "prompt": slot.get("prompt") or "",
                "label": slot.get("label") or "",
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
        if not shape_id:
            # The editor reports every placement of the same source, including
            # copies. Store order cannot identify the original on the canvas.
            ids = set(_shape_ids(item.get("shapes")))
            if len(ids) == 1:
                shape_id = ids.pop()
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
