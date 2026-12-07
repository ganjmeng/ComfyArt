"""Exercise the actual Agent quote/dispatch loop with a cold schema and a $0.03 fixture."""
from __future__ import annotations

import asyncio

import pytest

from ComfyArt.api import wavespeed
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from ComfyArt.tests.test_linkedin_size_707 import FIXTURE, QWEN_EDIT
from ComfyArt.tests.test_plan_quote_235 import _provider, _tc


@pytest.mark.parametrize("catalog_available", [True, False])
async def test_cold_exact_canvas_quote_waits_for_start_or_refuses_dispatch(monkeypatch, catalog_available):
    provider = _provider()
    cached = {}
    events = []
    offered = asyncio.Event()
    approved = asyncio.Event()
    args = {"skill": "logo-abstract", "prompt": "a minimal mark", "ratio": "1:1",
            "refs": ["shape:source"], "ref_modes": ["content"]}
    responses = [
        [_tc(1, "quote_plan", {"steps": [{"tool": "generate_image", "arguments": args}]})],
        [_tc(2, "generate_image", args)],
        [],
    ]

    async def catalog(refresh=False):
        events.append("catalog")
        if not catalog_available:
            raise wavespeed.WaveSpeedError("offline catalog fixture")
        cached.update({QWEN_EDIT: FIXTURE[QWEN_EDIT]})
        return cached

    async def price(model, inputs):
        assert model == QWEN_EDIT and inputs["size"] == "2048*2048"
        events.append("price")
        return 0.03, "quote", "fixture"

    async def request(_session, _method, url, **_kwargs):
        if url.endswith("/chat/completions"):
            calls = responses.pop(0)
            return {"choices": [{"message": {"content": "" if calls else "Done", "tool_calls": calls}}]}
        return {"result": {"tools": [{"name": "generate_image"}]}}

    async def confirm(spec, _turn, _handle, **_kwargs):
        assert spec["total"] == "3 积分"
        assert "每次付费生成" in spec["prompt"]
        events.append("card")
        offered.set()
        await approved.wait()
        spec["confirmation_id"] = "confirmed-logo"
        events.append("start")
        return "start"

    async def dispatch(_session, _endpoint, name, arguments):
        assert name == "generate_image" and arguments["refs"] == args["refs"]
        events.append("dispatch")
        return '{"status":"running","ids":["shape:result"],"submitted":true}', []

    async def emit(_event):
        pass

    monkeypatch.setattr(wavespeed, "cached_models", lambda: dict(cached))
    monkeypatch.setattr(wavespeed, "catalog", catalog)
    monkeypatch.setattr(provider, "_threshold", lambda: 0.5)
    monkeypatch.setattr(provider, "_request_json", request)
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", dispatch)
    turn = TurnRequest(chat_id="exact-canvas-cold", user_text="做一个极简标志", lang="zh", mcp_endpoint="http://x/mcp", model="m")

    async with asyncio.timeout(5):
        if catalog_available:
            task = asyncio.create_task(provider.send(turn, emit, TurnHandle()))
            try:
                await offered.wait()
                assert events == ["catalog", "price", "card"]
                approved.set()
                result = await task
            finally:
                if not task.done():
                    task.cancel()
            assert not result.error and events == ["catalog", "price", "card", "start", "dispatch"]
        else:
            result = await provider.send(turn, emit, TurnHandle())
            assert result.error and "2048" in result.error
            assert events == ["catalog"]
