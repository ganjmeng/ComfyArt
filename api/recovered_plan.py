"""Resolve an optional checklist step for an independently verified late delivery."""

from __future__ import annotations

from collections import Counter, defaultdict


def _only_one_image(args: dict) -> bool:
    count = args.get("count", 1)
    return type(count) is int and count == 1


def plan_binding(blocks: list[dict], holder: str) -> dict | None:
    """Return the original, still visible plan step only when the holder completes it.

    Chat blocks explain the plan association. They do not prove that a supplier
    accepted a task or that its files were placed on the canvas.
    """
    from ..bot.local_llm import _json_obj, _tool_base

    if not isinstance(holder, str) or not holder.startswith("shape:") or len(holder) == len("shape:"):
        return None

    uses = defaultdict(list)
    results = defaultdict(list)
    call_ids = Counter()
    for position, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        name = _tool_base(str(block.get("name") or ""))
        call_id = block.get("id")
        if block.get("type") == "tool_use":
            uses[name].append((position, block))
            if isinstance(call_id, str) and call_id:
                call_ids[call_id] += 1
        elif block.get("type") == "tool_result" and isinstance(call_id, str) and call_id:
            results[call_id].append((position, name, block))

    def successful_result(use: tuple, name: str, before: int) -> tuple[int, dict] | None:
        position, block = use
        call_id = block.get("id")
        if not isinstance(call_id, str) or call_ids[call_id] != 1 or len(results[call_id]) != 1:
            return None
        index, result_name, result = results[call_id][0]
        if not position < index < before or result_name != name or result.get("status") != "success":
            return None
        data = _json_obj(result.get("text"))
        if data is None or data.get("error") or data.get("cancelled"):
            return None
        return index, data

    plans = uses["update_plan"]
    if not plans:
        return None
    plan = plans[-1]
    # A newer plan supersedes the submission plan. Multiple image calls under
    # one still-active plan do not prove that any single receipt completes it.
    images = [use for use in uses["generate_image"] if use[0] > plan[0]]
    if len(images) != 1:
        return None
    generation = images[0]
    submitted_at, call = generation
    plan_result = successful_result(plan, "update_plan", submitted_at)
    submitted = successful_result(generation, "generate_image", len(blocks))
    if not plan_result or plan_result[1].get("ok") is not True or not submitted:
        return None
    receipt = submitted[1]
    if (receipt.get("ids") != [holder] or receipt.get("submitted") is False
            or receipt.get("generation_succeeded") is False or receipt.get("replayed")
            or receipt.get("status") not in (None, "submitted", "done", "completed")):
        return None
    for same_id in results.values():
        for index, name, result in same_id:
            if name != "generate_image" or index == submitted[0]:
                continue
            ids = (_json_obj(result.get("text")) or {}).get("ids")
            if isinstance(ids, list) and holder in ids:
                return None

    args = call.get("input")
    prompt = args.get("prompt") if isinstance(args, dict) else None
    if not isinstance(prompt, str) or not prompt.strip() or not _only_one_image(args):
        return None

    quotes = [use for use in uses["quote_plan"] if use[0] < submitted_at]
    if not quotes:
        return None
    quote = quotes[-1]
    approved = successful_result(quote, "quote_plan", submitted_at)
    if not approved or approved[1].get("start") is not True or approved[1].get("ok") is False:
        return None
    steps = _steps(quote[1])
    matching = [step for step in steps if _tool_base(str(step.get("tool") or "")) == "generate_image"
                and isinstance(step.get("arguments"), dict) and step["arguments"].get("prompt") == prompt]
    if len(matching) != 1 or matching[0].get("fallback"):
        return None
    chosen = matching[0]
    quoted_args = chosen["arguments"]
    if not _only_one_image(quoted_args) or any(args.get(key) != value for key, value in quoted_args.items()
                                               if key != "count"):
        return None
    label = chosen.get("text")
    if not isinstance(label, str) or not label.strip() or sum(step.get("text") == label for step in steps) != 1:
        return None

    plan_steps = _steps(plan[1])
    if not plan_steps or any(not isinstance(step.get("text"), str) or not step["text"].strip()
                             or step.get("status") not in ("pending", "active", "done") for step in plan_steps):
        return None
    candidates = [i for i, step in enumerate(plan_steps) if step["text"] == label]
    active = [i for i, step in enumerate(plan_steps) if step["status"] == "active"]
    if len(candidates) != 1 or candidates != active:
        return None

    # The original turn must have tried to observe this exact holder after the
    # receipt arrived. A wait may have returned pending or ended with the turn.
    for index, wait in uses["wait_generation"]:
        wait_args = wait.get("input")
        wait_id = wait.get("id")
        if (index > submitted[0] and isinstance(wait_id, str) and call_ids[wait_id] == 1
                and isinstance(wait_args, dict) and isinstance(wait_args.get("ids"), list)
                and holder in wait_args["ids"]):
            return {"id": plan[1]["id"], "step": candidates[0]}
    return None


def _steps(block: dict) -> list[dict]:
    inputs = block.get("input")
    steps = inputs.get("steps") if isinstance(inputs, dict) else None
    return steps if isinstance(steps, list) and all(isinstance(step, dict) for step in steps) else []
