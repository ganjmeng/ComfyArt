"""Use the built-in image quote lifecycle for a direct MCP turn."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from contextlib import asynccontextmanager
from uuid import uuid4

from ..api.mcp_tools._context import (
    APPROVED_IMAGE_MAX_USD, APPROVED_IMAGE_MODEL, APPROVED_IMAGE_STOPPED, APPROVED_IMAGE_USAGE,
    APPROVED_LINKED_STILL,
)
from . import agent_loop
from .local_llm import (
    LocalLlmProvider,
    _PlanGate,
    _PLAN_REFUSE,
    _approved_image_row,
    _generation_submitted,
    apply_plan_limits,
    confirmed_quote_budget,
    note_submit_outcome,
    record_image_approval,
    reserve_image_attempt,
)
from .plan_quote import (ALREADY_SENT_TEXT, CANCEL_TEXT, EXPIRED_TEXT, _skill_row_flag, is_quote_source_token,
                         units_of, validate_source_steps)
from .run_budget import ProgressTracker, RunBudget, Stop, StopReason, void_ids


def _refused(error: str, status: str = "refused") -> dict:
    result = {"status": status, "submitted": False, "generation_succeeded": False, "error": error}
    if status == "cancelled":
        result["cancelled"] = True
    return result


def _uncertain(lang: str, *, video: bool = False) -> dict:
    subject = ("视频" if video else "图像") if lang == "zh" else ("Video" if video else "Image")
    return {
        "status": "unknown", "possibly_billed": True, "generation_succeeded": None,
        "fallback_blocked": True, "kind": "timeout",
        "error": (f"未能确认{subject}生成结果，扣费情况未知。请先查看画布和任务记录。" if lang == "zh" else
                  f"{subject} generation and billing are unconfirmed. Check the canvas and task history first."),
    }


def _row_call_id(quote_id: str, row: dict) -> str:
    key = json.dumps(row["key"], ensure_ascii=False).encode("utf-8")
    return f"mcp-image:{quote_id}:{hashlib.sha256(key).hexdigest()}"


def _replay(previous: dict, lang: str, *, video: bool = False) -> dict | None:
    status = previous.get("status")
    if status == "pending":
        return _uncertain(lang, video=video)
    if status not in ("done", "unknown"):
        return None
    try:
        replay = json.loads(previous.get("result") or "")
    except ValueError:  # Long receipts may be truncated in the checkpoint.
        replay = (_uncertain(lang, video=video) if status == "unknown" else
                  {"status": "submitted", "submitted": True, "ids": previous.get("ids", [])})
    return {**replay, "replayed": True}


class McpImageRun:
    def __init__(self, turn, handle, provider, run):
        self.turn = turn
        self.handle = handle
        self.provider = provider
        self.run = run
        self.lang = run.lang
        self.lock = asyncio.Lock()
        self.plan_gate = _PlanGate(turn.chat_id, run.confirmed_plan_scope)
        self.closed = False
        self._receipts_in_flight = 0
        self._receipt_heartbeat: agent_loop.lease_heartbeat | None = None
        self.deferred_close: tuple[str, str] | None = None

    @classmethod
    def open(cls, turn, handle, store, message_id: str):
        provider = LocalLlmProvider(base_url=lambda: "")
        policy = provider._run_policy()
        lang = "zh" if (turn.lang or "").startswith("zh") else "en"
        run = provider._paid_run_context(turn, window=32_000, lang=lang, policy=policy)
        run.store = store
        run.current_skill = agent_loop.current_skill_from_chat(turn.chat_id)
        if turn.resume_run_id:
            saved = store.get_run(turn.resume_run_id, owner_id=turn.owner_id, workspace_id=turn.workspace_id)
            if (not saved or not saved["id"].startswith("run-acp-")
                    or saved["chat_id"] != turn.chat_id or saved["project_id"] != run.project_id):
                raise ValueError("The requested MCP run could not be continued in this chat.")
            persisted = saved["state"]
            run.run_id = saved["id"]
            run.budget = RunBudget.restore(persisted["budget"], k=policy["projection_window"],
                                           soft_fraction=policy["soft_fraction"], clock=provider._run_clock)
            run.tracker = ProgressTracker.restore(persisted.get("tracker") or {})
            run.paid = persisted.get("paid") or {}
            run.load_persisted_counters(persisted)
        else:
            run.run_id = f"run-acp-{uuid4().hex[:16]}"
            store.create_run(run_id=run.run_id, chat_id=turn.chat_id, message_id=message_id,
                             mode=run.mode, goal=run.goal, owner_id=run.owner_id,
                             workspace_id=run.workspace_id, project_id=run.project_id, state=run.state())
        if not store.acquire_lease(run.run_id, run.lease_owner, policy["lease_s"]):
            raise ValueError("The MCP run is already being continued.")
        return cls(turn, handle, provider, run)

    def close(self, status: str, detail: str = "") -> None:
        if self.closed:
            return
        self.closed = True
        if self._receipts_in_flight:
            self.deferred_close = status, detail
            return
        self._finish(status, detail)

    def _finish(self, status: str, detail: str) -> None:
        run = self.run
        try:
            pending = any(entry.get("status") == "pending" for entry in run.paid.values())
            run.checkpoint(status="paused" if pending else status, detail=detail, stop=run.pending_stop)
        finally:
            run.store.release_lease(run.run_id, run.lease_owner)

    def _stopped(self) -> bool:
        return self.closed or self.handle.stop_requested or self.run.pending_stop is not None

    @asynccontextmanager
    async def _keep_receipt_lease(self):
        """Keep the original run writable until its browser replies settle."""
        self._receipts_in_flight += 1
        try:
            if self._receipts_in_flight == 1:
                self._receipt_heartbeat = agent_loop.lease_heartbeat(self.run)
                await self._receipt_heartbeat.__aenter__()
            yield
        finally:
            self._receipts_in_flight -= 1
            if self._receipts_in_flight == 0:
                heartbeat, self._receipt_heartbeat = self._receipt_heartbeat, None
                if heartbeat is not None:
                    await heartbeat.__aexit__(None, None, None)
                if self._receipts_in_flight == 0 and self.deferred_close is not None:
                    close, self.deferred_close = self.deferred_close, None
                    self._finish(*close)

    async def wait_generation(self, args: dict, dispatch) -> dict:
        if self.closed:
            return self._refuse()
        gate = self.plan_gate
        quote_id = gate.quote_id
        async with self._keep_receipt_lease():
            wait_args = {**args, "_approved_receipt": True} if gate.rows else args
            payload = await dispatch(wait_args)
            agent_loop.paid_void(self.run, void_ids(payload))
            if gate is self.plan_gate and quote_id == gate.quote_id:
                gate.record_placement(self.run, args.get("ids"), json.dumps(payload, ensure_ascii=False))
            return payload

    def _refuse(self) -> dict:
        if self._stopped():
            return _refused(CANCEL_TEXT[self.lang], "cancelled")
        return _refused(_PLAN_REFUSE[self.lang])

    def _steps(self, steps):
        return self.provider._prepared_plan_steps(steps, self.turn, self.run)

    def _requires_source_quote(self, args: dict | None = None) -> bool:
        skill = self.run.current_skill or agent_loop.current_skill_from_chat(self.turn.chat_id)
        return bool(_skill_row_flag({}, "requires_source_quote", active_skill=skill)
                    or _skill_row_flag(args or {}, "requires_source_quote"))

    async def _price(self, steps):
        return await self.provider._quote_steps(steps, self.lang, active_skill=self.run.current_skill,
                                                force_confirm=True)

    async def quote(self, args: dict) -> dict:
        steps = args.get("steps")
        if (not isinstance(steps, list) or not steps or any(
                not isinstance(step, dict)
                or not (step.get("tool") == "generate_image"
                        or (step.get("tool") == "animate_image" and "source_step" in step))
                or not isinstance(step.get("arguments"), dict) for step in steps)):
            return _refused("Quote generate_image steps and any animate_image step that uses an earlier still.")
        try:
            validate_source_steps(steps)
        except ValueError as exc:
            return _refused(str(exc))
        if any(key.startswith("_approved_") for step in steps for key in step["arguments"]):
            return _refused("Approval metadata is assigned by the server.")
        needs_source = self._requires_source_quote() or any(self._requires_source_quote(step["arguments"]) for step in steps)
        if needs_source and (len(steps) != 2 or not any("source_step" in step for step in steps)):
            return _refused("This skill requires a single approved quote for a still and its animation.")
        async with self.lock:
            return await self._confirm(self._steps(steps))

    async def _confirm(self, steps) -> dict:
        if self._stopped():
            return self._refuse()
        try:
            quote = await self._price(steps)
        except ValueError as exc:
            return _refused(str(exc))
        if self._stopped():
            return self._refuse()
        if (quote is None or not quote.ask or not quote.image_units
                or any(line.units > 0 and (line.unpriced or not line.routed_model) for line in quote.lines)):
            return _refused("An image model or price is unavailable. Request a new quote.", "unpriced")
        if self.plan_gate.already_started(quote, self.run):
            return _refused(ALREADY_SENT_TEXT[self.lang])
        keys = [line.key for line in quote.lines if line.units > 0]
        raw_keys = [line.raw_key for line in quote.lines if line.units > 0 and line.raw_key is not None]
        if len(keys) != len(set(keys)) or len(raw_keys) != len(set(raw_keys)):
            return _refused("Combine identical image requests in a single quoted step with a count.")
        if self.run.mode == "unattended":
            return _refused("This quote requires confirmation in an interactive turn.", "awaiting_confirm")
        spec = quote.ask_spec()
        choice = await self.provider._confirm_plan(spec, self.turn, self.handle, run=self.run)
        if self._stopped():
            return self._refuse()
        confirmation_id = spec.get("confirmation_id")
        if choice == "expired":
            return _refused(EXPIRED_TEXT[self.lang], "expired")
        if choice != "start" or not confirmation_id:
            self.run.pending_stop = Stop(StopReason.USER_STOP, "quote_declined", step=self.run.budget.used.steps)
            return _refused(CANCEL_TEXT[self.lang], "cancelled")
        paid = [{"name": st["tool"], "args": st["arguments"]} for st in steps]
        apply_plan_limits(self.run, self.turn.chat_id, quote, confirmation_id, paid)
        record_image_approval(self.run, quote, confirmation_id)
        gate = _PlanGate(self.turn.chat_id)
        gate.allow(quote, True, raw_keys, confirmation_id=confirmation_id)
        self.plan_gate = gate
        self.run.confirmed_plan_scope = gate.snapshot() if gate.rows else None
        self.run.checkpoint()
        return {"ok": True, "start": True}

    async def generate(self, args: dict, dispatch, *, before_admission=None) -> dict:
        from ..api.mcp_tools.canvas import approved_image_refusal, approved_model_changed, approved_price_changed

        run = self.run
        name = "generate_image"
        # The existing turn cap counts completed admissions. Serialize through the
        # browser receipt so concurrent approved rows see the same cap and budget.
        async with self.lock:
            if self._stopped():
                return self._refuse()
            steps = self._steps([{"tool": name, "arguments": args}])
            prepared = steps[0]["arguments"]
            if self._requires_source_quote(prepared) and not self.plan_gate.rows:
                return self._refuse()
            execution = self.plan_gate.execution(name, prepared, args, run)
            approved_row = execution[0] if execution else ""
            units = units_of(name, prepared)
            quote_id, _ = confirmed_quote_budget(run)
            if quote_id:
                row = _approved_image_row(run, prepared, args, self.turn.chat_id, 0)
                if row is None:
                    return self._refuse()
                call_id = _row_call_id(quote_id, row)
                previous = run.paid.get(approved_row or agent_loop.paid_key(run, name, prepared, call_id), {})
                replay = _replay(previous, self.lang)
                if replay is not None:
                    return replay
                if not row.get("routed_model"):
                    return approved_model_changed(self.lang)
                if row["remaining"] < units:
                    return self._refuse()
            if before_admission is not None:
                permission = await before_admission(prepared)
                if permission is not None:
                    return permission
            if not quote_id:
                confirmation = await self._confirm(steps)
                if not confirmation.get("start"):
                    return confirmation
                quote_id, _ = confirmed_quote_budget(run)
                row = _approved_image_row(run, prepared, args, self.turn.chat_id, units)
                if row is None:
                    return self._refuse()
                call_id = _row_call_id(quote_id, row)

            approved_model = row["routed_model"]
            approved_unit_price = row.get("unit_price")
            live = await self._price(steps)
            if live is not None and len(live.lines) == 1 and live.lines[0].routed_model != approved_model:
                return approved_model_changed(self.lang)
            if (live is None or len(live.lines) != 1 or live.lines[0].unpriced
                    or live.lines[0].units != units or type(approved_unit_price) not in (int, float)
                    or not math.isfinite(approved_unit_price) or approved_unit_price < 0
                    or round(live.total, 4) > round(approved_unit_price * units, 4)):
                return approved_price_changed(self.lang)
            pending_usd = sum(entry["price"] for entry in run.paid.values() if entry.get("status") == "pending")
            if pending_usd and not run.budget.can_afford(live.total + pending_usd):
                return _refused("A pending submission still holds part of the run budget.", "awaiting_result")

            async def price_call(_name, _args):
                return live.total

            async def confirm_budget(tool, _args, price, left):
                return await self.provider._confirm_over_quote(self.turn, self.handle, self.lang, tool, price, left)

            run.pricer = price_call
            action, message, price = await agent_loop.paid_gate(
                run, name, prepared, confirm_budget, call_id,
                on_admitted=lambda: reserve_image_attempt(run, prepared, prepared, args,
                                                          self.turn.chat_id, self.lang),
                should_stop=self._stopped,
                approved_row=approved_row, approved_price=execution[1]["amount"] if execution else None,
            )
            if action != "call":
                return _refused(message or _PLAN_REFUSE[self.lang])
            async with self._keep_receipt_lease():
                if self._stopped():
                    result = self._refuse()
                else:
                    paid_key = approved_row or agent_loop.paid_key(run, name, prepared, call_id)
                    event_id = run.paid.get(paid_key, {}).get("event_id")
                    token = APPROVED_IMAGE_MODEL.set(approved_model)
                    price_token = APPROVED_IMAGE_MAX_USD.set(min(approved_unit_price, price / units))
                    stop_token = APPROVED_IMAGE_STOPPED.set(self._stopped)
                    linked_token = APPROVED_LINKED_STILL.set(execution is not None)
                    usage_token = APPROVED_IMAGE_USAGE.set((run.run_id, event_id) if event_id is not None else None)
                    try:
                        result = await dispatch(prepared)
                    except Exception:
                        result = _uncertain(self.lang)
                    finally:
                        APPROVED_IMAGE_USAGE.reset(usage_token)
                        APPROVED_LINKED_STILL.reset(linked_token)
                        APPROVED_IMAGE_STOPPED.reset(stop_token)
                        APPROVED_IMAGE_MAX_USD.reset(price_token)
                        APPROVED_IMAGE_MODEL.reset(token)
                kind = result.get("kind")
                if (kind in ("approved_model_changed", "approved_price_changed", "approved_image_cancelled",
                             "approved_image_unsubmitted")
                        and result.get("submitted") is False and result.get("charged") is False):
                    result = approved_image_refusal(kind, self.lang)
                if result.get("status") == "unknown":
                    result = {**result, "possibly_billed": True, "fallback_blocked": True}
                text = json.dumps(result, ensure_ascii=False)
                charge = note_submit_outcome(run, prepared, text, model_args=args, chat_id=self.turn.chat_id)
                agent_loop.paid_done(run, name, prepared, text, price, not _generation_submitted(result),
                                     call_id=call_id, billing_unknown=charge == "possibly_billed",
                                     approved_row=approved_row)
                if not self.closed:
                    run.checkpoint()
                return result

    async def animate(self, args: dict, dispatch, *, before_admission) -> dict:
        run = self.run
        name = "animate_image"
        async with self.lock:
            if self._stopped() or is_quote_source_token(args.get("id")):
                return self._refuse()
            if not self.plan_gate.rows and not self._requires_source_quote(args):
                before_admission(args)
                return await dispatch(args)
            execution = self.plan_gate.execution(name, args, args, run)
            if execution is None:
                return self._refuse()
            approved_row, row, placed = execution
            if placed is None:
                return self._refuse()
            previous = run.paid.get(approved_row, {})
            replay = _replay(previous, self.lang, video=True)
            if replay is not None:
                return replay
            if previous:
                return self._refuse()
            before_admission(args, approved_dependency=True)
            live = await self._price(self._steps([{"tool": name, "arguments": args}]))
            if (live is None or len(live.lines) != 1 or not row["model"]
                    or live.lines[0].routed_model != row["model"] or live.lines[0].unpriced):
                return _refused("The animation model or price changed. Request a new quote.", "price_changed")
            pending = sum(entry["price"] for entry in run.paid.values() if entry.get("status") == "pending")
            if pending and not run.budget.can_afford(live.total + pending):
                return _refused("A pending submission still holds part of the run budget.", "awaiting_result")

            async def price_call(_name, _args):
                return live.total

            old_pricer = run.pricer
            run.pricer = price_call
            try:
                action, message, price = await agent_loop.paid_gate(
                    run, name, args, None, should_stop=self._stopped, approved_row=approved_row,
                    approved_price=row["amount"])
            finally:
                run.pricer = old_pricer
            if action != "call":
                return _refused(message or _PLAN_REFUSE[self.lang])
            async with self._keep_receipt_lease():
                if self._stopped():
                    result = self._refuse()
                else:
                    dispatched = {**args, "_approved_source": placed,
                                  "_approved_animation": {"model": row["model"], "max_usd": price}}
                    try:
                        result = await dispatch(dispatched, approval_checked=True, approved_dependency=True)
                    except Exception:
                        result = _uncertain(self.lang, video=True)
                uncertain = bool(result.get("possibly_billed") or result.get("status") == "unknown")
                if uncertain:
                    result = {**result, "possibly_billed": True, "fallback_blocked": True}
                agent_loop.paid_done(run, name, args, json.dumps(result, ensure_ascii=False), price,
                                     not _generation_submitted(result), billing_unknown=uncertain,
                                     approved_row=approved_row)
                if not self.closed:
                    run.checkpoint()
                return result
