"""#391 + #383: the budget + progress driven agent loop (feature flag agent.budget_loop).

Replaces the fixed step count: a run stops on done (after the #383 goal self-check), budget
(tokens / credits / wall time), stuck (no progress), the hard cap (300 by default, always
announced), user stop or error. Every step is checkpointed server-side through RunStore under a
DB lease, so a restart or a "continue" resumes from the last step without repeating paid calls.
"""
from __future__ import annotations

import asyncio
from asyncio import to_thread
from collections import Counter
from hashlib import file_digest

import aiohttp
import json
import re
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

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
    skill_read_matches,
    skill_read_selector,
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
                "run_summary_indices": self.summary_indices, "artifacts": self.artifacts, "paid": self.paid,
                "blocks": self.blocks[-400:], "done": self.done, "budget": self.budget.snapshot(),
                "tracker": self.tracker.snapshot(), "compressions": self.compressions,
                "selfcheck_nudged": self.selfcheck_nudged, "window": self.window, "lang": self.lang,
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


_DESIGN_DOCUMENTS = ("DESIGN.md", "design-contract.md", "implementation-handoff.md", "tokens.css")


def _skill_read_data(content):
    # The provider prefixes a cache hit with a localized reminder. Decode only
    # that exact envelope for inspection, leaving the original tool turn intact.
    if isinstance(content, str) and content.startswith("[cached]"):
        from .local_llm import _CACHED_SKILL_NOTE
        for note in _CACHED_SKILL_NOTE.values():
            if content.startswith(note):
                content = content[len(note):]
                break
    return _parse_json(content) or {}


def _skill_action(fn):
    if fn.get("name") == "skill":
        return (_parse_json(fn.get("arguments")) or {}).get("action")


def _bundle_preview(fn):
    if fn.get("name") == "view_canvas":
        args = _parse_json(fn.get("arguments")) or {}
        if "skill_images" in args or "skill_image" in args:
            return args


def _matches_bundle_preview(args, data, active_skill):
    from ..api.mcp_tools.canvas import _preview_size, _sheet_sources, _skill_image_ref, _tile_background, _tile_source

    if "error" in data or "omitted" in data:
        return False
    if "skill_images" in args:
        if args.get("contact_sheet") is not True:
            return False
        try:
            if data.get("tile_background") != _tile_background(args):
                return False
            _, refs, _ = _sheet_sources({k: v for k, v in args.items() if k != "contact_sheet"})
        except ValueError:
            return False
        tiles = data.get("tiles")
        return (any(r["id"] == active_skill for r in refs)
                and isinstance(tiles, list) and len(tiles) == len(refs)
                and all(isinstance(t, dict) and t.get("skill_image") == r for t, r in zip(tiles, refs)))

    ref = args.get("skill_image")
    limit = args.get("max_px", 1024)
    if (not _skill_image_ref(ref) or ref["id"] != active_skill or data.get("skill_image") != ref
            or args.keys() - {"skill_image", "max_px", "contact_sheet"}
            or args.get("contact_sheet", False) is not False or "crop" in data or "tiles" in data
            or type(limit) is not int or not 0 < limit < 2**53):
        return False
    info = _tile_source(None, data, None)
    return ("source_width" in info and type(data.get("width")) is int and type(data.get("height")) is int
            and (data["width"], data["height"]) == _preview_size(info["source_width"], info["source_height"], limit))


def _preview_pixels(group, call):
    from .local_llm import _tool_image_parts, _TOOL_IMAGES_PREFIX

    if (len(group) != 3 or not call.get("id") or group[1].get("role") != "tool"
            or group[1].get("tool_call_id") != call["id"]):
        return False
    parts = _tool_image_parts(group[2])
    if (not parts or len(parts) != 2 or parts[0].get("text") != _TOOL_IMAGES_PREFIX + "view_canvas:"
            or not isinstance(parts[1], dict) or parts[1].get("type") != "image_url"):
        return False
    image = parts[1].get("image_url")
    url = image.get("url") if isinstance(image, dict) else None
    return isinstance(url, str) and re.match(r"data:image/[^;,]+;base64,.+", url) is not None


def _latest_bundle_preview(groups, folded, active_skill):
    """Keep the last standalone reference or board with its original returned pixels."""
    if not active_skill:
        return
    for index in reversed(range(len(groups))):
        group = groups[index]
        calls = group[0].get("tool_calls") or []
        for call in calls:
            fn = call.get("function") or {}
            if _skill_action(fn) == "save":
                return
            args = _bundle_preview(fn)
            if not args:
                continue
            # Detail inspections do not replace a whole source. A newer whole
            # preview, even a failed one, rules out replaying an earlier choice.
            if "skill_images" not in args and ("crop" in args or "tile_crops" in args):
                continue
            if index >= folded or len(calls) != 1 or not _preview_pixels(group, call):
                return
            data = _parse_json(group[1].get("content")) or {}
            if _matches_bundle_preview(args, data, active_skill):
                return index
            return

def _fit_bundle_preview(messages, groups, folded, active_skill, keep):
    """Recover a whole reference only from slots freed by folding its detail checks."""
    if not keep or not active_skill or not folded:
        return
    _, original = _groups(messages)
    index = _latest_bundle_preview(original, folded, active_skill)
    if index is None:
        return
    whole = original[index]
    if whole[-1] != groups[index][-1]:
        # Initial screenshot pruning ran before we knew which crops would
        # be summarized. Count every other later image against the same cap.
        source = _parse_json(whole[1]["content"])
        tiles = source.get("tiles", [source])
        remaining = [whole[-1]]
        for i in range(index + 1, len(original)):
            group = original[i]
            if i < folded and _folded_detail(group, tiles, active_skill):
                continue
            remaining.extend(group)
        if prune_images(remaining, keep)[0] != whole[-1]:
            return
    return index, whole


def _folded_detail(group, tiles, active_skill):
    from ..api.mcp_tools.canvas import _crop_geometry

    calls = group[0].get("tool_calls") or []
    if len(calls) != 1 or not _preview_pixels(group, calls[0]):
        return False
    call = calls[0]
    args = _bundle_preview(call.get("function") or {}) or {}
    ref = args.get("skill_image")
    if not isinstance(ref, dict) or ref.get("id") != active_skill or "crop" not in args:
        return False
    source = next((tile for tile in tiles if tile.get("skill_image") == ref), None)
    if not source:
        return False
    data = _parse_json(group[1].get("content")) or {}
    return ("error" not in data and "omitted" not in data and data.get("skill_image") == ref
            and all(data.get(k) == source[k] for k in ("source_width", "source_height") if k in source)
            and _crop_geometry(args, data) is not None)

def _text_lookup(fn):
    if fn.get("name") == "get_canvas":
        args = _parse_json(fn.get("arguments")) or {}
        if "find_text" in args or "required_text" in args:
            return args


def _text_reminder(args, content):
    # Keep only reading targets. Do not carry copy, dimensions or edit approval forward.
    note = {"omitted": "Recheck text in smaller batches before editing."}
    frames, width = args.get("ids"), args.get("preview_width")
    visible = args.get("exclude_hidden", False)
    field = "find_text" if "find_text" in args else "required_text"
    if (field == "find_text" or "preview_width" in args) and (type(width) is not int or not 64 <= width <= 512):
        return note
    if (args.keys() - {"ids", field, "preview_width", "page", "exclude_hidden"}
            or type(visible) is not bool
            or not isinstance(frames, list) or not 1 <= len(frames) <= 12):
        return note
    from ..api.mcp_tools.canvas import _confirmed_font_sizes, _confirmed_frame_search, _distinct_shape_ids

    data = _parse_json(content) or {}
    if (not _distinct_shape_ids(frames) or "error" in data or data.get("cancelled")
            or data.get("status") not in (None, "ok", "success") or data.get("ok") is False
            or data.get("success") is False or data.get("exclude_hidden", False) is not visible):
        return note
    if field == "required_text":
        from ..api.mcp_tools.canvas import _confirmed_text_coverage, _valid_copy_terms

        terms = args.get(field)
        try:
            if not visible or not _valid_copy_terms(terms) or not _confirmed_text_coverage(args, data):
                return note
        except UnicodeEncodeError:
            return note
        # A carousel may distribute copy across frames. Only point back to
        # queries with no whole layer anywhere in this visible selection.
        rows = data["text_coverage"]
        for j in range(len(terms)):
            if not any(row["exact"][j] for row in rows):
                partial = any(row["partial"][j] for row in rows)
                key = "substring_only_terms" if partial else "no_visible_layer_match_terms"
                note.setdefault(key, []).append(j + 1)
        if width is not None:
            sizes = ((px, i, j) for i, row in enumerate(rows, 1)
                     for j, px in enumerate(row["font_px"], 1) if px is not None)
            if smallest := min(sizes, default=None):
                note.update(smallest_exact_frame=smallest[1], term=smallest[2])
    else:
        if (not isinstance(args[field], str) or not args[field].strip()
                or not _confirmed_frame_search(frames, data, "text_hits")
                or not _confirmed_font_sizes(width, data)):
            return note
        hits = list(enumerate(data["text_hits"], 1))
        edges = [(edge["gap_px"], i, edge["side"]) for i, hit in hits if (edge := hit.get("nearest_edge"))]
        if edges:
            _, frame, side = min(edges)
            note.update(recheck_frame=frame, side=side)
        # Unfiltered font measurements can include hidden variants.
        if visible:
            fonts = ((px, i) for i, hit in hits for px in hit["font_px"].values())
            if smallest := min(fonts, default=None):
                note["smallest_font_frame"] = smallest[1]
    if len(note) > 1:
        note["omitted"] = "Recheck before edits. 1-based request order."
    return note


def _download_check(fn):
    if fn.get("name") == "get_canvas":
        args = _parse_json(fn.get("arguments")) or {}
        if "html_download" in args:
            return args


def _download_measurement(groups, *, live=False):
    """Validate the latest standalone HTML read for both history and delivery checks."""
    for index in reversed(range(len(groups))):
        group = groups[index]
        calls = group[0].get("tool_calls") or []
        for call in calls:
            fn = call.get("function") if isinstance(call, dict) else None
            if not isinstance(fn, dict):
                return
            args = _download_check(fn)
            if not args:
                continue
            # An ambiguous or failed attempt supersedes earlier measurements too.
            uid = call.get("id")
            if (len(calls) != 1 or len(group) != 2 or not isinstance(uid, str) or not uid.strip()
                    or group[1].get("role") != "tool"
                    or group[1].get("tool_call_id") != uid or args.get("html_download") is not True
                    or args.keys() - {"html_download", "ids", "page"}):
                return
            data = _parse_json(group[1].get("content")) or {}
            if live and "historical" in data:
                return
            page, info = data.get("page"), data.get("html_download")
            if (data.keys() - {"page", "html_download", "historical"} or not isinstance(info, dict)
                    or not isinstance(page, str) or not re.fullmatch(r"page:[a-zA-Z0-9_-]{1,128}", page)):
                return
            requested = args.get("page", page)
            if (not isinstance(requested, str) or not requested.strip()
                    or requested.startswith("page:") and requested != page):
                return
            sid, size, digest = info.get("id"), info.get("bytes"), info.get("sha256")
            if (not isinstance(sid, str) or not re.fullmatch(r"shape:[a-zA-Z0-9_-]{1,128}", sid)
                    or args.get("ids") != [sid] or type(size) is not int or not 0 < size < 2**53
                    or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)):
                return
            return index, uid, page, sid, size, digest


def _download_baseline(groups):
    """Keep the latest folded check as historical tool data, never as user instructions."""
    measurement = _download_measurement(groups)
    if not measurement:
        return
    index, uid, page, sid, size, digest = measurement
    # Replace any page name with the resolved id. Drop narration and arbitrary tool fields.
    query = {"ids": [sid], "page": page, "html_download": True}
    receipt = {"historical": "Baseline only. Inspect again after reopening.", "page": page,
               "html_download": {"id": sid, "bytes": size, "sha256": digest}}
    fn = {"name": "get_canvas", "arguments": json.dumps(query)}
    return index, [{"role": "assistant", "tool_calls": [{"type": "function", "id": uid, "function": fn}]},
                   {"role": "tool", "tool_call_id": uid, "content": json.dumps(receipt)}]


def _download_followup(messages: list[dict], lang: str) -> str:
    """Compare consecutive independent HTML checks, never inferring a reopen or a saved file."""
    if (len(messages) < 4 or messages[-1].get("role") != "tool"
            or messages[-2].get("role") != "assistant"):
        return ""
    current = _download_measurement([messages[-2:]], live=True)
    if not current:
        return ""
    _, current_id, page, sid, size, digest = current
    _, groups = _groups(messages[:-2])
    previous = _download_measurement(groups)
    if not previous:
        return ""
    index, uid, old_page, old_sid, old_size, old_digest = previous
    if (uid == current_id or (page, sid) != (old_page, old_sid)
            or any(m.get("role") == "user" for group in groups[index:] for m in group)):
        return ""
    if (size, digest) != (old_size, old_digest):
        return ("同页同图层的两次 HTML 下载检查结果不同。对照已确认的修改核实差异，不能声称文件未变。"
                "保留已批准版本，不要自行覆盖或付费重做。" if lang == "zh" else
                "The two HTML download checks differ for the same page and layer. Check against approved edits "
                "before delivery. Do not claim the file is unchanged, overwrite approved work or start paid work.")
    return ("同页同图层的两次 HTML 下载字节数与摘要一致。仅据此不能确认冷开、保存或呈现效果。"
            "不要重复相同检查。" if lang == "zh" else
            "The HTML byte count and digest match for the same page and layer. This alone cannot confirm "
            "reopening, saving or rendering. Do not repeat an identical check.")


def _row_check(fn):
    if fn.get("name") == "get_canvas":
        args = _parse_json(fn.get("arguments")) or {}
        if args.get("text_rows") or args.keys() & {"expected_rows", "expected_csv", "compare_rows_to"}:
            return args


def _row_reminder(message):
    # Row differences may contain arbitrary file text. Never truncate them
    # into plausible-looking cells or keep a stale rows_match flag.
    result = _parse_json(message.get("content")) or {}
    digest = result.get("csv_sha256")
    note = {"omitted": "Previous row check only. Recheck current cells without row_cursor."}
    if "error" not in result and isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest):
        note["csv_sha256"] = digest
    return note


def _csv_recheck(groups, folded, active_skill):
    """Keep the latest complete CSV check turn, never stale cells or a claim of completion."""
    if not active_skill:
        return
    for index in reversed(range(len(groups))):
        group = groups[index]
        calls = group[0].get("tool_calls") or []
        checks = []
        for call in calls:
            fn = call.get("function") or {}
            if _skill_action(fn) == "save":
                return
            args = _row_check(fn)
            if args:
                checks.append(args.get("expected_csv"))
        if not checks:
            continue
        # A newer check supersedes the old one even if it cannot be retained.
        # Only keep parallel layouts checked against the same installed file.
        ref = checks[0]
        if (index >= folded or len(checks) != len(calls) or len(group) != len(calls) + 1
                or not isinstance(ref, dict) or ref.get("id") != active_skill
                or any(other != ref for other in checks)):
            return
        pending = set()
        for call in calls:
            uid = call.get("id")
            if not isinstance(uid, str) or not uid.strip() or uid in pending:
                return
            pending.add(uid)
        turn = [group[0]]
        digest = None
        for reply in group[1:]:
            uid = reply.get("tool_call_id")
            if reply.get("role") != "tool" or not isinstance(uid, str) or uid not in pending:
                return
            pending.remove(uid)
            note = _row_reminder(reply)
            if "csv_sha256" not in note or (digest and note["csv_sha256"] != digest):
                return
            digest = note["csv_sha256"]
            turn.append({**reply, "content": json.dumps(note)})
        return index, turn


_PAGE_LINE = "- place_html: "


def _page_receipt(content):
    from .local_llm import _PAGE_RECHECK, _hidden_cell_targets, _table_reading_targets
    result = _parse_json(content) or {}
    sid = result.get("id")
    if ("error" in result or result.get("status") not in (None, "ok", "success")
            or result.get("success") is False or result.get("ok") is False or result.get("cancelled")
            or not isinstance(sid, str) or not re.fullmatch(r"shape:[a-zA-Z0-9_-]{1,128}", sid)):
        return {"omitted": "Placement unconfirmed. Inspect the canvas before retrying."}
    pending = {key: True for key in ("navigation_unverified", "tables_unverified", "copy_unverified",
                                     "images_unverified", "actions_unverified", "disclosure_review") if key in result}
    receipt = {"id": sid, **pending, "omitted": _PAGE_RECHECK}
    # Preserve only locations to reread. This can run twice: a shortened tool
    # reply may later enter a user-role summary. Never carry copy or reasons.
    limit = result.get("checked_copy_rows", 128)
    if "copy_unverified" not in pending and type(limit) is int and 1 <= limit <= 128:
        for key in ("currency_review", "time_review", "quantity_review", "copy_style_review"):
            review = result.get(key)
            if not isinstance(review, dict):
                continue
            rows, total = review.get("rows"), review.get("row_count")
            if (type(total) is not int or not 1 <= total <= limit or not isinstance(rows, list)
                    or len(rows) != min(8, total)):
                continue
            if key == "currency_review":
                rows = [item.get("row") if isinstance(item, dict) else item for item in rows]
            if all(type(n) is int and 1 <= n <= limit for n in rows) and rows == sorted(set(rows)):
                receipt[key] = {"row_count": total, "rows": rows}
    if review := _table_reading_targets(result):
        receipt["table_review"] = review
        receipt["rows_per_table"] = result["rows_per_table"]
        if result.get("table_header_checked") is True:
            receipt["table_header_checked"] = True
    if targets := _hidden_cell_targets(result):
        receipt["recheck_hidden_cells"] = targets
    return receipt


def _page_history(content):
    # This summary has user role. Keep neither markup nor a stale approval.
    receipt = _page_receipt(content)
    return _PAGE_LINE + json.dumps(receipt, separators=(",", ":"))


def _page_preview_followup(batch: list[dict], lang: str) -> str:
    """Only inspect the live dispatch slice, never a saved transcript or user turn."""
    from .local_llm import _tool_image_parts, _TOOL_IMAGES_PREFIX

    calls = batch[0].get("tool_calls") if batch else None
    if not isinstance(calls, list) or len(batch) <= len(calls) + 1:
        return ""
    # The provider appends each preview immediately after its own tool reply.
    # Keep the actual replies for the normal ID, status and review checks.
    replies = [batch[0]]
    index = 1
    for position, call in enumerate(calls, 1):
        if index >= len(batch) or batch[index].get("role") != "tool":
            return ""
        reply = batch[index]
        if not isinstance(call, dict) or call.get("id") != reply.get("tool_call_id"):
            return ""
        replies.append(reply)
        index += 1
        if index < len(batch) and (parts := _tool_image_parts(batch[index])):
            fn = call.get("function")
            label = f"{_TOOL_IMAGES_PREFIX}view_canvas (call {position} of {len(calls)}):"
            if (not isinstance(fn, dict) or fn.get("name") != "view_canvas" or parts[0].get("text") != label
                    or len(parts) not in (2, 3) or not all(isinstance(p, dict) and p.get("type") == "image_url"
                                                          for p in parts[1:])):
                return ""
            index += 1
    return _page_followup(replies, lang) if index == len(batch) else ""


def _page_followup(messages: list[dict], lang: str) -> str:
    """Allow parallel reads, but only confirmed placements can supply review flags."""
    start = len(messages)
    while start and messages[start - 1].get("role") == "tool":
        start -= 1
    if not start or start == len(messages) or messages[start - 1].get("role") != "assistant":
        return ""
    calls = messages[start - 1].get("tool_calls") or []
    if not isinstance(calls, list) or len(calls) != len(messages) - start:
        return ""
    requested, placements = set(), set()
    for call in calls:
        fn = call.get("function") if isinstance(call, dict) else None
        if not isinstance(fn, dict):
            return ""
        uid = call.get("id")
        if not isinstance(uid, str) or not uid.strip() or uid in requested:
            return ""
        requested.add(uid)
        if fn.get("name") == "place_html":
            placements.add(uid)
        elif fn.get("name") not in ("get_canvas", "view_canvas") and _skill_action(fn) != "read":
            return ""
    replies = [m.get("tool_call_id") for m in messages[start:]]
    if not placements or not all(isinstance(uid, str) for uid in replies) or set(replies) != requested:
        return ""

    flags = set()
    for message in messages[start:]:
        if message["tool_call_id"] not in placements:
            continue
        receipt = _page_receipt(message.get("content"))
        if "id" in receipt:
            flags.update(receipt)
    # No tool values or page text in the system instruction.
    zh = lang == "zh"
    checks = []
    if flags.intersection(("currency_review", "time_review", "quantity_review")):
        checks.append("按提示行核对各语言的数字、单位和对应条件。" if zh else
                      "Check flagged rows across languages for values, units and conditions. ")
    if flags.intersection(("copy_unverified", "tables_unverified", "images_unverified")):
        checks.append("对照已确认来源复查未核实的文案、表格或图片。" if zh else
                      "Compare unverified copy, tables or images with approved sources. ")
    if flags.intersection(("copy_style_review", "disclosure_review", "recheck_hidden_cells")):
        checks.append("检查重要信息是否被隐藏或折叠，尤其在窄屏上。核对导出稿的文字与底色对比。" if zh else
                      "Check for hidden or collapsed information, especially on narrow screens. "
                      "Check text contrast against the exported background. ")
    if "table_review" in flags:
        checks.append("按标记位置查看宽窄版，确认相邻列能分开读、长词没被截断。行列号只供定位。" if zh else
                      "Inspect marked pairs for run-together text and long tokens for clipping at both widths. "
                      "Coordinates are reading targets only. ")
    if flags.intersection(("navigation_unverified", "actions_unverified")):
        checks.append("复查各尺寸入口与目标，区分静态检查与实际操作。" if zh else
                      "Recheck controls and destinations at each width. Distinguish static checks from interaction. ")
    if not checks:
        return ""
    if placements != requested:
        checks.append("并行读取可能早于放置。核对当前页面后再判断。" if zh else
                      "Parallel reads may predate placement. Check the current page before judging it. ")
    return "".join(checks) + (
        "网页已放置。保留已批准版本，不重复放置同一稿或付费重做。只做获准的检查，无法确认时如实说明，遵循指定回复格式。" if zh else
        "Preserve approved versions. Do not duplicate unchanged pages or start paid work. Only perform authorized checks. "
        "Disclose uncertainty and follow the requested reply format.")


def _summary_parts(groups, previous):
    previous_lines = [line for summary in previous for line in summary["content"].partition("\n")[2].split("\n")]
    answers = [line for line in previous_lines if line.startswith(_ASK_ANSWER_LINE)]
    lines = [line for line in previous_lines if not line.startswith(_ASK_ANSWER_LINE)]
    for g in groups:
        asks = {}
        skill_reads = set()
        skill_saves = set()
        omitted_results = set()
        previews = set()
        pages = set()
        for m in _hide_unanswered_ask_choices(list(g)):
            if m.get("role") == "assistant":
                for tc in m.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    name = fn.get("name")
                    if _is_ask_user(name) and tc.get("id"):
                        asks[tc["id"]] = fn
                        lines.append("- ask_user")
                    else:
                        if name == "place_html":
                            if tc.get("id"):
                                pages.add(tc["id"])
                            continue
                        if _text_lookup(fn):
                            omitted_results.add(tc.get("id"))
                            lines.append("- get_canvas: Text search omitted. Recheck the current layout.")
                            continue
                        if _download_check(fn):
                            omitted_results.add(tc.get("id"))
                            lines.append("- get_canvas: HTML bytes omitted. Inspect again before comparing.")
                            continue
                        if _bundle_preview(fn):
                            previews.add(tc.get("id"))
                            lines.append("- view_canvas: Reference preview omitted. Recheck sources before choosing.")
                            continue
                        # Never promote cell text or a partial source binding into the user summary.
                        if _row_check(fn):
                            if tc.get("id"):
                                omitted_results.add(tc["id"])
                            lines.append("- get_canvas: Rows omitted. Recheck against the source.")
                            continue
                        if name == "export_artboard":
                            args = _parse_json(fn.get("arguments")) or {}
                            if "keep_visible" in args:
                                # Old crop coordinates do not belong in a user-role summary.
                                omitted_results.add(tc.get("id"))
                                lines.append("- export_artboard: Recheck protected details after edits.")
                                continue
                            if args.keys() & {"required_text", "required_rows", "absent_text"}:
                                # Both the request and a failed check can quote superseded copy.
                                omitted_results.add(tc.get("id"))
                                lines.append("- export_artboard: Copy checks omitted. Recheck the current brief and board.")
                                continue
                        action = _skill_action(fn)
                        if action == "save":
                            # This summary is a user message. A proposed brief can be stale or unsaved.
                            if tc.get("id"):
                                skill_saves.add(tc["id"])
                            lines.append("- skill(save)")
                            continue
                        if tc.get("id") and action == "read":
                            skill_reads.add(tc["id"])
                        arguments = " ".join(str(fn.get("arguments") or "").split())
                        lines.append(f"- {name}({arguments[:120]})")
            elif m.get("role") == "tool":
                c = str(m.get("content") or "")
                ask = asks.get(m.get("tool_call_id"))
                if ask:
                    answers.extend(_summarize_ask_answers(ask, c))
                    continue
                if m.get("tool_call_id") in pages:
                    lines.append(_page_history(m.get("content")))
                    continue
                uid = m.get("tool_call_id")
                if uid in omitted_results or uid in previews:
                    continue
                # Never put an orphaned inspection or placement reply into a user-role summary.
                if (previews or omitted_results or pages) and not any(c.get("id") == uid for c in g[0].get("tool_calls") or []):
                    continue
                if m.get("tool_call_id") in skill_saves:
                    receipt = _parse_json(m.get("content")) or {}
                    sid = receipt.get("id")
                    if receipt.get("saved") and "error" not in receipt:
                        # Keep the resolved slug so same-name installations remain distinguishable.
                        label = f" (id={sid})" if isinstance(sid, str) and re.fullmatch(r"[\w-]{1,128}", sid) else ""
                        lines.append(f"  → Skill saved{label}.")
                    else:
                        lines.append("  → Skill save unconfirmed. Check the installed version.")
                    continue
                if m.get("tool_call_id") in skill_reads:
                    data = _skill_read_data(m.get("content"))
                    if ((c.lstrip().startswith(("{", "[cached]")) and c.endswith("…[compressed]"))
                            or "omitted" in data or "match_offsets" in data
                            or data.get("kind") == "image"
                            or data.get("path") and isinstance(data.get("content"), str)):
                        # A prefix may end mid-value and is not a user instruction.
                        lines.append("  → Skill file omitted. Re-read the source before using its values.")
                        continue
                    if (data.get("path") in _DESIGN_DOCUMENTS or isinstance(data.get("design_review"), dict)
                            or (not data.get("path") and ("instructions" in data or "content" in data))
                            or c.startswith("[cached]")):
                        # This summary is a user message. Don't turn superseded or
                        # over-budget package prose into apparent user directions.
                        lines.append("  → Skill reference omitted.")
                        continue
                lines.append("  → " + " ".join(c.split())[:160])
    return answers, lines


def _answer_records(answers, cap=_SUMMARY_CAP):
    for line in dict.fromkeys(reversed(answers)):
        record = _parse_json(line.removeprefix(_ASK_ANSWER_LINE))
        core = line
        if record and "option_reasons" in record:
            del record["option_reasons"]
            record.pop("option_reasons_partial", None)
            core = _ASK_ANSWER_LINE + json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        size = text_tokens(core + "\n")
        # An option label can exceed the entire summary. Keep the selected
        # IDs, user notes and review binding together instead of cutting text.
        if size > cap and record and isinstance(record.get("selected"), list):
            for choice in record["selected"]:
                if isinstance(choice, dict) and "label" in choice:
                    del choice["label"]
                    record["labels_omitted"] = True
            short = _ASK_ANSWER_LINE + json.dumps(record, ensure_ascii=False, separators=(",", ":"))
            cost = text_tokens(short + "\n")
            if cost < size:
                core, size = short, cost
        yield core, line, size


def _fit_option_reasons(core: str, full: str, budget: int, *, selected: bool) -> str:
    """Keep complete edits to the chosen direction before feedback on alternatives."""
    if core == full:
        return full
    original = _parse_json(full.removeprefix(_ASK_ANSWER_LINE)) or {}
    reasons = original.get("option_reasons")
    if not isinstance(reasons, list) or not reasons:
        return core

    if not all(isinstance(r, dict) and isinstance(r.get("id"), str) for r in reasons):
        return core
    can_restore = not selected or all(r.get("selected") is True for r in reasons)
    if can_restore and text_tokens(full + "\n") <= budget:
        return full

    record = _parse_json(core.removeprefix(_ASK_ANSWER_LINE))
    if not record:
        return core
    # Retain the original option order and never turn a truncated instruction
    # into a different request. The omission marker survives subsequent folds.
    record["option_reasons_partial"] = True
    kept = {r["id"]: r for r in record.get("option_reasons", [])}
    best = core
    for reason in reasons:
        if reason.get("selected") is not selected:
            continue
        variants = [(reason, record)]
        if selected:
            # Keep the label on the selection when possible. Only trade that
            # label for a complete edit to the same option, never to a sibling.
            edit = {k: v for k, v in reason.items() if k != "label"}
            if "label" in reason:
                variants.append((edit, record))
            choices = record.get("selected")
            if isinstance(choices, list):
                trimmed = [{k: v for k, v in c.items() if k != "label"}
                           if isinstance(c, dict) and c.get("id") == reason["id"] else c for c in choices]
                if trimmed != choices:
                    variants.append((edit, {**record, "selected": trimmed, "labels_omitted": True}))
        for variant, row in variants:
            kept[reason["id"]] = variant
            row["option_reasons"] = [kept[r["id"]] for r in reasons if r["id"] in kept]
            candidate = _ASK_ANSWER_LINE + json.dumps(row, ensure_ascii=False, separators=(",", ":"))
            if text_tokens(candidate + "\n") <= budget:
                best, record = candidate, row
                break
            del kept[reason["id"]]
    return best


def _summarize(groups: list[list[dict]], *, previous: tuple[dict, ...] = (), cap: int = _SUMMARY_CAP) -> str:
    from .local_llm import truncate_to_tokens
    # Fit complete choices first. A fixed fraction can drop the first question
    # of a card even when all its answers fit alongside the recent tool steps.
    answers, lines = _summary_parts(groups, previous)
    records = list(_answer_records(answers, cap))
    retained = {}
    for core, line, size in records:
        if size <= cap:
            retained[line] = (core, size)
            cap -= size
    if len(retained) < len(records):
        # A newer label can crowd out an entire earlier decision. Reclaim
        # label space without evicting any answer that already fit.
        compact = list(_answer_records(answers, cap=0))
        for core, line, size in compact:
            if line in retained and size < retained[line][1]:
                cap += retained[line][1] - size
                retained[line] = (core, size)
        for core, line, size in compact:
            if line not in retained and size <= cap:
                retained[line] = (core, size)
                cap -= size
        # Restore labels before optional reasons, newest decisions first.
        for core, line, size in records:
            if line in retained and size - retained[line][1] <= cap:
                cap -= size - retained[line][1]
                retained[line] = (core, size)
    # Reserve chosen edits across all cards before spending any room on
    # rejected alternatives, even when the latter were discussed more recently.
    for selected in (True, False):
        for _, full, _ in records:
            if full not in retained:
                continue
            core, size = retained[full]
            line = _fit_option_reasons(core, full, size + cap, selected=selected)
            if line != core:
                cost = text_tokens(line + "\n")
                retained[full] = (line, cost)
                cap -= cost - size
    answer_lines = [retained[full][0] for _, full, _ in records if full in retained]
    kept = []
    # Give newly folded results room even after the previous summary filled its budget.
    for line in reversed(lines):
        size = text_tokens(line + "\n")
        if size > cap:
            if not kept and not line.startswith(_PAGE_LINE):
                kept.append(truncate_to_tokens(line, cap))
            break
        kept.append(line)
        cap -= size
    return "\n".join([*reversed(answer_lines), *reversed(kept)])


def _keeps_answer_details(answers, summary):
    """Permit label savings only for choices with their own user correction."""
    def details(line):
        row = _parse_json(line.removeprefix(_ASK_ANSWER_LINE))
        if not row:
            return line
        reasons = row.get("option_reasons", [])
        choices = row.get("selected", [])
        if not isinstance(reasons, list) or not isinstance(choices, list):
            return line
        edits = [r.get("id") for r in reasons if isinstance(r, dict) and r.get("selected") is True]
        for choice in choices + reasons:
            if isinstance(choice, dict) and choice.get("id") in edits:
                choice.pop("label", None)
        row.pop("labels_omitted", None)
        row.pop("option_reasons_partial", None)
        return row

    kept = [details(line) for line in summary.split("\n") if line.startswith(_ASK_ANSWER_LINE)]
    return kept == [details(line) for line in reversed(dict.fromkeys(reversed(answers)))]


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


def _complete_file(reads):
    """Check one file in read order. Offsets are JavaScript UTF-16 units."""
    offset, total = 0, None
    for _, requested, data in reversed(reads):
        text = data.get("content")
        if ("error" in data or "omitted" in data or requested != offset
                or not isinstance(text, str) or not text):
            return False
        if "offset" not in data:
            return len(reads) == 1 and not data.keys() & {"has_more", "next_offset", "total_chars"}
        if total is None:
            total = data.get("total_chars")
        if (type(data.get("total_chars")) is not int or data["total_chars"] != total
                or type(data["offset"]) is not int or data["offset"] != offset):
            return False
        offset += len(text.encode("utf-16-le", errors="surrogatepass")) // 2
        more = offset < total
        if (offset > total or data.get("has_more") is not more
                or (more and type(data.get("next_offset")) is not int)
                or data.get("next_offset") != (offset if more else None)):
            return False
    return offset == total


def _indexed_guide(data):
    # Require the opening index. A later section may list only a subset of the references.
    # The reader indexes open Markdown tasks across the source. As with
    # image guides, keep the original tool replies only after a complete read.
    offset = data.get("first_unchecked_offset")
    if type(offset) is int and offset >= 0:
        total = data.get("total_chars")
        if total is None:
            total = len(data["content"].encode("utf-16-le", errors="surrogatepass")) // 2
        if offset < total:
            return True
    images = data.get("image_paths")
    return isinstance(images, list) and images and all(isinstance(p, str) and p.strip() for p in images)


def _guide_targets(data):
    links = data.get("guide_line_offsets")
    if not isinstance(links, dict):
        return []
    return [path for path, offset in links.items()
            if isinstance(path, str) and path.lower().endswith(".md") and type(offset) is int and offset >= 0]


def _image_revision_starts(groups):
    """Find the latest observed change per installation, including other sources on a board."""
    from .local_llm import _skill_image_index

    # A guide can sit between two SKILL.md reads. Establish the boundary
    # before choosing its pages, even when the old root was superseded.
    latest = {}
    changed = {}
    for index in reversed(range(len(groups))):
        group = groups[index]
        for call in reversed(group[0].get("tool_calls") or []):
            fn = call.get("function") or {}
            if fn.get("name") != "skill":
                continue
            args = _parse_json(fn.get("arguments")) or {}
            if args.get("action") == "save":
                return changed
            if args.get("action") != "read" or args.get("path") or "find_text" in args:
                continue
            uid = call.get("id")
            replies = [m for m in group[1:] if m.get("role") == "tool" and m.get("tool_call_id") == uid]
            if not uid or len(replies) != 1:
                continue
            data = _skill_read_data(replies[0].get("content"))
            key = data.get("id")
            if not isinstance(key, str) or not key or key in changed:
                continue
            if not skill_read_matches(skill_read_selector(args), data):
                continue
            inventory = _skill_image_index(data)
            if inventory is None:
                continue
            if key in latest and latest[key][0] != inventory:
                changed[key] = max(latest[key][1], index + 1)  # Never split a mixed-version batch.
            else:
                latest[key] = inventory, index
    return changed


def _stale_previews(groups, changed):
    """Locate previews referencing an outdated image inventory. A sheet's pixels are indivisible."""
    stale = set()
    for index in range(max(changed.values(), default=0)):
        for call in groups[index][0].get("tool_calls") or []:
            args = _bundle_preview(call.get("function") or {})
            if not args:
                continue
            refs = args.get("skill_images")
            if not isinstance(refs, list):
                refs = [args.get("skill_image")]
            if any(isinstance(ref, dict) and isinstance(ref.get("id"), str)
                   and index < changed.get(ref["id"], 0) for ref in refs):
                stale.add(index)
                break
    return stale


def _design_reads(groups, folded, active_skill, available, image_tokens, *, image_start=None):
    """Keep complete read exchanges under their original tool role, never as user instructions.

    Recent reads supersede the same page. Keep a parallel design read as
    one original turn only if every call qualifies. Never split its replies.
    """
    if not active_skill or available <= 0:
        return set()
    from .local_llm import _design_revision, _file_revision, _skill_text_files

    design_version = ""
    primary, extra, sources, guides = [], [], [], []
    briefs, openings, linked = [], {}, set()
    files = {}
    roots = {}

    def fit():
        # A later example or theme override can displace the brief and the
        # defaults it points to. Promote only whole, eligible exchanges.
        reads = primary + extra
        if linked:
            reads.sort(key=lambda i: linked.isdisjoint(openings[i]))
        return _fit_design_reads(briefs + reads + sources + guides, files, roots, groups,
                                 folded, available, image_tokens)

    if image_start is None:
        image_start = _image_revision_starts(groups).get(active_skill, 0)
    listed_files = None
    seen_pages = set()
    seen_docs = set()
    complete_docs = set()
    revisions = {}
    for index in reversed(range(len(groups))):
        group = groups[index]
        calls = group[0].get("tool_calls") or []
        pages = []
        records = []
        targets = []
        entry = None
        # Parallel replies can arrive in a different order. Keep the original
        # turn intact and require a unique tool reply for every call.
        replies = {m["tool_call_id"]: m for m in group[1:]
                   if m.get("role") == "tool" and isinstance(m.get("tool_call_id"), str)}
        for call in reversed(calls):
            fn = call.get("function") or {}
            if fn.get("name") != "skill":
                continue
            args = _parse_json(fn.get("arguments")) or {}
            if args.get("action") == "save":
                return fit()
            lookup = "find_text" in args
            if args.get("action") != "read":
                continue
            path = args.get("path") or ""
            offset = args.get("offset", 0)
            if not isinstance(path, str) or (path and listed_files is not None and path not in listed_files):
                continue
            structured = bool(path) and path not in _DESIGN_DOCUMENTS
            if structured and (not path.lower().endswith((".csv", ".json", ".yaml", ".yml", ".md"))
                               or (path, 0) in seen_pages):
                continue  # Do not mix earlier file versions into the newest read.
            superseded = path in complete_docs or (path, offset) in seen_pages
            if type(offset) is not int or offset < 0 or (path and superseded):
                continue
            selector = skill_read_selector(args)
            # An explicit request supersedes that page even if the latest
            # exchange was parallel or incomplete. Resolve aliases below.
            if selector == active_skill and not lookup:
                seen_pages.add((path, offset))
            if len(group) != len(calls) + 1:
                continue
            uid = call.get("id")
            if not isinstance(uid, str) or not uid or uid not in replies:
                continue
            reply = replies[uid]
            data = _skill_read_data(reply.get("content"))
            # A display name can belong to multiple installations. The reader's
            # resolved id is authoritative, including for name-based cache hits.
            if data.get("id") != active_skill or not skill_read_matches(selector, data):
                continue
            if not path:
                # Even a superseded root can record a deletion between two
                # editions. Apply it only to earlier reads of this installation.
                directory = _skill_text_files(data)
                if directory is not None:
                    listed_files = directory if listed_files is None else listed_files & directory
                if superseded:
                    continue
            if index < image_start and (not path or data.get("image_paths")):
                continue
            if lookup:
                # A lookup can reveal a revision change but has no page content.
                # Never count it as reading page zero or replay it as a brief.
                if (path and data.get("path") == path and isinstance(data.get("match_offsets"), list)
                        and "error" not in data and "omitted" not in data):
                    if path == "DESIGN.md" and not design_version:
                        design_version = _design_revision(data)
                    revision = data.get("file_revision")
                    if isinstance(revision, str) and revision:
                        revisions.setdefault(path, revision)
                continue
            seen_pages.add((path, offset))
            # The same installation and offsets can now point at different
            # text. Do not pair an old tail with the new first page or vice versa.
            if ((data.get("path") or "") == path
                    and (isinstance(data.get("content"), str) or not path and isinstance(data.get("instructions"), str))
                    and "error" not in data and "omitted" not in data):
                revision = _file_revision(data)
                if revisions.setdefault(path, revision) != revision:
                    complete_docs.add(path)
                    continue
            if "error" in data or "omitted" in data or data.get("offset", 0) != offset:
                continue
            if path:
                if data.get("path") != path or not isinstance(data.get("content"), str):
                    continue
            else:
                # SKILL.md has no path. A short brief returns instructions,
                # while a paged one returns content and its original offset.
                whole = not offset and (isinstance(data.get("design_review"), dict)
                                        or isinstance(data.get("instructions"), str))
                page = data.get("offset") == offset and isinstance(data.get("content"), str)
                if data.get("path") or not (whole or page):
                    continue
            # A root read can embed the same brief as a separate DESIGN.md
            # call. Preserve whole tool turns, never splice old and new copy.
            version = _design_revision(data)
            if version:
                if design_version and design_version != version:
                    continue
                design_version = version
            # A complete reread can replace a longer edition, including its old tail pages.
            # Walk newest first so a newer partial read still keeps its other sections.
            if not offset and ("offset" not in data or data.get("has_more") is False):
                complete_docs.add(path)
            if structured:
                records.append((path, offset, data))
            elif not offset:
                targets.extend(_guide_targets(data))
            review = data.get("design_review")
            if not path and not offset and isinstance(review, dict) and review.get("path") in _DESIGN_DOCUMENTS:
                entry = review
            pages.append((uid, path, offset))

        # Charge the whole assistant/tool exchange once. A mixed or stale
        # batch still supersedes older pages, but cannot be replayed intact.
        if not pages or len({uid for uid, _, _ in pages}) != len(calls):
            continue
        for target in targets:
            roots.setdefault(target, index)
        for path, offset, data in records:
            files.setdefault(path, []).append((index, offset, data))
        docs = {path for _, path, offset in pages if path or offset == 0}
        if entry:
            for key in ("path", "tokens", "checklist", "handoff"):
                if entry.get(key) in _DESIGN_DOCUMENTS:
                    linked.add(entry[key])
        if index < folded:
            if entry:
                bucket = briefs
            elif len(records) < len(pages):
                openings[index] = {path for _, path, offset in pages if not offset}
                bucket = primary if docs - seen_docs else extra
            else:
                bucket = guides if any(p.lower().endswith(".md") for p in docs) else sources
            bucket.append(index)
        seen_docs.update(docs)
    return fit()


def _fit_design_reads(candidates, files, roots, groups, folded, available, image_tokens):
    # Follow only links from an accepted read. Remember the introducing
    # turn so a large guide cannot disappear while its appendix survives.
    complete = {path for path, reads in files.items() if _complete_file(reads)}
    parents = dict(roots)
    for path in files:
        if path in complete and path.lower().endswith(".md") and _indexed_guide(files[path][-1][2]):
            parents[path] = None  # independently eligible image guide or checklist
    pending = list(parents)
    for path in pending:
        if path in complete:
            index, _, first = files[path][-1]
            for target in _guide_targets(first):
                if target not in parents:
                    parents[target] = index
                    pending.append(target)

    # One turn may contain pages from multiple files. Link consecutive turns
    # for each file so that a missing page or a tight budget drops the whole set.
    links = {}
    incomplete = set()
    for path, reads in files.items():
        indices = [i for i, _, _ in reads if i < folded]
        if path not in complete or (path.lower().endswith(".md") and path not in parents):
            incomplete.update(indices)
        parent = parents.get(path)
        if indices and parent is not None and parent < folded:
            links.setdefault(indices[-1], []).append(parent)
        # Recent turns contribute pages but are already paid for in the tail.
        for a, b in zip(indices, indices[1:]):
            links.setdefault(a, []).append(b)
            links.setdefault(b, []).append(a)

    # A rejected appendix must leave its parent eligible on its own.
    costs = {}
    keep = set()
    for index in candidates:
        if index in keep:
            continue
        pending = [index]
        batch = set()
        while pending:
            current = pending.pop()
            if current not in batch and current not in keep:
                batch.add(current)
                pending.extend(links.get(current, ()))
        if incomplete.isdisjoint(batch):
            for i in batch:
                if i not in costs:
                    costs[i] = messages_tokens(groups[i], image_tokens)
            cost = sum(costs[i] for i in batch)
            if cost <= available:
                keep.update(batch)
                available -= cost
    return keep


def _canvas_listing(group):
    """Only a standalone canvas listing, never a targeted check, edit or user reply."""
    calls = group[0].get("tool_calls") or []
    if len(group) != 2 or len(calls) != 1 or group[1].get("role") != "tool":
        return False
    call = calls[0]
    fn = call.get("function") or {}
    if fn.get("name") != "get_canvas" or not call.get("id") or call["id"] != group[1].get("tool_call_id"):
        return False
    args = _parse_json(fn.get("arguments"))
    return isinstance(args, dict) and args.keys() <= {"page", "offset", "limit"}


def _listing_page(group, budget):
    from .local_llm import _canvas_page
    args = _parse_json(group[0]["tool_calls"][0]["function"]["arguments"])
    page = _canvas_page(group[1]["content"], args.get("offset", 0), token_limit=budget)
    return {**group[1], "content": page} if page is not None else None


def _has_ask(group):
    return any(_is_ask_user((c.get("function") or {}).get("name")) for c in group[0].get("tool_calls") or [])


def _answered_card(group):
    """Only fold a complete, standalone question and its own reply."""
    calls = group[0].get("tool_calls") or []
    if len(group) != 2 or len(calls) != 1 or not _has_ask(group):
        return False
    uid = calls[0].get("id")
    reply = group[1]
    if not uid or reply.get("role") != "tool" or reply.get("tool_call_id") != uid:
        return False
    content = reply.get("content")
    return isinstance(content, str) and bool(_summarize_ask_answers(calls[0]["function"], content))


def _omit_placed_html(group):
    """Only compact answered calls in the model history. Keep parallel results intact."""
    answered = {m.get("tool_call_id") for m in group[1:] if m.get("role") == "tool"}
    calls = []
    for call in group[0].get("tool_calls") or ():
        fn = call.get("function") or {}
        if fn.get("name") == "place_html" and call.get("id") and call["id"] in answered:
            omitted = '{"omitted":"Page source omitted from history. Do not replay."}'
            if len(str(fn.get("arguments") or "")) > len(omitted):
                call = {**call, "function": {**fn, "arguments": omitted}}
        calls.append(call)
    return [{**group[0], "tool_calls": calls}, *group[1:]] if calls else group


def _detail_reminder(args, content):
    """Keep a bounded viewing target in the matching tool reply, never a delivery receipt."""
    note = {"omitted": "Export receipt omitted. Recheck this board before delivery."}
    data = _parse_json(content) or {}
    crop = data.get("detail_crop")
    if (data.get("status") != "done" or data.get("format") != "png" or "error" in data
            or data.get("success") is False or data.get("ok") is False or data.get("detail_checked") is not True
            or not isinstance(args.get("id"), str) or not args["id"] or data.get("id") != args["id"]
            or not isinstance(crop, dict) or crop.keys() != {"x", "y", "width", "height"}):
        return note
    for axis, extent in (("x", "width"), ("y", "height")):
        start, size, limit = crop[axis], crop[extent], args.get(extent)
        if (any(type(v) is not int for v in (start, size, limit, data.get(extent)))
                or limit != data[extent] or start < 0 or size < 1 or start + size > limit or limit >= 2**53):
            return note
    note["detail_crop"] = crop
    # Keep this whole note below the 60-token cutoff even on a second fit.
    for key in ("required_image_covered", "required_detail_covered", "required_detail_overlap"):
        if data.get(key) is True:
            note[key] = True
            break
    return note


def _shorten_result(message, history=()):
    # The last batch may be too large even after folding everything else.
    # Match only this result's call, including in a batch with other tools.
    if message.get("role") == "tool" and (uid := message.get("tool_call_id")):
        batch = next((m for m in reversed(history) if m.get("role") == "assistant"), {})
        match = next((c.get("function") or {} for c in batch.get("tool_calls") or () if c.get("id") == uid), {})
        if match.get("name") == "export_artboard":
            args = _parse_json(match.get("arguments")) or {}
            if "keep_visible" in args:
                if sum(c.get("id") == uid for c in batch["tool_calls"]) != 1:
                    args = {}
                note = _detail_reminder(args, message["content"])
                return {**message, "content": json.dumps(note, separators=(",", ":"))}
            if args.keys() & {"required_text", "required_rows", "absent_text"}:
                # A truncated success or error can look like a current delivery receipt.
                note = {"omitted": "Recheck current copy and export status. Do not repeat unchanged exports."}
                return {**message, "content": json.dumps(note)}
        if match.get("name") == "place_html":
            return {**message, "content": json.dumps(_page_receipt(message["content"]), separators=(",", ":"))}
        if lookup := _text_lookup(match):
            if sum(c.get("id") == uid for c in batch["tool_calls"]) != 1:
                lookup = {}
            return {**message, "content": json.dumps(_text_reminder(lookup, message["content"]), separators=(",", ":"))}
        if _download_check(match):
            return {**message, "content": '{"omitted":"Inspect HTML download again."}'}
        if _bundle_preview(match):
            note = "Reference omitted. Preview the source again before choosing."
            return {**message, "content": json.dumps({"omitted": note})}
        if _row_check(match):
            return {**message, "content": json.dumps(_row_reminder(message))}
        if _skill_action(match) == "read":
            data = _skill_read_data(message["content"])
            if "error" not in data and any(k in data for k in ("content", "instructions", "design_review")):
                note = "Skill page omitted. Re-read the same page with a smaller limit before using it."
                return {**message, "content": json.dumps({"omitted": note})}
    from .local_llm import truncate_to_tokens
    content = message["content"]
    return {**message, "content": truncate_to_tokens(content, max(50, text_tokens(content) // 2)) + " …[compressed]"}


def compress(messages: list[dict], *, window: int, policy: RunPolicy,
             summary_indices: Optional[list[int]] = None, active_skill: str = "") -> tuple[list[dict], bool]:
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
    previous = tuple(m for i, m in enumerate(head) if i in positions)
    head = [m for i, m in enumerate(head) if i not in positions]
    row = {"role": "user", "content": f"{_SUMMARY_HEAD}\n"}
    header = message_tokens(row, img)
    # Fold exchanges from earlier image inventories now. If the old root
    # vanishes but its guide stays verbatim, a second fold can revive it.
    changed = _image_revision_starts(groups)
    image_start = changed.get(active_skill, 0)
    stale = _stale_previews(groups, changed)
    preview_start = max(image_start, max(stale, default=-1) + 1)
    keep = min(policy["verbatim_steps"], len(groups) - preview_start)
    # A tighter fit can fold more steps. Measure each new card only once.
    measured = 0
    answer_sizes = {}
    while True:
        old, recent = groups[:-keep] if keep else groups, groups[-keep:] if keep else []
        tail = [m for g in recent for m in g]
        room = limit - messages_tokens(head + tail, img)
        cards = [g for g in old[measured:] if _has_ask(g)]
        answers, _ = _summary_parts(cards, previous if not measured else ())
        measured = len(old)
        answer_sizes.update((line, size) for _, line, size in _answer_records(answers) if size <= _SUMMARY_CAP)
        answer_room = header + min(_SUMMARY_CAP, sum(answer_sizes.values())) if answer_sizes else 0
        # An oversized card can fill the window with unchosen options and
        # leave only a JSON prefix of the answer. Fold the pair as one unit.
        if keep == 1 and room < 0 and _answered_card(recent[0]):
            keep = 0
            continue
        # A self-contained page can exceed the entire window in the assistant
        # arguments alone. Shortening the tool reply would lose the receipt.
        if keep == 1 and room < answer_room:
            tail = _omit_placed_html(recent[0])
            room = limit - messages_tokens(head + tail, img)
        if room >= answer_room or keep <= 1:
            break
        keep -= 1
    summary = []
    if previous or old:
        # If a single large canvas snapshot needs truncation anyway, do it
        # before fitting reads. Otherwise the freed space arrives one step
        # too late and the next request has already lost the active brief.
        if answer_room and room < answer_room and len(tail) == 2:
            calls = tail[0].get("tool_calls") or []
            result = tail[1]
            content = result.get("content")
            if (len(calls) == 1 and (calls[0].get("function") or {}).get("name") == "get_canvas"
                    and result.get("role") == "tool" and isinstance(content, str) and text_tokens(content) > 60):
                page = _listing_page(tail, text_tokens(content) // 2) if _canvas_listing(tail) else None
                tail[1] = page or _shorten_result(result, tail[:1])
                room += message_tokens(result, img) - message_tokens(tail[1], img)
        # Never truncate a recent answer's JSON just to fit older history.
        reserve = 0 if any(map(_has_ask, recent)) else min(max(answer_room, _SUMMARY_RESERVE), limit // 10)
        # User decisions and the latest steps take priority over visual references.
        # Let long briefs use spare space only after reserving the full
        # summary. Never take more than half the compressed context.
        def fit_reads(space):
            available = min(limit // 4, space - max(reserve, answer_room))
            spare = space - _SUMMARY_CAP - header
            return _design_reads(groups, len(old), active_skill, max(available, min(limit // 2, spare)),
                                 img, image_start=image_start)

        retained = fit_reads(room)
        if active_skill and old and not retained:
            # Before losing the entire brief, try folding one older canvas
            # listing. Keep the newest listing and the last step verbatim.
            listings = [i for i, group in enumerate(recent) if _canvas_listing(group)]
            if len(listings) > 1:
                index = listings[0]
                freed = messages_tokens(recent[index], img)
                retained = fit_reads(room + freed)
                if retained:
                    old.append(recent.pop(index))
                    tail = [m for group in recent for m in group]
                    room += freed
            elif listings and len(recent) == 1 and isinstance(tail[1].get("content"), str):
                # Trade only the listing body for a smaller, resumable page.
                # Reserve the original call, reply envelope and user answers.
                space = room + text_tokens(tail[1]["content"])
                candidates = fit_reads(space)
                cost = sum(messages_tokens(old[i], img) for i in candidates)
                budget = space - cost - max(reserve, answer_room)
                if candidates and budget > 0:
                    page = _listing_page(recent[0], budget)
                    if page is not None:
                        tail[1] = page
                        room = space - text_tokens(page["content"])
                        retained = candidates
        # The usual summary reserve and quarter-window share can leave
        # enough space for the entire brief unused. Borrow only when every
        # answer and edit survives, keeping the half-window ceiling.
        if active_skill and answer_room and not retained and room > answer_room:
            extra = _design_reads(groups, len(old), active_skill, min(limit // 2, room - answer_room),
                                  img, image_start=image_start)
            if extra:
                cost = sum(messages_tokens(old[i], img) for i in extra)
                cap = min(_SUMMARY_CAP, room - cost - header)
                trial = _summarize(old, previous=previous, cap=cap)
                original, _ = _summary_parts(old, previous)
                if _keeps_answer_details(original, trial):
                    retained = extra
                    reserve = room - cost
        # Reserve answers, brief pages and the recent tail first. A partial
        # call (especially a long list of IDs) cannot be used for verification.
        check = _csv_recheck(groups, len(groups) - keep, active_skill)
        if check:
            index, turn = check
            available = room - max(reserve, answer_room) - sum(messages_tokens(old[i], img) for i in retained)
            if messages_tokens(turn, img) <= min(available, limit // 4):
                old[index] = turn
                retained.add(index)
        # Spend only spare room after the full summary, brief and data checks.
        candidate = _fit_bundle_preview(messages, groups, len(groups) - keep, active_skill, policy["keep_screenshots"])
        if candidate and candidate[0] >= image_start and candidate[0] not in stale:
            preview, whole = candidate
            available = room - header - _SUMMARY_CAP - sum(messages_tokens(old[i], img) for i in retained)
            if messages_tokens(whole, img) <= min(available, limit // 4):
                old[preview] = whole
                retained.add(preview)
        # Lower priority than decisions, source reads and the latest visual evidence.
        baseline = _download_baseline(old)
        if baseline:
            index, pair = baseline
            available = room - max(reserve, answer_room) - sum(messages_tokens(old[i], img) for i in retained)
            if messages_tokens(pair, img) <= min(available, limit // 4):
                old[index] = pair
                retained.add(index)
        if retained:
            reads = [m for i, group in enumerate(old) if i in retained for m in group]
            old = [group for i, group in enumerate(old) if i not in retained]
            tail = reads + tail
            room -= messages_tokens(reads, img)
        cap = min(_SUMMARY_CAP, max(room, reserve) - header)
        if cap > 0:
            condensed = _summarize(old, previous=previous, cap=cap)
            if condensed:
                row["content"] += condensed
                summary.append(row)
    if summary_indices is not None:
        summary_indices[:] = [len(head)] if summary else []
    out = head + summary + tail
    # Still over (huge recent tool results): truncate the largest tool contents.
    guard = 0
    exhausted = set()
    while messages_tokens(out, img) > limit and guard < 50:
        guard += 1
        idx = max((i for i, m in enumerate(out) if m.get("role") in ("tool", "user") and isinstance(m.get("content"), str)
                   and i not in exhausted and i >= len(head) + len(summary) and text_tokens(m["content"]) > 60),
                  key=lambda i: message_tokens(out[i], img), default=None)
        if idx is None:
            break
        shorter = _shorten_result(out[idx], out[:idx])
        if message_tokens(shorter, img) >= message_tokens(out[idx], img):
            # An atomic receipt may not shrink further. Try the next result.
            exhausted.add(idx)
        out[idx] = shorter
    # A tight refit must never leave a partial decision or a broken JSON binding.
    if summary and messages_tokens(out, img) > limit:
        room = limit - messages_tokens(head + out[len(head) + 1:], img)
        row = {"role": "user", "content": f"{_SUMMARY_HEAD}\n"}
        cap = room - header
        condensed = _summarize(old, previous=previous, cap=cap) if cap > 0 else ""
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


# Only a terminal input phrase. A further action, format or alternative can
# change what must be delivered. Keep it for the ordinary receipt checks.
_SIZED_REFERENCE = re.compile(
    r"(?:(?:[，,]\s*(?:[并並]\s*)?|[并並]\s*)使用\s*"
    r"|(?:,\s*|\b)(?:using|based on)\s+(?:(?:an?|the)\s+)?)"
    rf"{sc_mod._EXPORT_DIMENSIONS.pattern}(?:\s*(?:px|像素))?(?:\s*的)?\s*{sc_mod._INPUT_ROLE}"
    r"(?=[ \t]*(?:[。.!?！？；;\n]|$))", re.I,
)


def _export_targets(text: str) -> str:
    """Separate a sized reference from an explicit PNG size in the same request."""
    match = _SIZED_REFERENCE.search(text)
    if not match or any(m.start() < match.end() and match.start() < m.end()
                        for m in sc_mod._TEXT_LITERALS.finditer(text)):
        return text
    sentence = sc_mod._SENTENCE_END.split(text[:match.start()])[-1]
    clauses = sc_mod._export_clauses(sentence)
    if len(clauses) != 1:
        return text
    target = sc_mod._CANVAS_REFERENCE.sub(" ", sc_mod._TEXT_LITERALS.sub(" ", clauses[0]))
    if not re.search(r"(?<![a-z])pngs?(?![a-z0-9])", target, re.I) or not sc_mod._EXPORT_DIMENSIONS.search(target):
        return text
    return text[:match.start()].rstrip(" \t") + text[match.end():]


def _itemized_png_sizes(clause: str) -> list[tuple[int, int]]:
    """Each list item must specify its own PNG, dimensions and optional quantity."""
    parts = re.split(r"[,，、]\s*(?:and\b)?|\band\b|&|和|[与與]|以及|及", clause, flags=re.I)
    if len(parts) < 2:
        return []
    sizes = []
    implicit = False
    for part in parts:
        match = sc_mod._EXPORT_DIMENSIONS.search(part)
        if not match or not re.fullmatch(r"\s*(?:px|像素)?\s*的?\s*pngs?", part[match.end():].rstrip(), re.I):
            return []
        prefix = part[:match.start()].strip()
        if not prefix or prefix.lower() in ("a", "an"):
            if part.rstrip().lower().endswith("pngs"):
                return []
            implicit = implicit or not prefix
            count = 1
        else:
            quantity = sc_mod._PNG_COUNT.fullmatch(prefix + " PNG")
            if not quantity or prefix.lower() == "several":
                return []
            count = sc_mod._num((quantity[1] or quantity[2]).replace("兩", "两"))
            if not 1 <= count <= 999:
                return []
        size = int(match[1]), int(match[2])
        if min(size) < 1:
            return []
        sizes.extend([size] * count)
    # A repeated bare measurement might only restate the same target.
    return [] if implicit and len(set(sizes)) != len(parts) else sizes


def _requested_export_sizes(text: str, goal: sc_mod.Goal) -> list[tuple[int, int]]:
    """Match one list of unnamed sizes. Preserve ordered or reviewed bindings."""
    clauses = sc_mod._export_clauses(sc_mod._delivery_scope(text))
    if len(clauses) != 1 or goal.reviewed:
        return []
    clause, = clauses
    if sc_mod._CANVAS_REFERENCE.search(clause) or not sc_mod._EXPORT_TARGET.search(clause):
        return []
    counts = sc_mod._export_counts(sc_mod._EXPORT_DIMENSIONS.sub(" ", clause.strip()),
                                   sc_mod._ARTBOARD_COUNT, sc_mod._PNG_COUNT, _SPLIT_PNG_COUNT)
    items = list(sc_mod._EXPORT_DIMENSIONS.finditer(clause))
    if len(items) < 2:
        return []
    if listed := _itemized_png_sizes(clause):
        return listed if len(listed) >= goal.count else []
    if counts:
        if set(counts) != {goal.count} or len(items) != goal.count:
            return []
    else:
        # A bare list of PNG output sizes can specify the set without a
        # separate total. Never infer multiplicity, source sizes or filenames.
        prefix = clause[:items[0].start()].strip()
        suffix = clause[items[-1].end():].strip()
        if goal.count not in (1, len(items)):
            return []
        if prefix:
            if not re.fullmatch(r"pngs\s+(?:at|in)|pngs?\s*[,，:：]?\s*尺寸(?:[为為]|[:：])?", prefix, re.I):
                return []
            if not re.fullmatch(r"(?:px|像素)?", suffix, re.I):
                return []
        elif not re.fullmatch(r"(?:(?:px|像素)\s*)?的?\s*pngs?", suffix, re.I):
            return []
    if re.search(r"\b(?:respectively|in order|either|or|from|instead|not|sources?|references?)\b"
                 r"|分[别別]|依次|按[顺順]序|或|不要|而非|原[图圖]|[参參]考|素材", clause, re.I):
        return []
    if not all(re.fullmatch(r"\s*(?:px|像素)?\s*(?:[,，、]\s*(?:and\b)?|and|&|和|[与與]|以及|及)\s*",
                            clause[left.end():right.start()], re.I)
               for left, right in zip(items, items[1:])):
        return []
    sizes = [(int(m[1]), int(m[2])) for m in items]
    if not counts and (len(set(sizes)) != len(sizes) or any(min(size) < 1 for size in sizes)):
        return []
    return sizes if len(set(sizes)) > 1 else []


# Require an explicit split. A spread, a mockup showing both sides and an
# instruction to use the back as reference can all legitimately be one PNG.
_SEPARATE_SIDES = re.compile(
    r"^(?:[把将將]?\s*(?:正[反背][两兩]?面|正面\s*(?:和|[与與]|及|、)\s*[背反]面)\s*"
    r"(?:分[别別开開]|各)\s*(?:[为為成]\s*)?(?:一[张張份]\s*)?png(?![a-z0-9])"
    r"|(?:the\s+)?front\s+(?:and|&)\s+(?:the\s+)?back\s+as\s+separate\s+pngs\b"
    r"|(?:a|one)\s+png\s+for\s+each\s+side\b(?:\s+of\s+the\s+[\w-]+)?\s*[,，:]\s*"
    r"front\s+(?:and|&)\s+back\b)",
    re.I,
)


# Count only explicit output quantities, never page ordinals, source pages,
# or a multi-page spread flattened to one file. Dimensions are removed first.
_SPLIT_PNG_COUNT = re.compile(
    r"^(?:[把将將]?\s*(?:[这這那])?\s*(\d{1,3}|[一两兩二三四五六七八九十]{1,2})\s*"
    r"(?:[页頁]\s*(?:分[别別开開]|各|[,，]?\s*每[页頁]|[为為]\s*[单單][独獨]的?)\s*"
    r"(?:[为為成]\s*)?(?:一[张張份]\s*)?|[张張份个個幅]\s*(?:[独獨]立|[单單][独獨])的?\s*)png(?![a-z0-9])"
    r"|(?:(?:the|these)\s+)?(\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
    r"(?:(?:(?:pages|slides)\s+as\s+)?separate\s+pngs?\b"
    r"|(?:pages|slides)\s*,?\s*(?:one|a)\s+png\s+(?:per|for each)\s+(?:page|slide)\b))",
    re.I,
)


# Require both an explicit number of versions and a separate file per version.
# A list of languages alone may describe the text on a single board.
_VERSION_PNG_COUNT = re.compile(
    r"(?:[把将將]?\s*[这這那]?\s*(?P<zh>\d{1,3}|[一两兩二三四五六七八九十]{1,2})\s*"
    r"[个個种種]\s*(?:[语語]言(?:版本)?|版本)\s*"
    r"(?:分[别別开開]|各自?|每[种種][语語]言)\s*(?:[为為成]\s*)?"
    r"(?:(?:[独獨]立|[单單][独獨])的?\s*)?(?:一[张張份个個]\s*)?png"
    r"|(?P<each>(?:one|a)\s+png\s+(?:for each of|per language for)\s+)?"
    r"(?:(?:the|these)\s+)?(?P<en>\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
    r"(?:languages|(?:(?:language|locali[sz]ed)\s+)?(?:versions|variants))"
    r"(?P<split>\s+as\s+separate\s+pngs|(?:\s*,\s*|\s+)(?:one|a)\s+png\s+"
    r"(?:per|for each)\s+(?:language|version|variant))?)",
    re.I,
)


def _separate_png_count(text: str) -> int:
    clauses = sc_mod._export_clauses(sc_mod._delivery_scope(text))
    if len(clauses) != 1 or sc_mod._CANVAS_REFERENCE.search(clauses[0]):
        return 0
    clause = clauses[0].strip()
    if re.search(r"\b(?:or|instead)\b|或|改[为為]", clause, re.I):
        return 0
    if _SEPARATE_SIDES.match(clause):
        return 2
    target, dimensions = sc_mod._EXPORT_DIMENSIONS.subn(" ", clause)
    # Only strip a trailing size introducer when a measurement followed it.
    if dimensions == 1:
        target = re.sub(r"\s+at\s+$", "", target, flags=re.I)
    if versions := _VERSION_PNG_COUNT.fullmatch(target.strip()):
        if versions["zh"]:
            return sc_mod._num(versions["zh"].replace("兩", "两"))
        # English can put "one PNG per language" before or after the count.
        if bool(versions["each"]) != bool(versions["split"]):
            return sc_mod._num(versions["en"].lower())
    counts = sc_mod._export_counts(target, _SPLIT_PNG_COUNT)
    return counts[0] if counts else 0


def _export_slots(sizes, exports, ids):
    """Match only by size, retaining receipt order among equally sized boards."""
    by_size = {}
    for frame in reversed(ids):
        by_size.setdefault(exports[frame].size, []).append(frame)
    return [by_size[size].pop() if by_size.get(size) else None for size in sizes]


def _duplicate_png(check: sc_mod.SelfCheck, recent: set[str], *, text: str = "") -> bool:
    """Compare only the latest eligible receipt per board, including earlier batches."""
    if not check.from_native_export or not check.goal or check.goal.count < 2:
        return False
    fingerprints = {
        frame: (state.size, state.saved_png[1])
        for frame, state in check.artboard_exports.items()
        if state.content_revision and state.saved_png and frame not in check.failed_placement_ids
    }
    if len(fingerprints) < 2 or not recent.intersection(fingerprints):
        return False
    from ..api.mcp_tools.canvas import artboard_pixel_keys

    # Never trust a pixel key in a tool message. A cache miss (including
    # after restart) still permits exact file comparisons.
    pixels = artboard_pixel_keys()
    keys = {frame: (size, pixels.get(digest) or digest) for frame, (size, digest) in fingerprints.items()}
    counts = Counter(keys.values())
    repeated = {key[0] for frame, key in keys.items() if frame in recent and counts[key] > 1}
    if not repeated:
        return False

    # Spare drafts can resolve a duplicate only in the same requested size.
    # Without size slots, any set of distinct candidates can satisfy the count.
    sizes = _requested_export_sizes(_export_targets(text), check.goal) if text and not check.text_replacements else []
    if not sizes:
        return len(counts) < check.goal.count
    required = Counter(sizes)
    distinct = Counter(size for size, _ in counts)
    return any(distinct[size] < required[size] for size in repeated)


def _export_review_batch(obs, blocks):
    """Verify successes separately, but keep the original result order for review."""
    ready = [o for o in obs if not o.failed]
    if not ready:
        return None
    uses = [b for b in blocks if b.get("type") == "tool_use"]
    replies = [b for b in blocks if b.get("type") == "tool_result"]
    partial = len(ready) != len(obs)
    if partial:
        # Never isolate an earlier success from a failed retry on the same board.
        if any(b.get("name") != "export_artboard" or not isinstance(b.get("input"), dict) for b in uses):
            return None
        boards = [b["input"].get("id") for b in uses]
        calls = [b.get("id") for b in uses]
        ids = [b.get("id") for b in replies]
        if (len(calls) != len(obs) or len(ids) != len(obs)
                or not all(isinstance(i, str) and i.strip() for i in boards + calls + ids)
                or len(set(boards)) != len(obs) or len(set(calls)) != len(obs) or set(ids) != set(calls)):
            return None
        keep = {uid for uid, o in zip(ids, obs) if not o.failed}
        blocks = [b for b in blocks if b.get("type") in ("tool_use", "tool_result") and b.get("id") in keep]
    exports = sc_mod._artboard_exports(blocks)
    if exports and len(exports) == len(ready) and all(s.content_revision for s in exports.values()):
        # Match the original results to their calls, including failed slots. Never
        # forward board IDs, layer IDs or copy into the one-shot instruction.
        inputs = {b["id"]: b["input"] for b in uses
                  if isinstance(b.get("id"), str) and isinstance(b.get("input"), dict)}
        limits = []
        for result in replies:
            uid = result.get("id")
            args = inputs.get(uid, {}) if isinstance(uid, str) else {}
            rows = args.get("required_rows")
            ids = rows.get("ids") if isinstance(rows, dict) else None
            text = args.get("required_text")
            limits.append((len(text) if isinstance(text, list) else 0, len(ids) if isinstance(ids, list) else 0))
        return obs, set(exports), partial, limits
    return None


def _export_followup(obs: list[StepObservation], lang: str, *, duplicate=False, partial=False, series=False,
                     limits=None) -> str:
    """Surface layout warnings without copying untrusted text into system instructions."""
    warning = ""
    if partial:
        warning = ("本批有导出失败，不能据此确认整批交付。复核已有回执，单独核对失败项，"
                   "不要重复导出未改的成功稿或发起付费生成。\n" if lang == "zh" else
                   "Some exports failed. Do not report the batch complete. Review existing receipts and check "
                   "failed items separately. Do not re-export unchanged successes or start paid work.\n")
    if duplicate:
        warning += ("不同画板导出的 PNG 内容相同。对照简报与回执核对每页内容，避免漏交。"
                   "保留有意的副本和已批准版本。不要重复导出未改版本或发起付费生成。"
                   "无法确认时如实说明，遵循用户指定的回复格式。\n" if lang == "zh" else
                   "Different boards exported identical PNG content. Check each page against the brief "
                   "for a missing deliverable. Keep intentional copies and approved versions. Do not repeat an "
                   "unchanged export or start paid generation. Disclose uncertainty and follow the requested format.\n")
    hidden = layout = False
    issues = set()
    examples = []
    outside_image = covered_image = covered_detail = detail_overlap = False
    uniform = False
    grid = None
    extents = []

    for position, observation in enumerate(obs, 1):
        if getattr(observation, "failed", False):
            continue
        receipt = _parse_json(observation.result) or {}
        digest = receipt.get("sha256")
        if isinstance(digest, str):
            from ..api.mcp_tools.canvas import artboard_grid_hint, artboard_small_extent, uniform_artboard_png

            uniform = uniform or uniform_artboard_png(digest)
            # Observations follow tool results, which can differ from call order.
            if extent := artboard_small_extent(digest):
                extents.append(f"#{position} ({extent[0]}×{extent[1]} px)")
            if series and not grid:
                grid = artboard_grid_hint(digest)
        # Bound examples and interpolate only fixed names and checked integers.
        copies, cells = limits[position - 1] if limits and position <= len(limits) else (0, 0)
        for prefix, field, limit, count in (("required_text", "required_text", 12, copies),
                                            ("row_text", "required_rows.ids", 36, cells)):
            for issue in ("hidden", "covered", "wrap_risk", "low_contrast",
                          "label_overlaps", "panel_overlaps", "image_overlaps"):
                indices = receipt.get(f"{prefix}_{issue}")
                if not isinstance(indices, list):
                    continue
                for i in indices:
                    if type(i) is not int or not 0 <= i < limit or (limits is not None and i >= count):
                        continue
                    issues.add(issue)
                    if len(examples) >= 4 or not count:
                        break
                    sample = f"#{position} {field}[{i}] {issue}"
                    if sample not in examples:
                        examples.append(sample)
        hidden |= receipt.get("required_skill_image_hidden") is True or receipt.get("required_upload_hidden") is True
        outside_image |= receipt.get("required_image_outside") is True
        covered_image |= receipt.get("required_image_covered") is True
        covered_detail |= receipt.get("required_detail_covered") is True
        detail_overlap |= receipt.get("required_detail_overlap") is True
        counts = (receipt.get("text_box_overflow_count"), receipt.get("text_box_overlap_count"))
        overflows = receipt.get("required_text_overflows")
        layout |= (isinstance(overflows, list) and bool(overflows)) or any(type(n) is int and n > 0 for n in counts)
    if grid:
        cells = f"{grid[0]}×{grid[1]}"
        warning += (f"本批 PNG 中检测到类似 {cells} 的分格线。若简报要求独立文件，在允许时用 view_canvas 核对每页和顺序。"
                    "预览图不能代替独立成品。保留有意分格，不要直接裁切预览充当成品或付费重做。\n"
                    if lang == "zh" else
                    f"A PNG in this batch has dividers resembling a {cells} grid. If separate files are required, "
                    "check each page and its order with view_canvas if allowed. A preview cannot replace individual finals. "
                    "Keep intentional panels. Do not crop a preview into finals or start paid work.\n")
    if extents:
        bounds = ", ".join(extents[:4]) + (" …" if len(extents) > 4 else "")
        warning += (f"按本批工具结果顺序，以下 PNG 的非透明内容宽高均不超过画布的四分之一。请复核 {bounds}。"
                    "按实际使用尺寸核对主体与小字，保留有意留白和定位，不要自动裁切。"
                    if lang == "zh" else
                    f"Check nontransparent bounds in tool result order {bounds}, at most a quarter of each canvas dimension. "
                    "Check the subject and fine text at the intended display size. Preserve deliberate spacing "
                    "and placement. Do not crop automatically. ")
    if uniform:
        warning += ("本批至少一张 PNG 只有一种颜色。保留有意制作的纯色色卡。若需要文字或主体，"
                    "在允许查看时用 view_canvas 核对图层是否可见。无法确认时说明，不要擅改已批准版本或付费重做。\n"
                    if lang == "zh" else
                    "A verified PNG is a single color. Keep intentional swatches. If text or a subject is expected, "
                    "check visibility with view_canvas if allowed. Disclose uncertainty. Preserve approved "
                    "versions and do not start paid work.\n")
    if examples:
        warning += ("按本批工具结果顺序编号，含失败项。方括号为原请求中从零开始的下标。"
                    if lang == "zh" else
                    "Tool results in batch order, including failures. Brackets index the matching input from zero. ")
        warning += ", ".join(examples) + "\n"
    if hidden or "hidden" in issues:
        warning += ("导出回执提示必需的文字或图片图层隐藏或完全透明。检查对应图层和父组。"
                    if lang == "zh" else
                    "A required text or image layer is hidden or fully transparent. Check the layer and its parents. ")
    if layout:
        warning += ("导出回执提示文字框越界或重叠。" if lang == "zh" else
                    "Export receipts flag text boxes outside the frame or overlapping. ")
    if "covered" in issues:
        warning += ("必需文字框被上方不透明图形覆盖。核对图层顺序、位置和成品可读性。" if lang == "zh" else
                    "An opaque shape covers a required text box. Check layer order, placement and legibility. ")
    if "image_overlaps" in issues:
        warning += ("上方图片框与必需文字框相交，图片可能有透明区域。核对成品文字是否可读。" if lang == "zh" else
                    "An image above required text intersects its box. It may have transparent areas. Check legibility. ")
    if "wrap_risk" in issues:
        warning += ("固定文字框可能换行后放不下。按回执下标核对末尾的字词、数字和单位，保留有意换行。"
                    if lang == "zh" else
                    "A fixed text box may wrap without room for another line. Check the last word, digit and unit "
                    "at the flagged indices. Preserve intentional line breaks. ")
    if "label_overlaps" in issues:
        warning += ("文字框相交，可能只碰到留白。核对相邻文字是否真的互相遮挡。"
                    if lang == "zh" else
                    "Text boxes intersect, possibly only in whitespace. Check whether adjacent labels obscure each other. ")
    if "panel_overlaps" in issues:
        warning += ("上方不透明图形与必需文字框部分相交，可能只碰到留白。按交付尺寸核对交界处的字符、数字和符号。"
                    if lang == "zh" else
                    "An opaque shape overlaps part of a required text box, possibly just whitespace. "
                    "Check letters, digits and symbols at the boundary at delivery size. ")
    if "low_contrast" in issues:
        warning += ("必需文字与底色的估算对比度低于 3:1。按交付尺寸核对文字能否看清。" if lang == "zh" else
                    "Estimated contrast below 3:1 for required text. Check readability at delivery size. ")
    if outside_image:
        warning += ("必需图片位于画板外。核对图片位置和画板边界。" if lang == "zh" else
                    "A required image is outside the artboard. Check placement and frame bounds. ")
    if covered_image:
        warning += ("必需图片被上方不透明图形覆盖。核对图层顺序和成品。" if lang == "zh" else
                    "An opaque shape covers a required image. Check layer order and the rendered result. ")
    if covered_detail:
        warning += ("上方不透明图形完全遮住了图片中指定保留的区域。核对图层顺序和导出图。" if lang == "zh" else
                    "An opaque shape covers the entire keep_visible region. Check layer order and the exported image. ")
    if detail_overlap:
        warning += ("上方图层与指定保留区相交，可能含透明区域或留白。若允许查看，用本次导出的 detail_crop 在原画板上核对细节。"
                    if lang == "zh" else
                    "An upper layer intersects the protected region, possibly only transparency or whitespace. "
                    "If permitted, inspect the artboard using detail_crop from this export. ")
    if (extents or hidden or layout or issues
            or outside_image or covered_image or covered_detail or detail_overlap):
        return warning + ("逐张检查有提示的画板，内容匹配不能证明完整可见。"
                "若尚未核实且允许查看，用 view_canvas 按交付尺寸检查相关内容，示例可能不全。"
                "区分有意排版和实际缺失、截字或遮挡。无法核实时说明。不要擅改已批准的版本。"
                "只有确认缺陷且允许修改时才修正、复查并重新导出受影响的画板。不要重复导出未改版本。"
                "核对所有交付项，按用户要求的格式回复。" if lang == "zh" else
                "Check each flagged board. Matching content does not prove visibility. If unverified and permitted, "
                "use view_canvas at delivery size to inspect the affected content. Examples may be incomplete. "
                "Distinguish intentional layout from missing, clipped or obscured content. Disclose uncertainty. "
                "Preserve approved versions. Only fix confirmed defects when authorized, then recheck and re-export "
                "changed boards only. Check all deliverables and follow the requested reply format.")
    if duplicate or partial or grid:
        return warning.rstrip()
    return warning + ("核对刚保存的 PNG 与用户要求的尺寸、数量和全部交付项。若全部满足，"
            "用用户的语言简短回复，遵循用户指定的回复格式、长度和必答内容，依据实际结果回答。若指定了格式，只输出所要求的内容，不另加导出确认、前言或结语。"
            "原生导出不套用生成后的审图、完成摘要和下一步建议模板。"
            "无需再调用 get_canvas 或重复导出同一版本。分开交付时，继续导出其余已准备好的画板。应用会核对画板修订。"
            "有未完成或不确定的事项时，继续处理或询问用户。" if lang == "zh" else
            "Check the saved PNG against the requested dimensions, count and all deliverables. "
            "If all are satisfied, reply briefly in the user's language, following their requested format, "
            "length and required details. Ground the reply in actual results. If a format is specified, give only "
            "the requested content, without a separate export confirmation, preamble or sign-off. Skip the post-generation "
            "review, Done and next-step template for native exports. Do not call get_canvas "
            "or repeat an unchanged export. For separate files, continue exporting the remaining ready "
            "artboards. The app checks the artboard revision. Otherwise continue or ask.")


def _missing_export_sizes(text, check, *, receipts=False):
    if not check.from_native_export or not check.goal or check.text_replacements:
        return ""
    sizes = _requested_export_sizes(_export_targets(text), check.goal)
    if not sizes:
        return ""
    exports = check.artboard_exports
    # Between steps we only know which frames have receipts. The final check
    # separately verifies saved files and live revisions before crediting them.
    ids = check.placed_ids
    if receipts:
        ids = [f for f, state in exports.items() if state.content_revision and f not in check.failed_placement_ids]
    slots = _export_slots(sizes, exports, ids)
    return ", ".join(f"{i}. {w}×{h}" for i, (w, h) in enumerate(sizes, 1) if slots[i - 1] is None)


def _check_delivery(text, blocks, canvas_ids=None, **evidence) -> sc_mod.SelfCheck:
    from .local_llm import remaining_shape_ids

    # A live read is authoritative. If it fails, don't count a deleted draft.
    candidates = remaining_shape_ids(blocks) if canvas_ids is None else canvas_ids
    text = _export_targets(text or "")
    check = sc_mod.check(text, blocks, candidates, **evidence)
    if canvas_ids is None and not check.from_native_export:
        check.canvas_checked = False
    if not check.from_native_export or not check.goal:
        return check
    if not check.goal.reviewed:
        # For unnamed boards the base check already retains every eligible
        # receipt. Count distinct current frames, never calls or generated images.
        check.goal.count = max(check.goal.count, _separate_png_count(text))
    if check.text_replacements:
        return check
    sizes = _requested_export_sizes(text, check.goal)
    if not sizes:
        return check
    if len(set(sizes)) == 1:
        # The base check already filtered these receipts. Sum explicit items
        # instead of taking the largest quantity in the list.
        check.goal.count = len(sizes)
        return check
    if check.artboard_exports:
        return check

    # Verify each candidate with the same receipt, placement and live-revision
    # checks as single exports. The preflight must retain all candidates so a
    # newer valid file can take the place of a stale or unavailable one.
    check.goal.count = len(sizes)
    slots = Counter(sizes)
    exports = {k: v for k, v in (sc_mod._artboard_exports(blocks) or {}).items() if v.size in slots}
    result = sc_mod._export_check(check.goal, exports, set(), evidence.get("canvas_export_revisions"),
                                  evidence.get("unavailable_export_ids"), check.generated, evidence.get("live_layers"),
                                  sc_mod._failed_placements(blocks, exports))

    remaining = sizes

    def claim(ids):
        nonlocal remaining
        matched = _export_slots(remaining, exports, ids)
        remaining = [size for size, frame in zip(remaining, matched) if frame is None]
        return [frame for frame in matched if frame is not None]

    result.placed_ids = claim(result.placed_ids)
    result.placed = len(result.placed_ids)
    result.stale_export_ids = claim(result.stale_export_ids)
    result.unavailable_export_ids = claim(result.unavailable_export_ids)
    result.failed_placement_ids = claim(result.failed_placement_ids)
    result.exported_artboards = sum((slots & Counter(v.size for v in exports.values())).values())
    return result


def _remaining_steps(ctx: RunContext) -> int:
    """Projected steps left: missing deliverables x observed steps per deliverable (+1 to wrap up)."""
    check = _check_delivery(ctx.goal, ctx.blocks)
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


def _native_export_pause_note(check: sc_mod.SelfCheck, lang: str, goal_text: str = "") -> str:
    if check.failed_placement_ids:
        return sc_mod.missing_note(check, lang)
    if check.exported_artboards and not check.canvas_checked:
        return ("暂时无法核对当前画板修订。画板连接恢复后可继续核对。" if lang == "zh"
                else "The current artboard revision is unavailable. Continue after reconnecting the canvas.")
    note = sc_mod.missing_note(check, lang)
    if goal_text and check.missing and (sizes := _missing_export_sizes(goal_text, check)):
        note += f"待核实的尺寸为 {sizes}。" if lang == "zh" else f" Unverified sizes are {sizes}."
    if check.unavailable_export_ids:
        return note + ("已保存的 PNG 缺失或内容已变，或多个画板共用同一文件。请单独导出尚未核实的画板。" if lang == "zh"
                       else " A PNG is missing, changed or shared by several artboards. Export each unverified board to a separate PNG.")
    if check.exported_artboards and check.missing and not check.stale_export_ids:
        return note + ("请从当前画板重新导出待核实的 PNG。" if lang == "zh"
                       else " Export the unverified PNGs from the current artboards again.")
    return note


def _unavailable_saved_exports(saved: dict[str, tuple[str, str]]) -> tuple[set[str], list[set[str]]]:
    """Group valid receipts by resolved file path, not by URL spelling or pixel content."""
    from os.path import normcase, realpath
    from ..api._common import view_path

    unavailable = set()
    files: dict[str, set[str]] = {}
    digests: dict[str, str] = {}
    for frame, (url, expected_sha) in saved.items():
        try:
            path = view_path(url)
            key = normcase(realpath(path))
            if key not in digests:
                with open(path, "rb") as png:
                    digests[key] = file_digest(png, "sha256").hexdigest()
            if digests[key] == expected_sha:
                files.setdefault(key, set()).add(frame)
            else:
                unavailable.add(frame)
        except (OSError, ValueError):
            unavailable.add(frame)
    return unavailable, [frames for frames in files.values() if len(frames) > 1]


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
        elif check.from_native_export and key == "stuck:self_check_failed":
            body = _native_export_pause_note(check, lk, ctx.goal)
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
    check = check or _check_delivery(ctx.goal, ctx.blocks)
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


def stop_text(stop: Stop, lang: str, done: list[str], hard_cap: int = 0,
              check: Optional[sc_mod.SelfCheck] = None, goal_text: str = "") -> str:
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
        note = _native_export_pause_note(check, lang, goal_text) if check.from_native_export else sc_mod.missing_note(check, lang)
        text = sc_mod.scrub_done_claims((text + " " + note).strip())
    return text


async def run(provider, *, session, turn, emit, handle, base: str, model: str, tools: list,
              messages: list[dict], window: int, lang: str, policy: RunPolicy,
              store: Optional[RunStore], clock=time.monotonic) -> TurnResult:
    from .local_llm import (
        LlmHttpError,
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
        messages = list(st.get("messages_compact") or messages)
        ctx.summary_indices = _restore_summary_indices(st, messages, resumed["goal"])
        replay = _dangling_tool_calls(messages)
        if turn.user_text.strip():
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

    def fit_request(messages: list[dict], window: int) -> list[dict]:
        fitted, _ = compress(messages, window=window, policy=policy, active_skill=ctx.current_skill, summary_indices=ctx.summary_indices.copy())
        return prune_images(fitted, policy["keep_screenshots"])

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

    async def read_canvas(args: dict) -> dict:
        """Read the requested delivery shapes, keeping any continuation on the same page."""
        async def read(query):
            raw, _ = await provider._mcp_call_tool(session, turn.mcp_endpoint, "get_canvas", query)
            return json.loads(raw)

        data = await read(args)
        shapes = data["shapes"]
        page = data.get("page")
        batch = data
        # One tldraw page holds 4,000 shapes, in batches of 300. Bound even a faulty relay.
        for _ in range(4000 // 300):
            offset = batch.get("next_offset")
            if not page or type(offset) is not int or offset != len(shapes) or not batch["shapes"]:
                break
            try:
                batch = await read({**args, "page": page, "offset": offset})
            except Exception:
                break  # Preserve only the live shapes already seen, never assume the rest exist.
            if not isinstance(batch, dict) or batch.get("page") != page or not isinstance(batch.get("shapes"), list):
                break
            shapes.extend(batch["shapes"])
        return data

    async def goal_check(*, final: bool = False) -> sc_mod.SelfCheck:
        """Verify tool receipts against the live canvas without adding a chat block."""
        def review_frames():
            from ..api.reviewed_artboard import current_frames

            return current_frames(turn.chat_id)

        pre = _check_delivery(ctx.goal, ctx.blocks, review_frames=review_frames)
        if not pre.applies or not (pre.placed_ids or pre.exported_artboards):
            return pre
        args = {"export_revisions_for": pre.export_frame_ids} if pre.export_frame_ids else {}
        if pre.text_replacements:
            args["_verify_texts"] = [
                {"id": sid, "text": replacement.text,
                 **({"frame_id": replacement.frame_id} if replacement.frame_id else {})}
                for sid, replacement in pre.text_replacements.items()
            ]
        if not pre.from_native_export:
            # The limiting kind alone may omit the other half of an image + video delivery.
            args["ids"] = ([sid for item in pre.by_kind.values() for sid in item["placed_ids"]]
                           if pre.by_kind else pre.placed_ids)
        try:
            data = await read_canvas(args)
        except Exception:  # noqa: BLE001 - fall back to the tool-reported shapes
            return pre
        shapes = data.get("shapes") if isinstance(data, dict) else None
        if not isinstance(shapes, list):
            return pre
        shapes = [s for s in shapes if isinstance(s, dict) and s.get("id")]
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
        unavailable, shared = set(), []
        if final and states:
            saved = {frame: export.saved_png for frame, export in pre.artboard_exports.items()
                     if export.saved_png is not None and states.get(frame) == export}
            if saved:
                unavailable, shared = await to_thread(_unavailable_saved_exports, saved)
        layers = None
        if pre.from_native_export and (pre.generated or pre.goal.layout_layers):
            # The revision response only contains frames, not their children or generated images.
            ids = [sid for children in pre.goal.layout_layers.values() for sid in children]
            if pre.generated:
                from .local_llm import turn_result_from_blocks

                receipt = turn_result_from_blocks(ctx.blocks) or {}
                ids.extend(s["id"] for s in receipt.get("shapes", []) if s["type"] == "image")
            try:
                shapes = (await read_canvas({"ids": ids} if ids else {}))["shapes"]
            except Exception:
                return pre
            if not isinstance(shapes, list):
                return pre
            layers = {s["id"]: (s["frame"], s["type"]) for s in shapes if isinstance(s, dict)
                      and all(isinstance(s.get(k), str) for k in ("id", "frame", "type"))}
        canvas_ids = {str(s["id"]) for s in shapes if isinstance(s, dict) and s.get("id")}

        def verified_delivery():
            return _check_delivery(ctx.goal, ctx.blocks, canvas_ids, canvas_export_revisions=states,
                                verified_text_ids=verified_ids, live_layers=layers,
                                unavailable_export_ids=unavailable, review_frames=review_frames)

        result = verified_delivery()
        # The check prioritizes named targets. If several credited frames share
        # a file, keep the first and let other eligible exports fill freed slots.
        for _ in range(len(shared)):
            credited = set(result.placed_ids)
            collisions = [group for group in shared if len(group & credited) > 1]
            if not collisions:
                break
            for group in collisions:
                chosen = next(sid for sid in result.placed_ids if sid in group)
                unavailable.update(group - {chosen})
            result = verified_delivery()
        return result

    async def finish(stop: Stop, *, remaining: int = 0, extra_error: str = "",
                     export_reply: str | None = None) -> TurnResult:
        check = await goal_check(final=True)
        if stop.code == "stuck:repeat" and handle.stop_requested:
            stop = Stop(StopReason.USER_STOP, step=stop.step)
        if stop.reason == StopReason.DONE and (check.from_native_export or export_reply is not None) and not check.passed:
            stop = Stop(StopReason.STUCK, "self_check_failed", step=stop.step)
        if export_reply and stop.reason == StopReason.DONE and check.from_native_export and check.passed:
            await rec_emit(BotEvent(t="delta", text=export_reply))
        # Every stop except done can be continued / retried from its checkpoint.
        status = "done" if stop.reason == StopReason.DONE else "paused"
        detail = stop.sub or stop.reason.value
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
        text = extra_error or stop_text(stop, ctx.lang, ctx.done, ctx.budget.limits.hard_steps, check, ctx.goal)
        return TurnResult(usage=usage, error=text, run=run_info)

    skill_cache: dict[str, str] = {}
    gens: dict[str, dict] = {}
    loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": gens, "budget_loop": True, "run": ctx,
            "keep_screenshots": policy["keep_screenshots"], "identical": IdenticalCallGuard()}
    gate = _PlanGate(turn.chat_id, ctx.confirmed_plan_scope)
    export_batch = None
    preview_hint = ""
    reason_next = False  # #413: set after a step that wrote memory; consumed by the next request
    try:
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
            # Folding the latest read can evict the earlier receipt needed for comparison.
            review_tools = continued or ctx.budget.used.steps > first_step
            download_hint = _download_followup(messages, ctx.lang) if review_tools and not export_batch else ""
            new_messages, did = compress(messages, window=window, policy=policy, active_skill=ctx.current_skill, summary_indices=ctx.summary_indices)
            if did:
                ctx.compressions += 1
                messages[:] = new_messages
                await emit(BotEvent(t="run_compress", input={"run_id": ctx.run_id, "count": ctx.compressions}))
            request_messages = prune_images(
                _hide_unanswered_ask_choices(messages), policy["keep_screenshots"])
            has_system = request_messages and request_messages[0].get("role") == "system"
            hint = ""
            if export_batch and has_system:
                observations, recent, partial, review_limits = export_batch
                delivery = _check_delivery(ctx.goal, ctx.blocks)
                duplicate = _duplicate_png(delivery, recent, text=ctx.goal)
                series = bool(delivery.from_native_export and delivery.goal and delivery.goal.count > 1)
                hint = _export_followup(observations, ctx.lang, duplicate=duplicate, partial=partial, series=series,
                                        limits=review_limits)
                missing = _missing_export_sizes(ctx.goal, delivery, receipts=True)
                if missing and len(missing) <= 240:
                    hint += (f"\n按简报顺序，以下尺寸仍缺导出回执。请另核对同尺寸页面的内容。\n{missing}"
                             if ctx.lang == "zh" else
                             f"\nSizes without export receipts in brief order. Check same-size page content separately.\n{missing}")
            elif has_system and review_tools:
                hint = download_hint or preview_hint or _page_followup(request_messages, ctx.lang)
            if hint:
                # One request only. Preserve the tool JSON, user messages and saved transcript.
                system = request_messages[0]
                request_messages = [{**system, "content": system["content"] + "\n\n" + hint}, *request_messages[1:]]
                # Include the one-shot instruction in this request's token estimate only.
                request_messages = fit_request(request_messages, window)
            elif edit_hint := _shape_edit_hint(ctx.tracker, ctx.lang):
                # Keep the loop note beside the latest tool results, out of the checkpoint.
                request_messages = [*request_messages, {"role": "user", "content": edit_hint}]
            export_batch = None
            preview_hint = ""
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
                        # Endpoint/model without that reasoning setting: same request, plain.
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
                messages[:] = compress(messages, window=window, policy=policy, active_skill=ctx.current_skill, summary_indices=ctx.summary_indices)[0]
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
                # Publish a native export closing reply only after the final live canvas check.
                if not tool_calls and _check_delivery(ctx.goal, ctx.blocks).from_native_export:
                    export_reply = content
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
                                    export_reply=export_reply if check.from_native_export else None)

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
            if obs and len(tool_calls) == len(obs) and all(o.tool == "export_artboard" for o in obs):
                export_batch = _export_review_batch(obs, ctx.blocks[b_before:])
            elif any(o.tool == "place_html" for o in obs):
                # Capture the one-shot cue before compression or screenshot pruning.
                preview_hint = _page_preview_followup(messages[n_before - 1:], ctx.lang)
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
