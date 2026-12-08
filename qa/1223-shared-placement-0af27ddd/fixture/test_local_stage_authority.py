"""Exact Local placement authorization controls with app and supplier loopback endpoints."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest
from conftest import wait_bot_done
from server import PromptServer

from ComfyArt.api import bot_asks, chat_store, mcp_commands
from ComfyArt.api.mcp_tools import canvas
from test_a_class_fullapp_e2e_911 import _calls, _reply, local_agent  # noqa: F401
from test_wavespeed import T2I, ws  # noqa: F401

SKILL = "meta-ads-creative-director"
BRIEF = "为 AEROBREW Mini 设计 Meta 广告。根据已准备好的内容做这一步的成品。"
EXPLICIT = "为 AEROBREW Mini 设计 Meta 广告。这张最终投放广告图请按 9:16 比例，用于 Story。"
GLOBAL = "为 AEROBREW Mini 设计 Meta 广告。全部用 9:16 比例。"
QUESTION = "这套广告的投放版位？"
NEW_QUESTION = "这次最终广告要投放在哪些版位？"
OPTIONS = [{"id": "A", "label": "4:5 · Feed"}, {"id": "B", "label": "9:16 · Story"}]


def ask(prompt):
    return {"prompt": prompt, "options": OPTIONS, "min_selections": 1, "max_selections": 1,
            "allow_other": True}


def response(*calls, prefix):
    value = _calls(*calls)
    for i, item in enumerate(value["choices"][0]["message"]["tool_calls"]):
        item["id"] = f"fixture-{prefix}-{i}"
    return value


async def pending_or_done(chat, provider_state, kind, *, prompt="", timeout=4):
    async def poll():
        while True:
            for item in bot_asks.PENDING.values():
                if item.chat_id == chat and item.spec.get("kind") == kind:
                    questions = item.spec.get("questions") or []
                    if not prompt or item.spec.get("prompt") == prompt or any(q.get("prompt") == prompt for q in questions):
                        return item
            if provider_state["result"] is not None:
                return None
            await asyncio.sleep(0.02)
    return await asyncio.wait_for(poll(), timeout)


def public_asks(data):
    rows = []
    for message in data["messages"]:
        for block in message.get("blocks") or []:
            if block.get("type") != "ask":
                continue
            questions = block.get("questions") or []
            rows.append({"kind": block.get("kind"), "status": block.get("status"),
                         "selected": block.get("selected"), "answers": block.get("answers"),
                         "prompt": block.get("prompt"), "questions": [q.get("prompt") for q in questions],
                         "total": block.get("total"), "lines": block.get("lines")})
    return rows


@pytest.mark.parametrize(("scenario", "stage", "proposal", "expected"), [
    ("no-choice", 3, "4:5", None),
    ("no-choice-direct", 3, "4:5", None),
    ("pending-newer-choice", 3, "1:1", None),
    ("answered-feed", 3, "1:1", "4:5"),
    ("answered-story-replaces-feed", 3, "1:1", "9:16"),
    ("stale-feed-start", 3, "1:1", None),
    ("explicit-story", 3, "1:1", "9:16"),
    ("explicit-global", 3, "1:1", "9:16"),
    ("independent-anchor", 1, "4:5", "1:1"),
    ("untagged", None, "4:5", "4:5"),
], ids=["no-choice", "no-choice-direct", "pending-newer-choice", "answered-feed",
        "answered-story-replaces-feed", "stale-feed-start", "explicit-story", "explicit-global",
        "independent-anchor", "untagged"])
async def test_stage_authority(bot_client, local_agent, ws, monkeypatch, scenario, stage, proposal, expected):
    provider, state = local_agent
    project, client_tab = "authority-test-project", "authority-test-tab"
    chat = chat_store.create_chat(user="default", project=project, provider="local-llm", run_mode="auto")["id"]
    chat_path = f"/comfyart/bot/chats/{chat}"
    monkeypatch.setitem(PromptServer.instance.sockets, client_tab, object())
    monkeypatch.setitem(mcp_commands._pages, client_tab, project)
    ws["prices"][T2I] = lambda inputs: .17 if str(inputs.get("size")).startswith("1152*") else .09
    text = {"explicit-story": EXPLICIT, "explicit-global": GLOBAL}.get(scenario, BRIEF)
    generation = {"skill": SKILL, "ratio": proposal, "model": T2I, "count": 1,
                  "prompt": "AEROBREW Mini engineering placement test"}
    if stage is not None:
        generation["stage"] = stage
    quote = {"steps": [{"tool": "generate_image", "text": generation["prompt"], "arguments": generation}]}
    asked = scenario in {"answered-feed", "pending-newer-choice", "answered-story-replaces-feed", "stale-feed-start"}
    newer_before_price = scenario in {"pending-newer-choice", "answered-story-replaces-feed"}
    release_plan, paused_plan = asyncio.Event(), asyncio.Event()
    approvals, relayed, planner_steps, private_results = [], [], [], []
    foreign_ask = None
    newer_question_before_pricing = None
    before_allowance = None
    provider_phase = provider._request_json
    original_emit_result = provider._emit_result
    result_steps = []

    async def capture_step_result(item, text, **kwargs):
        completed = kwargs["done"]
        before = len(completed)
        result = await original_emit_result(item, text, **kwargs)
        result_steps.append({"tool": item["name"], "error": kwargs.get("is_error", False),
                             "completion_labels_added": completed[before:]})
        return result

    async def quote_gate(session, method, url, **kwargs):
        if newer_before_price and str(url).endswith("/chat/completions") and state["n"] == 2:
            paused_plan.set()
            await asyncio.wait_for(release_plan.wait(), 10)
        return await provider_phase(session, method, url, **kwargs)

    def respond(messages, n):
        if n == 0:
            planner_steps.append("skill")
            return response(("skill", {"action": "read", "name": SKILL}), prefix="skill")
        if n == 1 and asked:
            planner_steps.append("first-ask")
            return response(("ask_user", ask(QUESTION)), prefix="first-ask")
        qn = 2 if asked else 1
        if n == qn:
            if scenario == "no-choice-direct":
                planner_steps.append("generate")
                return response(("generate_image", generation), prefix="generate")
            planner_steps.append("quote")
            return response(("quote_plan", quote), prefix="quote")
        if n == qn + 1:
            result = next((m["content"] for m in reversed(messages)
                           if m.get("tool_call_id") == "fixture-quote-0"), "")
            private_results.append({"step": "quote", "text": str(result)[:600]})
            if '"start": true' in result:
                assert len(approvals) == 1
                planner_steps.append("generate")
                return response(("generate_image", generation), prefix="generate")
        result = next((m["content"] for m in reversed(messages)
                       if m.get("tool_call_id") == "fixture-generate-0"), "")
        if result and not any(row["step"] == "generate" for row in private_results):
            private_results.append({"step": "generate", "text": str(result)[:600]})
        return _reply("已完成工程回放。")

    async def submit(action, args, target, timeout, *, chat):
        assert target == project and chat
        if action == "skill":
            assert args.get("name") == SKILL
            return {"id": SKILL, "instructions": "Use the declared stage geometry."}
        if action == "get_canvas":
            return {"shapes": []}
        assert action == "generate_image" and len(approvals) == 1 and not ws["submits"]
        # Emulate the Native generator's normal Stage shape-to-provider parameters.
        # This uses the real WaveSpeed API handler and real mapper; transport is loopback.
        relayed.append({k: args.get(k) for k in ("width", "height", "ratio")})
        body = {"inputs": {"feature": "text_to_image", "model": T2I, "prompt": args["prompt"],
                           "ratio": args["ratio"], "width": args["width"], "height": args["height"],
                           "confirmed": True}}
        reply = await bot_client.post("/comfyart/wavespeed/run", json=body)
        task = await reply.json()
        assert reply.status == 200 and task.get("prompt_id"), task
        return {"ids": ["shape:offline-fixture"], "model": T2I, "status": "submitted"}

    def snapshot():
        return {"provider_quotes": len(ws["quotes"]), "provider_submits": len(ws["submits"]),
                "canvas_relays": len(relayed), "start_answers": len(approvals)}

    async def answer(card, selected):
        if selected == "start":
            approvals.append(None)
        wire = await bot_client.post(f"{chat_path}/asks/{card.id}/answer", json={"selected": [selected]})
        assert wire.status == 202
        if selected == "start":
            approvals[-1] = wire.status

    async def read_chat():
        request = await bot_client.get(chat_path)
        assert request.status == 200
        return await request.json()

    async def open_new_question():
        nonlocal foreign_ask
        foreign_ask = asyncio.create_task(bot_client.post(
            "/comfyart/mcp", params={"bot_chat": chat}, json={"jsonrpc": "2.0", "id": "second-placement",
            "method": "tools/call", "params": {"name": "ask_user", "arguments": ask(NEW_QUESTION)}}))
        latest = await pending_or_done(chat, state, bot_asks.QUESTION_KIND, prompt=NEW_QUESTION)
        assert latest is not None and latest.id != first.id
        return latest

    state["respond"] = respond
    monkeypatch.setattr(provider, "_request_json", quote_gate)
    monkeypatch.setattr(provider, "_emit_result", capture_step_result)
    monkeypatch.setattr(canvas, "submit_command", submit)
    try:
        send = await bot_client.post(f"{chat_path}/send", json={"text": text, "skill": SKILL, "lang": "zh"})
        assert send.status == 200, await send.text()
        if asked:
            first = await pending_or_done(chat, state, bot_asks.QUESTION_KIND, prompt=QUESTION)
            assert first is not None and snapshot() == {"provider_quotes": 0, "provider_submits": 0,
                                                       "canvas_relays": 0, "start_answers": 0}
            await answer(first, "A")
        if newer_before_price:
            await asyncio.wait_for(paused_plan.wait(), 4)
            latest = await open_new_question()
            if scenario == "answered-story-replaces-feed":
                await answer(latest, "B")
            newer_question_before_pricing = public_asks(await read_chat())
            assert [row["status"] for row in newer_question_before_pricing] == (
                ["answered", "answered"] if scenario == "answered-story-replaces-feed" else ["answered", "pending"])
            assert not ws["quotes"]
            release_plan.set()
        pending = await pending_or_done(chat, state, "plan_quote")
        if scenario == "stale-feed-start":
            assert pending is not None and len(ws["quotes"]) == 1
            latest = await open_new_question()
            await answer(latest, "B")
        before_allowance = snapshot()
        visible_before = public_asks(await read_chat())
        if pending is not None:
            assert before_allowance["provider_submits"] == before_allowance["canvas_relays"] == 0
            await answer(pending, "start")
        finished = await wait_bot_done(bot_client, chat, timeout=7)
        if foreign_ask:
            completion = await asyncio.wait_for(foreign_ask, 3)
            assert completion.status == 200
        actual_ratio = relayed[0]["ratio"] if relayed else None
        receipt = {"scenario": scenario, "stage": stage, "planner_proposed_ratio": proposal, "actual_user_text": text,
                   "expected_authorized_ratio": expected, "observed_relay_ratio": actual_ratio,
                   "newer_question_before_pricing": newer_question_before_pricing,
                   "visible_before_start": visible_before, "recorded_asks_after_turn": public_asks(finished),
                   "counters_before_start": before_allowance, "counters_after_turn": snapshot(),
                   "start_http_status": approvals, "planner_calls": planner_steps,
                   "private_results": private_results, "canvas_relays": relayed,
                   "synthetic_result_steps": result_steps,
                   "provider_price_payloads": deepcopy(ws["quotes"]),
                   "provider_simulated_submissions": deepcopy(ws["submits"]),
                   "external_requests": 0, "actual_spend_usd": 0}
        out = Path(os.environ["PLACEMENT_AUDIT_OUT"])
        (out / f"{scenario}.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        if scenario == "stale-feed-start":
            assert snapshot() == {"provider_quotes": 1, "provider_submits": 0, "canvas_relays": 0, "start_answers": 1}
        elif expected is None:
            assert snapshot() == {"provider_quotes": 0, "provider_submits": 0,
                                  "canvas_relays": 0, "start_answers": 0}
        else:
            assert actual_ratio == expected and len(ws["submits"]) == 1
            w, h = relayed[0]["width"], relayed[0]["height"]
            assert ws["quotes"][0]["input"]["size"] == ws["submits"][0][1]["size"] == f"{w}*{h}"
        if expected is None and os.environ.get("PLACEMENT_AUDIT_EXPECT_DONE") == "1":
            assert not any(row["completion_labels_added"] for row in result_steps
                           if row["tool"] in {"quote_plan", "generate_image"})
    finally:
        release_plan.set()
        if foreign_ask and not foreign_ask.done():
            foreign_ask.cancel()
            await asyncio.gather(foreign_ask, return_exceptions=True)
