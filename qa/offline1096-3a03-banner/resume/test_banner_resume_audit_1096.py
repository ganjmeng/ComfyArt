"""Resume after the real cost card, with a fresh model Generate proposal."""
import asyncio
import json

import pytest
from sqlalchemy import update

from ComfyArt.api import bot_asks, db, providers
from ComfyArt.api.run_store_sqlite import AgentRun, SqliteRunStore
from ComfyArt.bot.providers import _REGISTRY
from ComfyArt.bot.run_budget import resolve_policy
from conftest import wait_bot_done, write_settings
from test_agent_budget_391 import Rig, calls, reply
import test_wavespeed as supplier
from test_wavespeed import EDIT, ws  # noqa: F401

SKILL = "banner-design-director"
GOAL = "请按选定的方向板设计官网横幅，终稿用 21:9。"
APPROVED = {"skill": SKILL, "stage": 2, "ratio": "16:9", "refs": ["shape:chosen-board"],
            "ref_modes": ["content"], "count": 1, "prompt": "Hero layout from the chosen board"}


def model_call(tool, arguments, call_id):
    result = calls((tool, arguments))
    result["choices"][0]["message"]["tool_calls"][0]["id"] = call_id
    return result


@pytest.mark.parametrize("scenario", ["same-refs", "changed-refs", "legacy-blank-goal"])
async def test_real_continue_uses_saved_banner_authority(bot_client, ws, monkeypatch, scenario):
    write_settings(**{"enable-mcp": True, "enable-bot": True, "bot-model-local-llm": "scripted-fixture"})
    store = SqliteRunStore()
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    ws["prices"][EDIT] = 0.07
    fixture = supplier._meta(EDIT, {"prompt": {"type": "string"}, "images": {"type": "array", "maxItems": 3},
                                    "size": {"type": "string"}}, ("prompt", "images"))
    monkeypatch.setattr(supplier, "MODELS", [
        fixture if row["model_id"] == EDIT else row for row in supplier.MODELS
    ])
    phase = {"resume": False, "resumed_calls": 0}
    dispatch, requests = [], []

    def script(messages, index):
        if not phase["resume"]:
            assert index == 0, (index, messages[-2:])
            return model_call("quote_plan", {"steps": [
                {"tool": "generate_image", "text": "Print-ready hero", "arguments": APPROVED}
            ]}, "before-pause-quote")
        phase["resumed_calls"] += 1
        if phase["resumed_calls"] == 1:
            args = dict(APPROVED)
            if scenario == "changed-refs":
                args["refs"] = ["shape:unapproved-board"]
            return model_call("generate_image", args, "new-model-call-after-continue")
        if phase["resumed_calls"] == 2 and dispatch:
            return model_call("wait_generation", {"ids": ["shape:final"]}, "wait-after-continue")
        return reply("已检查交付记录。")

    rig = Rig(monkeypatch, script, store=store, prices={"generate_image": 0.07})
    monkeypatch.setitem(_REGISTRY, "local-llm", rig.p)
    monkeypatch.setattr(rig.p, "_run_policy", lambda: resolve_policy(
        user={"hard_cap_steps": 12 if phase["resume"] else 1}, env={}))
    monkeypatch.setattr(rig.p, "_quote_route", lambda _name, args, position=0: (EDIT, args))

    async def price(model, args):
        requests.append({"price_model": model, "args": dict(args)})
        return 0.07, "quote", "test-fixture"

    monkeypatch.setattr(rig.p, "_price_one", price)

    async def mock_browser(_session, _endpoint, name, args):
        if name == "get_canvas":
            return json.dumps({"images": [{"id": "shape:chosen-board"}]}), []
        if name == "wait_generation":
            return json.dumps({"results": [{"id": "shape:final", "status": "done", "placed": True,
                                              "shapes": ["shape:final"], "generation_succeeded": True}]}), []
        assert name == "generate_image"
        dispatch.append(dict(args))
        # Standard image edit POST with the selected board mapped to the browser's upload URL.
        refs = [f"https://fixture.invalid/{ref.replace('shape:', '')}.png" for ref in args["refs"]]
        response = await bot_client.post("/comfyart/wavespeed/run", json={"inputs": {
            "feature": "image_edit", "model": EDIT, "prompt": args["prompt"], "images": refs,
            "width": args["width"], "height": args["height"], "ratio": args["ratio"], "confirmed": True,
        }})
        assert response.status == 200, await response.text()
        return json.dumps({"ids": ["shape:final"], "submitted": True}), []

    monkeypatch.setattr(rig.p, "_mcp_call_tool", mock_browser)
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
    saved = paused["state"]
    assert paused["status"] == "paused" and paused["goal"] == GOAL, paused
    assert saved["confirmed_image_quote"][0] == ask.id
    [approved_row] = saved["confirmed_image_rows"]
    assert json.loads(approved_row["key"][2])["ratio"] == "21:9"
    assert json.loads(approved_row["raw_key"][2])["ratio"] == "16:9"
    assert saved["confirmed_plan_scope"]["keys"]
    assert not ws["submits"] and not dispatch
    assert not saved.get("paid"), saved.get("paid")
    if scenario == "legacy-blank-goal":
        with db.session() as session, session.begin():
            session.execute(update(AgentRun).where(AgentRun.id == paused["id"]).values(goal=""))
    phase["resume"] = True
    response = await bot_client.post(f"/comfyart/bot/runs/{paused['id']}/continue", json={"lang": "zh"})
    assert response.status == 200 and (await response.json())["run_id"] == paused["id"]
    history = (await wait_bot_done(bot_client, chat_id))["messages"]
    [resumed] = store.list_runs(chat_id=chat_id)
    record = {"scenario": scenario, "approved_row": approved_row, "task": resumed["id"],
              "dispatch": dispatch, "supplier_posts": ws["submits"],
              "paid_usage": [e for e in store.list_usage_events(run_id=resumed["id"]) if e["kind"] == "paid_call"],
              "asks_after_continue": [row for row in history[-1]["blocks"] if row["type"] == "ask_user"]}
    print("AUDIT", json.dumps(record, ensure_ascii=False), flush=True)
    if scenario == "same-refs":
        [sent] = dispatch
        assert (sent["ratio"], sent["width"], sent["height"], sent["refs"]) == (
            "21:9", 2048, 878, ["shape:chosen-board"])
        [(model, wire)] = ws["submits"]
        assert model == EDIT and wire["size"] == "2048*878"
        assert wire["images"] == ["https://fixture.invalid/chosen-board.png"]
    else:
        assert dispatch == [] and ws["submits"] == [] and not record["paid_usage"]
