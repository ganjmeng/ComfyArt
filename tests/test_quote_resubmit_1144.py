"""#1144: a failed generate_image is not submitted again without a new confirmation.

Every case goes through LocalLlmProvider._dispatch_tools. The provider call is a
mock. No WaveSpeed, DeepSeek, Replicate, or kie request is made.
"""
from __future__ import annotations

import asyncio
import inspect
import json
from types import SimpleNamespace

import pytest

from ComfyArt.api import bot_asks, chat_store, gen_ledger
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
from ComfyArt.bot import agent_loop, shot_plan
from ComfyArt.bot.local_llm import (
    LocalLlmProvider,
    _PLAN_REFUSE,
    _PlanGate,
    _QUOTE_COUNT_USED,
    _SUBMIT_FAIL_NOT_CHARGED,
    _SUBMIT_FAIL_UNKNOWN,
)
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from ComfyArt.bot.skill_output import apply_generate, single_image_skip

PPT = "ppt-visual"
SINGLE = "yingzao"


def _quote_blocks(skill: str, count: int, quote_id: str) -> list[dict]:
    return [
        {
            "type": "tool_use",
            "id": quote_id,
            "name": "quote_plan",
            "input": {"steps": [{
                "tool": "generate_image",
                "arguments": {"count": count, "skill": skill},
            }]},
        },
        {
            "type": "tool_result",
            "id": quote_id,
            "name": "quote_plan",
            "status": "ok",
            "text": '{"ok": true, "start": true}',
        },
    ]


def _install(chat: str, skill: str, count: int, quote_id: str = "q-confirmed") -> list[dict]:
    blocks = _quote_blocks(skill, count, quote_id)
    ACTIVE_TURNS[chat] = type("S", (), {"blocks": blocks})()
    return blocks


def _provider(provider_type: type[LocalLlmProvider] = LocalLlmProvider):
    provider = provider_type(base_url=lambda: "http://127.0.0.1/v1")

    async def quote_steps(steps, lang, active_skill=None):
        return None

    provider._quote_steps = quote_steps
    return provider


def _run(provider, chat: str, skill: str, approved: tuple[str, int] | None = None):
    turn = TurnRequest(
        chat_id=chat, user_text="draw", lang="zh",
        mcp_endpoint="http://127.0.0.1/mcp", model="m",
    )
    run = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
    run.current_skill = skill
    run.confirmed_image_quote = approved

    async def pricer(name, args):
        return 0.0

    run.pricer = pricer
    return turn, run


def _body(kind: str, n: int) -> str:
    if kind == "ok":
        return json.dumps({"id": f"job-{n}", "status": "submitted", "submitted": True})
    if kind == "notask":
        return json.dumps({
            "ok": False, "kind": "noTaskId", "submitted": False,
            "error": "WaveSpeed did not return a task id",
        })
    if kind == "timeout":
        return json.dumps({
            "ok": False, "kind": "noTaskId", "submitted": False,
            "error": "submit interrupted (ConnectionTimeoutError)",
        })
    if kind == "disconnect":
        return json.dumps({
            "ok": False, "kind": "noTaskId", "submitted": False,
            "error": "submit interrupted (ServerDisconnectedError)",
        })
    if kind == "relay_timeout":
        return ("[tool error] ValueError: the ComfyArt page did not finish 'generate_image' within 90s; "
                "it may still complete — check get_canvas before retrying")
    raise AssertionError(kind)


async def _dispatch(provider, turn, run, calls: list[dict], outcomes: list[str | BaseException] | None, submits: list,
                    *, quote_id: str = "", quote_count: int = 1, quote_steps: list[dict] | None = None,
                    gate=None, handle=None, session=None, trace=None):
    """Dispatch against the supplied MCP session, or stub MCP results with ``outcomes``."""
    results: dict[str, str] = {}
    messages, done = [], []

    async def emit(ev):
        if trace is not None:
            trace.events.append(ev)
        if getattr(ev, "t", "") == "tool_result" and getattr(ev, "name", "") == "generate_image":
            results[str(getattr(ev, "id", ""))] = str(getattr(ev, "text", "") or "")
        if ev.t == "notify":
            results["notice"] = ev.text
        if ev.name == "quote_plan":
            blocks = ACTIVE_TURNS[turn.chat_id].blocks
            if ev.t == "tool_use":
                blocks.append({"type": ev.t, "name": ev.name, "id": ev.id, "input": ev.input})
            elif ev.t == "tool_result":
                status = "error" if ev.is_error else ev.detail or "ok"
                blocks.append({"type": ev.t, "name": ev.name, "id": ev.id, "status": status, "text": ev.text})

    sent = 0

    async def mcp(self, session, endpoint, name, args):
        nonlocal sent
        assert name == "generate_image", name
        sent += 1
        submits.append(dict(args))
        outcome = outcomes[sent - 1]
        if isinstance(outcome, BaseException):
            raise outcome
        return _body(outcome, sent), []

    if outcomes is not None:
        provider._mcp_call_tool = mcp.__get__(provider, LocalLlmProvider)
    tool_calls = [{
        "id": call["id"],
        "function": {
            "name": "generate_image",
            "arguments": json.dumps({
                "skill": call.get("skill") or run.current_skill,
                "prompt": call["prompt"],
                "count": 1,
            }),
        },
    } for call in calls]
    if quote_id:
        if quote_steps is None:
            quote_steps = [{
                "text": "Retry the image",
                "tool": "generate_image",
                "arguments": {"skill": run.current_skill, "prompt": "single hero", "count": quote_count},
            }]
        tool_calls.append({"id": quote_id, "function": {
            "name": "quote_plan",
            "arguments": json.dumps({"steps": quote_steps}),
        }})
    await provider._dispatch_tools(
        tool_calls, session=session, turn=turn, emit=emit, handle=handle or TurnHandle(),
        messages=messages, done=done, lang="zh", skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=gate or _PlanGate(turn.chat_id), usage=None, llm_model="m",
    )
    if trace is not None:
        trace.messages = messages
        trace.done = done
    return results


def test_notaskid_failure_is_not_resubmitted_and_ledger_has_one_failure():
    chat = "c-1144-notask"
    token = BOT_CHAT_ID.set(chat)
    submits: list[dict] = []
    try:
        provider = _provider()
        turn, run = _run(provider, chat, PPT, ("q-confirmed", 1))

        async def go():
            await _dispatch(provider, turn, run, [{"id": "a", "prompt": "slide one"}], ["notask"], submits)
            return await _dispatch(
                provider, turn, run, [{"id": "b", "prompt": "slide one"}], ["ok"], submits)

        results = asyncio.run(go())
    finally:
        BOT_CHAT_ID.reset(token)
        ACTIVE_TURNS.pop(chat, None)

    assert [row["prompt"] for row in submits] == ["slide one"]
    assert "生成失败" not in submits[0]["prompt"]
    assert results["b"] == _SUBMIT_FAIL_NOT_CHARGED["zh"]
    fails = gen_ledger.failures()
    assert len(fails) == 1
    assert fails[0]["kind"] == "noTaskId"
    assert fails[0]["possibly_billed"] is False
    assert fails[0]["generation_succeeded"] is False


@pytest.mark.parametrize("failure", ["timeout", "disconnect"])
def test_interrupted_submit_is_possibly_billed_and_not_resubmitted(failure):
    chat = "c-1144-timeout"
    token = BOT_CHAT_ID.set(chat)
    submits: list[dict] = []
    try:
        provider = _provider()
        turn, run = _run(provider, chat, PPT, ("q-confirmed", 1))

        async def go():
            first = await _dispatch(provider, turn, run, [{"id": "a", "prompt": "slide one"}], [failure], submits)
            second = await _dispatch(
                provider, turn, run, [{"id": "b", "prompt": "slide one"}], ["ok"], submits)
            return first, second

        first, results = asyncio.run(go())
    finally:
        BOT_CHAT_ID.reset(token)
        ACTIVE_TURNS.pop(chat, None)

    assert len(submits) == 1
    for text in (first["a"], first["notice"]):
        assert "可能已扣费" in text
        assert "未扣费" not in text
    assert results["b"] == _SUBMIT_FAIL_UNKNOWN["zh"]
    assert "可能已扣费" in results["b"]
    assert "may have been charged" in _SUBMIT_FAIL_UNKNOWN["en"]
    fails = gen_ledger.failures()
    assert len(fails) == 1
    assert fails[0]["possibly_billed"] is True
    assert fails[0]["kind"] == "noTaskId"


def test_retry_after_a_new_confirmation_submits_exactly_once():
    chat = "c-1144-retry"
    token = BOT_CHAT_ID.set(chat)
    submits: list[dict] = []
    try:
        provider = _provider()
        turn, run = _run(provider, chat, PPT, ("q-first", 1))

        async def go():
            await _dispatch(provider, turn, run, [{"id": "a", "prompt": "slide one"}], ["notask"], submits)
            blocked = await _dispatch(
                provider, turn, run, [{"id": "b", "prompt": "slide one"}], ["ok"], submits)
            run.confirmed_image_quote = ("q-retry", 1)
            allowed = await _dispatch(
                provider, turn, run, [{"id": "c", "prompt": "slide one again"}], ["ok"], submits)
            extra = await _dispatch(
                provider, turn, run, [{"id": "d", "prompt": "slide one again"}], ["ok"], submits)
            return blocked, allowed, extra

        blocked, allowed, extra = asyncio.run(go())
    finally:
        BOT_CHAT_ID.reset(token)
        ACTIVE_TURNS.pop(chat, None)

    assert [row["prompt"] for row in submits] == ["slide one", "slide one again"]
    assert blocked["b"] == _SUBMIT_FAIL_NOT_CHARGED["zh"]
    assert '"submitted": true' in allowed["c"]
    assert extra["d"] == _QUOTE_COUNT_USED["zh"]
    assert run.count_table_sent.get("q-first") == 1
    assert run.count_table_sent.get("q-retry") == 1


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("choice", ["start", "cancel"])
def test_single_image_retry_requires_an_explicit_start_for_a_new_quote(monkeypatch, batch, choice):
    chat = "c-1144-single-retry"
    submits: list[dict] = []
    confirmations: list[dict] = []
    token = BOT_CHAT_ID.set(chat)
    try:
        _install(chat, SINGLE, 1, "q-original")
        provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
        turn, run = _run(provider, chat, SINGLE, ("q-original", 1))
        gate = _PlanGate(chat)

        async def price(model, inputs):
            return 0.01

        async def confirm(spec, turn, handle, **kwargs):
            assert len(submits) == 1
            confirmations.append(spec)
            if choice == "start":
                spec["confirmation_id"] = "approval-retry"
            return choice

        monkeypatch.setattr(provider, "_price_one", price)
        monkeypatch.setattr(provider, "_threshold", lambda: 1.0)
        monkeypatch.setattr(provider, "_quote_route", lambda *a: ("test/image-model", {}))
        monkeypatch.setattr(provider, "_confirm_plan", confirm)

        async def go():
            await _dispatch(provider, turn, run, [{"id": "a", "prompt": "single hero"}], ["notask"], submits)
            unchanged = await _dispatch(
                provider, turn, run, [{"id": "b", "prompt": "single hero"}], [], submits)
            assert unchanged["b"] == _SUBMIT_FAIL_NOT_CHARGED["zh"]

            retry = [{"id": "retry", "prompt": "single hero"}]
            result = await _dispatch(
                provider, turn, run, retry if batch else [], ["ok"], submits, quote_id="q-retry", gate=gate)
            if choice == "cancel":
                return result
            if not batch:
                result = await _dispatch(provider, turn, run, retry, ["ok"], submits, gate=gate)
            assert '"submitted": true' in result["retry"]
            return await _dispatch(
                provider, turn, run, [{"id": "extra", "prompt": "single hero"}], [], submits, gate=gate)

        results = asyncio.run(go())
    finally:
        BOT_CHAT_ID.reset(token)
        ACTIVE_TURNS.pop(chat, None)

    assert len(confirmations) == 1 and confirmations[0]["kind"] == "plan_quote"
    assert run.count_table_sent["q-original"] == 1
    if choice == "start":
        assert results["extra"] == _QUOTE_COUNT_USED["zh"]
        assert run.count_table_sent["approval-retry"] == 1
        assert [row["prompt"] for row in submits] == ["single hero", "single hero"]
    else:
        assert "approval-retry" not in run.count_table_sent
        assert [row["prompt"] for row in submits] == ["single hero"]


@pytest.mark.parametrize("quote_id", ["model-quote-call", ""])
async def test_real_start_records_the_ask_id_and_priced_units(monkeypatch, quote_id):
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    chat = chat_store.create_chat(user="default", project="local", provider="local-llm")["id"]
    message = chat_store.create_message(chat_id=chat, role="assistant", blocks=[])
    state = ACTIVE_TURNS[chat] = _TurnState(TurnHandle(), chat, message["id"])
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, chat, PPT)
    store = run.store = SqliteRunStore()
    store.create_run(run_id=run.run_id, chat_id=chat, message_id=message["id"], mode=run.mode, goal=run.goal,
                     owner_id=run.owner_id, workspace_id=run.workspace_id, project_id=run.project_id,
                     state=run.state())
    assert store.acquire_lease(run.run_id, run.lease_owner, float(run.policy["lease_s"]))
    submits: list[dict] = []

    async def price(model, inputs):
        return 0.09

    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_threshold", lambda: 0.01)
    monkeypatch.setattr(provider, "_quote_route", lambda *args: ("test/image-model", {}))
    task = asyncio.create_task(_dispatch(
        provider, turn, run, [{"id": "first", "prompt": "single hero"}], ["notask"], submits,
        quote_id=quote_id, quote_count=7))
    try:
        for _ in range(50):
            if state.blocks or task.done():
                break
            await asyncio.sleep(0)
        if task.done():
            await task
            pytest.fail("Generation finished before the confirmation card was answered")
        [ask] = bot_asks.list_pending_for_chat(chat)
        assert ask.spec["kind"] == "plan_quote"
        assert run.confirmed_image_quote is None and not submits
        assert bot_asks.resolve_confirm_answer(ask, ["start"]) == "answered"
        await asyncio.wait_for(task, timeout=2)
        assert run.confirmed_image_quote == (ask.id, 1)
        assert run.count_table_sent == {ask.id: 1}
        assert store.get_run(run.run_id)["state"]["confirmed_image_quote"] == [ask.id, 1]
        assert len(submits) == 1

        retry = await _dispatch(provider, turn, run, [{"id": "retry", "prompt": "single hero"}], [], submits)
        assert retry["retry"] == _SUBMIT_FAIL_NOT_CHARGED["zh"]
        assert len(submits) == 1
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        bot_asks.cancel_chat_asks(chat)
        ACTIVE_TURNS.pop(chat, None)


async def test_noninteractive_quote_result_does_not_create_an_approval():
    chat = "c-1144-unconfirmed"
    _install(chat, PPT, 1)
    provider = _provider()
    turn, run = _run(provider, chat, PPT)
    submits: list[dict] = []
    try:
        await _dispatch(provider, turn, run, [
            {"id": "first", "prompt": "frame A"}, {"id": "second", "prompt": "frame B"},
        ], ["ok", "ok"], submits)
    finally:
        ACTIVE_TURNS.pop(chat, None)

    assert run.confirmed_image_quote is None and run.count_table_sent == {}
    assert [row["prompt"] for row in submits] == ["frame A", "frame B"]


@pytest.mark.parametrize("approval", ["prior-message", "same-message"])
async def test_strict_quote_scope_refusal_is_not_counted_as_completed(monkeypatch, approval):
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, "c-1160-strict-scope", PPT)
    gate = _PlanGate(turn.chat_id)
    submits = []
    quote = {"quote_id": "quote-a", "quote_steps": [{
        "tool": "generate_image", "arguments": {"skill": PPT, "prompt": "A", "count": 1},
    }]}
    monkeypatch.setitem(ACTIVE_TURNS, turn.chat_id, SimpleNamespace(blocks=[]))

    async def price(model, inputs):
        return 0.07

    async def confirm(spec, *args, **kwargs):
        spec["confirmation_id"] = "approved-a"
        return "start"

    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_threshold", lambda: 0)
    monkeypatch.setattr(provider, "_quote_route", lambda *args: ("test/image-model", {}))
    monkeypatch.setattr(provider, "_confirm_plan", confirm)

    if approval == "prior-message":
        await _dispatch(provider, turn, run, [], [], submits, gate=gate, **quote)
        assert gate.strict
        quote = {}

    trace = SimpleNamespace(events=[])
    results = await _dispatch(provider, turn, run, [
        {"id": "unapproved", "prompt": "B"}, {"id": "approved", "prompt": "A"},
    ], ["ok"], submits, gate=gate, trace=trace, **quote)

    refusal = results["unapproved"]
    assert refusal == _PLAN_REFUSE["zh"]
    assert [(ev.t, ev.is_error) for ev in trace.events if ev.id == "unapproved"] == [
        ("tool_use", False), ("tool_result", True),
    ]
    assert {"role": "tool", "tool_call_id": "unapproved", "content": refusal} in trace.messages
    assert '"submitted": true' in results["approved"]
    assert [row["prompt"] for row in submits] == ["A"]
    assert run.count_table_sent == {"approved-a": 1} and len(run.paid) == 1
    assert trace.done == (["生成图像"] if approval == "prior-message" else ["生成图像", "确认费用"])


@pytest.mark.parametrize(("case", "skill", "copy"), [
    pytest.param("unsupported-ratio", "banner-design-director", "未提交", id="unsupported-ratio"),
    pytest.param("pending-shot-plan", shot_plan.SKILL_ID, shot_plan.REFUSE, id="pending-shot-plan"),
    pytest.param("failed-quote", PPT, "offline quote failure", id="failed-quote"),
])
async def test_pre_submit_error_does_not_add_a_completed_step(monkeypatch, case, skill, copy):
    provider = _provider()
    turn, run = _run(provider, "c-1160-pre-submit", skill)
    submits = []
    quote = {}
    expected_ids = {"generate"}

    if case == "unsupported-ratio":
        turn.user_text = "Use 7:5"
    elif case == "pending-shot-plan":
        run.plan_gate_active = True
    else:
        async def failed_quote(steps, lang, **options):
            raise RuntimeError("offline quote failure")

        monkeypatch.setattr(provider, "_quote_steps", failed_quote)
        monkeypatch.setitem(ACTIVE_TURNS, turn.chat_id, SimpleNamespace(blocks=[]))
        quote = {"quote_id": "quote", "quote_steps": [{
            "tool": "generate_image", "arguments": {"skill": skill, "prompt": "Frame", "count": 1},
        }]}
        expected_ids.add("quote")

    trace = SimpleNamespace(events=[])
    results = await _dispatch(provider, turn, run, [{"id": "generate", "prompt": "Frame"}],
                              [], submits, trace=trace, **quote)

    assert copy in results["generate"]
    assert {ev.id for ev in trace.events if ev.t == "tool_use"} == expected_ids
    errors = [ev for ev in trace.events if ev.t == "tool_result"]
    assert {ev.id for ev in errors} == expected_ids and all(ev.is_error for ev in errors)
    assert trace.messages == [{"role": "tool", "tool_call_id": ev.id, "content": ev.text} for ev in errors]
    assert submits == [] and run.count_table_sent == {} and run.paid == {}
    if case == "pending-shot-plan":
        assert run.plan_gate_active and not run.shot_confirmed and run.shot_cursor == 0
    assert trace.done == []


@pytest.mark.parametrize(("choice", "stop_code"), [
    ("cancel", "user_stop:quote_declined"),
    ("unattended", "awaiting_confirm:not_approved"),
])
async def test_unapproved_quote_remains_visible_without_a_completed_step(monkeypatch, choice, stop_code):
    from test_single_gen_confirm_418 import _one

    provider = _provider()
    turn, run = _run(provider, "c-1160-unapproved-quote", PPT)
    submits = []
    trace = SimpleNamespace(events=[])
    monkeypatch.setitem(ACTIVE_TURNS, turn.chat_id, SimpleNamespace(blocks=[]))

    async def quote_steps(steps, lang, **options):
        return _one()

    async def confirm(spec, *args, **kwargs):
        return choice

    monkeypatch.setattr(provider, "_quote_steps", quote_steps)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    await _dispatch(provider, turn, run, [{"id": "generate", "prompt": "Frame"}], [], submits,
                    quote_id="quote", trace=trace)

    [result] = [ev for ev in trace.events if ev.t == "tool_result"]
    assert result.id == "quote" and result.detail == "cancelled" and not result.is_error
    assert trace.messages == [{"role": "tool", "tool_call_id": "quote", "content": result.text}]
    assert run.pending_stop.code == stop_code
    assert submits == [] and run.count_table_sent == {} and run.paid == {}
    assert trace.done == []


async def test_single_image_skip_does_not_create_a_second_completed_step():
    provider = _provider()
    turn, run = _run(provider, "c-1160-skip-extra-image", SINGLE)
    submits = []
    trace = SimpleNamespace(events=[])
    results = await _dispatch(provider, turn, run, [
        {"id": "accepted", "prompt": "First frame"}, {"id": "skipped", "prompt": "Extra frame"},
    ], ["ok"], submits, trace=trace)

    [skip] = [ev for ev in trace.events if ev.t == "tool_result" and ev.id == "skipped"]
    assert skip.text == results["skipped"] == single_image_skip("generate_image", SINGLE, "zh", 1)
    assert not skip.is_error
    assert {"role": "tool", "tool_call_id": "skipped", "content": skip.text} in trace.messages
    assert '"submitted": true' in results["accepted"]
    assert [row["prompt"] for row in submits] == ["First frame"] and len(run.paid) == 1
    assert trace.done == ["生成图像"]


@pytest.mark.parametrize("choice", ["start", "cancel"])
@pytest.mark.parametrize(("first_count", "next_count"), [(1, 1), (2, 1), (2, 2)])
async def test_distinct_stage_after_an_implicit_approval_needs_a_new_start(
        monkeypatch, choice, first_count, next_count):
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, "c-1147-implicit-stages", PPT)
    checked, submits = [], []
    threshold = 0.01

    async def price(model, inputs):
        return 0.09

    async def confirm(spec, *args, **kwargs):
        checked.append((len(submits), len(spec["lines"])))
        spec["confirmation_id"] = f"approval-{len(checked)}"
        return "start" if len(checked) == 1 else choice

    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_threshold", lambda: threshold)
    monkeypatch.setattr(provider, "_quote_route", lambda *args: ("test/image-model", {}))
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    initial = [{"id": f"first-{i}", "prompt": f"First frame {i}"} for i in range(first_count)]
    next_stage = [{"id": f"next-{i}", "prompt": f"Different frame {i}"} for i in range(next_count)]
    initial_prompts = [call["prompt"] for call in initial]
    next_prompts = [call["prompt"] for call in next_stage]
    gate = _PlanGate(turn.chat_id)

    await _dispatch(provider, turn, run, initial, ["ok"] * first_count, submits, gate=gate)
    threshold = 1.0  # Even a normally unconfirmed price needs its own Start here.
    if first_count > 1:
        scope = run.confirmed_plan_scope
        assert scope["implicit_images"] is True
        legacy = {key: value for key, value in scope.items() if key != "implicit_images"}
        legacy_gate = _PlanGate(turn.chat_id, legacy)
        refused = await _dispatch(provider, turn, run, next_stage, [], submits, gate=legacy_gate)
        assert refused == {call["id"]: _PLAN_REFUSE["zh"] for call in next_stage}
        gate = _PlanGate(turn.chat_id, scope)

    duplicate = {**initial[0], "id": "duplicate"}
    results = await _dispatch(provider, turn, run, [duplicate, *next_stage],
                              ["ok"] * next_count, submits, gate=gate)

    assert results["duplicate"] == _QUOTE_COUNT_USED["zh"]
    assert checked == [(0, first_count), (first_count, next_count)]
    if choice == "start":
        assert [call["prompt"] for call in submits] == initial_prompts + next_prompts
        assert run.count_table_sent == {"approval-1": first_count, "approval-2": next_count}
    else:
        assert [call["prompt"] for call in submits] == initial_prompts
        assert run.count_table_sent == {"approval-1": first_count}


@pytest.mark.parametrize("restore", ["none", "current", "legacy"])
async def test_implicit_quote_prior_stage_frames_are_not_quoted_again(monkeypatch, restore):
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, "c-1160-implicit-stages", PPT)
    gate = _PlanGate(turn.chat_id)
    submits, confirmations = [], []
    monkeypatch.setitem(ACTIVE_TURNS, turn.chat_id, SimpleNamespace(blocks=[]))

    async def price(model, inputs):
        return 0.09

    async def confirm(spec, *args, **kwargs):
        confirmations.append((len(submits), len(spec["lines"])))
        spec["confirmation_id"] = f"approval-{len(confirmations)}"
        return "start"

    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_threshold", lambda: 0)
    monkeypatch.setattr(provider, "_quote_route", lambda *args: ("test/image-model", {}))
    monkeypatch.setattr(provider, "_confirm_plan", confirm)

    await _dispatch(provider, turn, run, [{"id": "a", "prompt": "Alpha"}, {"id": "b", "prompt": "Beta"}],
                    ["ok", "ok"], submits, gate=gate)
    await _dispatch(provider, turn, run, [{"id": "g", "prompt": "Gamma"}], ["ok"], submits, gate=gate)
    if restore != "none":
        saved = run.state()
        if restore == "legacy":
            for quote in saved["quote_submit_charge"].values():
                quote.pop("implicit_frames", None)
            for row in saved["confirmed_image_rows"]:
                row.pop("implicit", None)
        store = SqliteRunStore()
        store.create_run(run_id=run.run_id, chat_id=turn.chat_id, message_id="", mode=run.mode, goal=run.goal,
                         owner_id=run.owner_id, workspace_id=run.workspace_id, project_id=run.project_id,
                         state=saved)
        saved = store.get_run(run.run_id)["state"]
        _, run = _run(provider, turn.chat_id, PPT)
        run.paid = saved["paid"]
        run.load_persisted_counters(saved)
        gate = _PlanGate(turn.chat_id, run.confirmed_plan_scope)

    renamed = {"id": "renamed-a", "prompt": "Alpha"}
    delta = {"id": "d", "prompt": "Delta"}
    results = await _dispatch(provider, turn, run, [renamed, delta], ["ok", "ok"], submits, gate=gate)
    if restore == "legacy":
        assert [row["prompt"] for row in submits] == ["Alpha", "Beta", "Gamma"]
        assert confirmations == [(0, 2), (2, 1)]
        assert results == {"renamed-a": _PLAN_REFUSE["zh"], "d": _PLAN_REFUSE["zh"]}
    else:
        assert [row["prompt"] for row in submits] == ["Alpha", "Beta", "Gamma", "Delta"]
        assert confirmations == [(0, 2), (2, 1), (3, 1)]
        assert results["renamed-a"] == _QUOTE_COUNT_USED["zh"]
        assert run.count_table_sent == {"approval-1": 2, "approval-2": 1, "approval-3": 1}

    # A later explicit Start can approve Alpha again, including when it is a separate tool message.
    await _dispatch(provider, turn, run, [], [], submits, quote_id="explicit-alpha", gate=gate, quote_steps=[
        {"tool": "generate_image", "arguments": {"skill": PPT, "prompt": "Alpha", "count": 1}},
    ])
    before_repeat = len(submits)
    retry = await _dispatch(provider, turn, run, [{**renamed, "id": "explicit-repeat"}], ["ok"], submits, gate=gate)
    assert confirmations[-1] == (before_repeat, 1)
    assert len(submits) == before_repeat + 1 and submits[-1]["prompt"] == "Alpha"
    assert '"submitted": true' in retry["explicit-repeat"]


async def test_pricing_refusal_does_not_use_an_approved_image_unit():
    chat = "c-1144-price-refusal"
    provider = _provider()
    turn, run = _run(provider, chat, PPT, ("q-confirmed", 1))
    submits: list[dict] = []

    async def failed_price(name, args):
        raise TimeoutError("Pricing timed out before dispatch")

    async def price(name, args):
        return 0.0

    run.pricer = failed_price
    skipped = await _dispatch(provider, turn, run, [{"id": "price", "prompt": "hero"}], [], submits)
    assert "价格检查失败" in skipped["price"]
    assert run.count_table_sent == {} and gen_ledger.failures() == []

    run.pricer = price
    result = await _dispatch(provider, turn, run, [{"id": "retry", "prompt": "hero"}], ["ok"], submits)
    assert '"submitted": true' in result["retry"]
    assert run.count_table_sent == {"q-confirmed": 1}
    assert len(submits) == 1


async def test_replaying_a_paid_call_reuses_its_result_after_the_quote_is_spent():
    chat = "c-1144-paid-replay"
    provider = _provider()
    turn, run = _run(provider, chat, PPT, ("q-confirmed", 1))
    submits: list[dict] = []
    call = {"id": "same-tool-call", "prompt": "hero"}

    first = await _dispatch(provider, turn, run, [call], ["ok"], submits)
    replay = await _dispatch(provider, turn, run, [call], [], submits)

    assert '"submitted": true' in first[call["id"]] and '"submitted": true' in replay[call["id"]]
    assert run.count_table_sent == {"q-confirmed": 1}
    assert len(submits) == 1


async def _approve_two_rows(monkeypatch, turn, run, provider, gate):
    async def price(model, inputs):
        return 0.04

    async def confirm(spec, turn, handle, **kwargs):
        spec["confirmation_id"] = "approved-rows"
        return "start"

    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_threshold", lambda: 0)
    monkeypatch.setattr(provider, "_quote_route", lambda *args: ("test/image-model", {}))
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    steps = [{"tool": "generate_image", "arguments": {"skill": PPT, "prompt": name, "count": 1}}
             for name in ("A", "B")]
    await _dispatch(provider, turn, run, [], [], [], quote_id="model-quote", quote_steps=steps, gate=gate)
    assert run.confirmed_image_quote == ("approved-rows", 2)


async def test_successful_row_cannot_spend_another_rows_approval(monkeypatch):
    chat = "c-1144-row-allowance"
    _install(chat, PPT, 2)
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, chat, PPT)
    gate = _PlanGate(chat)
    submits: list[dict] = []
    try:
        await _approve_two_rows(monkeypatch, turn, run, provider, gate)
        await _dispatch(provider, turn, run, [{"id": "a", "prompt": "A"}], ["ok"], submits, gate=gate)
        results = await _dispatch(
            provider, turn, run, [{"id": "duplicate", "prompt": "A"}, {"id": "b", "prompt": "B"}],
            ["ok"], submits, gate=gate)
    finally:
        ACTIVE_TURNS.pop(chat, None)

    assert results["duplicate"] == _PLAN_REFUSE["zh"]
    assert [row["prompt"] for row in submits] == ["A", "B"]
    assert run.count_table_sent == {"approved-rows": 2}


@pytest.mark.parametrize("interrupted", [False, True])
async def test_restored_approval_keeps_rows_and_pending_frames(monkeypatch, interrupted):
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    class Interrupted(BaseException):
        pass

    chat = "c-1144-restored-rows"
    _install(chat, PPT, 2)
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, chat, PPT)
    store = run.store = SqliteRunStore()
    store.create_run(run_id=run.run_id, chat_id=chat, message_id="", mode=run.mode, goal=run.goal,
                     owner_id=run.owner_id, workspace_id=run.workspace_id, project_id=run.project_id,
                     state=run.state())
    assert store.acquire_lease(run.run_id, run.lease_owner, float(run.policy["lease_s"]))
    gate = _PlanGate(chat)
    submits: list[dict] = []
    try:
        await _approve_two_rows(monkeypatch, turn, run, provider, gate)
        first = [{"id": "original", "prompt": "A"}]
        if interrupted:
            with pytest.raises(Interrupted):
                await _dispatch(provider, turn, run, first, [Interrupted()], submits, gate=gate)
        else:
            await _dispatch(provider, turn, run, first, ["ok"], submits, gate=gate)
            run.checkpoint()
        saved = store.get_run(run.run_id)["state"]
        _, restored = _run(provider, chat, PPT)
        restored.paid = saved["paid"]
        restored.load_persisted_counters(saved)
        assert [row["remaining"] for row in restored.confirmed_image_rows] == [0, 1]
        restored_gate = _PlanGate(chat, restored.confirmed_plan_scope)
        replay = await _dispatch(provider, turn, restored, first, [], submits, gate=restored_gate)
        results = await _dispatch(provider, turn, restored, [
            {"id": "unquoted", "prompt": "C"},
            {"id": "new-id", "prompt": "A"},
            {"id": "approved", "prompt": "B"},
        ], ["ok"], submits, gate=restored_gate)
    finally:
        ACTIVE_TURNS.pop(chat, None)

    assert results["unquoted"] == _PLAN_REFUSE["zh"]
    if interrupted:
        assert results["new-id"] == _SUBMIT_FAIL_UNKNOWN["zh"]
    else:
        assert '"submitted": true' in replay["original"]
        assert results["new-id"] == _PLAN_REFUSE["zh"]
    assert [row["prompt"] for row in submits] == ["A", "B"]
    assert restored.count_table_sent == {"approved-rows": 2}


async def test_legacy_remaining_total_does_not_authorize_a_new_call():
    chat = "c-1144-legacy-rows"
    provider = _provider()
    turn, run = _run(provider, chat, PPT)
    run.load_persisted_counters({
        "confirmed_image_quote": ["old-approval", 2],
        "count_table_sent": {"old-approval": 1},
    })
    submits: list[dict] = []
    result = await _dispatch(provider, turn, run, [{"id": "new-id", "prompt": "unverified"}], [], submits)

    assert result["new-id"] == _PLAN_REFUSE["zh"]
    assert run.count_table_sent == {"old-approval": 1} and not submits


async def test_repeated_quote_refusals_stop_without_changing_unknown_billing(monkeypatch):
    from test_agent_budget_391 import Rig, calls

    def script(messages, step):
        if step > 2:
            pytest.fail("the agent kept requesting tools after two groups of three refusals")
        frames = ["Original frame"] if step == 0 else [f"Blocked frame {step}-{i}" for i in range(3)]
        result = calls(*(("generate_image", {"prompt": prompt}) for prompt in frames))
        for call in result["choices"][0]["message"]["tool_calls"]:
            call["id"] = f"round-{step}-{call['id']}"
        return result

    def mcp(name, args, index):
        assert index == 1 and name == "generate_image"
        return _body("disconnect", index)

    rig = Rig(monkeypatch, script, mcp=mcp, prices={"generate_image": 0.04})
    runs = []

    async def confirm(spec, turn, handle, *, run, **kwargs):
        runs.append(run)
        spec["confirmation_id"] = "approval-unknown"
        return "start"

    monkeypatch.setattr(rig.p, "_threshold", lambda: 0)
    monkeypatch.setattr(rig.p, "_quote_route", lambda *args: ("test/image-model", {}))
    monkeypatch.setattr(rig.p, "_confirm_plan", confirm)

    result, events = await rig.send("画一只猫", goal="")
    assert result.run["stop"]["sub"] == "tool_error"
    assert rig.n == 3 and len(rig.paid_mcp()) == 1
    refusals = [e for e in events if e.t == "tool_result" and e.id.startswith(("round-1-", "round-2-"))]
    assert len(refusals) == 6 and all(e.is_error and e.text == _SUBMIT_FAIL_UNKNOWN["zh"] for e in refusals)
    [run] = runs
    [attempt] = run.paid.values()
    assert attempt["status"] == "unknown" and attempt["price"] is None
    assert run.budget.used.credits == 0.0 and run.tracker.gen_calls == 0


async def test_browser_relay_timeout_remains_pending_and_cannot_repeat(monkeypatch):
    chat = "c-1144-relay-timeout"
    _install(chat, PPT, 2)
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, chat, PPT)
    gate = _PlanGate(chat)
    submits: list[dict] = []
    try:
        await _approve_two_rows(monkeypatch, turn, run, provider, gate)
        await _dispatch(provider, turn, run, [{"id": "a", "prompt": "A"}], ["relay_timeout"], submits, gate=gate)
        result = await _dispatch(provider, turn, run, [{"id": "retry", "prompt": "A"}], [], submits, gate=gate)
    finally:
        ACTIVE_TURNS.pop(chat, None)

    assert result["retry"] == _SUBMIT_FAIL_UNKNOWN["zh"]
    assert len(submits) == 1


@pytest.mark.parametrize("tab_closes", [False, True])
async def test_lost_browser_reply_is_unknown_from_mcp_through_usage_and_replay(bot_client, monkeypatch, tab_closes):
    from conftest import SENT
    from server import PromptServer

    from ComfyArt.api import mcp_commands
    from ComfyArt.api.bot_turns import _TurnState
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.api.providers import AgentLlmProvider
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    chat = chat_store.create_chat(user="default", project="relay-project", provider="local-llm")["id"]
    client = "relay-page"
    sockets = PromptServer.instance.sockets
    sockets[client] = object()
    await bot_client.post("/comfyart/mcp_page", json={"client_id": client, "project": "relay-project"})
    transport_results = []

    async def no_reply(action, payload, project, timeout, **kwargs):
        if tab_closes:
            asyncio.get_running_loop().call_soon(sockets.pop, client, None)
        return await mcp_commands.submit_command(action, payload, project, timeout=0.05, **kwargs)

    monkeypatch.setattr(canvas, "submit_command", no_reply)
    # This fixture builds the run directly. Its HTTP call still uses the in-process Agent transport.
    provider = _provider(AgentLlmProvider)
    real_mcp = provider._mcp_call_tool

    async def capture(*args, **kwargs):
        response = await real_mcp(*args, **kwargs)
        transport_results.append(response[0])
        return response

    monkeypatch.setattr(provider, "_mcp_call_tool", capture)
    turn, run = _run(provider, chat, PPT, ("confirmed-test", 1))
    turn.project_id = run.project_id = "relay-project"
    turn.mcp_endpoint = str(bot_client.make_url(f"/comfyart/mcp?bot_chat={chat}"))
    handle = TurnHandle()
    monkeypatch.setitem(ACTIVE_TURNS, chat, _TurnState(handle, chat, "relay-message"))
    store = run.store = SqliteRunStore()
    store.create_run(run_id=run.run_id, chat_id=chat, message_id="", mode=run.mode, goal=run.goal,
                     owner_id=run.owner_id, workspace_id=run.workspace_id, project_id=run.project_id,
                     state=run.state())
    assert store.acquire_lease(run.run_id, run.lease_owner, float(run.policy["lease_s"]))

    async def price(name, args):
        return 0.04

    run.pricer = price
    original = {"id": "first-image", "prompt": "One plain sample"}
    try:
        result = await _dispatch(provider, turn, run, [original], None, [], session=bot_client.session, handle=handle)
        retry = await _dispatch(provider, turn, run, [{**original, "id": "second-id"}], None, [],
                                session=bot_client.session, handle=handle)
    finally:
        sockets.pop(client, None)

    [reply] = transport_results
    payload = json.loads(reply.removeprefix("[tool error] "))
    assert payload["status"] == "unknown" and payload["possibly_billed"] is True
    assert payload["fallback_blocked"] is True and payload["generation_succeeded"] is None
    assert ("closed before" if tab_closes else "may still complete") in payload["error"]
    assert "扣费情况未知" in result["notice"] and "画布" in result["notice"]
    assert retry["second-id"] == _SUBMIT_FAIL_UNKNOWN["zh"]
    [command] = [event for name, event in SENT if name == mcp_commands.COMMAND_EVENT]
    assert command["action"] == "generate_image"
    late = await bot_client.post("/comfyart/mcp_command_result", json={
        "command_id": command["id"], "ok": True, "result": {"ids": ["already-sent"]},
    })
    assert await late.json() == {"ok": False, "reason": "unknown or expired command"}
    [usage] = store.list_usage_events(run_id=run.run_id)
    assert (usage["status"], usage["amount_usd"], run.budget.used.credits) == ("unknown", None, 0.0)
    assert run.count_table_sent == {"confirmed-test": 1}


async def test_budget_increase_does_not_authorize_retry_after_unquoted_failure(monkeypatch):
    chat = "c-1144-over-budget"
    provider = _provider()
    turn, run = _run(provider, chat, PPT)
    submits, approvals = [], []
    run.budget.limits.credits = 0

    async def price(name, args):
        return 0.04

    async def confirm(turn, handle, lang, name, amount, left):
        approvals.append(name)
        return True

    run.pricer = price
    monkeypatch.setattr(provider, "_confirm_over_quote", confirm)
    await _dispatch(provider, turn, run, [{"id": "a", "prompt": "A"}], ["disconnect"], submits)
    result = await _dispatch(provider, turn, run, [{"id": "retry", "prompt": "A"}], [], submits)

    assert approvals == ["generate_image"]
    assert result["retry"] == _SUBMIT_FAIL_UNKNOWN["zh"]
    assert run.confirmed_image_quote is None and len(submits) == 1


async def test_rejected_admission_does_not_raise_the_credit_ceiling():
    provider = _provider()
    _turn, run = _run(provider, "c-1144-refused-budget", PPT)
    approvals: list[float] = []
    run.budget.limits.credits = 0.02

    async def price(name, args):
        return 0.04

    async def confirm(name, args, amount, left):
        approvals.append(amount)
        return True

    run.pricer = price
    result = await agent_loop.paid_gate(
        run, "generate_image", {"prompt": "A"}, confirm, "refused",
        on_admitted=lambda: "The approved line has already been used.",
    )

    assert approvals == [0.04]
    assert result == ("skip", "The approved line has already been used.", 0.0)
    assert run.budget.limits.credits == 0.02
    assert run.paid == {}


@pytest.mark.parametrize("stop_during", ["pricing", "over_quote"])
async def test_stop_during_paid_admission_does_not_reserve_or_submit(monkeypatch, stop_during):
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    provider = _provider()
    turn, run = _run(provider, "c-1147-stop-admission", PPT, ("image-approval", 1))
    handle = TurnHandle()
    submits, budget_asks = [], []
    run.budget.limits.credits = 0.02
    store = run.store = SqliteRunStore()
    store.create_run(run_id=run.run_id, chat_id=turn.chat_id, message_id="", mode=run.mode, goal=run.goal,
                     owner_id=run.owner_id, workspace_id=run.workspace_id, project_id=run.project_id,
                     state=run.state())
    assert store.acquire_lease(run.run_id, run.lease_owner, float(run.policy["lease_s"]))

    async def price(name, args):
        if stop_during == "pricing":
            handle.stop_requested = True
        return 0.04

    async def confirm(turn, handle, lang, name, amount, left):
        budget_asks.append(amount)
        handle.stop_requested = True
        return True

    run.pricer = price
    monkeypatch.setattr(provider, "_confirm_over_quote", confirm)
    await _dispatch(provider, turn, run, [{"id": "one", "prompt": "A"}], ["ok"], submits, handle=handle)

    assert handle.stop_requested and not submits
    assert budget_asks == ([0.04] if stop_during == "over_quote" else [])
    assert run.budget.limits.credits == 0.02
    assert run.count_table_sent == run.paid == run.quote_submit_charge == {}
    assert store.list_usage_events(run_id=run.run_id) == []


@pytest.mark.parametrize(
    ("outcome", "status", "amount"), [("ok", "done", 0.04), ("notask", "failed", 0.0),
                                    ("disconnect", "unknown", None)])
async def test_usage_preserves_the_billing_outcome(monkeypatch, outcome, status, amount):
    from ComfyArt.api import wavespeed
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    provider = _provider()
    turn, run = _run(provider, "c-1147-usage", PPT)
    store = run.store = SqliteRunStore()
    store.create_run(run_id=run.run_id, chat_id=turn.chat_id, message_id="", mode=run.mode, goal=run.goal,
                     owner_id=run.owner_id, workspace_id=run.workspace_id, project_id=run.project_id,
                     state=run.state())
    assert store.acquire_lease(run.run_id, run.lease_owner, float(run.policy["lease_s"]))
    monkeypatch.setattr("ComfyArt.api.providers.ensure_run_store", lambda: store)

    async def price(name, args):
        return 0.04

    run.pricer = price
    submits: list[dict] = []
    call = [{"id": "one", "prompt": "A"}]
    await _dispatch(provider, turn, run, call, [outcome], submits)

    [event] = store.list_usage_events(run_id=run.run_id)
    assert (event["status"], event["amount_usd"]) == (status, amount)
    api_default = await wavespeed.usage_list(SimpleNamespace(query={}))
    api_with_unknown = await wavespeed.usage_list(SimpleNamespace(query={"include_unknown": "1"}))
    default_items = json.loads(api_default.body)["items"]
    extended_items = json.loads(api_with_unknown.body)["items"]
    if status == "unknown":
        assert run.budget.used.credits == 0.0
        assert "billing unknown" in event["reason"] and "not charged" not in event["reason"]
        [item] = extended_items
        assert item["amount_usd"] is None and item["status"] == "unknown" and default_items == []
        run.checkpoint()
        saved = store.get_run(run.run_id)["state"]
        _, restored = _run(provider, turn.chat_id, PPT)
        restored.paid = saved["paid"]
        restored.load_persisted_counters(saved)
        replay = await _dispatch(provider, turn, restored, call, [], submits)
        assert "可能已扣费" in replay["one"] and len(submits) == 1
        assert store.list_usage_events(run_id=run.run_id) == [event]
    elif status == "done":
        assert run.budget.used.credits == amount
        assert default_items == extended_items and default_items[0]["amount_usd"] == amount
    else:
        assert "not charged" in event["reason"] and default_items == extended_items == []


def test_failed_frame_of_n_is_not_resent_and_attempts_stay_within_n():
    chat = "c-1144-frames"
    n = 3
    token = BOT_CHAT_ID.set(chat)
    submits: list[dict] = []
    try:
        provider = _provider()
        turn, run = _run(provider, chat, PPT, ("q-confirmed", n))

        async def go():
            await _dispatch(provider, turn, run, [
                {"id": "a", "prompt": "frame A"},
                {"id": "b", "prompt": "frame B"},
            ], ["ok", "notask"], submits)
            return await _dispatch(provider, turn, run, [
                {"id": "b2", "prompt": "frame B"},
                {"id": "c", "prompt": "frame C"},
            ], ["ok", "ok"], submits)

        results = asyncio.run(go())
    finally:
        BOT_CHAT_ID.reset(token)
        ACTIVE_TURNS.pop(chat, None)

    assert [row["prompt"] for row in submits] == ["frame A", "frame B", "frame C"]
    assert len(submits) <= n
    assert results["b2"] == _SUBMIT_FAIL_NOT_CHARGED["zh"]
    assert "job-" in results["c"]
    assert len(gen_ledger.failures()) == 1
    assert run.count_table_sent.get("q-confirmed") == n


def test_successful_single_image_and_n_frame_flows_keep_the_prompt():
    single_chat = "c-1144-single-ok"
    multi_chat = "c-1144-multi-ok"
    single_token = BOT_CHAT_ID.set(single_chat)
    submits: list[dict] = []
    try:
        provider = _provider()
        turn, run = _run(provider, single_chat, SINGLE, ("q-single", 1))
        expected = apply_generate(
            {"skill": SINGLE, "prompt": "one hero", "count": 1}, SINGLE, confirmed_images=1)
        asyncio.run(_dispatch(
            provider, turn, run, [{"id": "s", "prompt": "one hero"}], ["ok"], submits))
        assert len(submits) == 1
        assert submits[0]["prompt"] == "one hero"
        assert (submits[0]["width"], submits[0]["height"], submits[0]["count"]) == (
            expected["width"], expected["height"], expected["count"])
    finally:
        BOT_CHAT_ID.reset(single_token)
        ACTIVE_TURNS.pop(single_chat, None)

    multi_token = BOT_CHAT_ID.set(multi_chat)
    multi_submits: list[dict] = []
    try:
        provider = _provider()
        turn, run = _run(provider, multi_chat, PPT, ("q-three", 3))
        prompts = ["page 1", "page 2", "page 3"]
        asyncio.run(_dispatch(
            provider, turn, run,
            [{"id": f"p{i}", "prompt": prompt} for i, prompt in enumerate(prompts)],
            ["ok", "ok", "ok"], multi_submits))
    finally:
        BOT_CHAT_ID.reset(multi_token)
        ACTIVE_TURNS.pop(multi_chat, None)

    assert [row["prompt"] for row in multi_submits] == prompts
    assert all(row["count"] == 1 for row in multi_submits)
    assert all("生成失败" not in row["prompt"] and "confirm again" not in row["prompt"] for row in multi_submits)


@pytest.mark.parametrize("legacy", [False, True])
def test_restored_quote_of_three_sends_nothing_more(fresh_user_dir, legacy):  # noqa: ARG001
    """Three sends, checkpoint, restore. The fourth generate_image is not sent."""
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    chat = "c-1144-restore"
    token = BOT_CHAT_ID.set(chat)
    submits: list[dict] = []
    try:
        blocks = _install(chat, PPT, 3)
        provider = _provider()
        turn, run = _run(provider, chat, PPT, ("q-confirmed", 3))
        store = SqliteRunStore()
        run.store = store
        run.blocks = list(blocks)
        store.create_run(
            run_id=run.run_id, chat_id=chat, message_id="", mode=run.mode, goal=run.goal,
            owner_id=run.owner_id, workspace_id=run.workspace_id, project_id=run.project_id,
            state=run.state())
        assert store.acquire_lease(run.run_id, run.lease_owner, float(run.policy["lease_s"]))
        prompts = ["page 1", "page 2", "page 3"]
        asyncio.run(_dispatch(
            provider, turn, run,
            [{"id": f"p{i}", "prompt": prompt} for i, prompt in enumerate(prompts)],
            ["ok", "ok", "ok"], submits))
        run.checkpoint(run.messages)
        saved = store.get_run(run.run_id)
        assert saved["state"]["count_table_sent"]["q-confirmed"] == 3
        if legacy:
            del saved["state"]["confirmed_image_quote"]

        fresh = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
        fresh.current_skill = PPT
        fresh.pricer = run.pricer
        fresh.blocks = list(saved["state"]["blocks"])
        fresh.load_persisted_counters(saved["state"])
        assert fresh.confirmed_image_quote == ("q-confirmed", 3)
        assert fresh.count_table_sent["q-confirmed"] == 3
        ACTIVE_TURNS.pop(chat, None)
        BOT_CHAT_ID.reset(token)
        token = None
        results = asyncio.run(_dispatch(
            provider, turn, fresh, [{"id": "extra", "prompt": "page 4"}], ["ok"], submits))
    finally:
        if token is not None:
            BOT_CHAT_ID.reset(token)
        ACTIVE_TURNS.pop(chat, None)

    assert [row["prompt"] for row in submits] == prompts
    assert results["extra"] == _QUOTE_COUNT_USED["zh"]
    assert "load_persisted_counters" in inspect.getsource(agent_loop.run)
    assert fresh.count_table_sent["q-confirmed"] == 3
