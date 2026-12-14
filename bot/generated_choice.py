"""Verified input, generated source, or human-selected placement for a leased run."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from .agent_loop import LeaseLost

if TYPE_CHECKING:
    from .agent_loop import RunContext
    from .providers import TurnHandle, TurnRequest

_VERSION = 1
_PROOF_KEYS = ("holder_id", "task_id", "shape_id", "asset_id", "src")


def _digest(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def restore_input_source(value: object) -> dict | None:
    if (not isinstance(value, dict) or type(value.get("producer_stage")) is not int or value["producer_stage"] < 1
            or any(not isinstance(value.get(key), str) or not value[key] for key in ("user", "project", "chat"))):
        return None
    if value.get("ambiguous") is True:
        return value if "ref_id" not in value else None
    if (not _digest(value.get("digest"))
            or any(not isinstance(value.get(key), str) or not value[key] for key in ("ref_id", "src"))
            or not value["src"].startswith(("/api/view?", "/view?"))):
        return None
    ref, shape, asset = value["ref_id"], value.get("shape_id"), value.get("asset_id")
    if ref.startswith("shape:") and shape == ref and isinstance(asset, str) and asset.startswith("asset:"):
        return value
    if ref.startswith("loose:") and ref[6:].isascii() and ref[6:].isdigit() and shape == asset == "":
        return value
    return None


def _placement(value: object) -> bool:
    return (isinstance(value, dict)
            and all(isinstance(value.get(key), str) and value[key] for key in _PROOF_KEYS)
            and ("client_id" not in value or isinstance(value["client_id"], str) and bool(value["client_id"]))
            and value["holder_id"].startswith("shape:") and value["shape_id"].startswith("shape:")
            and value["shape_id"] != value["holder_id"] and value["asset_id"].startswith("asset:"))


def valid_panels(labels: object) -> bool:
    from ..api.bot_asks import _MAX_OPTIONS

    return (isinstance(labels, list) and 2 <= len(labels) <= _MAX_OPTIONS
            and all(isinstance(s, str) and s == s.strip() and 0 < len(s) <= 120 and s.isprintable()
                    for s in labels)
            and len({s.casefold() for s in labels}) == len(labels))


def _directions(record):
    if "board_panels" in record:
        labels = record.get("observed_panels", record["board_panels"])
        return [(chr(65 + i), label, record["rows"][0]) for i, label in enumerate(labels)]
    return [(row["option_id"], row["label"], row) for row in record["rows"]]


def selected_panel(record):
    if not record or "board_panels" not in record or record.get("status") != "selected" or not restore(record):
        return None
    return next(label for key, label, _ in _directions(record) if key == record["selected"])


def restore(value: object) -> dict | None:
    if (not isinstance(value, dict) or type(value.get("version")) is not int
            or value["version"] != _VERSION or not isinstance(value.get("batch_id"), str) or not value["batch_id"]):
        return None
    phase = value.get("status")
    rows = value.get("rows")
    single = value.get("mode") == "single"
    if single:
        if (phase not in ("collecting", "bound") or not isinstance(rows, list) or len(rows) != 1
                or not isinstance(rows[0], dict) or ("placement" in rows[0]) != (phase == "bound")
                or any(k in value for k in ("selected", "ask_id", "answered_at", "expires_at"))):
            return None
    elif "mode" in value or phase not in ("collecting", "offered", "selected", "revise") or not isinstance(rows, list) or not rows:
        return None
    if any(not isinstance(row, dict)
           or any(not isinstance(row.get(key), str) or not row[key] for key in ("row_id", "option_id", "label"))
           or ("placement" in row and not _placement(row["placement"])) for row in rows):
        return None
    if any(len({row[key] for row in rows}) != len(rows) for key in ("row_id", "option_id")):
        return None
    if "board_panels" in value and (single or len(rows) != 1 or not valid_panels(value["board_panels"])):
        return None
    if "observed_panels" in value and (
            phase not in ("offered", "selected") or "board_panels" not in value
            or not valid_panels(value["observed_panels"])
            or len(value["observed_panels"]) != len(value["board_panels"])):
        return None
    placements = [row["placement"] for row in rows if "placement" in row]
    if any(len({proof[key] for proof in placements}) != len(placements) for key in _PROOF_KEYS):
        return None
    refs = value.get("user_refs")
    if not isinstance(refs, list) or any(not isinstance(ref, str) or not ref for ref in refs):
        return None
    if type(value.get("producer_stage")) is not int or value["producer_stage"] < 1:
        return None
    if single:
        return value if phase == "collecting" or _digest(placements[0].get("digest")) else None
    deadline = value.get("expires_at")
    if phase != "collecting" and (not value.get("ask_id") or not value.get("message_id")
                                  or type(deadline) not in (int, float) or not math.isfinite(deadline)
                                  or any("placement" not in row for row in rows)):
        return None
    if phase in ("selected", "revise"):
        answered_at = value.get("answered_at")
        if type(answered_at) not in (int, float) or not math.isfinite(answered_at) or answered_at >= deadline:
            return None
    if phase == "selected" and value.get("selected") not in [key for key, _, _ in _directions(value)]:
        return None
    return value


def _checkpoint(run: RunContext, record: dict, **status) -> None:
    previous = run.generated_choice
    run.generated_choice = record
    try:
        run.checkpoint(**status)
    except LeaseLost:
        run.generated_choice = previous
        raise


def configure(run: RunContext, batch_id: str, rows: list[dict], *, user_refs=(), producer_stage=1,
              single: bool = False, board_panels=None) -> bool:
    """Stage the producer batch after checking the lease. The caller checkpoints it with the approved quote."""
    from ..api.bot_asks import _MAX_OPTIONS

    if board_panels is not None and (single or len(rows) != 1 or not valid_panels(board_panels)):
        return False
    if type(single) is not bool or (single and len(rows) != 1):
        return False
    if not isinstance(batch_id, str) or not batch_id or not 1 <= len(rows) <= _MAX_OPTIONS or not run.owns_lease():
        return False
    if type(producer_stage) is not int or producer_stage < 1:
        return False
    if any(not isinstance(row, dict) or not isinstance(row.get("row_id"), str) or not row["row_id"]
           or not isinstance(row.get("label"), str) or not row["label"].strip() for row in rows):
        return False
    if len({row["row_id"] for row in rows}) != len(rows):
        return False
    refs = list(dict.fromkeys(ref for ref in user_refs if isinstance(ref, str) and ref))
    current = run.generated_choice
    if getattr(run, "input_image_source", None) is not None or (current is not None and (
            not restore(current) or (current.get("mode") == "single") != single)):
        return False
    if current and current.get("status") != "revise":
        signature = [(row["row_id"], row["label"]) for row in rows]
        return (current["batch_id"] == batch_id and current["user_refs"] == refs
                and current["producer_stage"] == producer_stage and current.get("board_panels") == board_panels
                and [(row["row_id"], row["label"]) for row in current["rows"]] == signature)
    if current and current["batch_id"] == batch_id:
        return False
    candidates = [{"row_id": row["row_id"], "label": row["label"], "option_id": chr(ord("A") + i)}
                  for i, row in enumerate(rows)]
    run.generated_choice = {"version": _VERSION, "batch_id": batch_id, "rows": candidates,
                            "user_refs": refs, "producer_stage": producer_stage, "status": "collecting"}
    if board_panels:
        run.generated_choice["board_panels"] = list(board_panels)
    if single:
        run.generated_choice["mode"] = "single"
    return True


def record_placement(run: RunContext, batch_id: str, row_id: str, *, holder_id: str, task_id: str,
                     shape_id: str, asset_id: str, src: str, digest: str | None = None,
                     client_id: str = "") -> bool:
    """Attach a placement obtained from the protected provider and wait receipts."""
    current = run.generated_choice
    if (getattr(run, "input_image_source", None) is not None or not restore(current)
            or current["batch_id"] != batch_id or not run.owns_lease()):
        return False
    proof = {"holder_id": holder_id, "task_id": task_id, "shape_id": shape_id, "asset_id": asset_id, "src": src}
    if not _placement(proof):
        return False
    if digest:
        proof["digest"] = digest
    if client_id:
        proof["client_id"] = client_id
    rows = current["rows"]
    matched = next((row for row in rows if row["row_id"] == row_id), None)
    if matched is None:
        return False
    if "placement" in matched:
        return matched["placement"] == proof
    if current["status"] != "collecting" or any(
            any(row["placement"][key] == proof[key] for key in _PROOF_KEYS)
            for row in rows if "placement" in row):
        return False
    if current.get("mode") == "single" and not _digest(proof.get("digest")):
        return False
    _checkpoint(run, {**current, "status": "bound" if current.get("mode") == "single" else "collecting",
                      "rows": [{**row, "placement": proof} if row is matched else row for row in rows]})
    return True


def selected_source(run: RunContext | None) -> dict | None:
    attached = getattr(run, "input_image_source", None)
    current = getattr(run, "generated_choice", None)
    if attached is not None:
        source = restore_input_source(attached)
        return dict(source) if current is None and source and "ref_id" in source else None
    if not restore(current):
        return None
    if current["status"] == "bound":
        return dict(current["rows"][0]["placement"])
    if current["status"] != "selected":
        return None
    return next(dict(row["placement"]) for key, _, row in _directions(current) if key == current["selected"])


def _panel_offer(record, options, previews):
    """Only the first offer may adopt descriptions from a retained view of this board."""
    if "board_panels" not in record or record["status"] != "collecting":
        return record
    shape = record["rows"][0]["placement"]["shape_id"]
    if not any(key.startswith("single:") and key.split(":", 2)[-1] == shape for key in previews):
        return record
    if not isinstance(options, list) or len(options) != len(record["board_panels"]):
        return None
    labels = [o.get("label") for i, o in enumerate(options)
              if isinstance(o, dict) and o.get("id") == chr(65 + i)]
    if len(labels) != len(options) or not valid_panels(labels):
        return None
    return {**record, "observed_panels": labels}


async def ask(run: RunContext, turn: TurnRequest, handle: TurnHandle, *, options=None, previews=()) -> dict:
    """Offer a verified batch and persist the selected source before acknowledging the answer."""
    import time

    from ..api import bot_asks, chat_store
    from ..api.bot_turns import ACTIVE_TURNS
    from ..api.mcp_tools.bot_tools import _await_ask

    record = run.generated_choice
    state = ACTIVE_TURNS.get(turn.chat_id)
    chat = chat_store.get_chat(turn.chat_id)
    if (not restore(record) or "mode" in record or getattr(run, "input_image_source", None) is not None
            or state is None or state.handle is not handle or handle.stop_requested
            or chat is None or (chat.get("project") or "local") != run.project_id
            or run.chat_id != turn.chat_id or not run.owns_lease()):
        return {"status": "unavailable"}
    if source := selected_source(run):
        return _answer(record, source)
    if record["status"] == "revise" or any("placement" not in row for row in record["rows"]):
        return {"status": "unavailable"}
    previous = bot_asks.PENDING.get(record.get("ask_id"))
    if previous is not None:
        if previous.generated_choice_owner is state and not previous.abandoned:
            return {"status": "pending"}
        bot_asks.resolve_ask(previous.id, "cancelled")

    record = _panel_offer(record, options, previews)
    if record is None:
        return {"status": "needs_clarification",
                "note": "Use one option per visible panel in order (A, B, ...), with distinct positions and "
                        "descriptions. If the panel count differs from the plan, stop and report the mismatch."}
    en = turn.lang == "en"
    options = [{"id": key, "label": label, "image_url": row["placement"]["src"]}
               for key, label, row in _directions(record)]
    if len(options) == 1:
        options.append({"id": "revise", "label": "Revise this direction" if en else "返回修改方向"})
    prompt = "Which direction should we use?" if en else "请选择要采用的方向"
    if "board_panels" in record and "observed_panels" not in record:
        prompt = ("These labels are from the plan. Check the board before choosing a direction." if en
                  else "选项来自原计划，尚未核对画面。请对照方向板选择。")
    spec = bot_asks.validate_spec({"prompt": prompt, "options": options, "preselect": False})
    expires = time.time() + bot_asks.ASK_TIMEOUT_S
    spec.update(kind=bot_asks.GENERATED_CHOICE_KIND, expires_at=expires, lang="en" if en else "zh")
    pending = bot_asks.PendingAsk(turn.chat_id, state.message_id, spec, owner_id=run.owner_id,
                                  workspace_id=run.workspace_id, project_id=run.project_id)
    expected = {**record, "status": "offered", "ask_id": pending.id, "message_id": state.message_id,
                "expires_at": expires}
    step = run.budget.used.steps

    def choose(answer_chat, answer_ask, option, now):
        if (ACTIVE_TURNS.get(turn.chat_id) is not state or handle.stop_requested or answer_ask is not pending
                or answer_chat["id"] != run.chat_id or answer_chat["user"] != chat["user"]
                or (answer_chat.get("project") or "local") != run.project_id
                or run.generated_choice != expected or run.budget.used.steps != step):
            return False
        updated = run.store.answer_generated_choice(
            run.run_id, run.lease_owner, owner_id=run.owner_id, workspace_id=run.workspace_id,
            chat_id=run.chat_id, project_id=run.project_id, step=step, expected=expected,
            option_id=None if option == "revise" else option, answered_at=now)
        if updated is None:
            return False
        run.generated_choice = updated
        return True

    pending.choose_generated_source = choose
    pending.generated_choice_owner = state
    _checkpoint(run, expected, status="awaiting_confirm", detail=bot_asks.GENERATED_CHOICE_KIND)
    try:
        outcome = await _await_ask(turn.chat_id, state, spec, timeout=max(0.0, expires - time.time()), prepared=pending)
    finally:
        if bot_asks.PENDING.get(pending.id) is pending:
            bot_asks.resolve_ask(pending.id, "cancelled")
    if outcome.get("status") == "answered" and run.generated_choice.get("status") == "revise":
        return {"status": "revise", "selected": []}
    if outcome.get("status") == "answered" and (source := selected_source(run)):
        return _answer(run.generated_choice, source)
    return {"status": outcome["status"]}


def _answer(record, source):
    panel = selected_panel(record)
    return {"status": "answered", "selected": [record["selected"]],
            **({"panel": panel} if panel else {}),
            "source": {key: source[key] for key in ("shape_id", "asset_id", "src")}}
