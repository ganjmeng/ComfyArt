"""Managed MCP uses one approval and a real relay receipt for still-to-animation plans."""

import asyncio
import json
from dataclasses import replace

import pytest

from ComfyArt.api import mcp, paid_guard
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import APPROVED_IMAGE_MAX_USD, APPROVED_IMAGE_MODEL, BOT_CHAT_ID
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.mcp_image_run import McpImageRun
from ComfyArt.bot.providers import TurnHandle, TurnRequest


STILL = {"prompt": "Warm mist and an amber bottle", "ratio": "3:4", "count": 1}
ANIMATION = {"prompt": "Warm mist rises and returns", "ratio": "3:4", "duration": 5,
             "generate_audio": False, "loop": True}
STILL_JOB = "shape:still-job"
STILL_SHAPE = "shape:completed-still"
PLACED = {"shape_id": STILL_SHAPE, "asset_id": "asset:placed-still", "kind": "image", "src": "fixture:still"}
USER_TEXT = "请做一张竖版动态海报，先和我确认动效。"


@pytest.mark.parametrize("resume", [False, True])
@pytest.mark.asyncio
async def test_explicit_package_binds_the_received_still_and_only_submits_each_row_once(monkeypatch, resume):
    store = SqliteRunStore()
    turn = TurnRequest(chat_id="animated-package-mcp", user_text=USER_TEXT, lang="en",
                       project_id="package-mcp-project")
    handle = TurnHandle()
    adapter = McpImageRun.open(turn, handle, store, "message")
    confirmations, relays = [], []
    model_by_tool = {"generate_image": "test/image", "animate_image": "test/video"}
    prices = {"test/image": 0.02, "test/video": 0.08}

    async def price(model, _inputs):
        return prices[model]

    async def confirm(spec, *_args, **_kwargs):
        confirmations.append(spec["lines"])
        spec["confirmation_id"] = "package-start"
        return "start"

    def prepare(candidate):
        candidate.run.current_skill = "animated-poster"
        monkeypatch.setattr(candidate.provider, "_quote_route",
                            lambda tool, args, position=0: (model_by_tool[tool], args))
        monkeypatch.setattr(candidate.provider, "_price_one", price)
        monkeypatch.setattr(candidate.provider, "_confirm_plan", confirm)

    async def still(args, *, approval_checked):
        assert approval_checked and APPROVED_IMAGE_MODEL.get() == "test/image"
        assert APPROVED_IMAGE_MAX_USD.get() == 0.02
        relays.append(("still", args))
        return {"status": "submitted", "submitted": True, "ids": [STILL_JOB]}

    async def motion(args, *, approval_checked):
        assert approval_checked and args == {**ANIMATION, "id": STILL_SHAPE, "_approved_source": PLACED,
                                             "_approved_animation": {"model": "test/video", "max_usd": 0.08}}
        relays.append(("motion", args))
        return {"status": "submitted", "submitted": True, "ids": ["shape:animation-job"]}

    async def require_no_second_approval(*_args):
        pytest.fail("An approved package must not show a second confirmation")

    async def browser_wait(action, args, _project, _timeout):
        assert action == "wait_generation" and args["_approved_receipt"] is True
        return {"results": [{"id": STILL_JOB, "status": "done", "generation_succeeded": True,
                             "placed": True, "delivered": 1, "placed_output": PLACED}]}

    async def call(name, arguments):
        response = await mcp._tools_call({"name": name, "arguments": arguments}, external=True)
        assert not response["isError"], response
        return json.loads(response["content"][0]["text"])

    prepare(adapter)
    for name, handler in (("generate_image", still), ("animate_image", motion)):
        monkeypatch.setitem(mcp.TOOLS, name, {**mcp.TOOLS[name], "handler": handler})
    monkeypatch.setattr(canvas, "request_run_approval", require_no_second_approval)
    monkeypatch.setattr(canvas, "submit_command", browser_wait)
    chat_token = BOT_CHAT_ID.set(turn.chat_id)
    run_token = mcp._MCP_IMAGE_RUN.set(adapter)
    guard = paid_guard.begin_turn(turn.chat_id, text=turn.user_text, provider_text=turn.user_text, lang="en")
    assert guard.cap == guard.user_count == 1
    try:
        args = {**ANIMATION, "id": STILL_SHAPE}
        assert (await call("generate_image", STILL))["submitted"] is False
        assert (await call("animate_image", args))["submitted"] is False
        steps = [{"tool": "generate_image", "arguments": STILL},
                 {"tool": "animate_image", "source_step": 1, "arguments": ANIMATION}]
        assert (await call("quote_plan", {"steps": steps[:1]}))["submitted"] is False
        extra = {"tool": "generate_image", "arguments": {**STILL, "prompt": "Unrelated still"}}
        assert "single approved quote" in (await call("quote_plan", {"steps": [*steps, extra]}))["error"]
        forged = {**steps[1], "arguments": {**ANIMATION, "_approved_animation": {}}}
        assert "assigned by the server" in (await call("quote_plan", {"steps": [steps[0], forged]}))["error"]
        assert (await call("quote_plan", {"steps": steps}))["start"]
        assert len(confirmations) == 1 and len(confirmations[0]) == 2 and not relays
        assert (await call("generate_image", STILL))["ids"] == [STILL_JOB]
        assert (await call("generate_image", STILL))["replayed"]
        assert (await call("quote_plan", {"steps": steps}))["submitted"] is False and len(confirmations) == 1
        assert (await call("animate_image", args))["submitted"] is False

        for name, fields in (("wait_generation", {"_approved_receipt": True}),
                             ("animate_image", {"_approved_source": PLACED, "_approved_animation": {}})):
            rejected = await mcp._tools_call({"name": name, "arguments": fields}, external=True)
            assert rejected["isError"] and "Invalid approval parameters" in rejected["content"][0]["text"]
        await call("wait_generation", {"ids": ["shape:other-job"]})
        assert (await call("animate_image", args))["submitted"] is False
        await call("wait_generation", {"ids": [STILL_JOB]})

        if resume:
            adapter.close("paused")
            mcp._MCP_IMAGE_RUN.reset(run_token)
            adapter = McpImageRun.open(replace(turn, resume_run_id=adapter.run.run_id), TurnHandle(), store, "resume")
            run_token = mcp._MCP_IMAGE_RUN.set(adapter)
            prepare(adapter)
        assert (await call("animate_image", {**args, "id": "shape:wrong-still"}))["submitted"] is False
        assert (await call("animate_image", {**args, "duration": 6}))["submitted"] is False
        prices["test/video"] = 0.09
        assert (await call("animate_image", args))["submitted"] is False
        prices["test/video"] = 0.08
        assert (await call("animate_image", args))["ids"] == ["shape:animation-job"]
        assert (await call("animate_image", args))["replayed"]
        assert [name for name, _ in relays] == ["still", "motion"] and len(confirmations) == 1
        assert guard.used == {"": 1}
        assert guard.cap == 1
        events = store.list_usage_events(run_id=adapter.run.run_id)
        assert {(row["tool"], row["status"], row["amount_usd"]) for row in events} == {
            ("generate_image", "done", 0.02), ("animate_image", "done", 0.08),
        }
    finally:
        adapter.close("done")
        paid_guard.end_turn(turn.chat_id)
        mcp._MCP_IMAGE_RUN.reset(run_token)
        BOT_CHAT_ID.reset(chat_token)


@pytest.mark.asyncio
async def test_internal_approved_dependency_does_not_open_ordinary_paid_capacity(monkeypatch):
    chat_id = "approved-dependency-internal"
    chat_token = BOT_CHAT_ID.set(chat_id)
    guard = paid_guard.begin_turn(chat_id, text=USER_TEXT, provider_text=USER_TEXT, lang="en")
    calls = []

    async def animate(args, *, approval_checked=False):
        assert approval_checked
        calls.append(args)
        return {"status": "submitted", "submitted": True, "ids": ["shape:movie"]}

    monkeypatch.setitem(mcp.TOOLS, "animate_image", {**mcp.TOOLS["animate_image"], "handler": animate})
    image_result = {"status": "submitted", "submitted": True, "ids": [STILL_JOB]}
    paid_guard.after_call(chat_id, "generate_image", STILL, image_result, True)
    args = {**ANIMATION, "id": STILL_SHAPE, "_approved_source": PLACED,
            "_approved_animation": {"model": "test/video", "max_usd": 0.08}}
    try:
        forged = await mcp._tools_call({"name": "animate_image", "arguments": args}, external=True)
        assert forged["isError"] and "Invalid approval parameters" in forged["content"][0]["text"]
        invalid = await mcp._tools_call({"name": "animate_image", "arguments": {**args, "id": "shape:wrong"}})
        assert invalid["isError"] and "Invalid approved animation source" in invalid["content"][0]["text"]
        assert not calls
        approved = await mcp._tools_call({"name": "animate_image", "arguments": args})
        assert not approved["isError"] and calls == [args]
        assert guard.cap == guard.user_count == guard.used[""] == 1
        extra = await mcp._tools_call({"name": "generate_image", "arguments": {**STILL, "prompt": "Extra still"}})
        assert extra["isError"] and "Generated 1 images" in extra["content"][0]["text"]
        assert guard.stopped
    finally:
        paid_guard.end_turn(chat_id)
        BOT_CHAT_ID.reset(chat_token)


@pytest.mark.asyncio
async def test_wait_started_under_replaced_quote_does_not_bind_the_new_source(monkeypatch):
    store = SqliteRunStore()
    turn = TurnRequest(chat_id="package-wait-race", user_text="Draw a still and make it loop", lang="en",
                       project_id="package-wait-project")
    adapter = McpImageRun.open(turn, TurnHandle(), store, "message")
    release, waiting = asyncio.Event(), asyncio.Event()
    quote_ids = iter(("original-start", "replacement-start"))

    async def price(_model, _args):
        return 0.02

    async def confirm(spec, *_args, **_kwargs):
        spec["confirmation_id"] = next(quote_ids)
        return "start"

    async def still(_args):
        # Reuse the synthetic holder even across quotes to isolate the receipt-scope invariant.
        return {"submitted": True, "ids": [STILL_JOB]}

    async def wait(args):
        assert args["_approved_receipt"] is True
        waiting.set()
        await release.wait()
        return {"results": [{"id": STILL_JOB, "status": "done", "generation_succeeded": True,
                             "placed": True, "delivered": 1, "placed_output": PLACED}]}

    async def quote(args):
        return await adapter.quote({"steps": [{"tool": "generate_image", "arguments": args},
                                             {"tool": "animate_image", "source_step": 1, "arguments": ANIMATION}]})

    monkeypatch.setattr(adapter.provider, "_quote_route", lambda tool, args, position=0: (f"test/{tool}", args))
    monkeypatch.setattr(adapter.provider, "_price_one", price)
    monkeypatch.setattr(adapter.provider, "_confirm_plan", confirm)
    adapter.run.current_skill = "animated-poster"
    operation = None
    try:
        assert (await quote(STILL))["start"]
        await adapter.generate(STILL, still)
        operation = asyncio.create_task(adapter.wait_generation({"ids": [STILL_JOB]}, wait))
        await asyncio.wait_for(waiting.wait(), 2)
        replacement = {**STILL, "prompt": "Cool cobalt light"}
        assert (await quote(replacement))["start"]
        await adapter.generate(replacement, still)
        release.set()
        await asyncio.wait_for(operation, 2)
        assert all("placed_output" not in row for row in adapter.run.paid.values())
    finally:
        release.set()
        if operation is not None:
            await asyncio.gather(operation, return_exceptions=True)
        adapter.close("done")
