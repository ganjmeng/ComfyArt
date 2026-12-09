"""An active clarification defers later paid calls at shared dispatch."""

import json
from unittest.mock import AsyncMock

import pytest

from ComfyArt.api import bot_asks, bot_turns
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
from ComfyArt.bot.providers import TurnHandle, TurnRequest


@pytest.mark.parametrize("tool", ["quote_plan", "generate_image"])
async def test_pending_question_defers_paid_tool_without_a_builtin_skill(monkeypatch, tool):
    chat_id = "imported-creative-workflow"
    handle = TurnHandle()
    state = bot_turns._TurnState(handle, chat_id, "message")
    state.blocks.append({
        "type": "ask", "kind": bot_asks.QUESTION_KIND, "status": "pending",
    })
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat_id, state)
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    quote, dispatch = AsyncMock(), AsyncMock()
    monkeypatch.setattr(provider, "_quote_steps", quote)
    monkeypatch.setattr(provider, "_mcp_call_tool", dispatch)
    turn = TurnRequest(chat_id=chat_id, user_text="Draft an ad", lang="en",
                       mcp_endpoint="http://127.0.0.1/mcp", model="fixture")
    messages = []
    await provider._dispatch_tools(
        [{"id": "paid", "function": {"name": tool, "arguments": "{}"}}],
        session=None, turn=turn, emit=AsyncMock(), handle=handle,
        messages=messages, done=[], lang="en", skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}},
        gate=_PlanGate(chat_id), usage=None, llm_model="fixture",
    )
    quote.assert_not_awaited()
    dispatch.assert_not_awaited()
    result = json.loads(messages[-1]["content"])
    assert (result["status"], result["reason"]) == ("deferred", "awaiting_user_answer")
