"""#391: SQLite implementation of bot.run_store.RunStore (the only place with agent-run SQL)."""
from __future__ import annotations

import json
import logging
import time
from typing import Optional

from sqlalchemy import Float, ForeignKey, Index, Integer, String, Text, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Mapped, mapped_column

from ..bot.run_budget import (LOCAL_OWNER_ID, LOCAL_PROJECT_ID, LOCAL_WORKSPACE_ID, WAVESPEED_USAGE_FEATURES)
from ..bot.run_store import RunStore
from . import db

log = logging.getLogger("comfyart.usage")


class AgentRun(db.Base):
    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agent_runs_owner", "owner_id", "workspace_id", "status"),
                      Index("ix_agent_runs_chat", "chat_id"))

    id:               Mapped[str] = mapped_column(String, primary_key=True)
    owner_id:         Mapped[str] = mapped_column(String, default=LOCAL_OWNER_ID)
    workspace_id:     Mapped[str] = mapped_column(String, default=LOCAL_WORKSPACE_ID)
    project_id:       Mapped[str] = mapped_column(String, default=LOCAL_PROJECT_ID)
    chat_id:          Mapped[str] = mapped_column(String)
    message_id:       Mapped[str] = mapped_column(String, default="")
    status:           Mapped[str] = mapped_column(String, default="running")
    status_detail:    Mapped[str] = mapped_column(String, default="")
    mode:             Mapped[str] = mapped_column(String, default="interactive")
    goal:             Mapped[str] = mapped_column(Text, default="")
    step:             Mapped[int] = mapped_column(Integer, default=0)
    state:            Mapped[str] = mapped_column(Text, default="{}")   # messages_compact, artifacts, plan, budget, tracker, paid
    stop_reason:      Mapped[str] = mapped_column(String, default="")
    stop:             Mapped[str] = mapped_column(Text, default="")
    lease_owner:      Mapped[Optional[str]] = mapped_column(String, nullable=True)
    lease_expires_at: Mapped[float] = mapped_column(Float, default=0.0)
    created_at:       Mapped[float] = mapped_column(Float)
    updated_at:       Mapped[float] = mapped_column(Float)


class AgentUsageEvent(db.Base):
    __tablename__ = "agent_usage_events"
    __table_args__ = (Index("ix_agent_usage_run", "run_id"), Index("ix_agent_usage_owner", "owner_id", "workspace_id"),
                      {"sqlite_autoincrement": True})

    seq:          Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id:       Mapped[str] = mapped_column(String)
    owner_id:     Mapped[str] = mapped_column(String, default=LOCAL_OWNER_ID)
    workspace_id: Mapped[str] = mapped_column(String, default=LOCAL_WORKSPACE_ID)
    kind:         Mapped[str] = mapped_column(String)        # paid_call | llm_tokens
    tool:         Mapped[str] = mapped_column(String, default="")
    amount_usd:   Mapped[float] = mapped_column(Float, default=0.0)
    tokens:       Mapped[int] = mapped_column(Integer, default=0)
    reason:       Mapped[str] = mapped_column(Text, default="")
    artifact_ids: Mapped[str] = mapped_column(Text, default="[]")
    status:       Mapped[str] = mapped_column(String, default="done")   # pending | done | failed | void | unknown
    call_id:      Mapped[str] = mapped_column(String, default="")       # per-call idempotency id
    created_at:   Mapped[float] = mapped_column(Float)


class AgentUsageLink(db.Base):
    __tablename__ = "agent_usage_links"

    admission_event_id: Mapped[int] = mapped_column(
        ForeignKey("agent_usage_events.seq", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    provider_event_id:  Mapped[int] = mapped_column(ForeignKey("agent_usage_events.seq", ondelete="CASCADE"), unique=True)


class AgentRunLog(db.Base):
    __tablename__ = "agent_run_logs"
    __table_args__ = (Index("ix_agent_run_logs_run", "run_id"), {"sqlite_autoincrement": True})

    seq:          Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id:       Mapped[str] = mapped_column(String)
    owner_id:     Mapped[str] = mapped_column(String, default=LOCAL_OWNER_ID)
    workspace_id: Mapped[str] = mapped_column(String, default=LOCAL_WORKSPACE_ID)
    project_id:   Mapped[str] = mapped_column(String, default=LOCAL_PROJECT_ID)
    record:       Mapped[str] = mapped_column(Text)
    created_at:   Mapped[float] = mapped_column(Float)


def _row(r: AgentRun) -> dict:
    return {"id": r.id, "owner_id": r.owner_id, "workspace_id": r.workspace_id, "project_id": r.project_id, "chat_id": r.chat_id,
            "message_id": r.message_id, "status": r.status, "status_detail": r.status_detail,
            "mode": r.mode, "goal": r.goal, "step": r.step, "state": json.loads(r.state or "{}"),
            "stop_reason": r.stop_reason, "stop": json.loads(r.stop) if r.stop else None,
            "lease_owner": r.lease_owner, "lease_expires_at": r.lease_expires_at,
            "created_at": r.created_at, "updated_at": r.updated_at}


class SqliteRunStore(RunStore):
    def __init__(self, clock=time.time) -> None:
        self._clock = clock
        # create_all is idempotent; the engine may exist already (created before this module loaded)
        db.Base.metadata.create_all(db._engine(), tables=[
            AgentRun.__table__, AgentUsageEvent.__table__, AgentUsageLink.__table__, AgentRunLog.__table__,
        ])

    def create_run(self, *, run_id, chat_id, message_id, mode, goal, owner_id=LOCAL_OWNER_ID,
                   workspace_id=LOCAL_WORKSPACE_ID, project_id=LOCAL_PROJECT_ID, state=None):
        now = self._clock()
        with db.session() as s, s.begin():
            s.add(AgentRun(id=run_id, owner_id=owner_id, workspace_id=workspace_id, project_id=project_id, chat_id=chat_id,
                           message_id=message_id, status="running", mode=mode, goal=goal, step=0,
                           state=json.dumps(state or {}), created_at=now, updated_at=now))
        return self.get_run(run_id)

    def get_run(self, run_id, *, owner_id=None, workspace_id=None):
        with db.session() as s:
            r = s.get(AgentRun, run_id)
            if r is None or (owner_id and r.owner_id != owner_id) or (workspace_id and r.workspace_id != workspace_id):
                return None
            return _row(r)

    def list_runs(self, *, owner_id=LOCAL_OWNER_ID, workspace_id=None, chat_id=None, status=None):
        q = select(AgentRun).where(AgentRun.owner_id == owner_id)
        if workspace_id:
            q = q.where(AgentRun.workspace_id == workspace_id)
        if chat_id:
            q = q.where(AgentRun.chat_id == chat_id)
        if status:
            q = q.where(AgentRun.status == status)
        with db.session() as s:
            return [_row(r) for r in s.scalars(q.order_by(AgentRun.updated_at))]

    def save_checkpoint(self, run_id, lease_owner, *, status, status_detail="", step, state, stop=None):
        now = self._clock()
        values = {"status": status, "status_detail": status_detail, "step": step,
                  "state": json.dumps(state, ensure_ascii=False, default=str), "updated_at": now}
        if stop is not None:
            values["stop"] = json.dumps(stop, ensure_ascii=False)
            values["stop_reason"] = stop.get("code", "")
        with db.session() as s, s.begin():
            res = s.execute(update(AgentRun).where(AgentRun.id == run_id, AgentRun.lease_owner == lease_owner)
                            .values(**values))
            return res.rowcount == 1

    def acquire_lease(self, run_id, lease_owner, ttl_s):
        now = self._clock()
        with db.session() as s, s.begin():
            res = s.execute(update(AgentRun).where(
                AgentRun.id == run_id,
                or_(AgentRun.lease_owner.is_(None), AgentRun.lease_expires_at < now,
                    AgentRun.lease_owner == lease_owner))
                .values(lease_owner=lease_owner, lease_expires_at=now + ttl_s))
            return res.rowcount == 1

    def renew_lease(self, run_id, lease_owner, ttl_s):
        now = self._clock()
        with db.session() as s, s.begin():
            res = s.execute(update(AgentRun).where(AgentRun.id == run_id, AgentRun.lease_owner == lease_owner)
                            .values(lease_expires_at=now + ttl_s))
            return res.rowcount == 1

    def release_lease(self, run_id, lease_owner):
        with db.session() as s, s.begin():
            s.execute(update(AgentRun).where(AgentRun.id == run_id, AgentRun.lease_owner == lease_owner)
                      .values(lease_owner=None, lease_expires_at=0.0))

    def mark_interrupted(self):
        now = self._clock()
        with db.session() as s, s.begin():
            res = s.execute(update(AgentRun).where(
                AgentRun.status == "running",
                or_(AgentRun.lease_owner.is_(None), AgentRun.lease_expires_at < now)).values(
                status="paused", status_detail="interrupted", lease_owner=None, lease_expires_at=0.0,
                updated_at=self._clock()))
            return res.rowcount or 0

    def _usage_row(self, *, run_id, kind, reason, tool="", amount_usd=0.0, tokens=0, artifact_ids=None,
                   status="done", call_id="", owner_id=LOCAL_OWNER_ID, workspace_id=LOCAL_WORKSPACE_ID):
        return AgentUsageEvent(run_id=run_id, owner_id=owner_id, workspace_id=workspace_id, kind=kind,
                               tool=tool, amount_usd=float(amount_usd), tokens=int(tokens), reason=reason,
                               status=status, call_id=call_id,
                               artifact_ids=json.dumps(list(artifact_ids or [])), created_at=self._clock())

    def add_usage_event(self, *, linked_admission: tuple[str, int] | None = None, **kw):
        with db.session() as s, s.begin():
            if (linked_admission is not None and kw["kind"] == "paid_call"
                    and kw["run_id"].startswith("ws:") and kw["run_id"] == kw.get("call_id")):
                run_id, event_id = linked_admission
                admission = s.get(AgentUsageEvent, event_id)
                if (admission is not None and admission.run_id == run_id
                        and admission.kind == "paid_call"
                        and kw["tool"] in WAVESPEED_USAGE_FEATURES.get(admission.tool, ())):
                    kw.update(owner_id=admission.owner_id, workspace_id=admission.workspace_id)
                    try:
                        with s.begin_nested():
                            link = s.get(AgentUsageLink, event_id)
                            if link is None:
                                provider = self._usage_row(**kw)
                                s.add(provider)
                                s.flush()
                                s.add(AgentUsageLink(admission_event_id=event_id, provider_event_id=provider.seq))
                                return
                            provider = s.get(AgentUsageEvent, link.provider_event_id)
                            if (provider is not None and provider.run_id == kw["run_id"]
                                    and provider.call_id == kw["call_id"]):
                                return  # This provider task was already recorded for the exact admission.
                    except SQLAlchemyError:
                        log.warning("Could not associate provider quote with agent admission", exc_info=True)
            s.add(self._usage_row(**kw))

    def save_checkpoint_with_usage(self, run_id, lease_owner, *, status, step, state, usage, status_detail=""):
        now = self._clock()
        with db.session() as s, s.begin():
            res = s.execute(update(AgentRun).where(AgentRun.id == run_id, AgentRun.lease_owner == lease_owner)
                            .values(status=status, status_detail=status_detail, step=step, updated_at=now,
                                    state=json.dumps(state, ensure_ascii=False, default=str)))
            if res.rowcount != 1:
                return None  # not our lease: nothing was written
            row = self._usage_row(run_id=run_id, **usage)
            s.add(row)
            s.flush()
            return int(row.seq)

    def finish_usage_event(self, event_id, *, status, amount_usd=0.0, artifact_ids=None, reason=None):
        values = {"status": status, "amount_usd": float(amount_usd)}
        if artifact_ids is not None:
            values["artifact_ids"] = json.dumps(list(artifact_ids))
        if reason is not None:
            values["reason"] = reason
        with db.session() as s, s.begin():
            s.execute(update(AgentUsageEvent).where(AgentUsageEvent.seq == event_id).values(**values))

    def list_usage_events(self, *, run_id=None, owner_id=None):
        q = select(AgentUsageEvent, AgentUsageLink.admission_event_id).outerjoin(
            AgentUsageLink, AgentUsageLink.provider_event_id == AgentUsageEvent.seq)
        if run_id:
            q = q.where(AgentUsageEvent.run_id == run_id)
        if owner_id:
            q = q.where(AgentUsageEvent.owner_id == owner_id)
        with db.session() as s:
            return [{"run_id": e.run_id, "owner_id": e.owner_id, "workspace_id": e.workspace_id, "kind": e.kind,
                     "tool": e.tool, "amount_usd": None if e.status == "unknown" else e.amount_usd,
                     "tokens": e.tokens, "reason": e.reason,
                     "artifact_ids": json.loads(e.artifact_ids or "[]"), "created_at": e.created_at,
                     "status": e.status, "call_id": e.call_id, "id": e.seq,
                     **({"linked_admission_id": admission_id} if admission_id is not None else {})}
                    for e, admission_id in s.execute(q.order_by(AgentUsageEvent.seq))]

    def add_run_log(self, *, run_id, record, owner_id=LOCAL_OWNER_ID, workspace_id=LOCAL_WORKSPACE_ID,
                    project_id=LOCAL_PROJECT_ID):
        with db.session() as s, s.begin():
            s.add(AgentRunLog(run_id=run_id, owner_id=owner_id, workspace_id=workspace_id, project_id=project_id,
                              record=json.dumps(record, ensure_ascii=False, default=str), created_at=self._clock()))

    def list_run_logs(self, run_id):
        with db.session() as s:
            return [json.loads(r.record) for r in s.scalars(
                select(AgentRunLog).where(AgentRunLog.run_id == run_id).order_by(AgentRunLog.seq))]
