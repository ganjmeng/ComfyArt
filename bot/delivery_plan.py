"""Confirmed quote rows and the receipts that fulfill them."""
from __future__ import annotations

import hashlib
import json

from .run_budget import generation_ids


def _digest(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _identity(key: tuple) -> str:
    tool, _model, arguments = key
    args = json.loads(arguments)
    for field in ("count", "edit_model", "fallback_for"):
        args.pop(field, None)
    return _digest((tool, args))


def _role(key: tuple) -> str:
    from ..api import banner_compose, multi_angle

    tool, _model, arguments = key
    if tool != "generate_image":
        return "final"
    args = json.loads(arguments)
    if args.get("skill") == multi_angle.SKILL and args.get("multi_angle_stage") == "preview":
        return "preview"
    if args.get("skill") == banner_compose.SKILL:
        try:
            stage = banner_compose.resolve_banner_stage(args)
        except ValueError:
            return "final"
        return {"board": "preview", "base": "compose"}.get(stage, "final")
    return "final"


def _row(kind: str, role: str, label: str = "") -> dict:
    return {"kind": kind, "role": role, "label": label, "units": 0, "identities": [], "keys": [],
            "holders": [], "finished": [], "failed": [], "generated": {}, "placed": [], "sources": []}


def confirm(state: dict, confirmation_id: str, lines, *, retry: bool = False) -> None:
    from .local_llm import _SHAPE_TYPE

    confirmed = state.setdefault("confirmations", [])
    if confirmation_id in confirmed:
        return
    rows = state.setdefault("rows", {})
    latest = state.get("active", [])
    active = {}
    for line in lines:
        kind = _SHAPE_TYPE.get(line.key[0])
        if line.units <= 0 or kind not in ("image", "video"):
            continue
        role = _role(line.key)
        label = line.text.split(" · ", 1)[0]
        keys = [key for key in (line.key, line.raw_key) if key]
        identities = {_identity(key) for key in keys}
        match = next((key for key, row in rows.items()
                      if row["role"] == role and identities.intersection(row["identities"])), None)
        if match is None and len(lines) == 1:
            # A replacement can revise arguments while retaining the named
            # delivery. Use the latest scope only, and never take a live job
            # or a finished output away from an already fulfilled row.
            outstanding = [key for key in latest if rows[key]["kind"] == kind and rows[key]["role"] == role
                           and len(rows[key]["placed"]) < rows[key]["units"]
                           and set(rows[key]["holders"]).issubset(
                               set(rows[key].get("failed", [])) | rows[key]["generated"].keys())]
            same_label = [key for key in outstanding if rows[key]["label"] == label and label != line.key[0]]
            candidates = same_label or (outstanding if retry else [])
            if len(candidates) == 1:
                match = candidates[0]
        if match is None:
            match = _digest((role, _identity(line.key)))
            rows[match] = _row(kind, role, label)
        row = rows[match]
        active[match] = active.get(match, 0) + line.units
        row["units"] = max(row["units"], active[match])
        row["identities"] = sorted(set(row["identities"]) | identities)
        row["keys"] = sorted(set(row["keys"]) | {_digest(key) for key in keys})
    confirmed.append(confirmation_id)
    state["active"] = list(active)


def matching_row(state: dict, keys: set[tuple]) -> dict | None:
    keys = {_digest(key) for key in keys}
    rows = state.get("rows", {})
    for row_id in state.get("active", []):
        row = rows[row_id]
        if not keys.isdisjoint(row["keys"]):
            return row
    return None


def _tracked_rows(state: dict):
    yield from state.get("rows", {}).values()
    yield from state.get("unquoted", {}).values()


def holder_row(state: dict, holder: str) -> dict | None:
    return next((row for row in _tracked_rows(state) if holder in row["holders"]), None)


def unquoted_row(state: dict, key: tuple) -> dict | None:
    from .local_llm import _SHAPE_TYPE

    kind = _SHAPE_TYPE.get(key[0])
    if kind not in ("image", "video"):
        return None
    role = _role(key)
    # Defer storage until a normal paid call actually returns a holder.
    return state.get("unquoted", {}).get(f"{kind}:{role}") or _row(kind, role)



def record_submission(row: dict | None, result: dict | None, *, unquoted: dict | None = None) -> None:
    if row is None or not result or result.get("submitted") is False or result.get("error") or result.get("cancelled"):
        return
    for holder in generation_ids(result):
        if holder not in row["holders"]:
            if unquoted is not None:
                if holder_row(unquoted, holder) is not None:
                    continue
                unquoted.setdefault("unquoted", {})[f"{row['kind']}:{row['role']}"] = row
            row["holders"].append(holder)


def record_wait(state: dict, result: dict | None) -> None:
    from .local_llm import _shape_ids

    if not result or not isinstance(result.get("results"), list):
        return
    for receipt in result["results"]:
        if not isinstance(receipt, dict) or receipt.get("status") == "running":
            continue
        holder = str(receipt.get("id") or "")
        row = holder_row(state, holder)
        if row is None:
            continue
        if holder not in row["finished"]:
            row["finished"].append(holder)
        if (receipt.get("error") or receipt.get("cancelled") or receipt.get("generation_succeeded") is False
                or receipt.get("status") in ("error", "failed", "cancelled", "declined")):
            failed = row.setdefault("failed", [])
            if holder not in failed:
                failed.append(holder)
            continue
        if receipt.get("status") != "done":
            continue
        shapes = _shape_ids(receipt.get("shapes"))
        if row["role"] == "compose":
            if receipt.get("placed") is not False:
                urls = receipt.get("urls")
                sources = [*shapes, *(urls if isinstance(urls, list) else [])]
                row["sources"] = list(dict.fromkeys([*row["sources"], *sources]))
            continue
        delivered = receipt.get("delivered")
        amount = delivered if type(delivered) is int and delivered > 0 else max(1, len(set(shapes)))
        row["generated"][holder] = max(amount, row["generated"].get(holder, 0))
        if receipt.get("placed") is not False:
            row["placed"] = list(dict.fromkeys([*row["placed"], *shapes]))


def record_composition(state: dict, result: dict | None) -> None:
    if not result or result.get("status") != "done" or not result.get("id"):
        return
    base = result.get("source_id") or result.get("source_url")
    for row in _tracked_rows(state):
        if row["role"] == "compose" and base in row["sources"]:
            output = str(result["id"])
            row["generated"][output] = 1
            if output not in row["placed"]:
                row["placed"].append(output)
            break


def delivery_rows(state: dict, kind: str) -> list[dict]:
    rows = [row for row in state.get("rows", {}).values() if row["kind"] == kind]
    finals = [row for row in rows if row["role"] != "preview"]
    # A preview by itself can be the confirmed stage's only delivery. Once
    # finals are confirmed, a preview cannot fill any of their slots.
    return finals or rows


def unquoted_finals(state: dict, kind: str) -> list[dict]:
    return [row for row in state.get("unquoted", {}).values()
            if row["kind"] == kind and row["role"] != "preview"]
