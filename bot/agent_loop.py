"""#391 + #383: the budget + progress driven agent loop (feature flag agent.budget_loop).

Replaces the fixed step count: a run stops on done (after the #383 goal self-check), budget
(tokens / credits / wall time), stuck (no progress), the hard cap (300 by default, always
announced), user stop or error. Every step is checkpointed server-side through RunStore under a
DB lease, so a restart or a "continue" resumes from the last step without repeating paid calls.
"""
from __future__ import annotations

import asyncio
from asyncio import to_thread
from hashlib import file_digest, sha256

import aiohttp
import json
import re
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

from . import self_check as sc_mod
from .guide import PAID_TOOLS
from .plan_quote import canon_key
from . import reasoning_boost
from .assistant_history import _is_ask_user, _parse_json, ask_result_unanswered
from .assistant_history import assistant_history_message as _assistant_history_message
from .assistant_history import hide_unanswered_ask_choices as _hide_unanswered_ask_choices
from .run_budget import ui_credits
from .providers import BotEvent, TurnResult
from .run_budget import (
    BudgetLimits,
    IdenticalCallGuard,
    ProgressTracker,
    RunBudget,
    RunPolicy,
    StepObservation,
    Stop,
    StopReason,
    READONLY_LIMIT_NUDGE,
    TRY_ANOTHER_APPROACH,
    confirm_policy,
    message_tokens,
    messages_tokens,
    text_tokens,
)
from .run_store import RunStore

_log = logging.getLogger("ComfyArt.agent_run")

_SUMMARY_HEAD = "Earlier steps of this run (compressed):"
_SUMMARY_CAP = 2_000
_SUMMARY_RESERVE = 160
_ASK_ANSWER_LINE = "- Recorded user answer: "
_BLOCK_TEXT_CAP = 4_000

_STOP_TEXT = {
    "budget:exhausted": {"zh": "{dim}预算已用完，已停止，未继续扣费。可以点「继续」追加预算后从断点接着跑。",
                         "en": "The {dim} budget is used up; stopped with no further charges. Press Continue to "
                               "add budget and resume from this step."},
    "budget:unattended_skipped": {"zh": "无人值守任务预计会超出{dim}预算，已保存断点并停止，未扣费。",
                                  "en": "Unattended run would exceed the {dim} budget; checkpoint saved, stopped, "
                                        "nothing charged."},
    "user_stop:quote_declined": {"zh": "已取消：超出报价的付费调用未确认，未扣费。",
                                 "en": "Cancelled: the paid call over the quote was not confirmed; nothing charged."},
    "awaiting_confirm:not_approved": {"zh": "这次生成需要确认，但没有人确认，未开始，未扣费。",
                                      "en": "This generation needs a confirmation and none came, so it did not start; nothing charged."},
    "stuck": {"zh": "任务卡住了（{sub}），停在第 {step} 步，换思路重试后仍无进展，已停止，未继续扣费。",
                "en": "The task is stuck ({sub}) at step {step}; still no progress after trying another "
                      "approach, so it stopped with no further charges."},
    "hard_cap": {"zh": "已自动暂停，进度已保存，点「继续」接着做。",
                 "en": "Paused automatically; progress is saved. Press Continue to keep going."},
    "error:llm_retry_exhausted": {"zh": "{detail}", "en": "{detail}"},
    "error:tool": {"zh": "工具出错：{detail}", "en": "Tool error: {detail}"},
}
_DIM = {"zh": {"tokens": "token ", "credits": "积分", "time": "时长"},
        "en": {"tokens": "token", "credits": "credit", "time": "time"}}
NON_RETRYABLE_MARK = "[non-retryable]"  # #705: keep in sync with SKILL_NON_RETRYABLE (src/skills.ts)
_STALL_LABEL = {
    "zh": {"no_progress": "连续多步没有新产出", "repeat": "同一调用反复出现", "tool_error": "工具连续失败",
           "readonly_limit": "连续只读步骤过多", "same_tool": "同一工具连续调用超过 3 次", "non_retryable": "工具返回不可重试的错误", "budget": "超过单次运行的付费/工具调用上限", "timeout": "等待生成结果超时（30 分钟或 120 次轮询）", "self_check_failed": "结果未通过自检"},
    "en": {"no_progress": "no new output for several steps", "repeat": "the same call repeated",
           "tool_error": "tool failed repeatedly", "readonly_limit": "too many read-only steps in a row", "same_tool": "the same tool was called more than 3 times in a row", "non_retryable": "a tool returned a non-retryable error", "budget": "the run hit its paid or total tool-call cap", "timeout": "waiting for a generation took over 30 minutes or 120 polls",
           "self_check_failed": "the result failed the self-check"},
}
_PLACEMENT_NUDGE = {
    "zh": "画板（{ids}）上的 place_image 失败，导出的 PNG 可能缺图。请核对报错和画板图层，用同一来源修正放置，"
          "检查层序和完整画板，再重新导出。不要生成新图或付费。无法修复时请说明缺失内容。",
    "en": "A place_image call failed on artboard(s) {ids}. The exported PNG may be missing an image. "
          "Check the error and layers, correct the placement using the same source, inspect stacking and "
          "the full board, then export again. Do not generate or pay for images. If blocked, explain what is missing.",
}
_SELF_CHECK_NUDGE = {
    "zh": "系统核对：目标要求 {exp} 个{kind}，目前只有 {placed} 个落到画布。请继续把缺的 {miss} 个做完并放到画布上，不要只回复文字。",
    "en": "System check: the goal asks for {exp} {kind}; only {placed} are on the canvas. Generate the "
          "missing {miss} and place them on the canvas; do not reply with text only.",
}
# #1067: everything outstanding is already submitted; wait for it instead of generating again.
_SELF_CHECK_WAIT_NUDGE = {
    "zh": "系统核对：目标要求 {exp} 个{kind}，其中 {pending} 个已提交仍在生成（{ids}）。请调用 wait_generation 等这些结果落到画布，不要重新生成，也不要只回复文字。",
    "en": "System check: the goal asks for {exp} {kind}; {pending} are already submitted and still generating "
          "({ids}). Call wait_generation for them; do not generate them again and do not reply with text only.",
}
_PAID_DEDUPE_NOTE = {
    "zh": "（断点续跑：该付费调用此前已执行，复用已有结果，未重复扣费）",
    "en": "(resumed run: this paid call already ran; reusing its result, not charged again)",
}
_PAID_PENDING_NOTE = {
    "zh": "该付费调用在中断前已提交，为避免重复扣费不再提交；请用 wait_generation / get_canvas 查看结果。",
    "en": "This paid call was submitted before the interruption; it is not resubmitted to avoid a duplicate "
          "charge. Use wait_generation / get_canvas to see its result.",
}
_PAID_STOPPED_NOTE = {
    "zh": "已在提交付费调用前停止。",
    "en": "Stopped before submitting this paid call.",
}


def _is_wait_tool(name: str) -> bool:
    return re.sub(r"^mcp__\w+__", "", name or "") == "wait_generation"


def _tool_calls_wait(tool_calls: list) -> bool:
    for tc in tool_calls or []:
        name = str((tc.get("function") or {}).get("name") or tc.get("name") or "")
        if _is_wait_tool(name):
            return True
    return False


def _wait_ids_from_calls(tool_calls: list) -> list[str]:
    ids: list[str] = []
    for tc in tool_calls or []:
        fn = tc.get("function") or {}
        name = str(fn.get("name") or tc.get("name") or "")
        if not _is_wait_tool(name):
            continue
        raw = fn.get("arguments") or tc.get("input") or {}
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError:
                raw = {}
        if not isinstance(raw, dict):
            continue
        got = raw.get("ids") if raw.get("ids") is not None else raw.get("id")
        if isinstance(got, list):
            ids.extend(str(x) for x in got if x not in (None, ""))
        elif got not in (None, ""):
            ids.append(str(got))
    return ids or ["*"]


def _note_wait_start(tracker, tool_calls: list, now: float) -> None:
    """Start the 30 min wait clock when wait_generation begins, not when it returns."""
    for i in _wait_ids_from_calls(tool_calls):
        tracker.wait_first.setdefault(i, now)


def _wait_still_running(obs: list) -> bool:
    for o in obs:
        if not _is_wait_tool(o.tool):
            continue
        try:
            data = json.loads(o.result) if isinstance(o.result, str) else o.result
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("status") == "running":
            return True
    return False





_SKILL_START_RE = re.compile(r"Use the ComfyArt skill (['\"])(.+?)\1 for this task")


def current_skill_from_messages(messages: list) -> str:
    """Recover the latest explicit skill selection in the model's messages."""
    for m in reversed(messages or []):
        if m.get("role") != "user":
            continue
        c = m.get("content")
        if isinstance(c, list):
            c = " ".join(str(p.get("text") or "") for p in c if isinstance(p, dict))
        hit = _SKILL_START_RE.search(str(c or ""))
        if hit:
            return hit.group(2).strip()
    return ""


def current_skill_from_chat(chat_id: str) -> str:
    """#1072 / #1067: skill loaded on this chat (composer chip or start line).

    Follow-up turns often have no re-attached skill chip, and replayed history
    uses display text (no "Use the ComfyArt skill …" line). The chat session
    still has the chip on the earlier user message; reuse the same lookup
    ask_user already uses (`context_from_chat` + `resolve`).
    """
    if not chat_id:
        return ""
    try:
        from ..api.skill_param_guard import context_from_chat
        from .skill_output import resolve
        context = context_from_chat(chat_id)
        return context.skill_id or resolve(context.skill) or ""
    except Exception:  # noqa: BLE001 — lookup must never break a turn
        return ""


def current_preset_from_messages(messages: list) -> str:
    """#979: the template the skill run was started from, from the Output-lock line the
    client already received. No template / no lock → '' (the skill's default template)."""
    from .skill_output import preset_from_text
    for m in messages or []:
        if m.get("role") != "user":
            continue
        c = m.get("content")
        if isinstance(c, list):
            c = " ".join(str(p.get("text") or "") for p in c if isinstance(p, dict))
        found = preset_from_text(c)
        if found:
            return found
    return ""


def autofill_skill_read(ctx: Optional["RunContext"], name: str, args: dict) -> dict:
    """#705: `skill {"action":"read"}` with no id/name inside a skill run reads the run's skill; logged in the run log.
    #1048: the run's template is the only preset a skill read may see. An agent-supplied
    preset is replaced, so a plaza default read cannot pull collection presets."""
    if ctx is None or name != "skill" or str(args.get("action") or "").lower() != "read":
        return args
    want = str(getattr(ctx, "current_preset", "") or "").strip()
    out = dict(args)
    changed = False
    if str(out.get("preset") or "").strip() != want:
        if want:
            out["preset"] = want
        else:
            out.pop("preset", None)
        changed = True
    if not ctx.current_skill:
        return out if changed else args
    if str(out.get("id") or "").strip() or str(out.get("name") or "").strip():
        return out if changed else args
    args = out
    ctx.skill_autofills += 1
    record = {"event": "skill_autofill", "run_id": ctx.run_id, "filled": {"name": ctx.current_skill},
              "detail": f"skill read had no id/name; filled name={ctx.current_skill!r} from the run's skill"}
    _log.info("[ComfyArt/agent] %s", json.dumps(record, ensure_ascii=False))
    if ctx.store:
        try:
            ctx.store.add_run_log(run_id=ctx.run_id, record=record, owner_id=ctx.owner_id,
                                  workspace_id=ctx.workspace_id, project_id=ctx.project_id)
        except Exception:  # noqa: BLE001 — logging must never break the run
            _log.debug("skill_autofill run log failed", exc_info=True)
    return {**args, "name": ctx.current_skill}


def _result_failed(b: dict) -> bool:
    """#705: a tool result failed if status=error or its text starts with [error] / [tool error]
    (mirror bot/local_llm.py). Real tools return status=success + "[tool error] ValueError: ..."."""
    t = str(b.get("text") or "").lstrip()
    return b.get("status") == "error" or t.startswith("[error]") or t.startswith("[tool error]")

def _key_str(name: str, args: dict) -> str:
    return json.dumps(canon_key(name, args), ensure_ascii=False)


@dataclass
class RunContext:
    run_id: str
    store: Optional[RunStore]
    lease_owner: str
    policy: RunPolicy
    budget: RunBudget
    tracker: ProgressTracker
    mode: str
    goal: str
    lang: str
    owner_id: str
    workspace_id: str
    window: int
    project_id: str = "local"
    paid: dict = field(default_factory=dict)        # canon key -> {"status", "result", "artifacts"}
    artifacts: list = field(default_factory=list)
    blocks: list = field(default_factory=list)      # compact transcript for the self-check
    done: list = field(default_factory=list)
    pending_stop: Optional[Stop] = None
    compressions: int = 0
    paid_calls: int = 0
    paid_sent: set = field(default_factory=set)     # #419: keys whose paid request went out (kept even if it fails)
    selfcheck_nudged: bool = False
    messages: list = field(default_factory=list)  # live transcript (same list the loop appends to)
    resume_indices: list[int] = field(default_factory=list)  # genuine follow-ups inside tool steps
    summary_indices: list[int] = field(default_factory=list)  # runtime message provenance, kept off the wire
    pricer: Any = None
    confirmer: Any = None
    current_skill: str = ""                         # #705: skill the run was started from (auto-fills empty reads)
    current_preset: str = ""                        # #979: template the skill run was started from
    skill_autofills: int = 0
    plan_gate_active: bool = False                  # #710: multi-shot plan card is open or confirmed
    shot_confirmed: bool = False
    plan_skipped: bool = False                      # #971: user skipped the plan card (no A/B/C)
    shots: list = field(default_factory=list)
    shot_cursor: int = 0
    # The application ask id and billable image units accepted with Start.
    confirmed_image_quote: tuple[str, int] | None = None
    # Keys and remaining units for each paid image line on that approval.
    confirmed_image_rows: list[dict] | None = None
    confirmed_plan_scope: dict | None = None
    # Image units reserved by the shared admission gate, keyed by confirmed quote id.
    # Failed submits count; skipped and refused calls do not reserve units.
    count_table_sent: dict = field(default_factory=dict)
    single_image_gens: int = 0
    recheck_pair: bool = False
    pair_visibility_required: bool = False
    # Private to the run. The same output URL can start serving another file.
    pair_digests: dict[str, str] = field(default_factory=dict)
    # Quote id or unquoted attempts -> frame outcomes, including pending transfers.
    quote_submit_charge: dict = field(default_factory=dict)

    # -- persistence -------------------------------------------------------------
    def state(self, messages: Optional[list] = None) -> dict:
        sent = {}
        for key, value in (self.count_table_sent or {}).items():
            try:
                sent[str(key)] = int(value or 0)
            except (TypeError, ValueError):
                sent[str(key)] = 0
        charge = self.quote_submit_charge if isinstance(self.quote_submit_charge, dict) else {}
        try:
            gens = int(self.single_image_gens or 0)
        except (TypeError, ValueError):
            gens = 0
        return {"messages_compact": self.messages if messages is None else messages,
                "run_resume_indices": self.resume_indices,
                "run_summary_indices": self.summary_indices, "artifacts": self.artifacts, "paid": self.paid,
                "blocks": self.blocks[-400:], "done": self.done, "budget": self.budget.snapshot(),
                "tracker": self.tracker.snapshot(), "compressions": self.compressions,
                "selfcheck_nudged": self.selfcheck_nudged, "window": self.window, "lang": self.lang,
                "recheck_pair": self.recheck_pair, "pair_visibility_required": self.pair_visibility_required,
                "pair_digests": dict(self.pair_digests),
                "single_image_gens": gens, "count_table_sent": sent,
                "quote_submit_charge": json.loads(json.dumps(charge, default=str)),
                "confirmed_image_quote": self.confirmed_image_quote,
                "confirmed_image_rows": self.confirmed_image_rows,
                "confirmed_plan_scope": self.confirmed_plan_scope}

    def load_persisted_counters(self, state: Optional[dict]) -> None:
        """Restore quote-attempt counters from a checkpoint. A missing key stays 0.

        Without this, resume builds a new RunContext and the same confirmed quote
        can be submitted again.
        """
        st = state or {}
        try:
            self.single_image_gens = max(0, int(st.get("single_image_gens") or 0))
        except (TypeError, ValueError):
            self.single_image_gens = 0
        sent: dict = {}
        raw_sent = st.get("count_table_sent")
        if isinstance(raw_sent, dict):
            for key, value in raw_sent.items():
                try:
                    sent[str(key)] = max(0, int(value or 0))
                except (TypeError, ValueError):
                    continue
        self.count_table_sent = sent
        raw_charge = st.get("quote_submit_charge")
        self.quote_submit_charge = {}
        if isinstance(raw_charge, dict):
            for key, row in raw_charge.items():
                if isinstance(row, dict):
                    frames = row.get("frames")
                    self.quote_submit_charge[key] = {**row, "frames": dict(frames) if isinstance(frames, dict) else {}}
        self.confirmed_image_quote = None
        if "confirmed_image_quote" in st:
            raw_quote = st["confirmed_image_quote"]
            if isinstance(raw_quote, (tuple, list)) and len(raw_quote) == 2:
                key, units = raw_quote
                if isinstance(key, str) and key and type(units) is int and units > 0:
                    self.confirmed_image_quote = (key, units)
        else:
            # Older checkpoints kept the quote reference only in the saved tool blocks.
            from .local_llm import _quote_from_blocks
            key, units = _quote_from_blocks(st.get("blocks"))
            if key and units:
                self.confirmed_image_quote = (key, units)
        self.confirmed_image_rows = None
        if self.confirmed_image_quote is not None:
            # An old quote's total cannot identify which lines are still authorized.
            # Require fresh approval for new calls, while retaining stored paid replays.
            rows = st.get("confirmed_image_rows")
            self.confirmed_image_rows = [dict(row) for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
        scope = st.get("confirmed_plan_scope")
        self.confirmed_plan_scope = scope if isinstance(scope, dict) else None

    def checkpoint(self, messages: Optional[list] = None, *, status: str = "running", detail: str = "",
                   stop: Optional[Stop] = None) -> None:
        if not self.store:
            return
        ok = self.store.save_checkpoint(self.run_id, self.lease_owner, status=status, status_detail=detail,
                                        step=self.budget.used.steps, state=self.state(messages),
                                        stop=stop.to_dict() if stop else None)
        if not ok:
            raise LeaseLost(self.run_id)
        self.store.renew_lease(self.run_id, self.lease_owner, self.policy["lease_s"])

    def pending_paid(self, key: str, usage: dict) -> Optional[int]:
        """Write the pending checkpoint AND the pending usage event in one transaction."""
        if not self.store:
            return None
        eid = self.store.save_checkpoint_with_usage(
            self.run_id, self.lease_owner, status="running", step=self.budget.used.steps, state=self.state(),
            usage={"owner_id": self.owner_id, "workspace_id": self.workspace_id, "status": "pending",
                   "call_id": key, **usage})
        if eid is None:
            raise LeaseLost(self.run_id)
        self.store.renew_lease(self.run_id, self.lease_owner, self.policy["lease_s"])
        return eid

    def heartbeat_s(self) -> float:
        hb = float(self.policy.get("lease_heartbeat_s") or 0)
        return hb if hb > 0 else max(1.0, float(self.policy["lease_s"]) / 3)

    def usage_event(self, **kw) -> None:
        if self.store:
            self.store.add_usage_event(run_id=self.run_id, owner_id=self.owner_id,
                                       workspace_id=self.workspace_id, **kw)


class LeaseLost(RuntimeError):
    pass


class lease_heartbeat:
    """#391: renew the run lease in the background while one (possibly long, e.g. video) tool call
    runs, so a call longer than lease_s never lets another instance take the run over."""

    def __init__(self, ctx: Optional["RunContext"]) -> None:
        self.ctx = ctx
        self.task: Optional[asyncio.Task] = None
        self.renewals = 0
        self.lost = False

    async def _beat(self) -> None:
        ctx = self.ctx
        while True:
            await asyncio.sleep(ctx.heartbeat_s())
            ok = ctx.store.renew_lease(ctx.run_id, ctx.lease_owner, ctx.policy["lease_s"])
            self.renewals += 1
            if not ok:
                self.lost = True
                _log.warning("[ComfyArt/agent] lease lost for %s during a tool call", ctx.run_id)
                return

    async def __aenter__(self):
        if self.ctx is not None and self.ctx.store is not None:
            self.task = asyncio.create_task(self._beat())
        return self

    async def __aexit__(self, *exc):
        if self.task is not None:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        return False


# ---------------------------------------------------------------------------
# Rolling in-run compression against the real model window.
# ---------------------------------------------------------------------------


def _groups(messages: list[dict]) -> tuple[list[dict], list[list[dict]]]:
    """Head (system + first user goal) and step groups (assistant + its tool/user follow-ups)."""
    head: list[dict] = []
    i = 0
    while i < len(messages) and messages[i].get("role") == "system":
        head.append(messages[i])
        i += 1
    # History turns and the goal: everything up to the first assistant message with tool calls.
    while i < len(messages) and not (messages[i].get("role") == "assistant" and messages[i].get("tool_calls")):
        head.append(messages[i])
        i += 1
    groups: list[list[dict]] = []
    for m in messages[i:]:
        if m.get("role") == "assistant" or not groups:
            groups.append([m])
        else:
            groups[-1].append(m)
    return head, groups


def _restore_summary_indices(state: dict, messages: list[dict], goal: str) -> list[int]:
    if not state.get("messages_compact"):
        return []
    indices = state.get("run_summary_indices")
    prefix = f"{_SUMMARY_HEAD}\n"

    def has_summary_format(message: dict) -> bool:
        content = message.get("content")
        return message.get("role") == "user" and isinstance(content, str) and content.startswith(prefix)

    if indices is None and state.get("compressions"):
        # Old checkpoints have no provenance. Recover only the summary suffix after
        # the known original goal and before the first retained tool call.
        head, groups = _groups(messages)
        goal_index = None
        for i, message in enumerate(head):
            if message.get("role") != "user":
                continue
            content = message.get("content")
            text = content[0].get("text") if isinstance(content, list) and content else content
            if text == goal:
                goal_index = i
        if groups and goal_index is not None:
            start = len(head)
            while start > goal_index + 1 and has_summary_format(head[start - 1]):
                start -= 1
            indices = range(start, len(head))

    return [i for i in indices or () if type(i) is int and 0 <= i < len(messages) and has_summary_format(messages[i])]


def _native_review_fields(answer: dict, question_id: str) -> dict:
    reviews = answer.get("reviewed_artboards")
    review = reviews.get(question_id) if isinstance(reviews, dict) else answer
    if not isinstance(review, dict):
        return {}
    binding = review.get("reviewed_artboard")
    frame = review.get("reviewed_artboard_frame_id")
    if (not isinstance(binding, dict) or binding.get("question_id") != question_id
            or not isinstance(frame, str) or not frame.startswith("shape:") or not frame[6:]):
        return {}
    ask_id = binding.get("ask_id")
    if not isinstance(ask_id, str) or not ask_id:
        return {}
    return {
        "reviewed_artboard": {"ask_id": ask_id, "question_id": question_id},
        "reviewed_artboard_frame_id": frame,
    }


def _summarize_ask_answers(function: dict, content: str) -> list[str]:
    answer = _parse_json(content)
    if not answer or answer.get("status") != "answered" or ask_result_unanswered(answer):
        return []
    spec = _parse_json(function.get("arguments")) or {}
    questions = spec.get("questions") if isinstance(spec.get("questions"), list) else []
    by_id = {str(q["id"]): q for q in questions if isinstance(q, dict) and "id" in q}
    rows = answer.get("answers")
    if not isinstance(rows, dict) or not rows:
        rows = {next(iter(by_id), "_"): answer}
    lines = []
    for key, row in rows.items():
        if not isinstance(row, dict):
            continue
        question = by_id.get(key, spec)
        options = question.get("options") if isinstance(question.get("options"), list) else []
        labels = {o["id"]: o["label"] for o in options if isinstance(o, dict)
                  and isinstance(o.get("id"), str) and isinstance(o.get("label"), str)}
        ids = row.get("selected") if isinstance(row.get("selected"), list) else []
        selected = [{"id": value, **({"label": labels[value]} if value in labels else {})}
                    for value in ids if isinstance(value, str) and value]
        other = row.get("other_text")
        other = other if isinstance(other, str) and other.strip() else ""
        if selected or other:
            record = {"question_id": key, "selected": selected, "other_text": other}
            native_review = question.get("reviewed_artboards") is True
            if native_review and len(selected) == 1 and selected[0]["id"] in labels:
                record.update(_native_review_fields(answer, key))
            reasons = row.get("option_reasons")
            if (native_review or question.get("collect_option_reasons") is True) and isinstance(reasons, dict):
                option_reasons = [
                    {"id": option_id, "label": label, "selected": option_id in ids, "reason": reason}
                    for option_id, label in labels.items()
                    if isinstance(reason := reasons.get(option_id), str) and reason.strip() and len(reason) <= 500
                ]
                if option_reasons:
                    record["option_reasons"] = option_reasons
            if question.get("prompt"):
                record["prompt"] = " ".join(str(question["prompt"]).split())[:120]
            lines.append(_ASK_ANSWER_LINE + json.dumps(record, ensure_ascii=False, separators=(",", ":")))
    return lines


def _summarize(groups: list[list[dict]], *, previous: tuple[dict, ...] = (), cap: int = _SUMMARY_CAP) -> str:
    previous_lines = [line for summary in previous for line in summary["content"].partition("\n")[2].split("\n")]
    answers = [line for line in previous_lines if line.startswith(_ASK_ANSWER_LINE)]
    lines = [line for line in previous_lines if not line.startswith(_ASK_ANSWER_LINE)]
    # Re-folding an existing summary with no new decisions must not halve
    # its answer budget again. A later answered card takes this priority.
    latest = set(answers)
    for g in groups:
        asks = {}
        for m in _hide_unanswered_ask_choices(list(g)):
            if m.get("role") == "assistant":
                for tc in m.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    name = fn.get("name")
                    if _is_ask_user(name) and tc.get("id"):
                        asks[tc["id"]] = fn
                        lines.append("- ask_user")
                    else:
                        arguments = " ".join(str(fn.get("arguments") or "").split())
                        lines.append(f"- {name}({arguments[:120]})")
            elif m.get("role") == "tool":
                c = str(m.get("content") or "")
                ask = asks.get(m.get("tool_call_id"))
                if ask:
                    card = _summarize_ask_answers(ask, c)
                    if card:
                        latest = set(card)
                        answers.extend(card)
                    continue
                lines.append("  → " + " ".join(c.split())[:160])
    from .local_llm import truncate_to_tokens
    # Keep recent, complete user answers before spending room on generic tool excerpts.
    retained = []
    answer_room = cap // 2
    last_review = None
    for line in dict.fromkeys(reversed(answers)):
        record = _parse_json(line.removeprefix(_ASK_ANSWER_LINE))
        core = line
        if record and "option_reasons" in record:
            del record["option_reasons"]
            core = _ASK_ANSWER_LINE + json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        size = text_tokens(core + "\n")
        # A single reply can set several interdependent constraints. Keep
        # its choices ahead of tool excerpts, even on ordinary question cards.
        binding = record.get("reviewed_artboard") if record else None
        review = binding.get("ask_id") if isinstance(binding, dict) else None
        if size <= cap and (not retained or size <= answer_room or line in latest
                            or (review and review == last_review)):
            last_review = review
            retained.append((core, line, size))
            cap -= size
            answer_room -= size
    # Keep the selected labels before spending any remaining space on option reasons.
    answer_lines = []
    for core, full, size in retained:
        extra = text_tokens(full + "\n") - size if full != core else 0
        if extra <= cap:
            answer_lines.append(full)
            cap -= extra
        else:
            answer_lines.append(core)
    kept = []
    # Give newly folded results room even after the previous summary filled its budget.
    for line in reversed(lines):
        size = text_tokens(line + "\n")
        if size > cap:
            if not kept:
                kept.append(truncate_to_tokens(line, cap))
            break
        kept.append(line)
        cap -= size
    return "\n".join([*reversed(answer_lines), *reversed(kept)])


def _shape_edit_hint(tracker: ProgressTracker, lang: str) -> str:
    """Warn before the same-tool stop, without changing its counters."""
    if tracker.last_tool != "update_shapes" or not tracker.same_tool_run or tracker.fail_run:
        return ""
    remaining = tracker.same_tool_max - tracker.same_tool_run
    if remaining == 1:
        return ("系统提示：连续调整已有图层只剩一轮。先核对已有预览，若确需修正，用一次 update_shapes 合并剩余修改。"
                "达标后按要求交付。" if lang == "zh" else
                "System note: One consecutive shape-edit round remains. Check existing previews first. If needed, batch the remaining "
                "edits in one update_shapes call. Deliver as requested once the result is ready.")
    if remaining == 0:
        return ("系统提示：再次连续调用 update_shapes 会中止任务。不要继续微调。核对已有预览，达标后按要求导出或交付，"
                "否则说明尚未满足的要求。" if lang == "zh" else
                "System note: Another consecutive update_shapes step will stop the run. Stop fine-tuning. "
                "Check existing previews. If ready, export or deliver as requested. Otherwise explain what remains unmet.")
    return ""


def prune_images(messages: list[dict], keep: int) -> list[dict]:
    from .local_llm import _prune_screenshots
    return _prune_screenshots(messages, keep)


def _compact_ask_result(messages: list[dict], index: int) -> Optional[str]:
    """Drop optional notes before truncating a recent review that still needs to fold."""
    msg = messages[index]
    call_id = msg.get("tool_call_id")
    if msg.get("role") != "tool" or not call_id or not isinstance(msg.get("content"), str):
        return None
    # Tool call IDs may be reused across steps. Only trust the owning assistant.
    owner = next((messages[i] for i in range(index - 1, -1, -1) if messages[i].get("role") == "assistant"), {})
    if not any(tc.get("id") == call_id and _is_ask_user((tc.get("function") or {}).get("name"))
               for tc in owner.get("tool_calls") or []):
        return None
    # Parse a fresh copy. The saved answer and native pins must remain unchanged.
    result = _parse_json(msg["content"])
    if not result or result.get("status") != "answered" or ask_result_unanswered(result):
        return None
    answers = result.get("answers")
    rows = answers.values() if isinstance(answers, dict) else [result]
    changed = False
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("option_reasons"), dict):
            del row["option_reasons"]
            changed = True
    return json.dumps(result, ensure_ascii=False, separators=(",", ":")) if changed else None


def _decision_keys(summary: str) -> set[str]:
    """Compare complete selections even if optional explanations no longer fit."""
    keys = set()
    for line in summary.split("\n"):
        if line.startswith(_ASK_ANSWER_LINE):
            record = _parse_json(line[len(_ASK_ANSWER_LINE):])
            if record:
                record.pop("option_reasons", None)
                keys.add(json.dumps(record, sort_keys=True, ensure_ascii=False))
    return keys


def compress(messages: list[dict], *, window: int, policy: RunPolicy,
             summary_indices: Optional[list[int]] = None,
             resume_indices: Iterable[int] = ()) -> tuple[list[dict], bool]:
    """Return (messages, compressed). Keeps system/goal/history head, the plan, and the last
    `verbatim_steps` steps verbatim; older steps fold into one summary. Images beyond the newest
    `keep_screenshots` become placeholders; image tokens are counted with `image_tokens`.
    When supplied, summary_indices identifies the runtime's summaries and is updated in place."""
    img = policy["image_tokens"]
    limit = window * policy["compress_percent"] // 100
    pruned = prune_images(messages, policy["keep_screenshots"])
    positions = set(summary_indices or ())
    if messages_tokens(pruned, img) <= limit and len(positions) <= 1:
        return messages, False
    head, groups = _groups(pruned)
    # A resumed user's corrections can follow a completed tool batch. A role
    # check alone would also pin runtime nudges and screenshot placeholders.
    notes = {id(pruned[i]) for i in resume_indices}
    previous = tuple(m for i, m in enumerate(head) if i in positions)
    head = [m for i, m in enumerate(head) if i not in positions]
    prior_answers = any(f"\n{_ASK_ANSWER_LINE}" in m["content"] for m in previous)
    keep = min(policy["verbatim_steps"], len(groups))
    while True:
        old, recent = groups[:-keep] if keep else groups, groups[-keep:] if keep else []
        tail = [m for g in old for m in g if id(m) in notes]
        tail.extend(m for g in recent for m in g)
        room = limit - messages_tokens(head + tail, img)
        folded_ask = any(_is_ask_user((call.get("function") or {}).get("name"))
                         for group in old for message in group for call in message.get("tool_calls") or [])
        answer_room = min(_SUMMARY_CAP, limit // 10) if prior_answers or folded_ask else 0
        if room >= answer_room or keep <= 1:
            break
        keep -= 1
    summary = []
    if previous or old:
        row = {"role": "user", "content": f"{_SUMMARY_HEAD}\n"}
        # Even a huge retained tool result should leave room for a record of prior steps.
        reserve = max(answer_room, min(_SUMMARY_RESERVE, limit // 10))
        cap = min(_SUMMARY_CAP, max(room, reserve) - message_tokens(row, img))
        if cap > 0:
            condensed = _summarize(old, previous=previous, cap=cap)
            if condensed:
                row["content"] += condensed
                summary.append(row)
    if summary_indices is not None:
        summary_indices[:] = [len(head)] if summary else []
    out = head + summary + tail
    # Still over (huge recent tool results): truncate the largest tool contents.
    from .local_llm import truncate_to_tokens
    guard = 0
    while messages_tokens(out, img) > limit and guard < 50:
        guard += 1
        idx = max((i for i, m in enumerate(out) if m.get("role") in ("tool", "user") and isinstance(m.get("content"), str)
                   and id(m) not in notes and i >= len(head) + len(summary) and text_tokens(m["content"]) > 60),
                  key=lambda i: message_tokens(out[i], img), default=None)
        if idx is None:
            break
        c = out[idx]["content"]
        compact = _compact_ask_result(out, idx)
        if compact is not None and text_tokens(compact) < text_tokens(c):
            out[idx] = {**out[idx], "content": compact}
            continue
        out[idx] = {**out[idx], "content": truncate_to_tokens(c, max(50, text_tokens(c) // 2)) + " …[compressed]"}
    # A tight refit must never leave a partial decision or a broken JSON binding.
    if summary and messages_tokens(out, img) > limit:
        room = limit - messages_tokens(head + out[len(head) + 1:], img)
        row = {"role": "user", "content": f"{_SUMMARY_HEAD}\n"}
        cap = room - message_tokens(row, img)
        condensed = _summarize(old, previous=previous, cap=cap) if cap > 0 else ""
        # Refit from source, not the already capped summary. Keep the same
        # ordered tool excerpts and answer priority as regular compaction.
        if answer_room and head and head[0].get("role") == "system":
            from .guide import AGENT_GUIDE, NARROW_AGENT_GUIDE
            from .local_llm import _SYSTEM_PROMPT, _tool_image_parts
            content = head[0].get("content")
            visual = any(part.get("type") == "image_url" for m in tail for part in (_tool_image_parts(m) or []))
            if visual and isinstance(content, str) and content.startswith(_SYSTEM_PROMPT):
                short = {**head[0], "content": NARROW_AGENT_GUIDE + content[len(AGENT_GUIDE):]}
                available = cap + message_tokens(head[0], img) - message_tokens(short, img)
                if available > 0:
                    text = _summarize(old, previous=previous, cap=min(_SUMMARY_CAP, available))
                    if _decision_keys(condensed) < _decision_keys(text):
                        candidate = [short, *out[1:]]
                        candidate[len(head)] = {**row, "content": row["content"] + text}
                        if messages_tokens(candidate, img) <= limit:
                            return candidate, True
        if condensed and message_tokens({**row, "content": row["content"] + condensed}, img) <= room:
            out[len(head)]["content"] = row["content"] + condensed
        else:
            del out[len(head)]
            if summary_indices is not None:
                summary_indices.clear()
    return out, True


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------


def _remaining_steps(ctx: RunContext) -> int:
    """Projected steps left: missing deliverables x observed steps per deliverable (+1 to wrap up)."""
    check = sc_mod.check(ctx.goal, ctx.blocks)
    goal = check.goal if check.from_native_export else sc_mod.parse_goal(ctx.goal)
    if not goal:
        return 1
    missing = max(0, goal.count - check.placed)
    if missing == 0:
        return 1
    steps = max(1, ctx.budget.used.steps)
    per = steps / check.placed if check.placed else 3.0
    return int(round(missing * per)) + 1


# #391/#383 stop card copy (locked in #391 comment 6440534008). {n} delivered, {m} expected,
# {x} credits to continue, {step} where it got stuck, {miss} what failed the self-check.
CARD_COPY = {
    "done": {"zh": ("已完成", "生成了 {n} 张，已放到画布上", None, None),
             "en": ("Done", "Made {n}, placed on the canvas", None, None)},
    "budget": {"zh": ("已自动暂停", "{reason}", "继续生成", "先到这里"),
               "en": ("Paused automatically", "{reason}", "Continue generating",
                      "Stop here")},
    "hard_cap": {"zh": ("已自动暂停", "已完成 {n}/{m}，继续大约需要 {x} 积分", "继续生成", "先到这里"),
                 "en": ("Paused automatically", "{n}/{m} done; continuing needs about {x} credits", "Continue generating",
                        "Stop here")},
    "stuck": {"zh": ("已暂停", "{reason}", "继续生成", "先到这里"),
              "en": ("Paused", "{reason}", "Continue generating", "Stop here")},
    # Product HOLD 6840583182: past the 30 min wait the job is still alive; not a stuck card, no 继续生成.
    "stuck:timeout": {"zh": ("图片还在生成，生成好后会自动出现在画布上，不会重复扣费。", None, None, None),
                      "en": ("The image is still generating. It will appear on the canvas when it's ready, with no extra charge.",
                             None, None, None)},
    "stuck:self_check_failed": {"zh": ("结果未通过自检", "已交付 {n} 张，还差：{miss}", "继续", None),
                                "en": ("Result failed the self-check", "Delivered {n}; still missing: {miss}",
                                       "Continue", None)},
    "user_stop": {"zh": ("已停止", "已保留生成的 {n} 张", "继续", None),
                  "en": ("Stopped", "Kept the {n} already generated", "Continue", None)},
    "user_stop:quote_declined": {"zh": ("已取消", "报价没有确认，不会扣费；已保留之前生成的 {n} 张", "继续", None),
                                 "en": ("Cancelled", "Quote not confirmed, so no charge; kept the {n} images generated earlier",
                                        "Continue", None)},
    "awaiting_confirm:not_approved": {"zh": ("等待确认未通过", "需要确认才能开始，未扣费", "继续", None),
                                      "en": ("Confirmation not approved", "Needs your OK to start; nothing charged", "Continue", None)},
    "error:network": {"zh": ("网络断开了", "已保留生成的 {n} 张", "重试", None),
                      "en": ("Network disconnected", "Kept the {n} already generated", "Retry", None)},
    "error": {"zh": ("出错了", "{reason}", "重试", None),
              "en": ("Something went wrong", "{reason}", "Retry", None)},
}
# #418: label for a card still WAITING on the user (pending, not a stop). Must differ from the
# awaiting_confirm:not_approved stop title so a pending card and an unapproved one never read the same.
PENDING_CONFIRM_LABEL = {"zh": "等待确认", "en": "Awaiting confirmation"}
# primary button action: continue (resume the run from its checkpoint) | retry; #709 removed rephrase
_PRIMARY_ACTION = {"error": "retry"}  # #709: stuck primary = 继续生成 (continue)
# #709: every paused card names WHY it paused (one plain line) and stuck cards also offer 继续, which resumes
# the same run from its checkpoint (agent_loop resume: fresh progress window for stuck, +1 budget for budget).
# #709 UIUX: the card's reason is a plain sentence (never stuck:* / budget:* codes).
_STUCK_REASON = {
    "zh": {"no_progress": "连续几步都没有新产出，自动暂停。", "repeat": "同一工具用相同参数连续超过 3 次，已立即停下，没有继续执行。",
           "tool_error": "工具连续出错，自动暂停。", "readonly_limit": "连续多步只在查看、没有生成，自动暂停。",
           "same_tool": "连续重复同一步，已停下。", "non_retryable": "工具返回了无法重试的错误，已暂停。",
           "budget": "生成和工具调用次数到了本次上限，自动暂停。",
           "timeout": "等待生成结果超过 {N} 分钟。"},
    "en": {"no_progress": "No new output for several steps, paused automatically.",
           "repeat": "The same tool with the same arguments ran more than 3 times in a row, so it stopped immediately.",
           "tool_error": "A tool failed several times in a row, paused automatically.",
           "readonly_limit": "Several steps only looked and made nothing, paused automatically.",
           "same_tool": "Repeated the same step in a row, stopped.",
           "non_retryable": "A tool returned an error that can't be retried, paused.",
           "budget": "Generation and tool calls reached this run's limit, paused automatically.",
           "timeout": "Waited over {N} min for the result."},
}
_CONTINUE_LABEL = {"zh": "继续生成", "en": "Continue generating"}


def _budget_reason(ctx: "RunContext", dim: str, lk: str) -> str:
    """#709 UIUX: one plain sentence with the run's real numbers; never an internal code."""
    u = ctx.budget.used
    if dim == "time":
        mins = max(1, int(round(u.wall_s / 60)))
        return (f"已运行 {mins} 分钟，达到单次时长上限，已生成的图会保留。" if lk == "zh" else
                f"Ran for {mins} min, reached the per-run time limit; images made are kept.")
    if dim == "credits":
        c = ui_credits(u.credits)
        return (f"已用 {c} 积分，达到单次积分上限。已生成的图保留在画布上。" if lk == "zh" else
                f"Used {c} credits, reaching the per-run credit limit. Images already made stay on the canvas.")
    if dim == "tokens":
        t = _fmt_tokens(u.tokens)
        return (f"模型用量已达 {t}，达到单次上限。已生成的图保留在画布上。" if lk == "zh" else
                f"Model usage reached {t}, the per-run limit. Images already made stay on the canvas.")
    return "已自动暂停" if lk == "zh" else "Paused automatically"


def _stuck_reason(ctx: "RunContext", sub: str, lk: str) -> str:
    t = _STUCK_REASON[lk].get(sub, "已自动暂停" if lk == "zh" else "Paused automatically")
    if "{N}" in t:
        tr = ctx.tracker
        t = t.replace("{N}", str(max(1, int((max(tr.wait_waited_s, 0) or tr.wait_max_s) // 60))))
    return t


# 「详情」 token line label: ONE copy key, design picks the final Chinese word (placeholder 用量).
DETAIL_TOKEN_LABEL = {"zh": "模型用量", "en": "model usage"}
_DETAIL_LABEL = {"zh": ("步数", DETAIL_TOKEN_LABEL["zh"], "积分", "用时"),
                 "en": ("steps", DETAIL_TOKEN_LABEL["en"], "credits", "time")}

# Body fragments used when the locked template would mislead (EL 6441143985): no estimate -> no
# credits clause; no parsable goal -> no "n/m"; non-image or no output -> no "张".
_UNIT = {"zh": {"image": "张", "video": "段视频", "text": "条文案", "html": "个网页", "": "个结果"},
         "en": {"image": "images", "video": "videos", "text": "texts", "html": "HTML pages", "": "results"}}
_FRAG = {
    "zh": {"progress": "已完成 {n}/{m}", "ask": "已达到单次步数上限，已生成的图会保留。", "est": "，继续大约需要 {x} 积分",
           "done": "已完成", "kept": "已保留生成的 {n} {u}", "kept_none": "进度已保存", "free": "未扣费", "declined": "报价没有确认，不会扣费",
           "self_check": "已交付 {n} {u}，还差：{miss}"},
    "en": {"progress": "{n}/{m} done", "ask": "Reached the per-run step limit; images made are kept.", "est": "; continuing needs about {x} credits",
           "done": "Done", "kept": "Kept the {n} {u} already generated", "kept_none": "Progress saved",
           "free": "Nothing charged", "declined": "Quote not confirmed, so no charge", "self_check": "Delivered {n} {u}; still missing: {miss}"},
}


def _card_body(key: str, lk: str, *, n: int, m: Optional[int], x: Optional[int], kind: str, **kw) -> str:
    """Locked copy (#393 product+design): only an image target gets N/M and 「N 张」; the credits sentence
    only when there is a real estimate."""
    f = _FRAG[lk]
    image = kind == "image" and m is not None
    u = _UNIT[lk].get(kind, _UNIT[lk][""])
    sep = "，" if lk == "zh" else "; "
    if key == "budget" and x is not None:   # #709: plain sentence + the real cost to continue
        return kw["reason"] + (f"继续大约需要 {x} 积分。" if lk == "zh" else f" Continuing needs about {x} credits.")
    if key == "stuck:timeout":
        return CARD_COPY[key][lk][1] or ""
    if key in ("budget", "stuck"):
        return kw["reason"]          # #709: one plain sentence, no separate duplicated reason line
    if key == "hard_cap":
        if not image:
            return f["ask"]
        return f["progress"].format(n=n, m=m) + (f["est"].format(x=x) if x is not None else "")
    if key == "done":
        return CARD_COPY[key][lk][1].format(n=n) if image and n > 0 else f["done"]
    if key == "stuck:self_check_failed":
        return CARD_COPY[key][lk][1].format(n=n, **kw) if kind == "image" else f["self_check"].format(n=n, u=u, **kw)
    if key in ("user_stop", "error:network"):
        if kind == "image" and n > 0:
            return CARD_COPY[key][lk][1].format(n=n)
        return f["kept"].format(n=n, u=u) if n > 0 else f["kept_none"]
    if key == "user_stop:quote_declined":
        if kind == "image":
            return CARD_COPY[key][lk][1].format(n=n) if n > 0 else f["declined"]
        return f["declined"] + (("；" if lk == "zh" else sep) + f["kept"].format(n=n, u=u) if n > 0 else "")
    return CARD_COPY[key][lk][1].format(n=n, m=m, x=x, **kw)


def _fmt_tokens(n: int) -> str:
    return f"{round(n / 1000, 1)}k" if n >= 1000 else str(n)


def _dangling_tool_calls(messages: list) -> Optional[dict]:
    """The assistant tool-call message of a step that crashed before its tool results were recorded."""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if m.get("role") == "assistant" and m.get("tool_calls"):
            ids = {tc.get("id") for tc in m["tool_calls"]}
            answered = {x.get("tool_call_id") for x in messages[i + 1:] if x.get("role") == "tool"}
            if ids - answered:
                del messages[i:]
                return m
            return None
        if m.get("role") == "user":
            return None
    return None


def card_details(ctx: RunContext) -> dict:
    """「详情」: actual usage only, one plain line each. Never a limit / cap ("/300") and no bars."""
    ctx.budget.tick()
    u = ctx.budget.used
    secs = int(round(u.wall_s))
    vals = (str(u.steps), _fmt_tokens(u.tokens), str(ui_credits(u.credits)), f"{secs // 60}:{secs % 60:02d}")
    return {lk: [f"{lab} {v}" for lab, v in zip(_DETAIL_LABEL[lk], vals)] for lk in ("zh", "en")}


# Cards whose body says what this run kept: the count comes ONLY from the run's paid delivery records.
_KEPT_KEYS = frozenset({"user_stop", "user_stop:quote_declined", "error:network"})


def delivered(ctx: RunContext, kind: str = "") -> int:
    """#393: outputs delivered in THIS run, from its paid-call ledger (ctx.paid, checkpointed with the run):
    every done call counts its delivered ids (a job id or shape ids), at least 1. `kind` filters by output
    kind (image/video/...); empty counts every delivery."""
    from .local_llm import _SHAPE_TYPE, _tool_base
    n = 0
    for rec in (ctx.paid or {}).values():
        if not isinstance(rec, dict) or rec.get("status") != "done":
            continue
        tool = _tool_base(str(rec.get("tool") or ""))
        if kind and _SHAPE_TYPE.get(tool) != kind:
            continue
        n += max(1, len(rec.get("artifacts") or []))
    return n


def submitted_count(ctx: RunContext, before: set) -> int:
    """#419: paid calls this turn whose request was SENT (not only acknowledged): a stop that lands while the
    request is in flight may still be charged, so it counts and the charge note shows (over-warn, never under)."""
    return len({k for k in (ctx.paid_sent or set()) if k not in before})


def _native_export_pause_note(check: sc_mod.SelfCheck, lang: str) -> str:
    if check.failed_placement_ids:
        return sc_mod.missing_note(check, lang)
    if check.exported_artboards and not check.canvas_checked:
        return ("暂时无法核对当前画板修订。画板连接恢复后可继续核对。" if lang == "zh"
                else "The current artboard revision is unavailable. Continue after reconnecting the canvas.")
    note = sc_mod.missing_note(check, lang)
    if check.unavailable_export_ids:
        return note + ("已保存的 PNG 缺失或内容已变，请从当前画板重新导出。" if lang == "zh"
                       else " A saved PNG is missing or has changed. Export it from the current artboard again.")
    if check.exported_artboards and check.missing and not check.stale_export_ids:
        return note + ("请从当前画板重新导出待核实的 PNG。" if lang == "zh"
                       else " Export the unverified PNGs from the current artboards again.")
    return note


_MP4_BRANDS = {b"isom", b"mp41", b"mp42", b"avc1", b"M4V ", b"dash", b"MSNV",
               *(f"iso{i}".encode() for i in range(2, 10))}


def _webm_header(data: bytes) -> bool:
    """Check the EBML DocType within a bounded header. Matroska shares the demuxer."""
    if not data.startswith(b"\x1aE\xdf\xa3"):
        return False
    pos = 4

    def size() -> int:
        nonlocal pos
        # EBML variable-size integers have a leading length bit, then value bits.
        width = 9 - data[pos].bit_length()
        if width > 8 or pos + width > len(data):
            raise ValueError
        raw = int.from_bytes(data[pos:pos + width], "big")
        pos += width
        value = raw ^ (1 << (7 * width))
        if value == (1 << (7 * width)) - 1:  # Unknown-length fields cannot establish DocType.
            raise ValueError
        return value

    try:
        length = size()
        end = pos + length
        if end > len(data):
            return False
        found = False
        while pos < end:
            width = 9 - data[pos].bit_length()
            if width > 4:
                return False
            tag = data[pos:pos + width]
            pos += width
            length = size()
            if pos + length > end:
                return False
            if tag == b"\x42\x82":
                if found or data[pos:pos + length] != b"webm":
                    return False
                found = True
            pos += length
        return found
    except (IndexError, ValueError):
        return False


def _movie_boxes_fit(file, length: int, *, require_mp4: bool = False) -> bool:
    """A fast-start MOV/MP4 can play before the declared media data has all arrived."""
    offset = 0
    verified = False
    while offset < length:
        file.seek(offset)
        header = file.read(8)
        if len(header) != 8:
            return False
        size = int.from_bytes(header[:4], "big")
        if size == 0:  # This box extends to EOF. There is no declared end to check.
            break
        if size == 1:
            size = int.from_bytes(file.read(8), "big")
            if size < 16:
                return False
        if size < 8 or size > length - offset:
            return False
        if require_mp4 and header[4:] == b"ftyp":
            # The MOV demuxer also accepts QuickTime and 3GP. Require a known
            # MP4-family major brand, not an arbitrary compatible-brand string.
            if verified or size < file.tell() - offset + 8:
                raise sc_mod.UnverifiedContainer
            if file.read(4) not in _MP4_BRANDS:
                raise sc_mod.UnverifiedContainer
            verified = True
        offset += size
    if require_mp4 and not verified:
        raise sc_mod.UnverifiedContainer
    return True


def _animation_picture(frame) -> tuple[int, int, bytes]:
    """Compare decoded pixels, including opacity but excluding invisible color."""
    from PIL import Image

    size = frame.width, frame.height
    if not frame.format.has_palette and not any(c.is_alpha for c in frame.format.components):
        return (*size, frame.to_image().tobytes())

    rgba = frame.reformat(format="rgba")
    plane = rgba.planes[0]
    image = Image.frombuffer("RGBA", size, plane, "raw", "RGBA", plane.line_size, 1)
    alpha = image.getchannel("A")
    minimum, _ = alpha.getextrema()
    if minimum == 255:
        # Match opaque frames even if the decoder changes pixel format.
        return (*size, image.convert("RGB").tobytes())
    if minimum == 0:
        # Do not premultiply: rounding would hide faint but nonzero changes.
        image.paste((0, 0, 0, 0), mask=alpha.point([255] + [0] * 255))
    return (*size, image.tobytes())


def _motion_blocks(picture):
    """Average 8x8 RGB neighborhoods to suppress isolated H.264 quantization noise."""
    from PIL import Image

    return Image.frombytes("RGB", picture[:2], picture[2]).reduce(8)


def _motion_above_noise(first, current) -> bool:
    from PIL import ImageChops, ImageStat

    # Allow a local change above ~2.5% of channel range, or a weaker
    # frame-wide shift (e.g. a slow fade). Compare against the first frame
    # so sub-threshold steps can accumulate. This is not a quality verdict.
    if any(peak > 6 for _, peak in ImageChops.difference(first, current).getextrema()):
        return True
    return any(abs(a - b) >= 2 for a, b in zip(ImageStat.Stat(first).mean, ImageStat.Stat(current).mean))


def _video_orientation(frame):
    """Map the FFmpeg display matrix to a lossless pixel operation."""
    import struct
    from PIL.Image import Transpose

    matrix = frame.side_data.get("DISPLAYMATRIX")
    if matrix is None:
        return None
    # Translation only moves the origin of the displayed rectangle.
    a, b, u, c, d, v, _, _, w = struct.unpack("=9i", bytes(matrix))
    if u or v or w != 1 << 30:
        raise ValueError("unsupported video perspective")
    unit = 1 << 16
    transforms = {
        (unit, 0, 0, unit): None,
        (-unit, 0, 0, unit): Transpose.FLIP_LEFT_RIGHT,
        (unit, 0, 0, -unit): Transpose.FLIP_TOP_BOTTOM,
        (-unit, 0, 0, -unit): Transpose.ROTATE_180,
        (0, -unit, unit, 0): Transpose.ROTATE_90,
        (0, unit, -unit, 0): Transpose.ROTATE_270,
        (0, unit, unit, 0): Transpose.TRANSPOSE,
        (0, -unit, -unit, 0): Transpose.TRANSVERSE,
    }
    try:
        return transforms[a, b, c, d]
    except KeyError:
        raise ValueError("unsupported video transform") from None


def _display_size(size, sar, orientation):
    from PIL.Image import Transpose

    width, height = size
    if sar and sar > 0:
        width *= sar.numerator
        height *= sar.denominator
    if orientation in (Transpose.ROTATE_90, Transpose.ROTATE_270, Transpose.TRANSPOSE, Transpose.TRANSVERSE):
        return height, width
    return width, height


def _video_aspect_matches(frame, stream, requested: tuple[int, int]) -> bool:
    width, height = _display_size((frame.width, frame.height), stream.sample_aspect_ratio, _video_orientation(frame))
    return width * requested[1] == height * requested[0]


def _empty_alpha(image, depth: int) -> bool:
    """Only reject provably invisible PNGs. A single faint pixel counts."""
    # Pillow reduces some 16-bit channels to 8 bits, losing small alpha
    # values and distinctions between adjacent RGB color keys.
    if depth == 16 and image.mode not in ("I", "I;16"):
        return False
    if image.mode in ("RGBA", "LA"):
        return image.getbbox() is None
    key = image.info.get("transparency")
    if key is None:
        return False
    if image.mode == "P" and isinstance(key, bytes):
        # tRNS is indexed by palette entry. Unlisted entries are opaque.
        return all(i < len(key) and key[i] == 0 for i, n in enumerate(image.histogram()) if n)
    if image.mode == "RGB" and isinstance(key, tuple):
        return image.getextrema() == tuple((v, v) for v in key)
    if image.mode in ("1", "L", "P", "I", "I;16") and isinstance(key, int):
        if image.mode == "L" and depth in (2, 4):
            key *= 255 // ((1 << depth) - 1)
        return image.getextrema() == (key, key)
    return False


def _check_still_aspect(image, requested: tuple[int, int] | None,
                        requested_pixels: tuple[int, int] | None = None) -> None:
    if requested is None and requested_pixels is None:
        return
    from ..api.skill_size import RATIO_TOLERANCE, ratio_error

    # Compare in display orientation. Only ratio requests allow rounding.
    size = image.size
    if image.getexif().get(274) in (5, 6, 7, 8):
        size = size[::-1]
    if requested_pixels and size != requested_pixels:
        raise sc_mod.WrongPixels(size)
    if requested and ratio_error(requested, size) > RATIO_TOLERANCE:
        raise sc_mod.WrongAspect


@dataclass(frozen=True)
class _CoverSample:
    aspect: tuple[int, int]
    rgb: bytes = field(repr=False)


def _cover_sample(image, sar=None, *, orientation=None) -> _CoverSample | None:
    """Keep display proportions separately from the normalized layout."""
    from PIL import Image, ImageOps

    if image.mode in ("RGBA", "LA") and image.getextrema()[-1] != (255, 255):
        return None
    if image.mode not in ("L", "RGB", "LA", "RGBA") or "transparency" in image.info:
        return None
    size = _display_size(image.size, sar, orientation)
    small = image.resize((96, 96), Image.Resampling.LANCZOS)
    if orientation is not None:  # FLIP_LEFT_RIGHT has value zero.
        small = small.transpose(orientation)
    else:
        if image.getexif().get(274) in (5, 6, 7, 8):
            size = size[::-1]
        small = ImageOps.exif_transpose(small)
    return _CoverSample(size, small.convert("RGB").tobytes())


def _cover_matches(still: _CoverSample | None, first: _CoverSample | None,
                   following: _CoverSample | None = None) -> bool | None:
    """A visual consistency check, not a proof of frame identity."""
    from PIL import Image, ImageChops, ImageStat
    from ..api.skill_size import RATIO_TOLERANCE, ratio_error

    if still is None or first is None:
        return None
    if ratio_error(first.aspect, still.aspect) > RATIO_TOLERANCE:
        return False
    # Subtract before pooling. A shifted edge can have the same mean
    # colour in every coarse cell while individual pixels have changed.
    delta = ImageChops.difference(Image.frombytes("RGB", (96, 96), still.rgb),
                                  Image.frombytes("RGB", (96, 96), first.rgb))
    overall = sum(ImageStat.Stat(delta).mean) / 3
    blocks = delta.resize((12, 12), Image.Resampling.BOX).tobytes()
    worst = max(sum(blocks[i:i+3]) for i in range(0, len(blocks), 3)) / 3
    if overall <= 3 and worst <= 10:
        # Even a small movement can fit the compression tolerance. A much
        # better match to the adjacent picture is a reason to abstain.
        if following and following.aspect == first.aspect and overall > 0:
            other = ImageChops.difference(Image.frombytes("RGB", (96, 96), still.rgb),
                                          Image.frombytes("RGB", (96, 96), following.rgb))
            if sum(ImageStat.Stat(other).mean) / 3 < overall / 2:
                return None
        return True
    return False if overall >= 32 or worst >= 96 else None


def _frame_sample(frame, stream, opaque_preview: bool) -> _CoverSample | None:
    import struct

    if (not opaque_preview or frame.width * frame.height > 4_194_304
            or any(c.is_alpha for c in frame.format.components)):
        return None
    try:
        orientation = _video_orientation(frame)
    except (ValueError, struct.error):
        return None
    return _cover_sample(frame.to_image(), stream.sample_aspect_ratio, orientation=orientation)


def _center_zoom(start: _CoverSample | None, end: _CoverSample | None) -> int:
    """Strong centered expansion (+1), contraction (-1), or inconclusive (0)."""
    from PIL import Image, ImageChops, ImageStat

    if not start or not end or start.aspect != end.aspect:
        return 0
    a, b = [Image.frombytes("RGB", (96, 96), grid.rgb).convert("L") for grid in (start, end)]

    # Ignore the central half-width: a subject can approach a fixed camera.
    field = Image.new("L", a.size, 255)
    field.paste(0, (24, 24, 72, 72))

    def error(x, y):
        return ImageStat.Stat(ImageChops.difference(x, y), mask=field).mean[0]

    baseline = error(a, b)
    if baseline < 8:
        return 0

    def fit(wide, tight):
        return min(error(wide.resize(tight.size, box=(d, d, 96-d, 96-d)), tight)
                   for d in range(3, 23))

    inward, outward = fit(a, b), fit(b, a)
    if min(inward, outward) >= .72 * min(baseline, max(inward, outward)):
        return 0
    return 1 if inward < outward else -1


def _series_pixels(image, depth: int) -> str | None:
    """Exact samples only. Keep file identity when decoding may discard visual information."""
    if depth != 8 or image.mode not in ("L", "LA", "RGB", "RGBA"):
        return None
    if any(k in image.info for k in ("exif", "icc_profile", "gamma", "chromaticity", "srgb", "transparency")):
        return None
    # Reuse the decoded PNG. Bound temporary scanline copies on large canvases.
    digest = sha256(f"{image.mode}:{image.width}:{image.height}:".encode())
    rows = max(1, 256 * 1024 // image.width)
    for y in range(0, image.height, rows):
        with image.crop((0, y, image.width, min(y + rows, image.height))) as strip:
            digest.update(strip.tobytes())
    return "pixels:" + digest.hexdigest()


class _FinalFreeze:
    """Sample inside the requested hold using presentation time, not average fps."""

    def __init__(self, stream, seconds):
        self.start = stream.start_time * stream.time_base
        self.end = self.start + stream.duration * stream.time_base
        self.targets = [self.end - seconds * fraction for fraction in (0.8, 0.5, 0.2)]
        self.samples = []
        self.previous = None
        self.pts = None

    def observe(self, frame, stream):
        if frame.pts is None or not frame.time_base:
            return False
        pts = frame.pts * frame.time_base
        if self.pts is None and pts != self.start:
            return False
        if (self.pts is not None and pts <= self.pts) or pts >= self.end:
            return False
        # A variable-rate picture remains on screen until the next PTS.
        while self.targets and self.targets[0] < pts:
            if self.previous is None:
                return False
            self.samples.append(_frame_sample(self.previous, stream, True))
            self.targets.pop(0)
        self.pts, self.previous = pts, frame
        return True

    def moving(self, stream):
        duration = getattr(self.previous, "duration", None)
        if not duration or duration <= 0 or self.pts + duration * self.previous.time_base != self.end:
            return False
        final = _frame_sample(self.previous, stream, True)
        if final is None:
            return False
        # A frame match across two exports tolerates grading differences.
        # Here all frames share an encoder. Ignore small fluctuations and
        # require a large difference (>32/255) in >3% of channel samples.
        # Unresolved targets already lie inside the final picture itself.
        def changed(frame):
            if frame is None or frame.aspect != final.aspect:
                return False
            return sum(abs(a - b) > 32 for a, b in zip(frame.rgb, final.rgb)) > 0.03 * len(final.rgb)

        return sum(map(changed, self.samples)) >= 2


def _paired_decodable(fd: int, name: str, media_kind: str, length: int,
                      requested_seconds: float = 0, requires_silence: bool = False,
                      requested_aspect: tuple[int, int] | None = None, *, requires_sound: bool = False,
                      requested_pixels: tuple[int, int] | None = None,
                      requested_container: str | None = None,
                      last_frame: bool = False, zoom_direction: int = 0, final_freeze: float = 0,
                      content_id: list[str] | None = None,
                      sample: Callable[[_CoverSample | None], None] | None = None) -> bool:
    """Probe the already opened local file. No URL, path reopen or planner preview."""
    import os
    import struct

    import av
    from PIL import Image

    try:
        with os.fdopen(os.dup(fd), "rb") as file:
            file.seek(0)
            if media_kind == "image":
                if name.lower().endswith(".svg"):
                    if requested_pixels:
                        return False
                    from ..api import svg_image
                    result = svg_image.isolated_admit(file.read(svg_image.LIMITS.max_bytes + 1))
                    # The failure verdict also includes a downloadable SVG and a placeholder PNG.
                    if (result.status not in ("normal", "transparent")
                            or result.preview_png is None or result.download is None):
                        return False
                    if requested_aspect or sample:
                        from io import BytesIO
                        with Image.open(BytesIO(result.preview_png), formats=["PNG"]) as preview:
                            _check_still_aspect(preview, requested_aspect)
                            if sample:
                                sample(_cover_sample(preview))
                    return True
                # Limit Pillow to raster decoders. No external document readers.
                formats = ("PNG", "JPEG", "WEBP", "GIF", "BMP", "AVIF")
                with Image.open(file, formats=formats) as im:
                    if getattr(im, "is_animated", False):
                        return False
                    if im.format != "PNG":
                        im.load()
                        _check_still_aspect(im, requested_aspect, requested_pixels)
                        if sample:
                            sample(_cover_sample(im))
                        return True
                    # Loading the pixels alone may succeed with a missing IEND.
                    im.verify()
                # Pillow can stop at the IEND header before reading its checksum.
                file.seek(-12, os.SEEK_END)
                if file.read(12) != bytes.fromhex("00000000 49454e44 ae426082"):
                    return False
                file.seek(24)  # Bit depth in the verified PNG IHDR.
                depth, = file.read(1)
                file.seek(0)
                with Image.open(file, formats=["PNG"]) as im:
                    im.load()
                    _check_still_aspect(im, requested_aspect, requested_pixels)
                    if _empty_alpha(im, depth):
                        raise sc_mod.EmptyAlpha
                    if content_id is not None and (pixels := _series_pixels(im, depth)):
                        content_id.append(pixels)
                    if sample:
                        sample(_cover_sample(im))
                    return True
            if media_kind not in ("video", "animation"):
                return False
            # Restrict the demuxer to supported movie containers. Passing a file
            # object needs no protocols, including for nested references.
            fmt = "matroska" if file.peek(4)[:4] == b"\x1aE\xdf\xa3" else "mov"
            if requested_container == "webm":
                if fmt != "matroska" or not _webm_header(file.read(4096)):
                    raise sc_mod.UnverifiedContainer
                file.seek(0)
            elif requested_container == "mp4" and fmt != "mov":
                raise sc_mod.UnverifiedContainer
            if fmt == "mov":
                if not _movie_boxes_fit(file, length, require_mp4=requested_container == "mp4"):
                    return False
                file.seek(0)
            options = {"protocol_whitelist": ""}
            if requires_silence or requires_sound:
                # Demuxing audio consumes the container. Rewind the same verified
                # descriptor for the independent picture check, never reopen a path.
                from ..api.audio_evidence import decoded_audio
                with av.open(file, format=fmt, options=options) as probe:
                    if not probe.streams.video:
                        return False
                    if requires_sound and not probe.streams.audio:
                        raise sc_mod.MissingAudio
                    if probe.streams.audio:
                        if length > 64 * 1024 * 1024:
                            raise sc_mod.UnverifiedAudio
                        try:
                            levels = decoded_audio(probe)["decoded_audio"]
                        except (EOFError, OSError, ValueError, NotImplementedError, av.FFmpegError):
                            raise sc_mod.UnverifiedAudio from None
                        if requires_sound:
                            if not levels or "unverified" in levels:
                                raise sc_mod.UnverifiedAudio
                            if "nonzero" not in levels:
                                raise sc_mod.MissingAudio
                            if "zero" in levels:
                                # An alternate soundtrack cannot satisfy a silent default.
                                # Only mixed tracks need a unique playback choice.
                                defaults = []
                                for track, level in zip(probe.streams.audio, levels):
                                    flags = getattr(track, "disposition", 0)
                                    if getattr(flags, "value", flags) & 1:  # AV_DISPOSITION_DEFAULT
                                        defaults.append(level)
                                if len(defaults) != 1:
                                    raise sc_mod.UnverifiedAudio
                                if defaults[0] == "zero":
                                    raise sc_mod.MissingAudio
                        elif "nonzero" in levels:
                            raise sc_mod.UnexpectedAudio
                        # Some containers omit track duration. Decoded zeros
                        # alone cannot establish how much of that track survived.
                        elif not levels or any(level != "zero" for level in levels) or any(
                            not t.duration or t.duration < 0 or not t.time_base for t in probe.streams.audio
                        ):
                            raise sc_mod.UnverifiedAudio
                file.seek(0)
            with av.open(file, format=fmt, options=options) as movie:
                if not movie.streams.video:
                    return False
                if fmt == "mov":
                    # A final mdat with size 0 extends to EOF, even during a
                    # partial download. The fast-start index can still point
                    # past EOF. Check the last indexed sample without seeking
                    # or decoding the rest of the clip.
                    for track in (*movie.streams.video, *movie.streams.audio):
                        entries = track.index_entries
                        if entries:
                            last = entries[len(entries) - 1]
                            if last.pos >= 0 and last.pos + last.size > length:
                                return False
                from ..api.bot_media import playback_video
                stream = playback_video(movie)
                # Audio may outlast the picture. Matroska/WebM often omits
                # video duration, even when all packet timestamps are available.
                measure = False
                requested_seconds = max(requested_seconds, final_freeze)
                if requested_seconds:
                    rate = stream.average_rate
                    slack = min(0.1, requested_seconds / 10, 1 / rate if rate and rate > 0 else 0.1)
                    if stream.duration and stream.duration > 0 and stream.time_base:
                        if float(stream.duration * stream.time_base) + slack < requested_seconds:
                            raise sc_mod.ShortClip
                    elif fmt == "matroska" and length <= 64 * 1024 * 1024:
                        measure = True
                        start = end = None
                stream.codec_context.thread_count = 1
                # Motion depends on the requested medium, not whether a still
                # accompanies it. Only EOF can prove a fully static animation.
                compare = media_kind == "animation"
                decoder = None
                opaque_preview = True
                if fmt == "matroska" and (compare or sample):
                    from ..api.bot_media import webm_alpha_decoder

                    try:
                        decoder = webm_alpha_decoder(movie, stream)
                        opaque_preview = decoder is None
                    except ValueError:
                        if compare:
                            return False  # Missing codec, not a static clip.
                        # Native playback cannot establish a first-frame match.
                        opaque_preview = False
                remaining = 384_000_000  # ~6 s of 1080p at 30 fps
                first = None
                first_blocks = None
                count = 0
                picture_ok = False
                # Last-frame stills need normal EOF, including delayed pictures from decoder flush.
                last = previous = None
                zoom_samples = []
                # A direction hint must not force an otherwise valid long clip
                # past the existing packet/pixel limits. Unknown length abstains.
                expected = stream.frames if zoom_direction or final_freeze else 0
                codec = stream.codec_context
                if zoom_direction and not (9 <= expected < 256 and
                                           codec.width * codec.height * expected <= remaining):
                    zoom_direction = 0
                freeze = None
                if (final_freeze > 0 and fmt == "mov" and 3 <= expected < 256
                        and codec.width * codec.height * expected <= remaining
                        and stream.start_time is not None and stream.time_base and stream.duration
                        and stream.duration * stream.time_base >= final_freeze):
                    freeze = _FinalFreeze(stream, final_freeze)
                last_frame = last_frame or bool(zoom_direction) or freeze is not None
                for index, packet in enumerate(movie.demux(stream)):
                    if index >= 256:
                        if compare or last_frame:
                            # May still be verifying the duration after seeing motion.
                            raise sc_mod.ProbeLimit
                        return count >= 2
                    if measure and packet.size:
                        # Use presentation order and include the last hold. Do
                        # not infer length from frame count or the audio track.
                        if (packet.pts is None or not packet.time_base or
                                not packet.duration or packet.duration < 0):
                            measure = False
                        else:
                            pts = packet.pts * packet.time_base
                            until = pts + packet.duration * packet.time_base
                            start = pts if start is None else min(start, pts)
                            end = until if end is None else max(end, until)
                            if float(end - start) + slack >= requested_seconds:
                                measure = False
                    if picture_ok and not last_frame:
                        if not measure:
                            return True
                        continue
                    frames = decoder.decode(packet) if decoder is not None else packet.decode()
                    for frame in frames:
                        if frame.is_corrupt:
                            return False
                        if requested_pixels:
                            # Apply rotation, but do not count anamorphic display stretch as native pixels.
                            size = _display_size((frame.width, frame.height), None, _video_orientation(frame))
                            if size != requested_pixels:
                                raise sc_mod.WrongPixels(size)
                        if requested_aspect and not _video_aspect_matches(frame, stream, requested_aspect):
                            raise sc_mod.WrongAspect
                        count += 1
                        pixels = frame.width * frame.height
                        if decoder is not None and compare and not any(c.is_alpha for c in frame.format.components):
                            return False  # Declared opacity was lost.
                        remaining -= pixels
                        if (compare or last_frame) and (pixels > 4_194_304 or remaining < 0):
                            raise sc_mod.ProbeLimit
                        # Reuse bounded EOF decoding. Retain only two small extra grids.
                        if freeze and not freeze.observe(frame, stream):
                            freeze = None
                        if zoom_direction and count in (1, 1 + expected // 2):
                            zoom_samples.append(_frame_sample(frame, stream, opaque_preview))
                        if last_frame:
                            previous, last = last, frame
                            if picture_ok:
                                continue
                        elif count <= 2 and sample:
                            # Keep missing samples in order. Never promote the second frame.
                            sample(_frame_sample(frame, stream, opaque_preview))
                        if not compare:
                            picture_ok = count >= 2
                        else:
                            # Visible pixels only, excluding allocator padding.
                            picture = _animation_picture(frame)
                            if first is None:
                                first = picture
                            elif picture != first:
                                if (stream.codec_context.name == "h264" and
                                        frame.format.name in ("yuv420p", "yuvj420p") and
                                        first[:2] == picture[:2] and len(first[2]) == len(picture[2])):
                                    if first_blocks is None:
                                        first_blocks = _motion_blocks(first)
                                    picture_ok = _motion_above_noise(first_blocks, _motion_blocks(picture))
                                else:
                                    picture_ok = True
                        if picture_ok and not last_frame:
                            if not measure:
                                return True
                            # Only demux the remaining packets, without decoding.
                            break
                if picture_ok:
                    if measure and start is not None:
                        raise sc_mod.ShortClip
                    if freeze and count == expected and freeze.moving(stream):
                        raise sc_mod.MovingTail
                    if zoom_direction and count == expected:
                        opening, middle = zoom_samples
                        closing = _frame_sample(last, stream, opaque_preview)
                        if (_center_zoom(opening, middle) == -zoom_direction
                                and _center_zoom(middle, closing) == -zoom_direction):
                            raise sc_mod.OppositeZoom
                    if last_frame and sample:
                        sample(_frame_sample(last, stream, opaque_preview))
                        sample(_frame_sample(previous, stream, opaque_preview))
                    return True
                if count >= 2 and compare:
                    if first_blocks is not None:
                        raise sc_mod.UnverifiedMotion
                    raise sc_mod.StaticAnimation
                return False
    except (EOFError, OSError, SyntaxError, ValueError, LookupError, struct.error,
            Image.DecompressionBombError, av.FFmpegError):
        return False


def _paired_output_available(src: str, digests: dict[str, str] | None = None, *,
                             media_kind: str = "", requested_seconds: float = 0,
                             requires_silence: bool = False, requires_sound: bool = False,
                             requested_pixels: tuple[int, int] | None = None,
                             requested_container: str | None = None,
                             requested_aspect: tuple[int, int] | None = None, require_output: bool = False,
                             last_frame: bool = False, zoom_direction: int = 0, final_freeze: float = 0,
                             seen_files: set[tuple[int, int]] | None = None,
                             seen_content: set[str] | None = None,
                             sample: Callable[[_CoverSample | None], None] | None = None) -> bool:
    """Check local output receipts only. Never fetch a URL or follow a child link."""
    if not src.startswith(("/api/view?", "/view?")):
        return not require_output

    import os
    import stat
    from contextlib import ExitStack
    from urllib.parse import parse_qs, urlsplit

    import folder_paths

    def matches(fd, current):
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or not before.st_size:
            return False
        # Different receipt URLs (even different names) can address one output.
        identity = (before.st_dev, before.st_ino)
        if seen_files is not None and before.st_ino and identity in seen_files:
            raise sc_mod.DuplicateOutput
        # Stream only the original length. Reject partial reads, concurrent
        # writes and atomic replacement of the directory entry during hashing.
        remaining = before.st_size
        digest = sha256()
        while remaining:
            chunk = os.read(fd, min(remaining, 256 * 1024))
            if not chunk:
                return False
            digest.update(chunk)
            remaining -= len(chunk)
        # A failed first read must never pin the bytes of a broken download.
        # Recheck the path after both operations so a swap during decode fails too.
        key = sha256(src.encode("utf-8")).hexdigest()
        value = digest.hexdigest()
        if digests is not None and key in digests and digests[key] != value:
            return False
        content_id = [] if seen_content is not None else None
        if media_kind and not _paired_decodable(fd, name, media_kind, before.st_size,
                                                requested_seconds, requires_silence, requested_aspect,
                                                requires_sound=requires_sound, requested_pixels=requested_pixels,
                                                requested_container=requested_container, last_frame=last_frame,
                                                zoom_direction=zoom_direction, final_freeze=final_freeze,
                                                content_id=content_id, sample=sample):
            return False
        after = current()
        if (not os.path.samestat(before, after) or before.st_size != after.st_size
                or before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns):
            return False
        # Claim the file only after decode and revalidation. Never pin a rejected alias.
        if seen_content is not None:
            fingerprint = content_id[0] if content_id else value
            if fingerprint in seen_content:
                raise sc_mod.DuplicateOutput
            seen_content.add(fingerprint)
        if seen_files is not None and before.st_ino:
            seen_files.add(identity)
        if digests is not None:
            digests[key] = value
        return True

    try:
        query = parse_qs(urlsplit(src).query, keep_blank_values=True, max_num_fields=32, errors="strict")
        kind = query.get("type", ["output"])
        if kind in (["input"], ["temp"]):
            return not require_output
        if kind != ["output"]:
            return False
        name, = query.get("filename", [])
        folder, = query.get("subfolder", [""])
        parts = folder.split("/") if folder else []
        if any(not p or p in (".", "..") or any(c in p for c in "/\\:\x00") for p in [*parts, name]):
            return False
        root = folder_paths.get_output_directory()
        if os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW"):
            # Anchor each step to the opened parent, even if a directory
            # gets renamed during the check. Reject FIFOs before reading.
            with ExitStack() as stack:
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

                def open_parent():
                    parent = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
                    stack.callback(os.close, parent)
                    for part in parts:
                        parent = os.open(part, flags, dir_fd=parent)
                        stack.callback(os.close, parent)
                    return parent

                # Resolve the URL again from the configured root after hashing.
                # Even the whole subfolder may have been replaced.
                parent = open_parent()
                if not stat.S_ISREG(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode):
                    return False
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                stack.callback(os.close, fd)
                return matches(fd, lambda: os.stat(name, dir_fd=open_parent(), follow_symlinks=False))
        # Windows lacks dir_fd. Do not descend through reparse points.
        for part in [*parts, name]:
            root = os.path.join(root, part)
            info = os.lstat(root)
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return False
        if not stat.S_ISREG(info.st_mode):
            return False
        with open(root, "rb", buffering=0) as media:
            return matches(media.fileno(), lambda: os.lstat(root))
    except (OSError, ValueError):
        return False


def _unavailable_saved_exports(saved: dict[str, tuple[str, str]]) -> set[str]:
    from ..api._common import view_path

    unavailable = set()
    for frame, (url, expected_sha) in saved.items():
        try:
            with open(view_path(url), "rb") as png:
                if file_digest(png, "sha256").hexdigest() != expected_sha:
                    unavailable.add(frame)
        except (OSError, ValueError):
            unavailable.add(frame)
    return unavailable


def card_copy(ctx: RunContext, stop: Stop, check: sc_mod.SelfCheck, remaining: int = 0) -> dict:
    """Both languages, so the card follows a UI language switch. tone: neutral|warn|error|ok."""
    key = stop.code if stop.code in CARD_COPY else stop.reason.value
    goal = check.goal
    n = check.placed if goal else len(ctx.artifacts)
    if key in _KEPT_KEYS:
        n = delivered(ctx, goal.kind if goal else "")   # #393: single source = this run's delivery records
    m = goal.count if goal else None                       # no parsable goal: no "n/m"
    est = ctx.budget.projection(remaining) if remaining else {}
    cr = float(est.get("credits") or 0) if est else 0.0
    x = ui_credits(cr) if cr > 0 else None                 # no estimate: no credits clause
    kind = goal.kind if goal else ""
    out: dict = {"key": key, "action": _PRIMARY_ACTION.get(stop.reason.value, "continue"),
                 "tone": ("ok" if stop.reason == StopReason.DONE else "error" if stop.reason == StopReason.ERROR
                          else "neutral" if stop.reason == StopReason.USER_STOP else "warn")}
    for lk in ("zh", "en"):
        title, body, primary, secondary = CARD_COPY[key][lk]
        last = ctx.done[-1] if ctx.done else ""
        step = last or _STALL_LABEL[lk].get(stop.sub, stop.sub)
        miss = (f"{check.missing} {sc_mod._KIND_LABEL[lk][goal.kind]}" if lk == "en" else
                f"{check.missing} {dict(image='张', video='段', text='条', html='个')[goal.kind]}{sc_mod._KIND_LABEL[lk][goal.kind]}") if goal else ""
        reason = (stop.detail or _STALL_LABEL[lk].get(stop.sub, "") or stop.code).strip().splitlines()
        plain = (_budget_reason(ctx, stop.dimension, lk) if key == "budget" else
                 _stuck_reason(ctx, stop.sub, lk) if key == "stuck" else (reason[0] if reason else "")[:160])
        body = _card_body(key, lk, n=n, m=m, x=x, kind=kind, step=step, miss=miss, reason=plain)
        if check.from_native_export and key == "done":
            board = "artboard" if n == 1 else "artboards"
            body = f"已导出 {n} 张画板。" if lk == "zh" else f"Exported {n} {board}."
        elif (check.media_unverified or check.media_unavailable) and key == "stuck:self_check_failed":
            body = sc_mod.missing_note(check, lk)
        elif check.from_native_export and key == "stuck:self_check_failed":
            body = _native_export_pause_note(check, lk)
        out[lk] = {"title": title, "body": body,
                   "primary": primary, "secondary": secondary}
        if (stop.reason in (StopReason.BUDGET, StopReason.STUCK) and key not in ("budget", "stuck")
                and key != "stuck:timeout"):
            r = (_budget_reason(ctx, stop.dimension, lk) if stop.reason == StopReason.BUDGET
                 else _stuck_reason(ctx, stop.sub, lk))
            if r != out[lk]["body"]:
                out[lk]["reason"] = r
    return out


def _summary_card(ctx: RunContext, stop: Stop, remaining: int = 0,
                  check: Optional[sc_mod.SelfCheck] = None) -> dict:
    check = check or sc_mod.check(ctx.goal, ctx.blocks)
    goal = check.goal
    from .local_llm import _done_items
    zh = ctx.lang == "zh"
    return {
        "run_id": ctx.run_id, "stop": stop.to_dict(), "mode": ctx.mode,
        "done": _done_items(ctx.done, zh),
        "remaining": ({"deliverables": check.missing, "kind": goal.kind, "steps": remaining} if goal
                      else {"deliverables": 0, "kind": "", "steps": remaining}),
        "estimate": ctx.budget.projection(remaining) if remaining else {},
        "details": {} if stop.code == "stuck:timeout" else card_details(ctx),
        "self_check": check.to_dict(),
        "can_continue": stop.reason != StopReason.DONE and stop.code != "stuck:timeout",
        "copy": card_copy(ctx, stop, check, remaining),
    }


def stop_text(stop: Stop, lang: str, done: list[str], hard_cap: int = 0, check: Optional[sc_mod.SelfCheck] = None) -> str:
    from .local_llm import _with_done
    lk = "zh" if lang == "zh" else "en"
    if stop.reason == StopReason.HARD_CAP:
        # Same user copy as budget; the cap number is never shown to users.
        text = _with_done(_STOP_TEXT["hard_cap"][lk], done, lang)
    elif stop.reason == StopReason.STUCK and stop.sub == "timeout":
        # Product HOLD 6840583182: exact still-generating copy, not the stuck template.
        text = ("图片还在生成，生成好后会自动出现在画布上，不会重复扣费。" if lk == "zh"
                else "The image is still generating. It will appear on the canvas when it's ready, with no extra charge.")
    elif stop.reason == StopReason.STUCK:
        # #706: an identical-call stop carries the tool name in detail; other stuck stops keep the template.
        head = stop.detail if stop.sub == "repeat" and stop.detail else _STOP_TEXT["stuck"][lk].format(
            sub=_STALL_LABEL[lk].get(stop.sub, stop.sub), step=stop.step)
        text = _with_done(head, done, lang)
    elif stop.code in _STOP_TEXT:
        tmpl = _STOP_TEXT[stop.code][lk]
        text = tmpl.format(dim=_DIM[lk].get(stop.dimension, ""), detail=stop.detail)
        if stop.reason == StopReason.BUDGET:
            text = _with_done(text, done, lang)
    else:
        text = stop.detail or stop.code
    if check is not None and check.applies and not check.passed:
        if stop.sub == "self_check_failed":
            text = ""
        note = _native_export_pause_note(check, lang) if check.from_native_export else sc_mod.missing_note(check, lang)
        text = sc_mod.scrub_done_claims((text + " " + note).strip())
    return text


async def run(provider, *, session, turn, emit, handle, base: str, model: str, tools: list,
              messages: list[dict], window: int, lang: str, policy: RunPolicy,
              store: Optional[RunStore], clock=time.monotonic) -> TurnResult:
    from .local_llm import (
        LlmHttpError,
        _RefitTooLarge,
        is_context_overflow,
        _THINK_RE,
        _llm_fail_summary,
        _retry_kind,
        _skill_read_key,
        _step_label,
        _PlanGate,
        _call_key,
    )
    from ._cli_common import merge_usage

    usage: Optional[dict] = None
    lease_owner = turn.lease_owner or f"lease-{uuid.uuid4().hex}"
    resumed = None
    if turn.resume_run_id and store:
        resumed = store.get_run(turn.resume_run_id, owner_id=turn.owner_id)
        if resumed is None:
            return TurnResult(error="run not found")
        if not store.acquire_lease(resumed["id"], lease_owner, policy["lease_s"]):
            return TurnResult(error="this run is already being continued")
    k = policy["projection_window"]
    continued = resumed is not None
    if resumed:
        st = resumed["state"]
        budget = RunBudget.restore(st["budget"], k=k, soft_fraction=policy["soft_fraction"], clock=clock)
        prev = (resumed.get("stop") or {}).get("reason")
        tracker = ProgressTracker.restore(st.get("tracker") or {})
        if prev == "budget":            # Continue = one more budget of the same size (soft pause stays used)
            budget.extend()
        elif prev == "hard_cap":
            budget.limits.hard_steps += policy["hard_cap_steps"]
        elif prev == "stuck":         # a fresh progress window (and one more nudge) for the user's retry
            tracker = ProgressTracker(policy["stall_steps"], policy["readonly_max"], policy["tool_fail_max"],
                                      policy["repeat_max"], seen_artifacts=tracker.seen_artifacts)
            tracker.tool_calls_max, tracker.all_calls_max = int(policy["max_tool_calls"]), int(policy["max_all_tool_calls"])  # #705
        ctx = RunContext(run_id=resumed["id"], store=store, lease_owner=lease_owner, policy=policy, budget=budget,
                         tracker=tracker, mode=turn.run_mode or resumed["mode"], goal=resumed["goal"], lang=st.get("lang") or lang,
                         owner_id=resumed["owner_id"], workspace_id=resumed["workspace_id"],
                         project_id=resumed.get("project_id") or "local",
                         window=window, paid=st.get("paid") or {}, artifacts=st.get("artifacts") or [],
                         blocks=st.get("blocks") or [], done=st.get("done") or [],
                         compressions=st.get("compressions") or 0, selfcheck_nudged=bool(st.get("selfcheck_nudged")))
        # #1144: a fresh RunContext starts the quote counters at 0. Copy them from
        # the checkpoint or the same confirmed quote is submitted again.
        ctx.load_persisted_counters(st)
        ctx.recheck_pair = st.get("recheck_pair") is True
        ctx.pair_visibility_required = st.get("pair_visibility_required", ctx.recheck_pair) is True
        ctx.pair_digests = dict(st.get("pair_digests") or {})
        messages = list(st.get("messages_compact") or messages)
        ctx.summary_indices = _restore_summary_indices(st, messages, resumed["goal"])
        replay = _dangling_tool_calls(messages)
        indices = st.get("run_resume_indices")
        if st.get("messages_compact") and isinstance(indices, list):
            ctx.resume_indices = [i for i in indices if type(i) is int and 0 <= i < len(messages)
                                  and messages[i].get("role") == "user" and i not in ctx.summary_indices
                                  and isinstance(messages[i].get("content"), str)]
        if turn.user_text.strip():
            ctx.resume_indices.append(len(messages))
            messages.append({"role": "user", "content": turn.user_text})
    else:
        replay = None
        from .self_check import parse_goal
        goal = parse_goal(turn.goal_text or turn.user_text)
        tier = "chat" if goal is None else ("batch_or_long" if goal.count > 1 else "single_gen")
        limits = BudgetLimits.from_policy(policy, window=window, tier=tier)
        budget = RunBudget(limits, k=k, soft_fraction=policy["soft_fraction"], clock=clock)
        tracker = ProgressTracker(policy["stall_steps"], policy["readonly_max"], policy["tool_fail_max"],
                                  policy["repeat_max"])
        if goal is not None and goal.kind == "image" and goal.count > 1:
            tracker.planned_images = goal.count
        tracker.tool_calls_max, tracker.all_calls_max = int(policy["max_tool_calls"]), int(policy["max_all_tool_calls"])  # #705
        run_id = f"run-{uuid.uuid4().hex[:16]}"
        ctx = RunContext(run_id=run_id, store=store, lease_owner=lease_owner, policy=policy, budget=budget,
                         tracker=tracker, mode=turn.run_mode or "interactive", goal=turn.user_text, lang=lang,
                         owner_id=turn.owner_id, workspace_id=turn.workspace_id,
                         project_id=turn.project_id or "local", window=window)
        ctx.goal = turn.goal_text  # set by the chat turn (api/bot_turns); empty = no #383 check
        if store:
            store.create_run(run_id=run_id, chat_id=turn.chat_id, message_id="", mode=ctx.mode,
                             goal=ctx.goal, owner_id=turn.owner_id, workspace_id=turn.workspace_id,
                             project_id=ctx.project_id,
                             state=ctx.state(messages))
            store.acquire_lease(run_id, lease_owner, policy["lease_s"])
    ctx.messages = messages
    ctx.current_skill = (ctx.current_skill or current_skill_from_messages(messages)
                             or current_skill_from_chat(getattr(turn, "chat_id", "") or ""))
    ctx.current_preset = ctx.current_preset or current_preset_from_messages(messages)
    ctx.pricer = getattr(provider, "_price_call", None)
    ctx.confirmer = getattr(provider, "_confirm_paid_over_quote", None)
    t_start = clock()
    first_step = ctx.budget.used.steps
    paid_before = set(ctx.paid or {})  # #419: paid calls submitted before this turn are not "submitted" by it
    first_tokens = ctx.budget.used.tokens

    reduced: Optional[tuple[list[dict], int]] = None

    def fit_request(messages: list[dict], window: int) -> list[dict]:
        nonlocal reduced
        fitted, _ = compress(messages, window=window, policy=policy, summary_indices=ctx.summary_indices.copy(),
                             resume_indices=ctx.resume_indices)
        rows = prune_images(fitted, policy["keep_screenshots"])
        limit = min(window * policy["compress_percent"] // 100, provider._declared_max_input(model) or window)
        if messages_tokens(rows, policy["image_tokens"]) > limit:
            raise _RefitTooLarge
        reduced = rows, window
        return rows

    def save_compaction(fitted: list[dict]) -> None:
        # Compaction preserves user text rows by identity, even for duplicate replies.
        notes = {id(messages[i]) for i in ctx.resume_indices}
        ctx.resume_indices = [i for i, row in enumerate(fitted) if id(row) in notes]
        # Keep the original guide for checkpoints and later requests with room.
        if messages and messages[0].get("role") == "system":
            messages[:] = [messages[0], *fitted[1:]]
        else:
            messages[:] = fitted

    async def rec_emit(ev: BotEvent) -> None:
        if ev.t == "tool_use":
            ctx.blocks.append({"type": "tool_use", "name": ev.name, "input": ev.input or {}, "id": ev.id})
        elif ev.t == "tool_result":
            status = "cancelled" if ev.detail == "cancelled" else ("error" if ev.is_error else "success")
            ctx.blocks.append({"type": "tool_result", "name": ev.name, "text": ev.text[:_BLOCK_TEXT_CAP],
                               "status": status, "id": ev.id})
        elif ev.t == "delta":
            from .closing_copy import delivered_pixels_from_blocks, scrub_closing_copy
            ev.text = scrub_closing_copy(ev.text[:_BLOCK_TEXT_CAP], delivered_pixels_from_blocks(ctx.blocks))
            ctx.blocks.append({"type": "text", "text": ev.text})
        await emit(ev)

    async def emit_budget() -> None:
        await emit(BotEvent(t="run_budget", input={"run_id": ctx.run_id, **ctx.budget.ui()}))

    async def goal_check(*, final: bool = False) -> sc_mod.SelfCheck:
        """Verify tool receipts against the live canvas without adding a chat block."""
        def review_frames():
            from ..api.reviewed_artboard import current_frames

            return current_frames(turn.chat_id)

        pre = sc_mod.check(ctx.goal, ctx.blocks, review_frames=review_frames)
        if not pre.applies or not (pre.placed_ids or pre.paired_candidates or pre.exported_artboards):
            return pre
        args = {"export_revisions_for": pre.export_frame_ids} if pre.export_frame_ids else {}
        if pre.paired_candidates:
            # The page listing can end before either of the two media outputs.
            args["ids"] = pre.paired_candidates
        if pre.text_replacements:
            args["_verify_texts"] = [
                {"id": sid, "text": replacement.text,
                 **({"frame_id": replacement.frame_id} if replacement.frame_id else {})}
                for sid, replacement in pre.text_replacements.items()
            ]
        try:
            raw, _imgs = await provider._mcp_call_tool(session, turn.mcp_endpoint, "get_canvas", args)
            data = json.loads(raw)
        except Exception:  # noqa: BLE001 - a failed read cannot verify both media types
            data = None
        shapes = data.get("shapes") if isinstance(data, dict) else None
        # After a visibility failure, a legacy response cannot attest to recovery.
        visibility_checked = isinstance(data, dict) and data.get("media_visibility_checked") is True
        if pre.paired_candidates and visibility_checked:
            ctx.pair_visibility_required = True
        if pre.paired_candidates and ctx.pair_visibility_required and not visibility_checked:
            if final and all(r.get("generated", 0) >= r.get("expected", 1) for r in pre.by_kind.values()):
                ctx.recheck_pair = True
            shapes = None
        if not isinstance(shapes, list):
            if not pre.paired_candidates or not final:
                return pre
            # Keep the job receipts, but no items could be confirmed at finish.
            result = sc_mod.check(ctx.goal, ctx.blocks, set(), review_frames=review_frames)
            result.media_unverified = True
            return result
        shapes = [s for s in shapes if isinstance(s, dict) and s.get("id")]
        if pre.paired_candidates:
            types = {str(s["id"]): s.get("type") or "" for s in shapes}
            sources = {str(s["id"]): s.get("url") for s in shapes}
            invisible = {str(s["id"]) for s in shapes if s.get("not_visible") in ("hidden", "transparent", "clipped")}
            # A cancelled worker must not modify the live checkpoint.
            digests = ctx.pair_digests.copy()
            still = pre.by_kind.get("image", {})
            last_frame = still.get("last_frame_cover", False)
            bind_cover = last_frame or still.get("first_frame_cover", False)
            samples = {}
            # Identities are local to this canvas read. A repair may replace an alias.
            seen_files = {}
            # Only opt in for explicitly distinct sets. Identical copies are otherwise valid.
            distinct = set() if pre.goal and pre.goal.distinct_images else None

            def available(src, goal):
                grids = []
                valid = _paired_output_available(
                    src, digests, media_kind="animation" if goal.requires_motion else goal.kind,
                    requested_seconds=goal.requested_seconds, requires_silence=goal.requires_silence,
                    requires_sound=goal.requires_sound, requested_pixels=goal.requested_pixels,
                    requested_aspect=goal.requested_aspect, requested_container=goal.requested_container,
                    require_output=bind_cover or len(pre.by_kind) == 1 or
                                   bool(goal.requested_container or goal.requested_pixels),
                    last_frame=last_frame and goal.kind == "video", zoom_direction=goal.zoom_direction,
                    final_freeze=goal.final_freeze if goal.count == 1 else 0,
                    seen_files=seen_files.setdefault(goal.kind, set()) if goal.count > 1 else None,
                    seen_content=distinct, sample=grids.append if bind_cover else None)
                if valid and grids:
                    samples[goal.kind, src] = grids
                return valid

            def compare(still, clip):
                images = samples.get(("image", still))
                frames = samples.get(("video", clip))
                if not images or not frames:
                    return None
                return _cover_matches(images[0], frames[0], frames[1] if len(frames) > 1 else None)

            result = await to_thread(
                sc_mod.check, ctx.goal, ctx.blocks, set(types), canvas_types=types, invisible_ids=invisible,
                canvas_sources=sources, media_available=available, cover_matches=compare,
                review_frames=review_frames)
            # Commit new digests atomically for a frame-bound pair. Either file
            # may need repair. Never discard a previously confirmed digest.
            # Either copy may be the incorrect one. Stage the whole set until it passes.
            if (not bind_cover and distinct is None) or result.passed:
                ctx.pair_digests = digests
            # A missing file, like a hidden layer, can be restored without a
            # fresh job. A legacy client may recheck files until it first
            # establishes visibility. Never accept a downgrade after that.
            pair = result.by_kind.values()
            hidden = any(row.get("media_not_visible") for row in pair)
            unavailable = any(row.get("media_unavailable") for row in pair)
            if ((hidden or unavailable)
                    and all(row.get("generated", 0) >= row.get("expected", 1) for row in pair)):
                ctx.pair_visibility_required |= hidden
                ctx.recheck_pair = True
                if not final:
                    ctx.checkpoint(messages)
            return result
        # A size-only canvas reply cannot attest to the contents of a saved PNG.
        revisions = data.get("export_revisions")
        states = {
            frame: sc_mod.ArtboardState((item["width"], item["height"]), item["content_revision"])
            for frame, item in revisions.items()
            if isinstance(item, dict) and type(item.get("width")) is int and type(item.get("height")) is int
            and sc_mod.valid_content_revision(item.get("content_revision"))
        } if isinstance(revisions, dict) else None
        verified = data.get("verified_text_ids")
        verified_ids = {sid for sid in verified if isinstance(sid, str)} if isinstance(verified, list) else None
        unavailable = None
        if final and states:
            saved = {frame: export.saved_png for frame, export in pre.artboard_exports.items()
                     if export.saved_png is not None and states.get(frame) == export}
            if saved:
                unavailable = await to_thread(_unavailable_saved_exports, saved)
        layers = None
        if pre.from_native_export and (pre.generated or pre.goal.layout_layers):
            # The revision response only contains frames, not their children or generated images.
            try:
                full, _ = await provider._mcp_call_tool(session, turn.mcp_endpoint, "get_canvas", {})
                shapes = json.loads(full)["shapes"]
            except Exception:
                return pre
            if not isinstance(shapes, list):
                return pre
            layers = {s["id"]: (s["frame"], s["type"]) for s in shapes if isinstance(s, dict)
                      and all(isinstance(s.get(k), str) for k in ("id", "frame", "type"))}
        return sc_mod.check(ctx.goal, ctx.blocks, {str(s["id"]) for s in shapes if isinstance(s, dict) and s.get("id")},
                            canvas_export_revisions=states, verified_text_ids=verified_ids, live_layers=layers,
                            unavailable_export_ids=unavailable, review_frames=review_frames)

    async def finish(stop: Stop, *, remaining: int = 0, extra_error: str = "",
                     export_reply: str | None = None) -> TurnResult:
        check = await goal_check(final=True)
        if stop.reason == StopReason.DONE and check.by_kind and check.cancelled:
            stop = Stop(StopReason.USER_STOP, step=stop.step)
        if stop.code == "stuck:repeat" and handle.stop_requested:
            stop = Stop(StopReason.USER_STOP, step=stop.step)
        if stop.code == "stuck:self_check_failed" and ctx.recheck_pair and check.by_kind and check.applies and check.passed:
            stop = Stop(StopReason.DONE, step=stop.step)
        if stop.reason == StopReason.DONE and ctx.recheck_pair and not check.by_kind:
            stop = Stop(StopReason.STUCK, "self_check_failed", step=ctx.budget.used.steps)
        if stop.reason == StopReason.DONE and (check.hold_closing_reply or export_reply is not None) and not check.passed:
            stop = Stop(StopReason.STUCK, "self_check_failed", step=stop.step)
        if export_reply and stop.reason == StopReason.DONE and check.hold_closing_reply and check.passed:
            await rec_emit(BotEvent(t="delta", text=export_reply))
        # Every stop except done can be continued / retried from its checkpoint.
        status = "done" if stop.reason == StopReason.DONE else "paused"
        detail = stop.sub or stop.reason.value
        if stop.reason == StopReason.DONE:
            ctx.recheck_pair = False
            ctx.pair_visibility_required = False
        card = _summary_card(ctx, stop, remaining, check)
        if stop.reason == StopReason.USER_STOP and not stop.sub:
            # #419: jobs already submitted to WaveSpeed cannot be cancelled: they finish, fill their
            # placeholders, are charged. The UI shows only the charge note, and only when n > 0 (no stop label).
            card["submitted"] = submitted_count(ctx, paid_before)
        try:
            ctx.checkpoint(messages, status=status, detail=detail, stop=stop)
        except LeaseLost:
            _log.warning("[ComfyArt/agent] lease lost for %s at stop", ctx.run_id)
        record = {
            "event": "agent_run", "run_id": ctx.run_id, "owner_id": ctx.owner_id, "workspace_id": ctx.workspace_id,
            "project_id": ctx.project_id, "mode": ctx.mode, "steps": ctx.budget.used.steps, "steps_this_turn": ctx.budget.used.steps - first_step,
            "tokens": ctx.budget.used.tokens, "credits_usd": round(ctx.budget.used.credits, 4),
            "wall_s": round(ctx.budget.used.wall_s, 2), "turn_s": round(clock() - t_start, 2),
            "stop_reason": stop.reason.value, "stop_sub": stop.sub, "stop_code": stop.code,
            "dimension": stop.dimension, "compressions": ctx.compressions, "paid_calls": ctx.paid_calls,
            "skill_autofills": ctx.skill_autofills, "self_check": check.to_dict(), "status": status,
        }
        from .llm_call_guard import summarize_accounts
        record.update(summarize_accounts(getattr(provider, "llm_call_accounts", None)))
        _log.info("[ComfyArt/agent] %s", json.dumps(record, ensure_ascii=False))
        if ctx.store:
            ctx.store.add_run_log(run_id=ctx.run_id, record=record, owner_id=ctx.owner_id,
                                  workspace_id=ctx.workspace_id, project_id=ctx.project_id)
            llm_amount = float(record.get("llm_cost_usd") or 0) + float(record.get("llm_worst_case_usd") or 0)
            llm_reason = f"turn {stop.code} (tokens of this turn)"
            if record.get("llm_unknown_calls"):
                llm_reason += "；未知、可能已计费"
            ctx.usage_event(kind="llm_tokens", tokens=ctx.budget.used.tokens - first_tokens,
                            amount_usd=round(llm_amount, 6), reason=llm_reason)
            ctx.store.release_lease(ctx.run_id, ctx.lease_owner)
        await emit(BotEvent(t="run_stop", input=card))
        if ctx.mode == "unattended":  # nobody is watching: every stop reason notifies
            await emit(BotEvent(t="notify", text=stop_text(stop, ctx.lang, ctx.done), input={"run_id": ctx.run_id}))
        run_info = {"run_id": ctx.run_id, "status": status, "stop": stop.to_dict(), "self_check": check.to_dict(),
                    "log": record}
        if stop.reason == StopReason.DONE:
            return TurnResult(usage=usage, run=run_info)
        if stop.reason == StopReason.USER_STOP:
            return TurnResult(usage=usage, aborted=True, run=run_info)
        if stop.reason == StopReason.AWAITING_CONFIRM:  # #418: not approved ends normally, never a user stop
            return TurnResult(usage=usage, run=run_info)
        if stop.code == "budget:paused" or stop.code == "stuck:timeout":
            return TurnResult(usage=usage, run=run_info)
        text = extra_error or stop_text(stop, ctx.lang, ctx.done, ctx.budget.limits.hard_steps, check)
        return TurnResult(usage=usage, error=text, run=run_info)

    skill_cache: dict[str, str] = {}
    gens: dict[str, dict] = {}
    loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": gens, "budget_loop": True, "run": ctx,
            "keep_screenshots": policy["keep_screenshots"], "identical": IdenticalCallGuard()}
    gate = _PlanGate(turn.chat_id, ctx.confirmed_plan_scope)
    export_hint = False
    reason_next = False  # #413: set after a step that wrote memory; consumed by the next request
    try:
        if ctx.recheck_pair and not handle.stop_requested:
            return await finish(Stop(StopReason.DONE, step=ctx.budget.used.steps))
        if resumed is None:
            from .shot_plan import run_plan_card
            plan_stop = await run_plan_card(ctx, turn, handle, messages)
            if plan_stop == "stopped" or handle.stop_requested:
                return await finish(Stop(StopReason.USER_STOP, step=ctx.budget.used.steps))
        while True:
            if handle.model_blocked or getattr(provider, "_model_blocked", ""):
                reason = handle.model_blocked or provider._model_blocked
                return await finish(Stop(StopReason.ERROR, "browser_tab", step=ctx.budget.used.steps,
                                         detail=reason), extra_error=reason)
            if handle.stop_requested:
                return await finish(Stop(StopReason.USER_STOP, step=ctx.budget.used.steps))
            if ctx.budget.used.steps >= ctx.budget.limits.hard_steps:
                return await finish(Stop(StopReason.HARD_CAP, step=ctx.budget.used.steps), remaining=_remaining_steps(ctx))
            dim = ctx.budget.exhausted()
            if dim:
                sub = "unattended_skipped" if confirm_policy(ctx.mode, "exhausted") == "skip" else "exhausted"
                return await finish(Stop(StopReason.BUDGET, sub, dimension=dim, step=ctx.budget.used.steps))
            if ctx.budget.used.steps > first_step:
                remaining = _remaining_steps(ctx)
                dim = ctx.budget.should_soft_pause(remaining)
                if dim:
                    ctx.budget.soft_used = True
                    if confirm_policy(ctx.mode, "soft_limit") == "skip":
                        return await finish(Stop(StopReason.BUDGET, "unattended_skipped", dimension=dim,
                                                 step=ctx.budget.used.steps), remaining=remaining)
                    return await finish(Stop(StopReason.BUDGET, "paused", dimension=dim,
                                             step=ctx.budget.used.steps), remaining=remaining)
            new_messages, did = compress(messages, window=window, policy=policy, summary_indices=ctx.summary_indices,
                                         resume_indices=ctx.resume_indices)
            if did:
                ctx.compressions += 1
                save_compaction(new_messages)
                await emit(BotEvent(t="run_compress", input={"run_id": ctx.run_id, "count": ctx.compressions}))
            request_messages = prune_images(
                _hide_unanswered_ask_choices(new_messages), policy["keep_screenshots"])
            if export_hint and request_messages and request_messages[0].get("role") == "system":
                # One request only. Preserve the tool JSON, user messages and saved transcript.
                hint = ("核对刚保存的 PNG 与用户要求的尺寸、数量和全部交付项。若全部满足，"
                        "用用户的语言简短回复，遵循用户指定的回复格式、长度和必答内容，依据实际结果回答。若指定了格式，只输出所要求的内容，不另加导出确认、前言或结语。"
                        "原生导出不套用生成后的审图、完成摘要和下一步建议模板。"
                        "无需再调用 get_canvas 或重复导出。应用会核对画板修订。"
                        "有未完成或不确定的事项时，继续处理或询问用户。" if ctx.lang == "zh" else
                        "Check the saved PNG against the requested dimensions, count and all deliverables. "
                        "If all are satisfied, reply briefly in the user's language, following their requested format, "
                        "length and required details. Ground the reply in actual results. If a format is specified, give only "
                        "the requested content, without a separate export confirmation, preamble or sign-off. Skip the post-generation "
                        "review, Done and next-step template for native exports. Do not call get_canvas "
                        "or export again. The app checks the artboard revision. Otherwise continue or ask.")
                system = request_messages[0]
                request_messages = [{**system, "content": system["content"] + "\n\n" + hint}, *request_messages[1:]]
            elif edit_hint := _shape_edit_hint(ctx.tracker, ctx.lang):
                # Keep the loop note beside the latest tool results, out of the checkpoint.
                request_messages = [*request_messages, {"role": "user", "content": edit_hint}]
            export_hint = False
            try:
                if replay is not None:
                    # Crash mid-step: re-dispatch the exact same tool calls (same step + tool_call_id), so the
                    # paid gate reuses a done call or refuses a pending one instead of asking the model again.
                    data, replay, request_messages = {"choices": [{"message": replay}]}, None, []
                    fitted = window
                else:
                    body = {
                        "model": model, "messages": request_messages,
                        **({"tools": tools, "tool_choice": "auto"} if tools else {}), "temperature": 0.2,
                    }
                    # #413: only the call right after a successful memory add asks for low reasoning
                    boost = reasoning_boost.reasoning_params(base, model) if reason_next else {}
                    reason_next = False
                    from .llm_call_guard import AttemptBudget, LlmOutputTruncated
                    attempts = AttemptBudget()
                    reduced = None
                    try:
                        data, fitted = await provider._llm_request_fit(
                            session, f"{base}/chat/completions", {**body, **boost}, emit, handle, model=model, window=window,
                            refit=fit_request, attempts=attempts)
                    except LlmHttpError as e:
                        if not boost or e.status != 400 or not attempts.allow():
                            raise
                        if is_context_overflow(e):
                            # #493 B1: overflow again after the one resend; never a "no boost" retry.
                            raise
                        # Drop only the unsupported reasoning setting. If overflow already
                        # consumed the refit, reuse that exact request and its effective window.
                        if reduced is not None:
                            rows, fitted = reduced
                            data = await provider._llm_request(
                                session, f"{base}/chat/completions", {**body, "messages": rows},
                                emit, handle, attempts)
                        else:
                            data, fitted = await provider._llm_request_fit(
                                session, f"{base}/chat/completions", body, emit, handle, model=model, window=window,
                                refit=fit_request, attempts=attempts)
            except LlmOutputTruncated as e:
                from .llm_call_guard import truncated_text
                return await finish(Stop(StopReason.ERROR, "output_truncated", step=ctx.budget.used.steps,
                                         detail=truncated_text(ctx.lang)), extra_error=truncated_text(ctx.lang))
            except (asyncio.TimeoutError, LlmHttpError) as e:
                if handle.stop_requested:
                    return await finish(Stop(StopReason.USER_STOP, step=ctx.budget.used.steps))
                kind = _retry_kind(e)
                if not kind:
                    raise
                msg = _llm_fail_summary(kind, e, ctx.done, ctx.lang)
                return await finish(Stop(StopReason.ERROR, "llm_retry_exhausted", step=ctx.budget.used.steps,
                                         detail=msg), extra_error=msg)
            if replay is None and fitted != window:
                # #493: the model stated a smaller window; later steps compress against it. The failed
                # request is not charged and adds no step (only this one response is counted below).
                window = ctx.window = fitted
                save_compaction(compress(messages, window=window, policy=policy, summary_indices=ctx.summary_indices,
                                         resume_indices=ctx.resume_indices)[0])
            usage = merge_usage(usage, data.get("usage"))
            message = (data.get("choices") or [{}])[0].get("message") or {}
            content = provider._extract_text(message.get("content") or "")
            thought = _THINK_RE.search(content)
            reasoning = str(message.get("reasoning_content") or message.get("reasoning") or "") or (
                thought.group(1) or thought.group(2) or "" if thought else "")
            content = _THINK_RE.sub("", content).strip()
            tool_calls = message.get("tool_calls") or []
            raw_usage = data.get("usage") if isinstance(data.get("usage"), dict) else None
            supplier_prompt = raw_usage.get("prompt_tokens") if raw_usage else None
            supplier_completion = raw_usage.get("completion_tokens") if raw_usage else None
            if type(supplier_completion) is int:
                # completion_tokens already includes reasoning. Do not add a second estimate.
                out_tokens = supplier_completion
            else:
                out_tokens = text_tokens(content) + text_tokens(reasoning) + sum(
                    text_tokens(str((tc.get("function") or {}).get("arguments") or "")) for tc in tool_calls)
                rep = (raw_usage or {}).get("completion_tokens_details") if raw_usage else None
                rep = rep.get("reasoning_tokens") if isinstance(rep, dict) else None
                if isinstance(rep, int) and rep > text_tokens(reasoning):
                    out_tokens += rep - text_tokens(reasoning)
            billed_input = supplier_prompt if type(supplier_prompt) is int else (
                messages_tokens(request_messages, policy["image_tokens"]) if request_messages else 0)
            ctx.budget.charge_request(usage=raw_usage, output_tokens=out_tokens,
                                      request_tokens=billed_input)
            if reasoning.strip():
                await emit(BotEvent(t="thinking", text=reasoning.strip()))
            export_reply = ""
            if content:
                # Hold the closing claim until the last live read of all deliverables.
                claims_pair = sc_mod.claims_full_delivery(content)
                pre = sc_mod.check(ctx.goal, ctx.blocks) if not tool_calls or claims_pair else None
                if not tool_calls and pre.hold_closing_reply:
                    export_reply = content
                elif claims_pair and pre.by_kind and (tool_calls or pre.cancelled):
                    # A progress update or a cancelled turn cannot certify both items.
                    content = ""
                else:
                    await rec_emit(BotEvent(t="delta", text=content))
            if not tool_calls:
                check = await goal_check()
                if check.applies and not check.passed:
                    # Never request a new paid generation to repair a paired delivery.
                    # An existing in-flight job can still be awaited.
                    if (not ctx.selfcheck_nudged and (not check.by_kind or check.in_flight)
                            and (not check.from_native_export or check.failed_placement_ids)):
                        ctx.selfcheck_nudged = True
                        lk = "zh" if ctx.lang == "zh" else "en"
                        messages.append(_assistant_history_message(message, content or ""))
                        if check.failed_placement_ids:
                            nudge = _PLACEMENT_NUDGE[lk].format(ids=", ".join(check.failed_placement_ids))
                        elif check.in_flight:
                            nudge = _SELF_CHECK_WAIT_NUDGE[lk].format(
                                exp=check.goal.count, kind=sc_mod._KIND_LABEL[lk][check.goal.kind],
                                pending=check.pending, ids=", ".join(check.pending_ids))
                        else:
                            nudge = _SELF_CHECK_NUDGE[lk].format(
                                exp=check.goal.count, kind=sc_mod._KIND_LABEL[lk][check.goal.kind],
                                placed=check.placed, miss=check.missing)
                        messages.append({"role": "user", "content": nudge})
                        ctx.budget.end_step()
                        ctx.checkpoint(messages)
                        await emit_budget()
                        continue
                    return await finish(Stop(StopReason.STUCK, "self_check_failed", step=ctx.budget.used.steps))
                ctx.budget.end_step()
                return await finish(Stop(StopReason.DONE, step=ctx.budget.used.steps),
                                    export_reply=export_reply if check.hold_closing_reply else None)

            messages.append(_assistant_history_message(message, content, tool_calls))
            n_before = len(messages)
            b_before = len(ctx.blocks)
            has_wait = _tool_calls_wait(tool_calls)
            pure_wait = has_wait and all(
                _is_wait_tool(str((tc.get("function") or {}).get("name") or tc.get("name") or ""))
                for tc in tool_calls)
            if has_wait:
                _note_wait_start(ctx.tracker, tool_calls, clock())
            # Exclude only blocking pure-wait dispatch time, never later work.
            # Mixed steps count in full so non-wait tools cannot bypass the cap.
            if pure_wait:
                ctx.budget.pause_wall()
            try:
                stopped = await provider._dispatch_tools(
                    tool_calls, session=session, turn=turn, emit=rec_emit, handle=handle,
                    messages=messages, done=ctx.done, lang=ctx.lang, skill_cache=skill_cache,
                    loop=loop, gate=gate, usage=usage, llm_model=model)
            finally:
                if pure_wait:
                    ctx.budget.resume_wall()
            reason_next = reasoning_boost.wrote_memory(ctx.blocks[b_before:])
            # Tool results are charged as input of the next request (they are re-sent with it).
            ctx.budget.end_step()
            if ctx.pending_stop is not None:
                return await finish(ctx.pending_stop)
            if stopped is not None:
                if stopped.aborted or handle.stop_requested:
                    return await finish(Stop(StopReason.USER_STOP, step=ctx.budget.used.steps))
                if stopped.error:
                    return await finish(Stop(StopReason.ERROR, "tool", step=ctx.budget.used.steps,
                                             detail=stopped.error), extra_error=stopped.error)
                return await finish(Stop(StopReason.USER_STOP, step=ctx.budget.used.steps))
            # Progress: one observation per tool result of this step.
            uses = {b.get("id"): b for b in ctx.blocks[b_before:] if b.get("type") == "tool_use"}
            obs = []
            for b in ctx.blocks[b_before:]:
                if b.get("type") != "tool_result":
                    continue
                u = uses.get(b.get("id")) or {}
                obs.append(StepObservation(tool=str(b.get("name") or ""),
                                           args_key=_call_key(str(b.get("name") or ""), u.get("input") or {}),
                                           result=str(b.get("text") or ""),
                                           failed=_result_failed(b)))
            for o in obs:
                for a in sorted(o.artifacts()):
                    if a not in ctx.artifacts:
                        ctx.artifacts.append(a)
            from ..api.mcp_commands import mandatory_browser_stop
            blocked = next((mandatory_browser_stop(o.result) for o in obs if mandatory_browser_stop(o.result)), "")
            if blocked:
                # The tool result is already known. Stop before the next reserve,
                # without waiting for an external poller to notice the error.
                handle.model_blocked = blocked
                provider._model_blocked = blocked
                return await finish(Stop(StopReason.ERROR, "browser_tab", step=ctx.budget.used.steps,
                                         detail=blocked), extra_error=blocked)
            fatal = next((o for o in obs if o.failed and NON_RETRYABLE_MARK in o.result), None)
            if fatal is not None:  # #705: never let the model retry a call the tool says cannot succeed
                _log.warning("[ComfyArt/agent] run %s non-retryable %s error, stopping", ctx.run_id, fatal.tool)
                return await finish(Stop(StopReason.STUCK, "non_retryable", step=ctx.budget.used.steps))
            over = ctx.tracker.over_budget(obs)  # #705: hard cap, no nudge (e.g. every step a new image, never done)
            paid_void(ctx, ctx.tracker.voided_new)
            ctx.tracker.voided_new.clear()
            if ctx.tracker.confirmed_generates:
                point = ""
                if any(o.tool == "generate_image" for o in obs) and not any(
                        isinstance(row, dict) and row.get("point") == "after_dispatch"
                        for row in ctx.tracker.count_log):
                    point = "after_dispatch"
                elif any(o.tool == "wait_generation" for o in obs):
                    # Querying submitted tasks is not a new generate. A continued run
                    # records that resume; the same send's own next turn records the query.
                    wanted = "after_resume" if continued else "after_query"
                    if not any(isinstance(row, dict) and row.get("point") == wanted
                               for row in ctx.tracker.count_log):
                        point = wanted
                if point:
                    ctx.tracker.note_counts(point)
                    from ..api import multi_angle as _ma
                    _ma.persist_counts(turn.chat_id, ctx.tracker.count_log)
            if over:
                _log.warning("[ComfyArt/agent] run %s over budget: %d calls, %d generate_image (cap %d/%d)", ctx.run_id,
                             ctx.tracker.total_calls, ctx.tracker.gen_calls, ctx.tracker.tool_calls_max, ctx.tracker.gen_cap())
                # #729 stops the 300-call backstop on the call that reaches it. When that call is also
                # the #391 step hard cap, keep the continuable hard_cap card instead of stuck:budget (#804).
                paid_or_image = (ctx.tracker.paid_calls >= ctx.tracker.tool_calls_max
                                 or ctx.tracker.image_over())
                if not paid_or_image and ctx.budget.used.steps >= ctx.budget.limits.hard_steps:
                    return await finish(Stop(StopReason.HARD_CAP, step=ctx.budget.used.steps),
                                        remaining=_remaining_steps(ctx))
                return await finish(Stop(StopReason.STUCK, "budget", step=ctx.budget.used.steps))
            if ctx.tracker.wait_timeout(obs, now=clock()):  # one generation task waited > 30 min or > 120 polls
                _log.warning("[ComfyArt/agent] run %s wait_generation timeout: %s", ctx.run_id, ctx.tracker.wait_polls)
                return await finish(Stop(StopReason.STUCK, "timeout", step=ctx.budget.used.steps))
            stall = ctx.tracker.observe(ctx.budget.used.steps, obs, canvas_fp="|".join(ctx.artifacts[-200:]))
            if stall:
                if not ctx.tracker.nudged and stall != "same_tool":
                    ctx.tracker.reset_after_nudge()
                    lk = "zh" if ctx.lang == "zh" else "en"
                    nudge_tpl = READONLY_LIMIT_NUDGE if stall == "readonly_limit" else TRY_ANOTHER_APPROACH
                    messages.append({"role": "user", "content": nudge_tpl[lk].format(
                        why=_STALL_LABEL[lk][stall])})
                    _log.info("[ComfyArt/agent] run %s stuck:%s at step %d -> try another approach (once)",
                              ctx.run_id, stall, ctx.budget.used.steps)
                else:
                    return await finish(Stop(StopReason.STUCK, stall, step=ctx.budget.used.steps))
            if len(tool_calls) == len(obs) == 1 and obs[0].tool == "export_artboard" and not obs[0].failed:
                exports = sc_mod._artboard_exports(ctx.blocks[b_before:])
                export_hint = bool(exports and any(state.content_revision for state in exports.values()))
            ctx.checkpoint(messages)
            await emit_budget()
    except LeaseLost:
        return TurnResult(usage=usage, error="this run was taken over by another continue request",
                          run={"run_id": ctx.run_id, "status": "lease_lost"})
    except (aiohttp.ClientError, ConnectionError, OSError) as e:
        if handle.stop_requested:
            # #419: stop() closes the session, so the in-flight call dies with ServerDisconnectedError;
            # that is the user's stop (#391 card + charge note), not a network drop
            return await finish(Stop(StopReason.USER_STOP, step=ctx.budget.used.steps))
        # network drop: keep the run resumable (paused at its last checkpoint) instead of leaving it "running"
        _log.warning("[ComfyArt/agent] network error in %s: %s", ctx.run_id, e)
        msg = ("网络中断，进度已保存，可以重试。" if ctx.lang == "zh" else "Network dropped; progress saved, you can retry.")
        return await finish(Stop(StopReason.ERROR, "network", step=ctx.budget.used.steps, detail=msg), extra_error=msg)


# ---------------------------------------------------------------------------
# Paid call gate (called from LocalLlmProvider._emit_mcp when a run context is present)
# ---------------------------------------------------------------------------


_PRICE_ERROR_NOTE = {
    "zh": "[non-retryable] 价格检查失败（{err}），本次付费调用未发出，未扣费。",
    "en": "[non-retryable] The price check failed ({err}); this paid call was not sent and nothing was charged.",
}


def paid_key(ctx: RunContext, name: str, args: dict, call_id: str = "") -> str:
    """Per-call idempotency id: the step plus the model's tool_call id. Two calls with identical
    params are two calls (4 images = 4 calls); only the SAME call replayed after a checkpoint is
    deduped. Without a call id the params are the fallback."""
    return f"s{ctx.budget.used.steps}:{call_id or _key_str(name, args)}"


async def paid_gate(ctx: RunContext, name: str, args: dict, emit_confirm,
                    call_id: str = "", *,
                    on_admitted: Callable[[], str | None] | None = None,
                    should_stop: Callable[[], bool] | None = None) -> tuple[str, Optional[str], float]:
    """Decide one paid call. Returns (action, text, price): action 'call' (run it, charge `price`),
    'reuse' (idempotent resume: `text` is the stored result), 'skip' (nothing called, `text` explains)."""
    key = paid_key(ctx, name, args, call_id)
    lk = "zh" if ctx.lang == "zh" else "en"
    prev = ctx.paid.get(key)
    if prev and prev.get("status") == "unknown":
        return "reuse", prev["result"], 0.0
    if prev and prev.get("status") == "done":
        return "reuse", f"{prev.get('result') or ''}\n{_PAID_DEDUPE_NOTE[lk]}", 0.0
    if prev and prev.get("status") == "pending":
        return "skip", _PAID_PENDING_NOTE[lk], 0.0
    if should_stop is not None and should_stop():
        return "skip", _PAID_STOPPED_NOTE[lk], 0.0
    if ctx.pending_stop is not None:
        # #393: the run is already stopping (e.g. a declined quote): later paid calls of the same step are
        # neither asked about nor called. Exactly one quote per decline.
        why = f"{ctx.pending_stop.reason.value}:{ctx.pending_stop.sub}"
        return "skip", (_STOP_TEXT.get(why) or {}).get(lk, ""), 0.0
    price = 0.0
    if ctx.pricer is not None:
        try:
            p = await ctx.pricer(name, args)
            price = float(p) if p is not None else 0.0
        except Exception as e:
            # #732: fail CLOSED. A pricing error (e.g. the old ModuleNotFoundError in bot/local_llm.py) used to
            # fall through with price 0.0, so the budget check passed and the paid call went out unpriced.
            _log.exception("[ComfyArt/agent] pricing %s failed", name)
            return "skip", _PRICE_ERROR_NOTE[lk].format(err=type(e).__name__), 0.0
        if should_stop is not None and should_stop():
            return "skip", _PAID_STOPPED_NOTE[lk], 0.0
    over_budget = not ctx.budget.can_afford(price)
    if over_budget:
        if confirm_policy(ctx.mode, "paid_confirm") == "skip":
            ctx.pending_stop = Stop(StopReason.BUDGET, "unattended_skipped", dimension="credits",
                                    step=ctx.budget.used.steps)
            return "skip", _STOP_TEXT["budget:unattended_skipped"][lk].format(dim=_DIM[lk]["credits"]), 0.0
        agreed = await emit_confirm(name, args, price, ctx.budget.credits_left()) if emit_confirm else False
        if should_stop is not None and should_stop():
            return "skip", _PAID_STOPPED_NOTE[lk], 0.0
        if not agreed:
            ctx.pending_stop = Stop(StopReason.USER_STOP, "quote_declined", step=ctx.budget.used.steps)
            return "skip", _STOP_TEXT["user_stop:quote_declined"][lk], 0.0
    if on_admitted is not None:
        refusal = on_admitted()
        if refusal:
            return "skip", refusal, 0.0
    if over_budget:
        # Confirmed and admitted: raise the ceiling by exactly this quote.
        ctx.budget.limits.credits = round(ctx.budget.used.credits + price, 6)
    ctx.paid[key] = {"status": "pending", "price": price}
    ctx.paid_sent.add(key)
    # The pending marker AND its pending usage event are durable (one transaction) before the paid
    # call goes out: a crash never re-calls, and money never moves without a metering row.
    eid = ctx.pending_paid(key, {"kind": "paid_call", "tool": name, "amount_usd": price,
                                 "reason": f"{name} at step {ctx.budget.used.steps + 1} (pending)"})
    if eid is not None:
        ctx.paid[key]["event_id"] = eid
        ctx.checkpoint()
    return "call", None, price


def paid_void(ctx: RunContext, ids: list) -> None:
    """Give back what a submitted image cost once it failed with no charge kept.

    Finds the paid call that produced the id, releases that image's share of the run's credits and
    marks the metering row; the call's other images keep their share. Idempotent per id."""
    if not ids:
        return
    for gid in ids:
        for key, entry in ctx.paid.items():
            held = entry.get("ids") or entry.get("artifacts") or []
            if entry.get("status") != "done" or gid not in held or gid in (entry.get("voided") or []):
                continue
            share = round(float(entry.get("price") or 0.0) / max(1, len(held)), 6)
            entry["voided"] = [*(entry.get("voided") or []), gid]
            ctx.budget.used.credits = round(max(0.0, ctx.budget.used.credits - share), 6)
            left = round(max(0.0, float(entry.get("price") or 0.0) - share * len(entry["voided"])), 6)
            if len(entry["voided"]) >= len(held):
                entry["status"] = "void"
            eid = entry.get("event_id")
            reason = f"{entry.get('tool') or 'generate_image'}: {gid} failed, refunded (void)"
            if eid is not None and ctx.store:
                ctx.store.finish_usage_event(eid, status="void" if entry["status"] == "void" else "done",
                                             amount_usd=left, artifact_ids=list(held), reason=reason)
            else:
                ctx.usage_event(kind="paid_void", tool=str(entry.get("tool") or "generate_image"),
                                amount_usd=0.0, reason=reason, artifact_ids=[gid], status="void", call_id=key)
            break
    ctx.checkpoint()


def paid_done(ctx: RunContext, name: str, args: dict, text: str, price: float, failed: bool,
              messages_ref: Optional[list] = None, call_id: str = "", *, billing_unknown: bool = False) -> None:
    from .run_budget import artifact_ids, generation_ids
    key = paid_key(ctx, name, args, call_id)
    ids = sorted(artifact_ids(text))
    eid = (ctx.paid.get(key) or {}).get("event_id")
    status = "unknown" if billing_unknown else "failed" if failed else "done"
    if status == "failed":
        ctx.paid.pop(key, None)
    else:
        ctx.paid[key] = {"status": status, "price": price if status == "done" else None,
                         "result": text[:_BLOCK_TEXT_CAP], "artifacts": ids,
                         "tool": name, "ids": generation_ids(text), **({"event_id": eid} if eid is not None else {})}
    if status == "done":
        ctx.budget.charge_credits(price)
    ctx.paid_calls += 1
    reason = f"{name} at step {ctx.budget.used.steps + 1}"
    if billing_unknown:
        reason += " (billing unknown)"
    elif failed:
        reason += " (failed, not charged)"
    amount_usd = price if status == "done" else 0.0
    if eid is not None and ctx.store:
        ctx.store.finish_usage_event(eid, status=status, amount_usd=amount_usd, artifact_ids=ids, reason=reason)
    else:
        ctx.usage_event(kind="paid_call", tool=name, amount_usd=amount_usd, reason=reason,
                        artifact_ids=ids, status=status, call_id=key)
