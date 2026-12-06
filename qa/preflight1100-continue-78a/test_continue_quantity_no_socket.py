"""Use Continue's real route handler and SQLite with every socket connection disabled."""
from copy import deepcopy
import json
import socket
from types import SimpleNamespace

from ComfyArt.api import bot, bot_turns, chat_store, mcp, paid_guard, providers
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
from ComfyArt.bot.providers import TurnHandle
from ComfyArt.bot.run_budget import ProgressTracker, RunBudget
from test_paid_gen_guard import _tc
from test_quote_resubmit_1144 import _run

GOAL = "总共一张图。"
SKILL = "creator-identity"


class ContinueRequest:
    def __init__(self, run_id):
        self.match_info = {"rid": run_id}

    async def json(self):
        return {"lang": "zh"}


async def test_continue_guard_does_not_restore_the_original_hard_total(monkeypatch, fresh_user_dir):
    def no_network(*_args, **_kwargs):
        raise AssertionError("No network is allowed in the audit")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket.socket, "connect_ex", no_network)
    store = SqliteRunStore()
    chat = chat_store.create_chat(user="default", project="local", provider="local-llm")
    cid = chat["id"]
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1:1")
    request_turn, first_run = _run(provider, cid, SKILL)
    request_turn.goal_text = request_turn.user_text = GOAL
    first_run.goal = GOAL
    first_run.run_id = "run-continue-quantity-audit"
    first_run.lease_owner = "original-audit-lease"
    first_run.store = store
    store.create_run(run_id=first_run.run_id, chat_id=cid, message_id="", mode=first_run.mode, goal=GOAL,
                     owner_id=first_run.owner_id, workspace_id=first_run.workspace_id, project_id=first_run.project_id)
    assert store.acquire_lease(first_run.run_id, first_run.lease_owner, first_run.policy["lease_s"])

    approvals, submits, guards = [], [], []

    async def fake_price(_model, _inputs):
        return 0.07, "quote", "offline-fixture"

    async def approve(spec, *_args, **_kwargs):
        spec["confirmation_id"] = f"start-{len(approvals) + 1}"
        approvals.append(spec["confirmation_id"])
        return "start"

    async def provider_submission_fake(arguments):
        guard = paid_guard.TURNS[cid]
        guards.append({"cap": guard.cap, "total": guard.limit_is_total, "used": guard.used_units()})
        submits.append(arguments["prompt"])
        return {"ids": [f"shape:mock-{len(submits)}"], "submitted": True}

    async def guarded_mcp(_session, _endpoint, name, arguments):
        bt = BOT_CHAT_ID.set(cid)
        gt = GUARD_CHAT_ID.set(cid)
        try:
            result = await mcp._tools_call({"name": name, "arguments": arguments})
        finally:
            BOT_CHAT_ID.reset(bt)
            GUARD_CHAT_ID.reset(gt)
        return ("[tool error] " if result["isError"] else "") + result["content"][0]["text"], []

    async def discard(_event):
        return None

    monkeypatch.setattr(provider, "_price_one", fake_price)
    monkeypatch.setattr(provider, "_confirm_plan", approve)
    monkeypatch.setattr(provider, "_mcp_call_tool", guarded_mcp)
    monkeypatch.setitem(mcp.TOOLS, "generate_image", {
        **mcp.TOOLS["generate_image"], "handler": provider_submission_fake,
    })

    async def quote_and_generate(turn, run, gate, number):
        arguments = {"skill": SKILL, "prompt": f"mock result {number}", "ratio": "16:9", "count": 1}
        loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run}
        for i, (name, params) in enumerate((
            ("quote_plan", {"steps": [{"tool": "generate_image", "text": arguments["prompt"], "arguments": arguments}]}),
            ("generate_image", arguments),
        )):
            await provider._dispatch_tools([_tc(number * 10 + i, name, params)], session=None, turn=turn,
                                           emit=discard, handle=TurnHandle(), messages=[], done=[], lang="zh",
                                           skill_cache={}, loop=loop, gate=gate, usage=None, llm_model="mock")

    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, cid, SimpleNamespace(blocks=[]))
    paid_guard.begin_turn(cid, text=GOAL, provider_text=GOAL)
    await quote_and_generate(request_turn, first_run, _PlanGate(cid), 1)
    first_run.checkpoint(status="paused", detail="audit-pause")
    store.release_lease(first_run.run_id, first_run.lease_owner)
    saved = store.get_run(first_run.run_id, owner_id=first_run.owner_id)
    state = saved["state"]
    assert submits == ["mock result 1"] and saved["goal"] == GOAL
    assert state["confirmed_image_rows"][0]["remaining"] == 0
    assert state["count_table_sent"] == {"start-1": 1}
    [first_paid] = state["paid"].values()
    assert first_paid["status"] == "done" and first_paid["ids"] == ["shape:mock-1"]
    assert store.list_usage_events(run_id=saved["id"])[0]["status"] == "done"
    paid_guard.end_turn(cid)
    bot_turns.ACTIVE_TURNS.pop(cid)

    handoff = {}

    def continue_scheduler(chat_to_open, *, text, provider_text, resume_run_id, lease_owner, **_kwargs):
        handoff.update(text=text, provider_text=provider_text, run_id=resume_run_id, lease_owner=lease_owner)
        assert chat_to_open["id"] == cid
        # _run_turn's opening guard uses the scheduler text from the HTTP handler.
        paid_guard.begin_turn(cid, text=text, provider_text=provider_text)
        return {"id": "synthetic-assistant"}

    monkeypatch.setattr(bot_turns, "begin_turn", continue_scheduler)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(bot, "bot_enabled", lambda: True)
    monkeypatch.setattr(bot, "request_owner_id", lambda _request: first_run.owner_id)
    response = await bot.bot_run_continue(ContinueRequest(saved["id"]))
    assert response.status == 200 and json.loads(response.text)["run_id"] == saved["id"]
    assert (handoff["text"], handoff["provider_text"]) == ("", "")

    continue_turn, continued = _run(provider, cid, SKILL)
    continue_turn.goal_text = continue_turn.user_text = ""
    continue_turn.resume_run_id = saved["id"]
    continued.run_id = saved["id"]
    continued.goal = saved["goal"]
    continued.lease_owner = handoff["lease_owner"]
    continued.store = store
    continued.paid = deepcopy(state["paid"])
    continued.load_persisted_counters(state)
    continued.budget = RunBudget.restore(state["budget"], k=continued.policy["projection_window"],
                                         soft_fraction=continued.policy["soft_fraction"])
    continued.tracker = ProgressTracker.restore(state["tracker"])
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, cid, SimpleNamespace(blocks=[]))
    await quote_and_generate(continue_turn, continued, _PlanGate(cid, scope=continued.confirmed_plan_scope), 2)
    continued.checkpoint()
    after = store.get_run(saved["id"], owner_id=first_run.owner_id)
    usage = store.list_usage_events(run_id=saved["id"])
    paid_guard.end_turn(cid)
    assert submits == ["mock result 1", "mock result 2"], submits
    assert guards == [{"cap": 1, "total": True, "used": 0}, {"cap": 4, "total": False, "used": 0}]
    assert after["state"]["count_table_sent"] == {"start-1": 1, "start-2": 1}
    assert [u["status"] for u in usage] == ["done", "done"]
    print("AUDIT", json.dumps({"run_id": saved["id"], "goal": saved["goal"], "handoff":
                              {k:v for k,v in handoff.items() if k != "lease_owner"},
                              "guards": guards, "mock_mcp_submissions": submits,
                              "paid_at_pause": first_paid, "usage_statuses": [u["status"] for u in usage]},
                             ensure_ascii=False))
