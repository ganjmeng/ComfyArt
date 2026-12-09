"""Parallel native asks and paid MCP actions use the active turn's question state."""

import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path

import folder_paths
import pytest

from ComfyArt.api import bot_asks, bot_turns, chat_store, paid_guard, wavespeed
from test_external_meta_placement import GENERATION, external_chat  # noqa: F401

DIRECTION = {
    "prompt": "Which creative direction should we produce?",
    "options": [{"id": "A", "label": "01 Studio"}, {"id": "B", "label": "02 Morning scene"}],
}
AWAIT_ANSWER = "Answer the current question before starting a paid action. Nothing was submitted or charged."


def active_chat(turn_id):
    return next(cid for cid, state in bot_turns.ACTIVE_TURNS.items() if state.message_id == turn_id)


def is_waiting(response):
    if not response["isError"]:
        return False
    result = json.loads(response["content"][0]["text"])
    return result == {
        "status": "deferred", "reason": "awaiting_user_answer", "submitted": False,
        "note": AWAIT_ANSWER,
    }


@pytest.mark.parametrize("provider", ["claude-code", "hermes", "deepseek-harness"])
async def test_paid_mcp_does_not_pass_a_parallel_direction_ask(external_chat, provider):
    begin, call, placement, pending, choose, submitted = external_chat
    turn = begin()
    chat = active_chat(turn)
    chat_store.update_chat(chat, provider=provider)
    await placement(turn, "A")

    question = asyncio.create_task(call(turn, "ask_user", DIRECTION))
    ask_id = await pending(bot_asks.QUESTION_KIND)
    try:
        assert not (await call(turn, "server_info", {}))["isError"]
        step_count = paid_guard.TURNS[chat].external_steps
        response = await call(turn, "generate_image", GENERATION)
        assert is_waiting(response), response
        assert paid_guard.TURNS[chat].used == {}
        assert paid_guard.TURNS[chat].external_steps == step_count
        fallback = await call(turn, "generate_image", {**GENERATION, "fallback_for": "previous-model"})
        assert is_waiting(fallback), fallback
        assert paid_guard.TURNS[chat].external_steps == step_count
        assert not submitted
    finally:
        await choose(ask_id, "A")
        await question
    assert not (await call(turn, "generate_image", GENERATION))["isError"]
    assert [args["ratio"] for args in submitted] == ["4:5"]


async def test_run_approval_cannot_pass_a_new_pending_question(external_chat):
    begin, call, placement, pending, choose, submitted = external_chat
    turn = begin(mode="ask")
    await placement(turn, "A")
    generation = asyncio.create_task(call(turn, "generate_image", GENERATION))
    approval = await pending(bot_asks.RUN_APPROVAL_KIND)
    question = asyncio.create_task(call(turn, "ask_user", DIRECTION))
    ask_id = await pending(bot_asks.QUESTION_KIND)
    try:
        await choose(approval, "run")
        response = await generation
        assert is_waiting(response), response
        assert not submitted
    finally:
        await choose(ask_id, "A")
        await question

    retry = asyncio.create_task(call(turn, "generate_image", GENERATION))
    await choose(await pending(bot_asks.RUN_APPROVAL_KIND), "run")
    assert not (await retry)["isError"]
    assert len(submitted) == 1


async def test_routing_wait_rechecks_active_question_before_canvas_relay(external_chat, monkeypatch):
    begin, call, placement, pending, choose, submitted = external_chat
    turn = begin()
    await placement(turn, "A")
    entered, release = asyncio.Event(), asyncio.Event()

    async def model_catalog():
        entered.set()
        await release.wait()

    monkeypatch.setattr(wavespeed, "catalog", model_catalog)
    generation = asyncio.create_task(call(turn, "generate_image", GENERATION))
    await asyncio.wait_for(entered.wait(), timeout=2)
    question = asyncio.create_task(call(turn, "ask_user", DIRECTION))
    ask_id = await pending(bot_asks.QUESTION_KIND)
    try:
        release.set()
        response = await generation
        assert is_waiting(response), response
        assert not submitted
    finally:
        release.set()
        await choose(ask_id, "A")
        await question


async def test_pending_question_from_an_older_turn_does_not_block_the_current_turn(external_chat):
    begin, call, _, pending, choose, submitted = external_chat
    old = begin()
    question = asyncio.create_task(call(old, "ask_user", DIRECTION))
    ask_id = await pending(bot_asks.QUESTION_KIND)
    try:
        current = begin(text="Use 4:5 for the final creative.")
        assert (await call(old, "generate_image", GENERATION))["isError"]
        assert not (await call(current, "generate_image", GENERATION))["isError"]
        assert len(submitted) == 1
    finally:
        await choose(ask_id, "A")
        await question


@pytest.mark.parametrize("at", ["seal", "browser-holder"])
async def test_external_content_handoff_rechecks_question_after_await(external_chat, monkeypatch, fresh_user_dir, at):
    """A referenced edit can wait once more after ordinary canvas route selection."""
    from ComfyArt.api import paid_handoff
    from ComfyArt.api.mcp_tools import canvas
    from test_fallback_provider_handoff import _png

    begin, call, placement, pending, choose, submitted = external_chat
    turn = begin()
    chat = active_chat(turn)
    await placement(turn, "A")
    archive = os.environ.get("AEROBREW_ARCHIVE")
    if archive:
        root = Path(archive) / "1058-meta-ads-originals"
        record = json.loads((root / "receipt.json").read_text())["comfyart"]
        raw = []
        for stage in ("stage1a", "stage1b"):
            original = record[stage]["original"]
            source = root / original["path"]
            blob = source.read_bytes()
            assert sha256(blob).hexdigest() == original["sha256"]
            raw.append((source.name, blob))
    else:
        raw = [("anchor.png", _png("red")), ("direction.png", _png("green"))]
    input_dir = Path(folder_paths.get_input_directory())
    input_dir.mkdir(parents=True, exist_ok=True)
    refs = ["shape:product-anchor", "shape:direction-board"]
    images = []
    for ref, (name, blob) in zip(refs, raw, strict=True):
        (input_dir / name).write_bytes(blob)
        images.append({"type": "image", "shape": ref, "url": f"/api/view?filename={name}&type=input"})
    chat_store.create_message(chat_id=chat, role="user", blocks=images)
    monkeypatch.setattr(wavespeed, "resolve_model", lambda _feature, model: model)

    entered, release = asyncio.Event(), asyncio.Event()
    picked = []
    real_to_thread = asyncio.to_thread

    async def seal_now(func, *args, **kwargs):
        if func is not paid_handoff.seal_references:
            return await real_to_thread(func, *args, **kwargs)
        if at == "seal":
            entered.set()
            await release.wait()
        return func(*args, **kwargs)

    async def browser_holder(action, args, project, timeout, *, chat):
        token = args[paid_handoff.KEY]["token"]
        holder = paid_handoff._pending[token]
        holder.require_active()
        picked.append(holder)
        entered.set()
        await release.wait()
        return {"status": "failed", "submitted": False, "fallback_blocked": True}

    monkeypatch.setattr(asyncio, "to_thread", seal_now)
    if at == "browser-holder":
        monkeypatch.setattr(canvas, "submit_command", browser_holder)
    args = {**GENERATION, "refs": refs, "ref_modes": ["content", "content"]}
    generation = asyncio.create_task(call(turn, "generate_image", args))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        question = asyncio.create_task(call(turn, "ask_user", DIRECTION))
        ask_id = await pending(bot_asks.QUESTION_KIND)
        try:
            if at == "browser-holder":
                (holder,) = picked
                assert [ref.digest for ref in holder.references] == [sha256(blob).hexdigest() for _, blob in raw]
                with pytest.raises(paid_handoff.HandoffRefused):
                    holder.require_active()
            release.set()
            result = await generation
            if at == "seal":
                assert is_waiting(result), result
            assert not submitted
        finally:
            await choose(ask_id, "A")
            await question
    finally:
        release.set()
        await generation
