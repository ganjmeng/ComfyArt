"""Reconcile a paid image already accepted by WaveSpeed and placed after a reload."""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from urllib.parse import urlencode

from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert

from . import db
from .db import GenerationDelivery, Message

_log = logging.getLogger(__name__)
_TERMINAL_MESSAGES = ("done", "error")


def bind(task: str, origin: dict, holder: str) -> bool:
    """Bind one accepted task to the server's active image command."""
    if not task or not isinstance(holder, str) or not holder.startswith("shape:") or len(holder) > 128:
        return False
    with db.session() as session:
        result = session.execute(insert(GenerationDelivery).values(
            task=f"ws:{task}", holder=holder, **origin,
        ).on_conflict_do_nothing())
        session.commit()
        return result.rowcount == 1


def task_state(task: str) -> tuple[str, str] | None:
    with db.session() as session:
        row = session.execute(select(GenerationDelivery.user, GenerationDelivery.status).where(
            GenerationDelivery.task == f"ws:{task}",
        )).first()
        return (row.user, row.status) if row is not None else None


def stop(task: str) -> None:
    """Persist a terminal canvas cancellation even when the provider keeps running."""
    with db.session() as session:
        session.execute(update(GenerationDelivery).where(
            GenerationDelivery.task == f"ws:{task}", GenerationDelivery.status.in_(("pending", "ready")),
        ).values(status="stopped"))
        session.commit()


def provider_result(task: str, refs: list[dict], *, failed: bool = False) -> bool:
    """Record only the server's locally downloaded result, with no charge inference."""
    urls = []
    if not failed:
        for ref in refs:
            if ref.get("type") != "output" or not ref.get("filename"):
                continue
            query = urlencode({"filename": ref["filename"], "subfolder": ref.get("subfolder", ""), "type": "output"})
            urls.append(f"/api/view?{query}")
    with db.session() as session:
        result = session.execute(update(GenerationDelivery).where(
            GenerationDelivery.task == f"ws:{task}", GenerationDelivery.status == "pending",
        ).values(status="failed" if failed or not urls else "ready", outputs=json.dumps(urls)))
        session.commit()
        return result.rowcount == 1


def _placements(snapshot: dict) -> dict[str, dict[str, str]]:
    """Collect marked image shapes and their persisted asset sources from this save."""
    document = snapshot.get("document")
    store = document.get("store") if isinstance(document, dict) else None
    if not isinstance(store, dict):
        return {}
    placed: dict[str, dict[str, str]] = defaultdict(dict)
    for shape_id, shape in store.items():
        if not isinstance(shape, dict) or shape.get("typeName") != "shape" or shape.get("type") != "image":
            continue
        meta, props = shape.get("meta"), shape.get("props")
        if not isinstance(meta, dict) or not isinstance(props, dict):
            continue
        task = meta.get("recoveredTask")
        asset_id = props.get("assetId")
        if not (isinstance(task, str) and task.startswith("ws:") and isinstance(asset_id, str)):
            continue
        asset = store.get(asset_id)
        asset_props = asset.get("props") if isinstance(asset, dict) and asset.get("typeName") == "asset" else None
        src = asset_props.get("src") if isinstance(asset_props, dict) else None
        if isinstance(src, str):
            placed[task].setdefault(src, shape_id)
    return placed


def _known_wait(blocks: list[dict], holder: str) -> tuple[set[str], bool]:
    """Previously delivered URLs and whether the stored history terminated this job."""
    seen: set[str] = set()
    for block in blocks:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        if str(block.get("name") or "").split("__")[-1] != "wait_generation":
            continue
        try:
            data = json.loads(block.get("text") or "")
        except (TypeError, ValueError):
            continue
        results = data.get("results") if isinstance(data, dict) else None
        for result in results if isinstance(results, list) else []:
            if not isinstance(result, dict) or result.get("id") != holder:
                continue
            if result.get("refunded") is True or result.get("status") in ("stopped", "declined", "cancelled"):
                return seen, True
            urls = result.get("urls")
            if result.get("status") == "done" and result.get("placed") and isinstance(urls, list):
                seen.update(url for url in urls if isinstance(url, str))
    return seen, False


def _receipt(row: GenerationDelivery, blocks: list[dict], placements: dict[str, str]) -> dict | None:
    known, stopped = _known_wait(blocks, row.holder)
    if stopped:
        return None
    expected = json.loads(row.outputs or "[]")
    previous = next((b for b in blocks if isinstance(b, dict) and b.get("type") == "recovered_delivery"
                     and b.get("id") == row.task), None)
    shapes = dict(zip(previous.get("srcs", []), previous.get("shapes", []))) if previous else {}
    shapes.update({url: placements[url] for url in expected if url in placements and url not in known and url not in shapes})
    srcs = [url for url in expected if url in shapes]
    if not srcs:
        return None
    block = {"type": "recovered_delivery", "id": row.task, "holder": row.holder,
             "srcs": srcs, "shapes": [shapes[url] for url in srcs], "charged": None}
    if all(url in known or url in shapes for url in expected):
        from .recovered_plan import plan_binding

        if plan := plan_binding(blocks, row.holder):
            block["plan"] = plan
    return block if block != previous else None


def _reconcile(row: GenerationDelivery, placements: dict[str, str]) -> bool:
    """Compare-and-swap the original terminal message so concurrent saves can't erase a receipt."""
    for _ in range(3):
        with db.session() as session:
            message = session.scalar(select(Message).where(
                Message.id == row.message_id, Message.chat_id == row.chat_id,
                Message.role == "assistant", Message.status.in_(_TERMINAL_MESSAGES),
            ))
            if message is None:
                return False
            current = message.blocks
            blocks = json.loads(current)
            receipt = _receipt(row, blocks, placements)
            if receipt is None:
                return False
            for i, block in enumerate(blocks):
                if isinstance(block, dict) and block.get("type") == "recovered_delivery" and block.get("id") == row.task:
                    blocks[i] = receipt
                    break
            else:
                blocks.append(receipt)
            still_ready = select(GenerationDelivery.task).where(
                GenerationDelivery.task == row.task, GenerationDelivery.status == "ready",
            ).exists()
            written = session.execute(update(Message).where(
                Message.id == row.message_id, Message.chat_id == row.chat_id,
                Message.role == "assistant", Message.status.in_(_TERMINAL_MESSAGES),
                Message.blocks == current, still_ready,
            ).values(blocks=json.dumps(blocks, ensure_ascii=False))).rowcount
            session.commit()
            if written:
                return True
    return False


def reconcile_saved_project(user: str, project: str, snapshot: dict) -> None:
    placements = _placements(snapshot)
    if not placements:
        return
    try:
        with db.session() as session:
            deliveries = list(session.scalars(select(GenerationDelivery).where(
                GenerationDelivery.user == user, GenerationDelivery.project == project,
                GenerationDelivery.status == "ready", GenerationDelivery.task.in_(placements),
            )))
        from .bot_turns import broadcast

        for row in deliveries:
            if _reconcile(row, placements[row.task]):
                broadcast("delivery_recovered", {"chat_id": row.chat_id, "message_id": row.message_id})
    except Exception:  # noqa: BLE001 - a receipt failure must not invalidate a saved canvas
        _log.exception("Could not reconcile recovered image delivery for project %s", project)
