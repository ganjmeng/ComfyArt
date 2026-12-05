"""#1144: a failed generate_image is not submitted again without a new confirmation.

Every case goes through LocalLlmProvider._dispatch_tools. The provider call is a
mock. No WaveSpeed, DeepSeek, Replicate, or kie request is made.
"""
from __future__ import annotations

import asyncio
import inspect
import json

from ComfyArt.api import gen_ledger
from ComfyArt.api.bot_turns import ACTIVE_TURNS
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
from ComfyArt.bot import agent_loop
from ComfyArt.bot.local_llm import (
    LocalLlmProvider,
    _PlanGate,
    _QUOTE_COUNT_USED,
    _SUBMIT_FAIL_NOT_CHARGED,
    _SUBMIT_FAIL_UNKNOWN,
)
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from ComfyArt.bot.skill_output import apply_generate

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


def _provider():
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")

    async def quote_steps(steps, lang, active_skill=None):
        return None

    provider._quote_steps = quote_steps
    return provider


def _run(provider, chat: str, skill: str):
    turn = TurnRequest(
        chat_id=chat, user_text="draw", lang="zh",
        mcp_endpoint="http://127.0.0.1/mcp", model="m",
    )
    run = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
    run.current_skill = skill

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
    raise AssertionError(kind)


async def _dispatch(provider, turn, run, calls: list[dict], outcomes: list[str], submits: list):
    """One _dispatch_tools batch. ``outcomes`` are consumed only by real provider submits."""
    results: dict[str, str] = {}

    async def emit(ev):
        if getattr(ev, "t", "") == "tool_result" and getattr(ev, "name", "") == "generate_image":
            results[str(getattr(ev, "id", ""))] = str(getattr(ev, "text", "") or "")

    sent = 0

    async def mcp(self, session, endpoint, name, args):
        nonlocal sent
        assert name == "generate_image", name
        sent += 1
        submits.append(dict(args))
        return _body(outcomes[sent - 1], sent), []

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
    await provider._dispatch_tools(
        tool_calls, session=None, turn=turn, emit=emit, handle=TurnHandle(),
        messages=[], done=[], lang="zh", skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=_PlanGate(turn.chat_id), usage=None, llm_model="m",
    )
    return results


def test_notaskid_failure_is_not_resubmitted_and_ledger_has_one_failure():
    chat = "c-1144-notask"
    token = BOT_CHAT_ID.set(chat)
    submits: list[dict] = []
    try:
        _install(chat, PPT, 1)
        provider = _provider()
        turn, run = _run(provider, chat, PPT)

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


def test_connection_timeout_is_possibly_billed_and_not_resubmitted():
    chat = "c-1144-timeout"
    token = BOT_CHAT_ID.set(chat)
    submits: list[dict] = []
    try:
        _install(chat, PPT, 1)
        provider = _provider()
        turn, run = _run(provider, chat, PPT)

        async def go():
            await _dispatch(provider, turn, run, [{"id": "a", "prompt": "slide one"}], ["timeout"], submits)
            return await _dispatch(
                provider, turn, run, [{"id": "b", "prompt": "slide one"}], ["ok"], submits)

        results = asyncio.run(go())
    finally:
        BOT_CHAT_ID.reset(token)
        ACTIVE_TURNS.pop(chat, None)

    assert len(submits) == 1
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
        _install(chat, PPT, 1, "q-first")
        provider = _provider()
        turn, run = _run(provider, chat, PPT)

        async def go():
            await _dispatch(provider, turn, run, [{"id": "a", "prompt": "slide one"}], ["notask"], submits)
            blocked = await _dispatch(
                provider, turn, run, [{"id": "b", "prompt": "slide one"}], ["ok"], submits)
            _install(chat, PPT, 1, "q-retry")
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


def test_failed_frame_of_n_is_not_resent_and_attempts_stay_within_n():
    chat = "c-1144-frames"
    n = 3
    token = BOT_CHAT_ID.set(chat)
    submits: list[dict] = []
    try:
        _install(chat, PPT, n)
        provider = _provider()
        turn, run = _run(provider, chat, PPT)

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
        _install(single_chat, SINGLE, 1, "q-single")
        provider = _provider()
        turn, run = _run(provider, single_chat, SINGLE)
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
        _install(multi_chat, PPT, 3, "q-three")
        provider = _provider()
        turn, run = _run(provider, multi_chat, PPT)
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


def test_restored_quote_of_three_sends_nothing_more(fresh_user_dir):  # noqa: ARG001
    """Three sends, checkpoint, restore. The fourth generate_image is not sent."""
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    chat = "c-1144-restore"
    token = BOT_CHAT_ID.set(chat)
    submits: list[dict] = []
    try:
        blocks = _install(chat, PPT, 3)
        provider = _provider()
        turn, run = _run(provider, chat, PPT)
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

        fresh = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
        fresh.current_skill = PPT
        fresh.pricer = run.pricer
        fresh.blocks = list(saved["state"]["blocks"])
        fresh.load_persisted_counters(saved["state"])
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
