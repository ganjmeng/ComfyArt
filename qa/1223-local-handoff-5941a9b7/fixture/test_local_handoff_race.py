"""Deterministic Local final-placement race proof with real handlers and loopback provider."""
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import pytest

from ComfyArt.api import bot, bot_asks, chat_store, mcp, paid_guard, paid_handoff, wavespeed
from ComfyArt.api.mcp import BOT_CHAT_ID
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
from test_external_meta_placement import QUESTION, SKILL
from test_fallback_provider_handoff import approved, owned_refs, run as browser_run  # noqa: F401
from test_local_placement_price import LOCAL_PENDING
from test_quote_resubmit_1144 import _run
from test_wavespeed import EDIT, MODELS, T2I, uncurated, ws  # noqa: F401


def measured_aspect(payload):
    return payload.get("aspect_ratio") or {"1638*2048": "4:5", "1152*2048": "9:16"}.get(payload.get("size"))


@pytest.mark.parametrize("timing", [
    "unchanged", "native-bridge", "exact-price", "exact-price-rise", "open-price-card", "rise-unchanged",
    "provider-posted-503",
])
async def test_same_turn_placement_change_holds_old_local_image_edit(monkeypatch, ws, approved, owned_refs, timing):
    _, handle, active = approved
    refs, _, _ = owned_refs
    message = chat_store.create_message(chat_id=active.chat_id, role="assistant", blocks=[], status="streaming")
    active.message_id = message["id"]
    paid_guard.begin_turn(active.chat_id, text="Create the final placement creative.",
                          provider_text="Create the final placement creative.",
                          message_id=message["id"], lang="en")
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, active.chat_id, SKILL)
    ws["prices"][EDIT] = .75
    trace, bridged, replans = [], [], []
    paused, proceed = asyncio.Event(), asyncio.Event()
    jobs = []
    original_exact_price = wavespeed._quote_provider_payload
    original_json = wavespeed._json
    exact_calls = 0

    def event(name, **fields):
        trace.append({"event": name, "supplier_prices": len(ws["quotes"]),
                      "supplier_uploads": ws["uploads"], "supplier_posts": len(ws["submits"]), **fields})

    async def quote_final(session, model, payload):
        nonlocal exact_calls
        exact_calls += 1
        assert measured_aspect(payload) in {"4:5", "9:16"}
        event("provider-exact-price-entered", aspect=measured_aspect(payload), index=exact_calls)
        amount = await original_exact_price(session, model, payload)
        if exact_calls == 1 and timing in {"exact-price", "exact-price-rise"}:
            event("provider-exact-price-ready", aspect=measured_aspect(payload), amount=amount)
            paused.set()
            await asyncio.wait_for(proceed.wait(), 8)
        event("provider-exact-price-returned", aspect=measured_aspect(payload), amount=amount)
        return amount

    async def decode_reply(response):
        if timing == "provider-posted-503" and response.status == 503 and len(ws["submits"]) == 1:
            event("supplier-response-paused", status=response.status)
            paused.set()
            await asyncio.wait_for(proceed.wait(), 8)
        return await original_json(response)

    async def relay(action, args, project, timeout, *, chat):
        assert (action, project, chat) == ("generate_image", "p", active.chat_id)
        seal = args[paid_handoff.KEY]
        assert seal["primary"] and seal["feature"] == "image_edit"
        assert args["edit_model"] == EDIT
        bridged.append(args["ratio"])
        event("browser-bridge", aspect=args["ratio"])
        if len(bridged) == 1 and timing == "native-bridge":
            paused.set()
            await asyncio.wait_for(proceed.wait(), 8)
        payload = {"feature": "image_edit", "model": args["edit_model"], "prompt": args["prompt"],
                   "width": args["width"], "height": args["height"],
                   "images": ["first.png [input]", "last.png [input]"], "confirmed": True}
        response = await browser_run(seal["token"], payload)
        body = json.loads(response.body)
        event("browser-reply", status=response.status, kind=(body.get("error") or {}).get("kind"))
        if response.status == 200:
            return {"ids": ["shape:fixture-delivery"], "model": EDIT}
        error = body["error"]
        if error["kind"] == "noTaskId":
            return dict(LOCAL_PENDING)
        return {"status": "failed", "submitted": False, "fallback_blocked": True, **error}

    async def mcp_call(name, args):
        url = f"/comfyart/mcp?bot_chat={active.chat_id}&bot_turn={active.message_id}"
        request = make_mocked_request("POST", url)
        request.json = AsyncMock(return_value={"jsonrpc": "2.0", "id": "fixture", "method": "tools/call",
                                                "params": {"name": name, "arguments": args}})
        return json.loads((await mcp.mcp_post(request)).body)["result"]

    async def call(_session, _endpoint, name, args):
        return (await mcp_call(name, args))["content"][0]["text"], []

    async def pending(kind, unless_done=None):
        async def poll():
            while True:
                item = next((a for a in bot_asks.PENDING.values()
                             if a.chat_id == active.chat_id and a.spec.get("kind") == kind), None)
                if item is not None:
                    return item
                if unless_done is not None and unless_done.done():
                    return None
                await asyncio.sleep(.01)
        return await asyncio.wait_for(poll(), 4)

    async def choose(item, answer):
        request = make_mocked_request("POST", "/answer", match_info={"cid": active.chat_id, "aid": item.id})
        request.json = AsyncMock(return_value={"selected": [answer]})
        response = await bot.bot_answer_ask(request)
        assert response.status == 202

    async def choose_placement(option):
        task = asyncio.create_task(mcp_call("ask_user", QUESTION))
        jobs.append(task)
        item = await pending(bot_asks.QUESTION_KIND)
        await choose(item, option)
        assert not (await task)["isError"]
        event("normal-ask-answered", placement="Feed 4:5" if option == "A" else "Story 9:16")

    async def emit(result):
        if result.t == "tool_result":
            replans.append({"name": result.name, "error": result.is_error, "copy": result.text})
        if result.t == "notify":
            event("notice", copy=result.text)

    monkeypatch.setattr(bot, "bot_enabled", lambda: True)
    monkeypatch.setattr(bot, "_owned_chat", lambda request: chat_store.get_chat(request.match_info["cid"]))
    monkeypatch.setattr(mcp, "internal_request", lambda request: True)
    monkeypatch.setattr(mcp, "mcp_enabled", lambda: True)
    monkeypatch.setattr(canvas, "submit_command", relay)
    monkeypatch.setattr(wavespeed, "_quote_provider_payload", quote_final)
    monkeypatch.setattr(wavespeed, "_json", decode_reply)
    if timing == "provider-posted-503":
        ws["submit_responses"] = {EDIT: (503, {"data": {}}, {})}
    # Use the existing external-placement mock catalog's exact-size shape for the edit payload.
    catalog = {row["model_id"]: deepcopy(row) for row in MODELS if row["model_id"] in (T2I, EDIT)}
    catalog[EDIT]["api_schema"]["api_schemas"][0]["request_schema"]["properties"]["size"] = {"type": "string"}
    monkeypatch.setattr(wavespeed, "catalog", AsyncMock(return_value=catalog))
    monkeypatch.setattr(provider, "_mcp_call_tool", call)
    args = {"skill": SKILL, "stage": 3, "model": T2I, "count": 1,
            "ratio": "1:1", "prompt": "Preserve both fixture subjects in the final launch creative.",
            "refs": refs["refs"], "ref_modes": ["content", "content"]}
    loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run}
    chat_binding = BOT_CHAT_ID.set(active.chat_id)
    try:
        await choose_placement("A")
        active_call = asyncio.create_task(provider._dispatch_tools(
            [{"id": "fixture-final", "function": {"name": "generate_image", "arguments": json.dumps(args)}}],
            session=None, turn=turn, emit=emit, handle=handle, messages=[], done=[], lang="en",
            skill_cache={}, loop=loop, gate=_PlanGate(turn.chat_id), usage=None, llm_model="fixture",
        ))
        jobs.append(active_call)
        first = await pending("plan_quote")
        assert "75" in first.spec["total"] and not ws["submits"]
        if timing in {"exact-price-rise", "open-price-card", "rise-unchanged"}:
            ws["prices"][EDIT] = 1.20
        await choose(first, "start")
        event("plan-start-accepted", quote=first.spec["total"], index=1)
        if timing in {"native-bridge", "exact-price", "exact-price-rise", "provider-posted-503"}:
            await asyncio.wait_for(paused.wait(), 8)
            assert len(ws["submits"]) == (1 if timing == "provider-posted-503" else 0)
            await choose_placement("B")
            proceed.set()
        if timing in {"exact-price-rise", "open-price-card", "rise-unchanged"}:
            fresh = await pending("plan_quote", active_call)
            if fresh is not None:
                assert "120" in fresh.spec["total"] and not ws["submits"]
                event("fresh-price-card-displayed", quote=fresh.spec["total"],
                      approved_frame=bridged[-1], choice_at_card=provider._turn_placement_ratio(
                          active.chat_id, handle, SKILL))
                if timing == "open-price-card":
                    await choose_placement("B")
                await choose(fresh, "start")
                event("plan-start-accepted", quote=fresh.spec["total"], index=2)
        await asyncio.wait_for(active_call, 10)
        local_tasks = [{"model": model, "size": payload.get("size"), "aspect": measured_aspect(payload),
                        "reference_count": len(payload.get("images", []))} for model, payload in ws["submits"]]
        receipt = {"scenario": timing, "checkouts": os.environ["HANDOFF_RACE_PIN"].split(","),
                   "events": trace, "browser_frames": bridged, "supplier_tasks": local_tasks,
                   "supplier_prices": [{"model": wire["model_id"], "aspect": measured_aspect(wire["input"]),
                                        "reference_count": len(wire["input"].get("images", []))}
                                       for wire in ws["quotes"]],
                   "credits": run.budget.used.credits, "stop": getattr(run.pending_stop, "code", None),
                   "paid_statuses": [entry["status"] for entry in run.paid.values()],
                   "exact_quote_matches_post": bool(ws["submits"] and ws["quotes"][-1]["input"] == ws["submits"][-1][1]),
                   "last_tool_result": deepcopy(replans[-1:]), "external_requests": 0, "actual_spend_usd": 0}
        (Path(os.environ["HANDOFF_RACE_OUT"]) / (timing + ".json")).write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        if timing in {"unchanged", "rise-unchanged"}:
            assert len(local_tasks) == 1 and local_tasks[0]["aspect"] == "4:5"
            assert run.budget.used.credits == (1.20 if timing == "rise-unchanged" else .75)
        elif timing == "provider-posted-503":
            assert len(local_tasks) == 1 and run.pending_stop.code == "error:paid_unconfirmed"
            assert receipt["paid_statuses"] == ["unknown"] and run.budget.used.credits == 0
        else:
            assert not local_tasks
            assert run.budget.used.credits == 0
            if timing == "native-bridge":
                assert ws["uploads"] == 0 and len(ws["quotes"]) == 1
        if timing == "exact-price-rise":
            assert fresh is None
    finally:
        BOT_CHAT_ID.reset(chat_binding)
        proceed.set()
        for task in jobs:
            if not task.done():
                task.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
