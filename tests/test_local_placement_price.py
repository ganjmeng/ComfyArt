"""An approved placement image keeps its exact cap from the Local plan to WaveSpeed."""

import json
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import pytest

from ComfyArt.api import mcp, paid_handoff, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
from test_fallback_provider_handoff import approved, run as browser_run  # noqa: F401
from test_quote_resubmit_1144 import _run
from test_wavespeed import T2I, uncurated, ws  # noqa: F401


@pytest.mark.parametrize("live, tamper", [(.68, None), (1.20, None), (None, None), (.68, "size")])
async def test_local_placement_quote_reaches_the_final_provider_payload(monkeypatch, ws, approved, live, tamper):
    _, handle, active = approved
    skill = "meta-ads-creative-director"
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, active.chat_id, skill)
    ws["prices"][T2I] = .75
    events, requests, browser_status = [], [], []

    async def confirm(spec, *args, **kwargs):
        spec["confirmation_id"] = "placement-start"
        ws["prices"][T2I] = live
        return "start"

    async def relay(action, args, project, timeout, *, chat):
        assert (action, project, chat) == ("generate_image", "p", turn.chat_id)
        seal = args.get(paid_handoff.KEY, {})
        requests.append(args)
        payload = {key: args[key] for key in ("model", "prompt", "width", "height")}
        if tamper == "size":
            payload["height"] = 768
        response = await browser_run(seal.get("token"), {**payload, "feature": "text_to_image", "confirmed": True})
        browser_status.append(response.status)
        if response.status == 200:
            return {"ids": ["shape:placed"], "model": T2I}
        return {"status": "failed", "submitted": False, "fallback_blocked": True, **json.loads(response.body)["error"]}

    async def call(_session, _endpoint, name, args):
        url = f"/comfyart/mcp?bot_chat={active.chat_id}&bot_turn={active.message_id}"
        request = make_mocked_request("POST", url)
        request.json = AsyncMock(return_value={"jsonrpc": "2.0", "id": "local", "method": "tools/call",
                                                "params": {"name": name, "arguments": args}})
        result = json.loads((await mcp.mcp_post(request)).body)["result"]
        return result["content"][0]["text"], []

    async def emit(event):
        events.append(event)

    monkeypatch.setattr(mcp, "internal_request", lambda request: True)
    monkeypatch.setattr(mcp, "mcp_enabled", lambda: True)
    monkeypatch.setattr(canvas, "submit_command", relay)
    monkeypatch.setattr(provider, "_price_one", AsyncMock(return_value=(.75, "quote", "")))
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", call)
    args = {"skill": skill, "stage": 2, "model": T2I, "prompt": "Prepare a launch direction board.", "count": 1}
    await provider._dispatch_tools(
        [{"id": "board", "function": {"name": "generate_image", "arguments": json.dumps(args)}}],
        session=None, turn=turn, emit=emit, handle=handle, messages=[], done=[], lang="en",
        skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=_PlanGate(turn.chat_id), usage=None, llm_model="m",
    )

    if live is not None and live <= .75 and not tamper:
        assert browser_status == [200]
        [(model, payload)] = ws["submits"]
        assert model == T2I and payload["size"] == "2048*1152"
        assert ws["quotes"][-1]["input"] == payload
        assert run.budget.used.credits == live
    else:
        assert ws["submits"] == [] and browser_status == [400]
        assert run.budget.used.credits == 0
        assert run.quote_submit_charge["placement-start"]["last"] == "not_charged"
    (request,) = requests
    seal = request[paid_handoff.KEY]
    assert seal["primary"] is True and seal["model"] == T2I
    assert request["width"] == 2048 and request["height"] == 1152
    assert all(paid_handoff.KEY not in (event.input or {}) for event in events if event.t == "tool_use")
    assert (await browser_run(seal["token"])).status == 400
