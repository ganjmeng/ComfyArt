"""A Studio apparel Start keeps its dimensions across the normal Continue API."""
from __future__ import annotations

import asyncio
import json

import pytest
from sqlalchemy import update

from ComfyArt.api import bot_asks, db, providers
from ComfyArt.api.run_store_sqlite import AgentRun, SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.providers import _REGISTRY
from ComfyArt.bot.run_budget import resolve_policy
from conftest import wait_bot_done, write_settings
from test_agent_budget_391 import Rig, calls, reply
import test_wavespeed as supplier
from test_wavespeed import ws  # noqa: F401


EDIT = "openai/gpt-image-2.6-sunburst/edit"
GOAL = "请用 1:1 拍这件服装。"
PROPOSAL = {"skill": "studio-model", "ratio": "16:9", "refs": ["shape:garment"],
            "ref_modes": ["content"], "count": 1, "prompt": "Synthetic garment studio photo"}
STEPS = [{"tool": "generate_image", "text": "Studio photo", "arguments": PROPOSAL}]


def model_call(tool, arguments, call_id):
    result = calls((tool, arguments))
    result["choices"][0]["message"]["tool_calls"][0]["id"] = call_id
    return result


@pytest.mark.parametrize("scenario", ["original", "different-goal", "unknown-goal", "unknown-requote"])
async def test_studio_continue_keeps_approved_geometry(bot_client, ws, monkeypatch, scenario):
    write_settings(**{"enable-mcp": True, "enable-bot": True, "bot-model-local-llm": "scripted-fixture"})
    store = SqliteRunStore()
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    ws["prices"][EDIT] = 0.07
    fixture = supplier._meta(EDIT, {
        "prompt": {"type": "string"}, "images": {"type": "array", "maxItems": 3},
        "aspect_ratio": {"type": "string", "enum": ["1:1", "3:4", "16:9"]},
        "resolution": {"type": "string", "enum": ["1k", "2k"]},
    }, ("prompt", "images"))
    monkeypatch.setattr(supplier, "MODELS", [fixture, *[row for row in supplier.MODELS if row["model_id"] != EDIT]])
    phase = {"resume": False, "resumed_calls": 0}
    dispatched = []

    def script(_messages, index):
        if not phase["resume"]:
            assert index == 0
            return model_call("quote_plan", {"steps": STEPS}, "original-quote")
        phase["resumed_calls"] += 1
        if phase["resumed_calls"] == 1:
            if scenario == "unknown-requote":
                return model_call("quote_plan", {"steps": STEPS}, "continue-quote")
            return model_call("generate_image", PROPOSAL, "new-generate-after-continue")
        if phase["resumed_calls"] == 2 and dispatched:
            return model_call("wait_generation", {"ids": ["shape:result"]}, "wait-after-continue")
        return reply("已检查交付记录。")

    rig = Rig(monkeypatch, script, store=store, prices={"generate_image": 0.07})
    monkeypatch.setitem(_REGISTRY, "local-llm", rig.p)
    monkeypatch.setattr(rig.p, "_price_one", LocalLlmProvider._price_one.__get__(rig.p))
    monkeypatch.setattr(rig.p, "_run_policy", lambda: resolve_policy(
        user={"hard_cap_steps": 12 if phase["resume"] else 1}, env={}))

    async def browser(_session, _endpoint, name, args):
        if name == "get_canvas":
            return json.dumps({"images": [{"id": "shape:garment"}]}), []
        if name == "wait_generation":
            return json.dumps({"results": [{"id": "shape:result", "status": "done", "placed": True,
                                            "shapes": ["shape:result"], "generation_succeeded": True}]}), []
        assert name == "generate_image"
        dispatched.append(dict(args))
        response = await bot_client.post("/comfyart/wavespeed/run", json={"inputs": {
            "feature": "image_edit", "model": EDIT, "prompt": args["prompt"],
            "images": ["https://fixture.invalid/garment.png"],
            "width": args["width"], "height": args["height"], "ratio": args["ratio"], "confirmed": True,
        }})
        assert response.status == 200, await response.text()
        return json.dumps({"ids": ["shape:result"], "submitted": True}), []

    monkeypatch.setattr(rig.p, "_mcp_call_tool", browser)
    response = await bot_client.post("/comfyart/bot/chats", json={"provider": "local-llm", "project": "local"})
    assert response.status == 200, await response.text()
    chat_id = (await response.json())["chat"]["id"]
    response = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={"text": GOAL, "lang": "zh"})
    assert response.status == 200, await response.text()
    for _ in range(200):
        asks = [ask for ask in bot_asks.PENDING.values() if ask.chat_id == chat_id]
        if asks:
            break
        await asyncio.sleep(0.01)
    [ask] = asks
    ack = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/asks/{ask.id}/answer", json={"selected": ["start"]})
    assert ack.status == 202, await ack.text()
    await wait_bot_done(bot_client, chat_id)
    [paused] = store.list_runs(chat_id=chat_id)
    assert paused["status"] == "paused" and paused["goal"] == GOAL
    assert paused["state"]["confirmed_image_quote"][0] == ask.id
    [approved] = paused["state"]["confirmed_image_rows"]
    paid_args = json.loads(approved["key"][2])
    assert (paid_args["ratio"], paid_args["width"], paid_args["height"]) == ("1:1", 1024, 1024)
    assert json.loads(approved["raw_key"][2])["ratio"] == "16:9"
    assert not ws["submits"] and not dispatched
    quotes_before_continue = len(ws["quotes"])
    assert quotes_before_continue == 1
    assert ws["quotes"][0]["model_id"] == EDIT

    if scenario != "original":
        goal = "请用 3:4 拍这件服装。" if scenario == "different-goal" else ""
        with db.session() as session, session.begin():
            session.execute(update(AgentRun).where(AgentRun.id == paused["id"]).values(goal=goal))
    phase["resume"] = True
    response = await bot_client.post(f"/comfyart/bot/runs/{paused['id']}/continue", json={"lang": "zh"})
    assert response.status == 200 and (await response.json())["run_id"] == paused["id"]
    history = (await wait_bot_done(bot_client, chat_id))["messages"]
    usage = [event for event in store.list_usage_events(run_id=paused["id"]) if event["kind"] == "paid_call"]
    if scenario == "original":
        [(model, wire)] = ws["submits"]
        assert model == EDIT and wire["aspect_ratio"] == "1:1"
        [sent] = dispatched
        assert (sent["ratio"], sent["width"], sent["height"], sent["refs"]) == ("1:1", 1024, 1024, ["shape:garment"])
        assert wire["images"] == ["https://fixture.invalid/garment.png"]
        assert len(usage) == 1 and usage[0]["status"] == "done"
    else:
        assert ws["submits"] == [] and dispatched == [] and not usage
        text = "\n".join(str(row.get("text") or "") for row in history[-1]["blocks"])
        expected = "不在已确认的报价里" if scenario == "different-goal" else "无法核实之前确认的尺寸"
        assert expected in text
    assert len(ws["quotes"]) == quotes_before_continue
    assert not [ask for ask in bot_asks.PENDING.values() if ask.chat_id == chat_id]


async def test_resume_without_verified_goal_refuses_before_pricing(monkeypatch):
    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    provider = LocalLlmProvider(base_url=lambda: "https://invalid.example")
    turn = TurnRequest(chat_id="resume-size", user_text="Continue", lang="en", model="fixture",
                       resume_run_id="stale-run")
    run = provider._paid_run_context(turn, window=32768, lang="en", policy=provider._run_policy())
    run.current_skill = "studio-model"

    async def forbidden(*args, **kwargs):
        pytest.fail("Unverified geometry must stop before pricing or submission")

    for name in ("_price_one", "_models_for", "_confirm_plan", "_mcp_call_tool"):
        monkeypatch.setattr(provider, name, forbidden)
    events, done = [], []

    async def emit(event):
        events.append(event)

    call = {"id": "stale", "function": {"name": "generate_image",
            "arguments": {"prompt": "studio photo", "skill": "studio-model"}}}
    await provider._dispatch_tools(
        [call], session=None, turn=turn, emit=emit, handle=TurnHandle(), messages=[], done=done,
        lang="en", skill_cache={}, loop={"run": run, "repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}},
        gate=_PlanGate(turn.chat_id), usage=None, llm_model="fixture",
    )
    result, = [event for event in events if event.t == "tool_result"]
    assert result.is_error and "size could not be verified" in result.text
    assert not done and not run.paid
