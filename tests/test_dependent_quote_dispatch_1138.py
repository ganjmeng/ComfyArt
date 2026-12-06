"""Exercise a dependent quote through the built-in dispatcher and SQLite resume."""

import json
from pathlib import Path
import socket
from types import SimpleNamespace

import pytest

from ComfyArt.api import bot_turns, wavespeed
from ComfyArt.api.mcp_tools import bot_tools, canvas
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider, _PLAN_REFUSE, _PlanGate, _payload_of
from ComfyArt.bot.providers import QUOTE_ROUTE_REFUSED, TurnHandle, TurnRequest
from ComfyArt.bot.run_budget import RunBudget


@pytest.mark.parametrize("lang, refs", [
    ("en", []), ("en", ["shape:user-ref"]), ("zh", ["shape:user-ref"]),
], ids=["text-only", "extra-ref-en", "extra-ref-zh"])
async def test_dependent_quote_preflights_full_catalog_before_asking_or_pricing(monkeypatch, lang, refs):
    path = Path(__file__).parent / "fixtures" / "wavespeed_catalog_subset.json"
    catalog = json.loads(path.read_text())
    registered = wavespeed.load_config()["features"]["image_to_video"]["models"]
    assert registered and {entry["id"] for entry in registered} <= catalog.keys()

    async def frozen_catalog():
        return catalog

    async def unexpected_paid_call(*_args, **_kwargs):
        pytest.fail("The quote preflight must not dispatch a generation")

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    monkeypatch.setattr(wavespeed, "catalog", frozen_catalog)
    monkeypatch.setattr(wavespeed, "cached_models", lambda: catalog)
    monkeypatch.setattr(provider, "_mcp_call_tool", unexpected_paid_call)
    prices, cards, events = [], [], []

    async def price(model, inputs):
        prices.append((model, inputs))
        return 0.08, "quote"

    async def confirm(spec, _turn, _handle, **_options):
        cards.append(spec)
        spec["confirmation_id"] = "test-confirmation"
        return "start"

    async def emit(event):
        events.append(event)

    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    turn = TurnRequest(chat_id="full-catalog", user_text="Make a poster loop", lang=lang,
                       mcp_endpoint="http://127.0.0.1/mcp", model="test/llm")
    run = provider._paid_run_context(turn, window=32_000, lang=lang, policy=provider._run_policy())
    gate = _PlanGate(turn.chat_id)
    still = {"prompt": "Warm mist and a bottle", "ratio": "3:4", "count": 1, "refs": refs}
    motion = {"prompt": "Soft drifting mist", "ratio": "3:4", "duration": 4,
              "loop": True, "generate_audio": False, "refs": refs}
    steps = [
        {"tool": "generate_image", "text": "Poster still", "arguments": still},
        {"tool": "animate_image", "text": "Silent loop", "arguments": motion, "source_step": 1},
    ]
    calls = [{"id": "quote", "function": {"name": "quote_plan", "arguments": json.dumps({"steps": steps})}}]
    if refs:
        calls.append({"id": "still", "function": {"name": "generate_image", "arguments": json.dumps(still)}})
    messages = []
    result = await provider._dispatch_tools(
        calls, session=None, turn=turn, emit=emit, handle=TurnHandle(), messages=messages, done=[],
        lang=lang, skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=gate, usage=None, llm_model=turn.model)

    assert run.paid == {}
    if refs:
        reason = ("额外参考素材" if lang == "zh" else "the extra references")
        assert result.error and reason in result.error
        assert result.terminal_code == QUOTE_ROUTE_REFUSED
        assert not any(event.t == "delta" for event in events)
        quote_result, sibling_result = [event for event in events if event.t == "tool_result"]
        assert quote_result.is_error and quote_result.text == result.error
        assert sibling_result.is_error and json.loads(sibling_result.text) == {
            "status": "blocked", "reason": QUOTE_ROUTE_REFUSED, "submitted": False, "charged": False,
        }
        assert [message["content"] for message in messages] == [quote_result.text, sibling_result.text]
        assert prices == cards == [] and not gate.strict
    else:
        assert result is None and gate.strict and len(cards) == 1
        assert [line["text"] for line in cards[0]["lines"]] == ["Poster still", "Silent loop"]
        assert len(prices) == 2
        model, video = prices[1]
        assert model in {entry["id"] for entry in registered}
        assert video["image"] == video["last_image"] and video["duration"] == 4
        assert video["ratio"] == "3:4" and video["params"] == {"generate_audio": False}


@pytest.mark.asyncio
@pytest.mark.parametrize("browser_refuses_source", [False, True], ids=["accepted", "source-replaced"])
async def test_dependent_quote_dispatch_uses_only_its_placed_still_once(
    monkeypatch, fresh_user_dir, browser_refuses_source,
):
    model_ids = {"generate_image": "test/image", "animate_image": "test/video"}
    prices = {"test/image": 0.02, "test/video": 0.08}
    still = {"prompt": "Warm mist behind a bottle", "count": 1}
    motion = {"prompt": "Warm mist drifts and returns", "duration": 5, "loop": True}
    quote_id = "confirmed-poster"
    still_row = f"quote:{quote_id}:1"
    motion_row = f"quote:{quote_id}:2"
    holder = "shape:still-holder"
    movie = "shape:movie-holder"
    placed = {
        "shape_id": "shape:placed-still", "asset_id": "asset:placed-still", "kind": "image",
        "src": "/api/view?filename=still.png&type=output",
    }
    steps = [
        {"tool": "generate_image", "text": "Poster still", "arguments": still},
        {"tool": "animate_image", "text": "Silent loop", "arguments": motion, "source_step": 1},
    ]
    cards, events, dispatched = [], [], []
    receipt_holder = "shape:unrelated-holder"

    def no_network(*_args, **_kwargs):
        pytest.fail("The mock dispatcher must not open a network connection")

    async def warm_routes(_steps):
        pass

    async def answer(chat_id, state, spec, **_options):
        assert chat_id == "dependent-quote-test" and state.awaiting == "confirm"
        cards.append(spec)
        return {"status": "answered", "selected": ["start"], "ask_id": quote_id}

    async def quote_price(model, _args):
        return prices[model]

    async def dispatch_price(name, args):
        assert args["_approved_price_model"] == model_ids[name]
        return prices[model_ids[name]]

    async def mcp(_session, _endpoint, name, args):
        dispatched.append((name, dict(args)))
        if name == "wait_generation":
            assert args["ids"] == [holder] and args["_approved_receipt"] is True
            return json.dumps({
                "status": "done",
                "results": [{
                    "id": receipt_holder, "status": "done", "placed": True,
                    "generation_succeeded": True, "delivered": 1,
                    "shapes": [placed["shape_id"]], "urls": [placed["src"]],
                    "placed_output": placed,
                }],
            }), []
        if name == "generate_image":
            assert args["_approved_image"] == {"model": model_ids[name], "max_usd": prices[model_ids[name]]}
            ids = [holder]
        else:
            assert name == "animate_image"
            assert args["_approved_animation"] == {"model": model_ids[name], "max_usd": prices[model_ids[name]]}
            assert args["_approved_source"] == placed and args["id"] == placed["shape_id"]
            assert {key: args[key] for key in motion} == motion
            if browser_refuses_source:
                return json.dumps({
                    "status": "failed", "generation_succeeded": False, "submitted": False,
                    "kind": "animationSourceChanged", "error": "The approved first frame changed. Nothing was submitted.",
                }), []
            ids = [movie]
        return json.dumps({"ids": ids, "status": "submitted", "submitted": True}), []

    turn = TurnRequest(chat_id="dependent-quote-test", user_text="Make a 5-second poster loop", lang="en",
                       mcp_endpoint="http://127.0.0.1/mcp", model="test/llm")
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, turn.chat_id, SimpleNamespace(awaiting=""))
    monkeypatch.setattr(bot_tools, "_await_ask", answer)
    monkeypatch.setattr(canvas, "warm_image_quote_routes", warm_routes)
    monkeypatch.setattr(canvas, "animate_requires_catalog", lambda _args: False)
    monkeypatch.setattr(provider, "_quote_route", lambda tool, args, **_kwargs: (model_ids[tool], args))
    monkeypatch.setattr(provider, "_price_one", quote_price)
    monkeypatch.setattr(provider, "_mcp_call_tool", mcp)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket.socket, "connect_ex", no_network)

    store = SqliteRunStore()
    policy = provider._run_policy()
    run = provider._paid_run_context(turn, window=270_000, lang="en", policy=policy)
    run.store, run.pricer = store, dispatch_price
    store.create_run(run_id=run.run_id, chat_id=turn.chat_id, message_id="", mode=run.mode, goal=run.goal,
                     owner_id=run.owner_id, workspace_id=run.workspace_id, project_id=run.project_id,
                     state=run.state())
    assert store.acquire_lease(run.run_id, run.lease_owner, policy["lease_s"])
    gate = _PlanGate(turn.chat_id)
    loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run}
    messages, done = [], []

    async def emit(event):
        events.append(event)

    async def call(name, tool_id, args):
        previous_events = len(events)
        await provider._dispatch_tools(
            [{"id": tool_id, "function": {"name": name, "arguments": json.dumps(args)}}],
            session=None, turn=turn, emit=emit, handle=TurnHandle(), messages=messages, done=done,
            lang="en", skill_cache={}, loop=loop, gate=gate, usage=None, llm_model=turn.model)
        [result] = [event for event in events[previous_events:]
                    if event.t == "tool_result" and event.id == tool_id]
        return result

    async def refuse(tool_id, shape_id):
        previous_done = list(done)
        result = await call("animate_image", tool_id, {**motion, "id": shape_id})
        assert result.is_error and result.text == _PLAN_REFUSE["en"]
        assert done == previous_done

    started = await call("quote_plan", "quote", {"steps": steps})
    assert not started.is_error and json.loads(started.text) == {"ok": True, "start": True}
    assert len(cards) == 1
    assert [line["text"] for line in cards[0]["lines"]] == ["Poster still", "Silent loop"]
    assert not dispatched

    assert not (await call("generate_image", "still", still)).is_error
    assert run.paid[still_row]["ids"] == [holder]
    await refuse("no-receipt", placed["shape_id"])

    assert not (await call("wait_generation", "unrelated-wait", {"ids": [holder]})).is_error
    assert "placed_output" not in run.paid[still_row]
    await refuse("wrong-receipt", placed["shape_id"])

    receipt_holder = holder
    assert not (await call("wait_generation", "matched-wait", {"ids": [holder]})).is_error
    assert run.paid[still_row]["placed_output"] == placed
    await refuse("wrong-shape", "shape:other-still")
    assert motion_row not in run.paid

    motion_args = {**motion, "id": placed["shape_id"]}
    previous_done = list(done)
    animated = await call("animate_image", "animation", motion_args)
    if browser_refuses_source:
        assert run.paid[motion_row]["status"] == "failed"
        ledger = store.list_usage_events(run_id=run.run_id)
        assert [(item["call_id"], item["status"], item["amount_usd"]) for item in ledger] == [
            (still_row, "done", 0.02), (motion_row, "failed", 0.0),
        ]
        assert animated.is_error and done == previous_done
        return
    assert not animated.is_error and _payload_of(animated.text)["ids"] == [movie]
    repeated = await call("animate_image", "animation", motion_args)
    assert not repeated.is_error and repeated.text == animated.text
    assert [name for name, _ in dispatched] == [
        "generate_image", "wait_generation", "wait_generation", "animate_image",
    ]

    saved = store.get_run(run.run_id)["state"]
    assert saved["paid"][still_row]["placed_output"] == placed
    assert saved["paid"][motion_row]["ids"] == [movie]
    store.release_lease(run.run_id, run.lease_owner)
    resumed = provider._paid_run_context(turn, window=270_000, lang="en", policy=policy)
    resumed.run_id, resumed.store, resumed.pricer = run.run_id, store, dispatch_price
    resumed.paid = saved["paid"]
    resumed.load_persisted_counters(saved)
    resumed.budget = RunBudget.restore(saved["budget"], k=policy["projection_window"],
                                       soft_fraction=policy["soft_fraction"], clock=provider._run_clock)
    resumed.budget.used.steps += 1
    assert store.acquire_lease(resumed.run_id, resumed.lease_owner, policy["lease_s"])
    gate = _PlanGate(turn.chat_id, resumed.confirmed_plan_scope)
    loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": resumed}

    for tool_id in ("animation", "animation-new-rpc-id"):
        replay = await call("animate_image", tool_id, motion_args)
        assert not replay.is_error and replay.text == repeated.text
    await refuse("wrong-shape-after-resume", "shape:other-still")
    assert [name for name, _ in dispatched] == [
        "generate_image", "wait_generation", "wait_generation", "animate_image",
    ]
    ledger = store.list_usage_events(run_id=resumed.run_id)
    assert [(item["call_id"], item["tool"], item["status"], item["amount_usd"]) for item in ledger] == [
        (still_row, "generate_image", "done", 0.02),
        (motion_row, "animate_image", "done", 0.08),
    ]


@pytest.mark.asyncio
async def test_invalid_source_quote_returns_a_tool_error(monkeypatch, fresh_user_dir):
    async def unexpected(*_args, **_kwargs):
        pytest.fail("An invalid source_step must be rejected before pricing, asking, or dispatch")

    events, done = [], []

    async def emit(event):
        events.append(event)

    turn = TurnRequest(chat_id="invalid-source-quote", user_text="Make a poster loop", lang="en")
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    for method in ("_quote_steps", "_confirm_plan", "_mcp_call_tool"):
        monkeypatch.setattr(provider, method, unexpected)
    steps = [
        {"tool": "generate_image", "text": "Still", "arguments": {"prompt": "Poster"}},
        {"tool": "animate_image", "text": "Loop", "source_step": 0, "arguments": {"prompt": "Move"}},
    ]
    await provider._dispatch_tools(
        [{"id": "invalid", "function": {"name": "quote_plan", "arguments": json.dumps({"steps": steps})}}],
        session=None, turn=turn, emit=emit, handle=TurnHandle(), messages=[], done=done,
        lang="en", skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}},
        gate=_PlanGate(turn.chat_id), usage=None, llm_model="test/llm")
    [result] = [event for event in events if event.t == "tool_result"]
    assert result.id == "invalid" and result.is_error and "source_step" in result.text
    assert not done
