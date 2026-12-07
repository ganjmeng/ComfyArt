"""Verified single image sources for a leased run."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .agent_loop import LeaseLost

if TYPE_CHECKING:
    from .agent_loop import RunContext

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


def restore(value: object) -> dict | None:
    if (not isinstance(value, dict) or type(value.get("version")) is not int
            or value["version"] != _VERSION or not isinstance(value.get("batch_id"), str) or not value["batch_id"]):
        return None
    phase = value.get("status")
    rows = value.get("rows")
    if value.get("mode") != "single" or phase not in ("collecting", "bound"):
        return None
    if (not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
            or ("placement" in rows[0]) != (phase == "bound")):
        return None
    if any(not isinstance(row, dict)
           or any(not isinstance(row.get(key), str) or not row[key] for key in ("row_id", "option_id", "label"))
           or ("placement" in row and not _placement(row["placement"])) for row in rows):
        return None
    if any(len({row[key] for row in rows}) != len(rows) for key in ("row_id", "option_id")):
        return None
    refs = value.get("user_refs")
    if not isinstance(refs, list) or any(not isinstance(ref, str) or not ref for ref in refs):
        return None
    if type(value.get("producer_stage")) is not int or value["producer_stage"] < 1:
        return None
    if phase == "bound" and not _digest(rows[0]["placement"].get("digest")):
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
              single: bool = False) -> bool:
    """Stage the producer batch after checking the lease. The caller checkpoints it with the approved quote."""
    if (not single or not isinstance(batch_id, str) or not batch_id or len(rows) != 1
            or not run.owns_lease()):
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
    if current:
        signature = [(row["row_id"], row["label"]) for row in rows]
        return (current["batch_id"] == batch_id and current["user_refs"] == refs
                and (current.get("mode") == "single") == single
                and current["producer_stage"] == producer_stage
                and [(row["row_id"], row["label"]) for row in current["rows"]] == signature)
    candidates = [{"row_id": row["row_id"], "label": row["label"], "option_id": chr(ord("A") + i)}
                  for i, row in enumerate(rows)]
    run.generated_choice = {"version": _VERSION, "batch_id": batch_id, "rows": candidates,
                            "user_refs": refs, "producer_stage": producer_stage, "status": "collecting"}
    if single:
        run.generated_choice["mode"] = "single"
    return True


def record_placement(run: RunContext, batch_id: str, row_id: str, *, holder_id: str, task_id: str,
                     shape_id: str, asset_id: str, src: str, digest: str | None = None,
                     client_id: str = "") -> bool:
    """Attach a placement obtained from the protected provider and wait receipts."""
    current = run.generated_choice
    if not current or current["batch_id"] != batch_id or not run.owns_lease():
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
    if attached and attached.get("ref_id"):
        return dict(attached)
    current = getattr(run, "generated_choice", None)
    if current and current.get("mode") == "single" and current["status"] == "bound":
        return dict(current["rows"][0]["placement"])
    return None

