"""The real external MCP and ask routes with a fake canvas relay and no sockets."""
import asyncio
import json
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import pytest

from ComfyArt.api import bot, bot_asks, bot_turns, chat_store, mcp, paid_guard, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.providers import TurnHandle

SKILL = "meta-ads-creative-director"
QUESTION = {"prompt": "主要投放在哪些位置？", "options": [
    {"id": "A", "label": "Feed 4:5"}, {"id": "B", "label": "Story 9:16"},
]}
GENERATION = {"skill": SKILL, "stage": 3, "ratio": "4:5", "prompt": "AEROBREW mini creative", "count": 1}


@pytest.fixture
def external_chat(monkeypatch):
    chat = chat_store.create_chat(user="default", project="p", provider="claude-code", run_mode="auto")
    chat_id = chat["id"]
    submitted = []

    async def relay(action, args, project, timeout, *, chat):
        assert action == "generate_image" and project == "p" and chat == chat_id
        submitted.append(dict(args))
        return {"ids": [f"fixture-image-{len(submitted)}"], "status": "submitted"}

    monkeypatch.setattr(canvas, "submit_command", relay)
    monkeypatch.setattr(wavespeed, "catalog", AsyncMock(return_value=None))
    monkeypatch.setattr(mcp, "mcp_enabled", lambda: True)
    monkeypatch.setattr(bot, "bot_enabled", lambda: True)
    monkeypatch.setattr(bot, "_owned_chat", lambda request: chat_store.get_chat(request.match_info["cid"]))

    def begin(text="", mode="auto"):
        chat_store.update_chat(chat_id, run_mode=mode)
        message = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[], status="streaming")
        bot_turns.ACTIVE_TURNS[chat_id] = bot_turns._TurnState(TurnHandle(), chat_id, message["id"])
        paid_guard.begin_turn(chat_id, text=text, provider_text=text, message_id=message["id"], lang="en")
        return message["id"]

    async def call(turn_id, name, arguments):
        request = make_mocked_request("POST", f"/comfyart/mcp?bot_chat={chat_id}&bot_turn={turn_id}")
        request.json = AsyncMock(return_value={"jsonrpc": "2.0", "id": "fixture", "method": "tools/call",
                                                "params": {"name": name, "arguments": arguments}})
        return json.loads((await mcp.mcp_post(request)).body)["result"]

    async def pending(kind):
        for _ in range(200):
            await asyncio.sleep(0)
            found = next((a for a in bot_asks.PENDING.values() if a.chat_id == chat_id and a.spec.get("kind") == kind), None)
            if found is not None:
                return found.id
        raise AssertionError(f"no pending ask of kind {kind}")

    async def choose(ask_id, option):
        request = make_mocked_request("POST", "/answer", match_info={"cid": chat_id, "aid": ask_id})
        request.json = AsyncMock(return_value={"selected": [option]})
        assert (await bot.bot_answer_ask(request)).status == 202

    async def placement(turn_id, option):
        task = asyncio.create_task(call(turn_id, "ask_user", QUESTION))
        await choose(await pending(bot_asks.QUESTION_KIND), option)
        assert not (await task)["isError"]

    yield begin, call, placement, pending, choose, submitted
    for ask in list(bot_asks.PENDING.values()):
        if ask.chat_id == chat_id:
            bot_asks.resolve_ask(ask.id, "cancelled")
    bot_turns.ACTIVE_TURNS.pop(chat_id, None)
    paid_guard.end_turn(chat_id)


@pytest.mark.parametrize(("stage", "planner_ratio", "expected"), [
    (1, "9:16", ("1:1", 2048, 2048)),
    (2, "9:16", ("16:9", 2048, 1152)),
    (3, "4:5", ("9:16", 1152, 2048)),
])
async def test_external_mcp_uses_verified_placement_only_at_the_selected_stage(external_chat, stage, planner_ratio, expected):
    begin, call, placement, _, _, submitted = external_chat
    turn = begin()
    await placement(turn, "B")
    result = await call(turn, "generate_image", {**GENERATION, "stage": stage, "ratio": planner_ratio})
    assert result["isError"] is False
    assert [(a["ratio"], a["width"], a["height"]) for a in submitted] == [expected]


async def test_external_mcp_preserves_explicit_user_scope_and_unrelated_calls(external_chat):
    begin, call, placement, _, _, submitted = external_chat
    turn = begin(text="全部图都用 16:9")
    await placement(turn, "B")
    assert (await call(turn, "generate_image", GENERATION))["isError"] is False
    unrelated = {"prompt": "Unrelated mock image", "ratio": "4:5", "count": 1}
    assert (await call(turn, "generate_image", unrelated))["isError"] is False
    assert [a["ratio"] for a in submitted] == ["16:9", "4:5"]


@pytest.mark.parametrize("stage", [1, 2])
async def test_external_mcp_current_user_global_ratio_precedes_a_marker_without_a_card(external_chat, stage):
    from ComfyArt.bot.skill_output import STRICT_RATIO_994, USER_RATIO_KEY

    begin, call, _, _, _, submitted = external_chat
    turn = begin(text="全部图都用 16:9")
    raw = {**GENERATION, "stage": stage, USER_RATIO_KEY: "4:5", STRICT_RATIO_994: "4:5"}
    assert (await call(turn, "generate_image", raw))["isError"] is False
    assert [(a["ratio"], a["width"], a["height"]) for a in submitted] == [("16:9", 2048, 1152)]
    assert STRICT_RATIO_994 not in submitted[0]


async def test_external_mcp_final_requires_current_authority_but_accepts_a_direct_request(external_chat):
    begin, call, placement, _, _, submitted = external_chat
    previous = begin()
    await placement(previous, "A")
    unconfirmed = begin()
    response = await call(unconfirmed, "generate_image", GENERATION)
    refusal = json.loads(response["content"][0]["text"])
    assert refusal["kind"] == "placementUnresolved" and refusal["submitted"] is False
    assert submitted == []

    direct = begin(text="最终广告请用 9:16")
    assert (await call(direct, "generate_image", GENERATION))["isError"] is False
    assert [(a["ratio"], a["width"], a["height"]) for a in submitted] == [("9:16", 1152, 2048)]


async def test_external_mcp_rejects_geometry_changed_while_run_approval_waited(external_chat):
    begin, call, placement, pending, choose, submitted = external_chat
    turn = begin(mode="ask")
    await placement(turn, "A")
    attempt = asyncio.create_task(call(turn, "generate_image", GENERATION))
    approval_id = await pending(bot_asks.RUN_APPROVAL_KIND)
    await placement(turn, "B")
    await choose(approval_id, "run")
    refused = json.loads((await attempt)["content"][0]["text"])
    assert refused["kind"] == "placementChanged" and refused["submitted"] is False
    assert submitted == []

    fresh = asyncio.create_task(call(turn, "generate_image", GENERATION))
    await choose(await pending(bot_asks.RUN_APPROVAL_KIND), "run")
    assert (await fresh)["isError"] is False
    assert [a["ratio"] for a in submitted] == ["9:16"]


async def test_external_mcp_old_http_turn_does_not_reuse_an_answer(external_chat):
    begin, call, placement, _, _, submitted = external_chat
    old = begin()
    await placement(old, "A")
    current = begin()
    await placement(current, "B")
    assert (await call(old, "generate_image", GENERATION))["isError"] is True
    assert submitted == []
    assert (await call(current, "generate_image", GENERATION))["isError"] is False
    assert [a["ratio"] for a in submitted] == ["9:16"]


async def test_external_mcp_ended_turn_is_refused_after_an_inflight_run_approval(external_chat):
    begin, call, placement, pending, choose, submitted = external_chat
    turn = begin(mode="ask")
    await placement(turn, "B")
    attempt = asyncio.create_task(call(turn, "generate_image", GENERATION))
    approval_id = await pending(bot_asks.RUN_APPROVAL_KIND)
    chat_id = next(cid for cid, state in bot_turns.ACTIVE_TURNS.items() if state.message_id == turn)
    paid_guard.end_turn(chat_id)
    await choose(approval_id, "run")
    assert (await attempt)["isError"] is True
    assert submitted == []


async def test_external_mcp_does_not_reuse_older_choice_while_new_card_is_pending(external_chat):
    begin, call, placement, pending, choose, submitted = external_chat
    turn = begin()
    await placement(turn, "A")
    new_question = asyncio.create_task(call(turn, "ask_user", QUESTION))
    ask_id = await pending(bot_asks.QUESTION_KIND)
    try:
        response = await call(turn, "generate_image", GENERATION)
        assert response["isError"] is True
        refusal = json.loads(response["content"][0]["text"])
        assert refusal["reason"] == "awaiting_user_answer" and refusal["submitted"] is False
        assert submitted == []
    finally:
        await choose(ask_id, "B")
        await new_question
    assert (await call(turn, "generate_image", GENERATION))["isError"] is False
    assert [a["ratio"] for a in submitted] == ["9:16"]


async def test_external_mcp_rechecks_placement_after_routing_wait(external_chat, monkeypatch):
    begin, call, placement, _, _, submitted = external_chat
    turn = begin()
    await placement(turn, "A")
    entered, release = asyncio.Event(), asyncio.Event()

    async def catalog():
        entered.set()
        await release.wait()

    monkeypatch.setattr(wavespeed, "catalog", catalog)
    attempt = asyncio.create_task(call(turn, "generate_image", GENERATION))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        await placement(turn, "B")
    finally:
        release.set()
        response = await attempt
    refusal = json.loads(response["content"][0]["text"])
    assert refusal["kind"] == "placementChanged" and refusal["submitted"] is False
    assert submitted == []
