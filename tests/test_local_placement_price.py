"""An approved placement image keeps its exact cap from the Local plan to WaveSpeed."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import pytest

from ComfyArt.api import gen_ledger, mcp, paid_handoff, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate, _book_submit_failure
from test_fallback_provider_handoff import approved, run as browser_run  # noqa: F401
from test_quote_resubmit_1144 import _run
from test_wavespeed import T2I, uncurated, ws  # noqa: F401


LOCAL_PENDING = {"status": "unknown", "possibly_billed": True, "fallback_blocked": True,
                 "error": "结果待确认\n暂时无法确认处理结果，请勿重复提交"}


@pytest.mark.parametrize("live, tamper, supplier_status, task_id", [
    pytest.param(.68, None, None, None, id="below-cap"),
    pytest.param(1.20, None, None, None, id="above-cap"),
    pytest.param(None, None, None, None, id="unpriced"),
    pytest.param(.68, "size", None, None, id="size-drift"),
    pytest.param(.68, None, 503, None, id="503-unconfirmed"),
    pytest.param(.68, None, 307, None, id="307-unconfirmed-no-redirect"),
    pytest.param(.68, None, 503, "accepted-503", id="503-with-id"),
    pytest.param(.68, None, 307, "accepted-307", id="307-with-id-no-redirect"),
    pytest.param(.68, None, 422, None, id="422-definite-rejection"),
    pytest.param(.68, None, 503, " ", id="503-unusable-id"),
])
async def test_local_placement_quote_reaches_the_final_provider_payload(
        monkeypatch, ws, approved, live, tamper, supplier_status, task_id):
    _, handle, active = approved
    skill = "meta-ads-creative-director"
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, active.chat_id, skill)
    ws["prices"][T2I] = .75
    events, requests, browser_replies = [], [], []
    if supplier_status:
        headers = {"Location": "/api/v3/redirect-target"} if supplier_status == 307 else {}
        ws["submit_responses"] = {T2I: (supplier_status, {"data": {"id": task_id}}, headers)}

    async def confirm(spec, *args, **kwargs):
        if browser_replies:
            assert live is not None and live > .75
            assert "120" in spec["total"] and spec["price_state"] == "quote"
            return "cancel"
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
        body = json.loads(response.body)
        browser_replies.append((response.status, body))
        if response.status == 200:
            return {"ids": ["shape:placed"], "model": T2I}
        # Mirror the existing browser's pending holder response when no task ID is confirmed.
        error = body["error"]
        if error["kind"] == "noTaskId":
            return dict(LOCAL_PENDING)
        return {"status": "failed", "submitted": False, "fallback_blocked": True, **error}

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

    (status, body), = browser_replies
    if live is not None and live <= .75 and not tamper:
        [(model, payload)] = ws["submits"]  # A redirect target must receive no generation POST.
        assert model == T2I and payload["size"] == "2048*1152"
        assert ws["quotes"][-1]["input"] == payload and ws["uploads"] == 0
        if supplier_status == 422:
            assert status == 422 and body["error"]["kind"] != "noTaskId"
            assert run.pending_stop is None and not run.paid and run.budget.used.credits == 0
        elif supplier_status is not None and not (task_id or "").strip():
            assert status == 502 and body["error"]["kind"] == "noTaskId"
            assert run.pending_stop.code == "error:paid_unconfirmed"
            (receipt,) = run.paid.values()
            assert receipt["status"] == "unknown" and receipt["protected_handoff"] is True
            assert receipt["price"] is None and run.budget.used.credits == 0
            (diagnostic,) = gen_ledger.failures()
            assert diagnostic["reason"] == f"submit returned HTTP {supplier_status}"
            assert diagnostic["quoted_usd"] == live and diagnostic["cost_usd"] is None
            assert diagnostic["task_id"] is None and diagnostic["possibly_billed"] is True
        else:
            assert status == 200 and body["prompt_id"] == f"ws:{task_id or 'task1'}"
            assert run.budget.used.credits == live and run.pending_stop is None
            assert wavespeed._jobs[task_id or "task1"]["quoted"] == live
    else:
        assert ws["submits"] == [] and status == 400
        assert run.budget.used.credits == 0
        assert run.quote_submit_charge["placement-start"]["last"] == "not_charged"
    (request,) = requests
    seal = request[paid_handoff.KEY]
    assert seal["primary"] is True and seal["model"] == T2I
    assert request["width"] == 2048 and request["height"] == 1152
    assert all(paid_handoff.KEY not in (event.input or {}) for event in events if event.t == "tool_use")
    assert (await browser_run(seal["token"])).status == 400


@pytest.mark.parametrize("first", ["local", "provider"])
async def test_same_model_unknown_posts_keep_distinct_diagnostics(ws, approved, first):
    _, handle, active = approved
    ws["prices"][T2I] = .68
    ws["submit_responses"] = {T2I: (503, {"data": {}}, {})}
    inputs = {"feature": "text_to_image", "model": T2I, "prompt": "Identical brief",
              "width": 1024, "height": 1024, "confirmed": True}
    frame = paid_handoff.primary_frame(inputs)
    keys = [paid_handoff.issue(active.chat_id, handle, "", T2I, .75, frame=frame) for _ in range(2)]
    attempt_ids = {paid_handoff.diagnostic_attempt_id(key) for key in keys}

    def report_local():
        for attempt_id in attempt_ids:
            _book_submit_failure(json.dumps(LOCAL_PENDING, ensure_ascii=False), "possibly_billed",
                                 {"model": T2I}, attempt_id=attempt_id)

    try:
        for key in keys:
            paid_handoff.forward(key, active.chat_id, "generate_image", "", T2I, inputs)
        if first == "local":
            report_local()
            assert len(gen_ledger.failures()) == 2
            assert all(row["quoted_usd"] is None for row in gen_ledger.failures())
        replies = await asyncio.gather(*(browser_run(key, inputs) for key in keys))
        if first == "provider":
            report_local()
        for key, reply in zip(keys, replies):
            assert reply.status == 502 and json.loads(reply.body)["error"]["kind"] == "noTaskId"
            assert (await browser_run(key, inputs)).status == 400
        assert len(ws["submits"]) == len(ws["quotes"]) == 2 and ws["uploads"] == 0
        diagnostics = gen_ledger.failures()
        assert len(diagnostics) == len(attempt_ids) == 2
        assert {row["attempt_id"] for row in diagnostics} == attempt_ids
        for row in diagnostics:
            assert row["reason"] == "submit returned HTTP 503" and row["diagnostic_source"] == "provider"
            assert row["quoted_usd"] == .68 and row["cost_usd"] is None
            assert row["task_id"] is None and row["possibly_billed"] is True
        assert not any(key in Path(gen_ledger.path()).read_text() for key in keys)
    finally:
        for key in keys:
            paid_handoff.finish(key)
