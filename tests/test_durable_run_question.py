"""An interrupted native ask is recovered only into the exact saved run."""

import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock
from urllib.parse import urlsplit

from aiohttp.test_utils import make_mocked_request
import folder_paths
import pytest

from ComfyArt.api import bot, bot_asks, bot_turns, chat_store, mcp, paid_guard, paid_handoff, providers, wavespeed
from ComfyArt.api.mcp_tools import bot_tools, canvas
from ComfyArt.bot import agent_loop
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.plan_quote import QUOTE_TOOL
from test_agent_budget_391 import Crash, Rig, calls, expire_leases, reply, store  # noqa: F401

DIRECTION = {"questions": [
    {"id": "direction", "prompt": "选择最终创意方向", "options": [
        {"id": "A", "label": "01 极简棚拍"}, {"id": "B", "label": "02 晨间生活场景"},
    ]},
    {"id": "copy", "prompt": "需要逐字保留的优惠？", "allow_other": True, "options": [
        {"id": "A", "label": "保留标题"}, {"id": "B", "label": "保留标题和副标"},
    ]},
    {"id": "details", "prompt": "保留哪些产品质感？", "multi_select": True, "max_selections": 3,
     "collect_option_reasons": True, "options": [
         {"id": "steel", "label": "拉丝钢"}, {"id": "glass", "label": "半透明玻璃"},
         {"id": "light", "label": "柔和窗光"}, {"id": "glare", "label": "镜面亮斑"},
     ]},
]}
FEED = {"prompt": "主要投放在哪些位置？", "options": [
    {"id": "feed", "label": "Feed 4:5"}, {"id": "story", "label": "Story 9:16"},
]}
COPY = "限时立减 $20 · 30天无忧退换"
DETAILS = ["steel", "glass", "light"]
DETAIL_REASONS = {"steel": "保留细纹", "glass": "保留深度", "light": "保留阴影层次", "glare": "避免夺焦"}
REFS = ["shape:aerobrew-anchor", "shape:aerobrew-board"]
SKILL = "meta-ads-creative-director"


def seed_references(chat_id):
    archive = os.environ.get("AEROBREW_ARCHIVE")
    if archive:
        source = Path(archive) / "1058-meta-ads-originals"
        case = json.loads((source / "receipt.json").read_text())["comfyart"]
        files = []
        for stage in ("stage1a", "stage1b"):
            original = case[stage]["original"]
            path = source / original["path"]
            data = path.read_bytes()
            assert sha256(data).hexdigest() == original["sha256"]
            files.append((path.name, data))
    else:
        from test_fallback_provider_handoff import _png
        files = [("anchor.png", _png("red")), ("board.png", _png("blue"))]
    input_dir = Path(folder_paths.get_input_directory())
    input_dir.mkdir(parents=True, exist_ok=True)
    blocks = []
    for shape, (filename, data) in zip(REFS, files, strict=True):
        (input_dir / filename).write_bytes(data)
        blocks.append({"type": "image", "shape": shape, "url": f"/api/view?filename={filename}&type=input"})
    chat_store.create_message(chat_id=chat_id, role="user", blocks=blocks)
    return [sha256(data).hexdigest() for _, data in files]


async def continue_run(run_id, owner=None):
    request = make_mocked_request("POST", "/continue", match_info={"rid": run_id})
    if owner is not None:
        request["comfyart_owner_id"] = owner
    request.json = AsyncMock(return_value={"lang": "en"})
    return await bot.bot_run_continue(request)


async def answer(chat_id, ask_id, payload):
    request = make_mocked_request("POST", "/answer", match_info={"cid": chat_id, "aid": ask_id})
    request.json = AsyncMock(return_value=payload)
    return await bot.bot_answer_ask(request)


@pytest.mark.asyncio
@pytest.mark.parametrize("answer_interrupted", [False, True], ids=["answer-saved", "answer-crash-after-write"])
async def test_continue_recovers_original_ask_and_requires_a_fresh_quote(
        monkeypatch, store, fresh_user_dir, answer_interrupted):
    chat = chat_store.create_chat(user="default", project="local", provider="local-llm")
    chat_id = chat["id"]
    original_digests = seed_references(chat_id)
    records = {"calls": [], "quote": [], "priced": []}
    raw = {"skill": SKILL, "stage": 3, "ratio": "1:1", "count": 1, "refs": REFS,
           "ref_modes": ["content", "content"], "prompt": "AEROBREW，保留原商品外形。"}
    old_paid = {"skill": SKILL, "stage": 3, "ratio": "9:16", "prompt": "Stale creative", "count": 1}
    approved = {"require_confirmation": True, "steps": [{"tool": "generate_image", "arguments": old_paid}]}
    first = calls(("ask_user", DIRECTION), (QUOTE_TOOL, approved), ("generate_image", old_paid))
    ask_call_id = "call_original_direction"
    first["choices"][0]["message"]["tool_calls"][0]["id"] = ask_call_id
    payload = {"answers": {
        "direction": {"selected": ["A"]},
        "copy": {"selected": [], "other_text": COPY},
        "details": {"selected": DETAILS, "option_reasons": DETAIL_REASONS},
    }}
    scripted = {0: first, 1: calls(("ask_user", FEED)), 3: reply("已取消本次确认。")}

    def planner(messages, step):
        if step != 2:
            return scripted[step]
        [answer_message] = [row for row in messages if row.get("role") == "tool"
                            and row.get("tool_call_id") == ask_call_id]
        recovered = json.loads(answer_message["content"])
        assert recovered["answers"] == payload["answers"]
        review_prefix = "[Historical user option review; no new action or approval: "
        [review] = [row for line in recovered["recorded_answer"].splitlines() if line.startswith(review_prefix)
                    for row in [json.loads(line.removeprefix(review_prefix).removesuffix("]"))]
                    if row["question_id"] == "details"]
        details = review["choices"]
        assert {choice["id"]: choice["reason"] for choice in details} == DETAIL_REASONS
        assert [choice["id"] for choice in details if choice["selected"]] == DETAILS
        chosen = [f'{choice["label"]}（{choice["reason"]}）' for choice in details if choice["selected"]]
        arguments = {**raw, "prompt": "；".join([raw["prompt"], *chosen, recovered["answers"]["copy"]["other_text"]])}
        if answer_interrupted:
            return calls(("generate_image", arguments))
        return calls((QUOTE_TOOL, {"require_confirmation": True,
                                  "steps": [{"tool": "generate_image", "arguments": arguments}]}))

    rig = Rig(monkeypatch, planner, store=store)
    monkeypatch.setattr(rig.p, "_mcp_headers", providers.AgentLlmProvider._mcp_headers)
    vendor_stub = rig.p._request_json

    async def request_json(session, method, url, *, headers, json_body=None, timeout=120):
        if url.endswith("/chat/completions"):
            return await vendor_stub(session, method, url, headers=headers, json_body=json_body, timeout=timeout)
        parts = urlsplit(url)
        request = make_mocked_request("POST", f"{parts.path}?{parts.query}", headers=headers)
        request.json = AsyncMock(return_value=json_body)
        if json_body["method"] == "tools/call":
            records["calls"].append(json_body["params"]["name"])
        return json.loads((await mcp.mcp_post(request)).body)

    async def real_mcp(session, endpoint, name, arguments):
        return await LocalLlmProvider._mcp_call_tool(rig.p, session, endpoint, name, arguments)

    async def fake_price(model, _inputs):
        records["priced"].append(model)
        return .1035, "quote", ""

    async def capture_quote(steps, lang, **kwargs):
        for step in steps:
            arguments = step["arguments"]
            paths = paid_handoff.reference_paths(chat_id, arguments)
            assert [sha256(path.read_bytes()).hexdigest() for path in paths] == original_digests
            records["quote"].append(arguments)
        return await LocalLlmProvider._quote_steps(rig.p, steps, lang, **kwargs)

    model_catalog = AsyncMock(return_value=None)
    monkeypatch.setattr(wavespeed, "catalog", model_catalog)
    monkeypatch.setattr(rig.p, "_request_json", request_json)
    monkeypatch.setattr(rig.p, "_mcp_call_tool", real_mcp)
    monkeypatch.setattr(rig.p, "_price_one", fake_price)
    monkeypatch.setattr(rig.p, "_quote_steps", capture_quote)
    monkeypatch.setattr(canvas, "submit_command", AsyncMock(side_effect=AssertionError("no submit after cancel")))
    monkeypatch.setattr(bot_turns, "get_provider", lambda _: rig.p)
    monkeypatch.setattr(bot_turns, "provider_model", lambda _: "fixture-model")
    monkeypatch.setattr(bot, "bot_enabled", lambda: True)
    monkeypatch.setattr(bot, "_owned_chat", lambda request: chat_store.get_chat(request.match_info["cid"]))
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(mcp, "mcp_enabled", lambda: True)

    seen = []
    answer_tasks = []
    turn_done = asyncio.Event()
    original_broadcast = bot_tools.broadcast

    def on_ask(event, payload):
        if event == "turn_ask":
            seen.append(payload)
            if len(seen) == 1:
                raise Crash()
            if payload["kind"] == bot_asks.QUESTION_KIND:
                response = {"selected": ["feed"]}
            else:
                response = {"selected": ["cancel"]}
            answer_tasks.append(asyncio.create_task(answer(chat_id, payload["ask_id"], response)))
        original_broadcast(event, payload)

    def on_turn(event, payload):
        if event == "turn_done":
            turn_done.set()

    monkeypatch.setattr(bot_tools, "broadcast", on_ask)
    monkeypatch.setattr(bot_turns, "broadcast", on_turn)
    to_thread = asyncio.to_thread

    async def local_reference_io(func, *args, **kwargs):
        if func is paid_handoff.seal_references:
            assert [sha256(path.read_bytes()).hexdigest() for path in args[0]] == original_digests
            return func(*args, **kwargs)
        return await to_thread(func, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", local_reference_io)

    state_message = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[], status="streaming")
    state = bot_turns._TurnState(bot_turns.TurnHandle(), chat_id, state_message["id"])
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat_id, state)
    with pytest.raises(Crash):
        await bot_turns._run_turn(chat, "", state, provider_text=f"Use the ComfyArt skill '{SKILL}'.", lang="en")
    [run] = [item for item in store.list_runs() if item["chat_id"] == chat_id]
    run_id = run["id"]
    binding = run["state"].get("pending_question")
    assert binding == {"ask_id": seen[0]["ask_id"], "message_id": state.message_id, "tool_call_id": ask_call_id}
    assert len(rig.requests) == 1 and not records["priced"]

    bot_turns.ACTIVE_TURNS.pop(chat_id)
    paid_guard.end_turn(chat_id)
    expire_leases(store)
    assert store.mark_interrupted() >= 1
    assert bot_asks.reload_pending_from_store() == 1
    pending = await continue_run(run_id)
    assert pending.status == 409
    assert json.loads(pending.body)["ask_id"] == binding["ask_id"]
    assert (await continue_run(run_id, owner="unrelated-owner")).status == 404

    # A different card in the same chat has the same prompts and another answer.
    other_message = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[])
    other = bot_asks.validate_spec(DIRECTION)
    chat_store.update_message(chat_id, other_message["id"], blocks=[
        {"type": "ask", "ask_id": "other", "status": "answered", **other,
         "answers": {"direction": {"selected": ["B"]}, "copy": {"other_text": "UNRELATED"}}},
    ])
    if answer_interrupted:
        def crash_before_removing_pending(*_args):
            raise Crash()

        with monkeypatch.context() as local:
            local.setattr(bot_asks, "resolve_confirm_answer", crash_before_removing_pending)
            with pytest.raises(Crash):
                await answer(chat_id, binding["ask_id"], payload)
        assert binding["ask_id"] in bot_asks.PENDING
        assert bot_asks.reload_pending_from_store() == 0
    else:
        assert (await answer(chat_id, binding["ask_id"], payload)).status == 202
    assert (await answer(chat_id, binding["ask_id"], payload)).status == 409

    assert (await continue_run(run_id)).status == 200
    assert (await continue_run(run_id)).status == 409
    await asyncio.wait_for(turn_done.wait(), timeout=6)
    assert all(result.status == 202 for result in await asyncio.gather(*answer_tasks))
    [tool] = [r for r in rig.requests[1] if r.get("role") == "tool" and r.get("tool_call_id") == ask_call_id]
    result = json.loads(tool["content"])
    assert result["answers"] == payload["answers"]
    assert "01 极简棚拍" in result["recorded_answer"] and "UNRELATED" not in result["recorded_answer"]
    next_batch = [json.loads(r["content"]) for r in rig.requests[1]
                  if r.get("role") == "tool" and r.get("tool_call_id") != ask_call_id]
    assert len(next_batch) == 2 and all(r["reason"] == "resume_after_user_answer" for r in next_batch)
    [fresh_quote] = records["quote"]
    assert (fresh_quote["ratio"], fresh_quote["width"], fresh_quote["height"]) == ("4:5", 1638, 2048)
    assert fresh_quote["refs"] == REFS
    assert fresh_quote["ref_modes"] == ["content", "content"]
    assert fresh_quote["prompt"] == (
        "AEROBREW，保留原商品外形。；拉丝钢（保留细纹）；半透明玻璃（保留深度）；"
        f"柔和窗光（保留阴影层次）；{COPY}"
    )
    assert len(records["priced"]) == 1
    quotes = [event for event in seen if event["kind"] == "plan_quote"]
    assert len(quotes) == 1
    assert records["calls"] == ["ask_user", "ask_user"]
    canvas.submit_command.assert_not_awaited()
    saved = store.get_run(run_id)["state"]
    recovered = [item for item in saved["messages_compact"] if item.get("role") == "tool"
                 and '"recorded_answer"' in item.get("content", "")]
    assert len(recovered) == 1
    assert saved["pending_question"] is None
    assert not saved["paid"]
    summary = agent_loop._summarize([saved["messages_compact"]])
    [detail] = [row for line in summary.splitlines() if line.startswith(agent_loop._ASK_ANSWER_LINE)
                for row in [json.loads(line.removeprefix(agent_loop._ASK_ANSWER_LINE))]
                if row["question_id"] == "details"]
    assert [choice["id"] for choice in detail["selected"]] == DETAILS
    assert [(choice["id"], choice["selected"], choice["reason"]) for choice in detail["option_reasons"]] == [
        (key, key in DETAILS, reason) for key, reason in DETAIL_REASONS.items()
    ]


@pytest.mark.parametrize(("stale_turn", "external"), [
    (False, False), (True, False), (False, True),
], ids=["fake-key", "stale-http-turn", "external-with-current-key"])
async def test_mcp_rejects_a_durable_ask_outside_its_scoped_call(monkeypatch, fresh_user_dir, stale_turn, external):
    chat_id = chat_store.create_chat(user="default", project="local", provider="local-llm")["id"]
    message = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[])
    state = bot_turns._TurnState(bot_turns.TurnHandle(), chat_id, message["id"])
    state.run_ask_id = "issued"
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat_id, state)
    monkeypatch.setattr(mcp, "mcp_enabled", lambda: True)
    monkeypatch.setattr(paid_guard, "TURNS", {})
    paid_guard.begin_turn(chat_id, text="", provider_text="", message_id=message["id"], lang="en")
    turn_id = "ended-message" if stale_turn else message["id"]
    key = "issued" if stale_turn or external else "fabricated"
    wait = AsyncMock(return_value={"status": "expired"})
    monkeypatch.setattr(bot_tools, "_await_ask", wait)
    headers = {} if external else providers.AgentLlmProvider._mcp_headers()
    request = make_mocked_request("POST", f"/comfyart/mcp?bot_chat={chat_id}&bot_turn={turn_id}", headers=headers)
    request.json = AsyncMock(return_value={"jsonrpc": "2.0", "id": "test", "method": "tools/call",
                                          "params": {"name": "ask_user", "arguments": {
                                              **FEED, bot_asks.RUN_ASK_ID_KEY: key}}})
    response = json.loads((await mcp.mcp_post(request)).body)["result"]
    assert response["isError"]
    assert state.run_ask_id == "issued"
    wait.assert_not_awaited()
    assert not bot_asks.list_pending_for_chat(chat_id)


def test_finishing_a_different_message_keeps_the_bound_question_available(fresh_user_dir):
    chat_id = chat_store.create_chat(user="default", project="local", provider="local-llm")["id"]
    original = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[])
    second = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[])
    first_ask = bot_asks.create_ask(chat_id, original["id"], bot_asks.validate_spec(DIRECTION), ask_id="old-bound-question")
    second_ask = bot_asks.create_ask(chat_id, second["id"], bot_asks.validate_spec(FEED), ask_id="other-bound-question")
    cancelled = bot_asks.cancel_chat_asks(chat_id, current_message_id=second["id"])
    assert [ask.id for ask in cancelled] == [second_ask.id]
    pending = bot_asks.run_question(chat_id, {"message_id": original["id"], "ask_id": first_ask.id})
    assert pending and pending["status"] == "pending"
    assert bot_asks.run_question(chat_id, {"message_id": second["id"], "ask_id": first_ask.id}) is None
    bot_asks.cancel_chat_asks(chat_id)
