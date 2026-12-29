"""#1072: keep generate_* job ids bound to the prompt / label that created them.

wait_generation used to return only `{id, urls, shapes}` in submission order, with
no prompt or style label. Concurrent completion (or a positional remap) made it
easy to put the wrong thumbnail on a 4-choose-1 ask_user option. Annotate each
result with the unambiguous (job_id, shape_id, prompt, label) pair from this
turn's generate_* tool_use / tool_result and the matching quote_plan step.
"""
from __future__ import annotations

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


class PendingToolCalls:
    """Correlate receipts by normalized tool and call id, including legacy turns."""

    def __init__(self) -> None:
        self._calls: dict[tuple[str, str], tuple[int, dict]] = {}

    def start(self, name: str, block: dict, metadata: dict) -> None:
        key = (name, str(block.get("id") or ""))
        # If calls overlap without unique ids, drain the entire group without
        # guessing. A later sequential use can safely reuse the same id.
        if key in self._calls:
            self._calls[key] = (self._calls[key][0] + 1, {})
        else:
            self._calls[key] = (1, metadata)

    def finish(self, name: str, block: dict) -> dict:
        key = (name, str(block.get("id") or ""))
        count, metadata = self._calls.pop(key, (0, {}))
        if count > 1:
            self._calls[key] = (count - 1, {})
        return metadata


def job_descriptors_from_blocks(blocks: list[dict]) -> dict[str, dict]:
    """Map each submitted generate_* job id to `{prompt, label, tool}`.

    `label` comes from the quote_plan step whose arguments.prompt matches, else
    the step text is left empty (the prompt alone still identifies the style).
    """
    labels_by_prompt: dict[str, str] = {}
    pending = PendingToolCalls()
    out: dict[str, dict] = {}
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        kind = b.get("type")
        name = _base(b.get("name"))
        if kind == "tool_use" and name == "quote_plan":
            labels_by_prompt.clear()
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            for step in inp.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                args = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
                prompt = str(args.get("prompt") or "").strip()
                label = str(step.get("text") or "").strip()
                if prompt:
                    # Two steps can share the same prompt but use different references.
                    if labels_by_prompt.setdefault(prompt, label) != label:
                        labels_by_prompt[prompt] = ""
            continue
        if name not in _PAID_GEN:
            continue
        if kind == "tool_use":
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            prompt = str(inp.get("prompt") or inp.get("text") or "").strip()
            pending.start(name, b, {"prompt": prompt, "label": labels_by_prompt.get(prompt, "")})
            continue
        if kind != "tool_result":
            continue
        slot = pending.finish(name, b)
        if b.get("status") in ("cancelled", "error"):
            continue
        ids = _json_obj(b.get("text")).get("ids")
        if not isinstance(ids, list):
            continue
        for job_id in ids:
            if job_id:
                job_id = str(job_id)
                if slot or job_id not in out:
                    out[job_id] = {
                        "job_id": job_id, "tool": name,
                        "prompt": slot.get("prompt", ""), "label": slot.get("label", ""),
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
        # A batch has no canonical first shape. Leave the full result lists
        # intact for matching against a later get_canvas observation.
        ids = _shape_ids(item.get("shapes"))
        urls = item.get("urls")
        count = item.get("delivered")
        if (not item.get("shape_id") and len(ids) == 1
                and (urls is None or (isinstance(urls, list) and len(urls) == 1))
                and (count is None or (type(count) is int and count == 1))):
            item["shape_id"] = ids[0]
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
