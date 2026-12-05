"""#1136 COUNT_TABLE split must not depend on BOT_CHAT_ID / GUARD_CHAT_ID. Offline, $0.

Bug on 30f411c6: confirmed_quote_key() / confirmed_quote_image_count() read the confirmed quote through
generation_bind.current_turn_blocks(), which needs BOT_CHAT_ID or GUARD_CHAT_ID. Those context vars are
set only in api/mcp.py (the MCP tool server), not on the agent-loop path that runs _dispatch_tools, so a
live turn sees an empty key and a COUNT_TABLE skill ships 1 image whatever was confirmed. The #1136 tests
all hid this by calling BOT_CHAT_ID.set(chat).

These tests run the real LocalLlmProvider._dispatch_tools and never set BOT_CHAT_ID, GUARD_CHAT_ID or any env
var. The only inputs are what the live loop has: turn.chat_id, ACTIVE_TURNS[chat_id].blocks, run.blocks.
Fail on 30f411c6; pass once the split reads via turn.chat_id -> ACTIVE_TURNS -> run.blocks.
"""
from __future__ import annotations

import json

import pytest

SID = "crt-interface"


def _blocks(count: int, qid: str = "q-confirmed") -> list:
    return [{
        "type": "tool_use", "id": qid, "name": "quote_plan",
        "input": {"steps": [{"tool": "generate_image", "arguments": {"count": count, "skill": SID}}]},
    }, {
        "type": "tool_result", "id": qid, "name": "quote_plan",
        "status": "ok", "text": '{"ok": true, "start": true}',
    }]


@pytest.fixture
def no_ctx(monkeypatch):
    """Prove the context is empty exactly as on the agent-loop path."""
    from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID
    assert BOT_CHAT_ID.get() == "" and GUARD_CHAT_ID.get() == ""
    yield
    assert BOT_CHAT_ID.get() == "" and GUARD_CHAT_ID.get() == "", "a test leaked the chat context var"


async def _dispatch(counts, chat, *, active_blocks=None, run_blocks=None, ratio="4:3"):
    from ComfyArt.api.bot_turns import ACTIVE_TURNS
    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    invocations: list = []
    results: dict = {}

    async def emit(ev):
        if getattr(ev, "t", "") == "tool_result" and getattr(ev, "name", "") == "generate_image":
            results[str(getattr(ev, "id", ""))] = str(getattr(ev, "text", "") or "")

    async def mcp(self, session, endpoint, name, args):
        invocations.append(dict(args))
        return json.dumps({"id": f"job-{len(invocations)}", "status": "submitted", "submitted": True}), []

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn = TurnRequest(chat_id=chat, user_text="draw", lang="zh", mcp_endpoint="http://127.0.0.1/mcp", model="m")
    run = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
    run.current_skill = SID
    if run_blocks is not None:
        run.blocks = list(run_blocks)

    async def pricer(model, inputs):
        return 0.04

    async def models_for(feature):
        return [("openai/gpt-image-2.6-flare/edit", 0.04)]

    async def confirm(spec, turn, handle, **_kw):
        return "start"

    provider._price_one = pricer
    provider._models_for = models_for
    provider._confirm_plan = confirm
    provider._mcp_call_tool = mcp.__get__(provider, LocalLlmProvider)
    if active_blocks is not None:
        ACTIVE_TURNS[chat] = type("S", (), {"blocks": list(active_blocks)})()
    tool_calls = [{"id": f"t{i + 1}", "function": {"name": "generate_image", "arguments": json.dumps({
        "skill": SID, "prompt": f"crt hero {i + 1}", "ratio": ratio, "count": n})}} for i, n in enumerate(counts)]
    try:
        await provider._dispatch_tools(
            tool_calls, session=None, turn=turn, emit=emit, handle=TurnHandle(),
            messages=[], done=[], lang="zh", skill_cache={},
            loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
            gate=_PlanGate(turn.chat_id), usage=None, llm_model="m")
    finally:
        ACTIVE_TURNS.pop(chat, None)
    return invocations, results, run


async def test_confirmed_three_sends_exactly_three_without_context_vars(no_ctx):
    inv, results, run = await _dispatch([1, 1, 1, 1, 1], "qa-next2-c3", active_blocks=_blocks(3))
    assert len(inv) == 3, f"confirmed 3 sent {len(inv)} (empty key -> allowance 1 is the 30f411c6 bug)"
    assert all(c["count"] == 1 for c in inv)
    assert [c["prompt"] for c in inv] == ["crt hero 1", "crt hero 2", "crt hero 3"]
    assert results["t4"] and results["t5"]  # the two extras got the fixed skip, not a charge


async def test_confirmed_three_splits_one_model_call_of_five_into_three(no_ctx):
    inv, _results, _run = await _dispatch([5], "qa-next2-c3-split", active_blocks=_blocks(3))
    assert len(inv) == 3 and all(c["count"] == 1 for c in inv)


async def test_confirmed_three_counts_via_run_blocks_after_a_restore(no_ctx):
    """No live ACTIVE_TURNS entry (checkpoint resume): the run's own blocks carry the quote."""
    inv, _results, run = await _dispatch([1, 1, 1, 1], "qa-next2-restore", run_blocks=_blocks(3))
    assert len(inv) == 3


async def test_open_count_sends_exactly_one_without_context_vars(no_ctx):
    inv, results, _run = await _dispatch([1, 1, 1], "qa-next2-open", active_blocks=[])
    assert len(inv) == 1 and inv[0]["count"] == 1 and inv[0]["prompt"] == "crt hero 1"


async def test_count_is_recorded_under_the_confirmed_quote_id(no_ctx):
    _inv, _results, run = await _dispatch([1, 1, 1], "qa-next2-key", active_blocks=_blocks(3, "q-xyz"))
    sent = getattr(run, "count_table_sent", {}) or {}
    assert sent.get("q-xyz") == 3, f"count keyed under {sent!r}, not the confirmed quote id (empty key = the bug)"


async def test_control_same_input_with_BOT_CHAT_ID_set_gives_three():
    """Control, not a requirement: the old tests' setup. Passes on 30f411c6 -> the context var is the whole bug."""
    from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
    token = BOT_CHAT_ID.set("qa-next2-control")
    try:
        inv, _r, _run = await _dispatch([1, 1, 1, 1, 1], "qa-next2-control", active_blocks=_blocks(3))
    finally:
        BOT_CHAT_ID.reset(token)
    assert len(inv) == 3
