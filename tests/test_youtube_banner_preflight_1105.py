"""Current answer authority is shared by banner quote and browser relay."""
import json

import pytest

from ComfyArt.api import banner_compose, bot_asks, wavespeed
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState, _apply_event
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from test_youtube_banner_flow import FIXTURE, SUNBURST_EDIT, SUNBURST_T2I, _card1_block, _card2_block, _seed_chat


SKILL = banner_compose.SKILL


def _stage_args(stage, **fields):
    return {"skill": SKILL, "banner_stage": stage, "prompt": 'Bright fixture "unwanted model text"',
            "channel_name": "Loomi Studio", "ratio": "1:1", "width": 1024, "height": 1024, **fields}


def _live(monkeypatch, *blocks, history=()):
    chat = _seed_chat(*history)
    state = _TurnState(TurnHandle(), chat, "message")
    state.blocks.extend(blocks)
    monkeypatch.setitem(ACTIVE_TURNS, chat, state)
    return state


def _delivered_board():
    return [
        {"type": "tool_use", "name": "generate_image", "id": "board",
         "input": {"skill": SKILL, "banner_stage": "board"}},
        {"type": "tool_result", "name": "generate_image", "id": "board",
         "text": json.dumps({"ids": ["shape:board-holder"]})},
        {"type": "tool_result", "name": "wait_generation", "id": "wait",
         "text": json.dumps({"results": [{
             "id": "shape:board-holder", "status": "done", "placed": True, "generation_succeeded": True,
             "shapes": ["shape:direction-board"], "urls": ["/api/view?filename=board.png"],
         }]})},
    ]



@pytest.mark.parametrize("stage,mode,delivery,allowed", [
    ("base", "pending", "A", False), ("direct", "pending", "A", False),
    ("board", "pending", "A", False), (None, "pending", "A", False),
    ("base", "wrong-board", "A", False), ("base", "without-board", "A", False),
    ("direct", "A", "A", False), ("base", "B", "A", False), ("board", "A", "A", False),
    ("base", "A", "A", True), ("direct", "B", "A", True),
    ("base", "none", "B", True), ("direct", "none", "C", True),
    ("base", "none", "C", False), ("direct", "unmapped", "A", True),
    ("direct", "skipped-second", "A", True),
    ("base", "none", "skipped", True), ("base", "none", "partial", True),
    ("base", "historical", "A", True),
])
async def test_banner_quote_and_relay_use_current_card_decisions(monkeypatch, stage, mode, delivery, allowed):
    first = _card1_block(delivery=None if delivery in {"skipped", "partial"} else delivery)
    if delivery == "partial":
        first["questions"] = [q for q in first["questions"] if q["id"] != "yt_delivery"]
        first["answers"].pop("yt_delivery")
    blocks = [first]
    if delivery == "A" and mode not in {"none", "without-board"}:
        blocks.extend(_delivered_board())
    if mode == "pending":
        blocks.append(_card2_block(status="pending"))
    elif mode == "unmapped":
        blocks.append(_card2_block(other_text="Describe the composition differently"))
    elif mode == "skipped-second":
        blocks.append(_card2_block(direction=None))
    elif mode in {"A", "B", "wrong-board", "without-board"}:
        blocks.append(_card2_block(text_mode="B" if mode == "B" else "A"))
    state = _live(monkeypatch, history=blocks) if mode == "historical" else _live(monkeypatch, *blocks)
    captured = []

    async def approval(_label):
        captured.append("approval")

    async def submit(action, args, *_args, **_kwargs):
        captured.append((action, dict(args)))
        return {"ids": ["shape:generated"]}

    async def catalog():
        return FIXTURE

    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approval)
    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(wavespeed, "catalog", catalog)
    # This legacy base field was priced as a reference even though stage_args removes it.
    reference = "shape:unrelated" if mode == "wrong-board" else "shape:direction-board"
    flags = {"refs": [reference], "ref_modes": ["content"]} if mode in {"A", "B", "wrong-board", "without-board", "unmapped", "skipped-second"} else {}
    args = _stage_args(stage, base="shape:ignored-legacy-base", **flags)
    model, quoted = canvas.quote_route("generate_image", args, catalog=FIXTURE, chat_id=state.chat_id)
    token = BOT_CHAT_ID.set(state.chat_id)
    try:
        payload = await canvas.TOOLS["generate_image"]["handler"](args)
    finally:
        BOT_CHAT_ID.reset(token)
    if not allowed:
        assert model == "" and quoted["param_blocked"]["kind"] == "bannerStageRefused"
        assert payload["submitted"] is False and payload["charged"] is False and captured == []
        return
    assert model == (SUNBURST_EDIT if flags else SUNBURST_T2I)
    assert quoted["ratio"] == "16:9" and quoted["resolution"] == "2k"
    assert len(quoted.get("images") or []) == bool(flags)
    assert captured[0] == "approval"
    [(action, relay)] = captured[1:]
    assert action == "generate_image" and relay["ratio"] == "16:9" and relay["edit_resolution"] == "2k"
    assert (relay.get("edit_model") or relay.get("model")) == model
    assert relay.get("refs") == flags.get("refs")
    if stage == "base":
        assert "unwanted model text" not in relay["prompt"] and relay["prompt"].endswith(banner_compose.BASE_CLAUSE)


@pytest.mark.parametrize("board_stage", [None, "board"])
async def test_board_receipt_survives_inferred_stage_through_local_relay(monkeypatch, board_stage):
    state = _live(monkeypatch, _card1_block(delivery="A"))
    captured = []
    prices = []

    async def submit(action, args, *_args, **_kwargs):
        captured.append((action, dict(args)))
        if action == "wait_generation":
            return json.loads(_delivered_board()[-1]["text"])
        return {"ids": ["shape:board-holder" if len(captured) == 1 else "shape:base-holder"]}

    async def approval(_label):
        pass

    async def catalog():
        return FIXTURE

    async def mcp(_session, _endpoint, name, args):
        return json.dumps(await canvas.TOOLS[name]["handler"](args)), []

    async def price(model, inputs):
        prices.append((model, inputs))
        return 0.20

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approval)
    monkeypatch.setattr(wavespeed, "catalog", catalog)
    monkeypatch.setattr(wavespeed, "cached_models", lambda: FIXTURE)
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    monkeypatch.setattr(provider, "_mcp_call_tool", mcp)
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_threshold", lambda: 0.10)
    turn = TurnRequest(chat_id=state.chat_id, user_text="", lang="en", model="fixture")

    async def emit(event):
        _apply_event(state, event)

    async def dispatch(name, args, call_id):
        return await provider._emit_mcp(
            {"name": name, "args": args, "id": call_id, "skill_key": "", "cached": False},
            session=None, turn=turn, emit=emit, handle=state.handle, done=[], lang="en", skill_cache={},
            llm_model="fixture",
        )

    token = BOT_CHAT_ID.set(state.chat_id)
    try:
        initial = _stage_args(board_stage)
        if board_stage is None:
            initial.pop("banner_stage")
        await dispatch("generate_image", initial, "board")
        assert captured[0][1]["prompt"].endswith(banner_compose.BOARD_CLAUSE)
        assert "banner_stage" not in captured[0][1]
        await dispatch("wait_generation", {"ids": ["shape:board-holder"]}, "wait")
        state.blocks.append(_card2_block(text_mode="A"))

        final = _stage_args(None, refs=["shape:direction-board"], ref_modes=["content"])
        final.pop("banner_stage")
        model, payload = canvas.quote_route("generate_image", final, chat_id=state.chat_id)
        assert model == SUNBURST_EDIT, payload
        assert payload["images"] == ["ref-1"] and payload["ratio"] == "16:9"
        assert bot_asks.latest_youtube_board_receipt(state.chat_id).shape_id == "shape:direction-board"
        route = canvas.quote_route
        positions = []

        def tracked(*args, **kwargs):
            positions.append(kwargs.get("position"))
            return route(*args, **kwargs)

        monkeypatch.setattr(canvas, "quote_route", tracked)
        quote = await provider._quote_steps(
            [{"tool": "generate_image", "text": "Final banner", "arguments": final}],
            "en", chat_id=state.chat_id,
        )
        assert positions == [0]  # the price pass reuses the preflight route
        assert quote.ask and quote.image_units == 1
        [(priced_model, priced_inputs)] = prices
        assert priced_model == SUNBURST_EDIT and priced_inputs["images"] == ["ref-1"]
        assert "banner_stage" not in priced_inputs

        wrong = {**final, "refs": ["shape:unrelated"]}
        blocked_model, blocked = canvas.quote_route("generate_image", wrong, chat_id=state.chat_id)
        assert blocked_model == "" and blocked["param_blocked"]["submitted"] is False
        await dispatch("generate_image", wrong, "wrong")
        assert [action for action, _ in captured] == ["generate_image", "wait_generation"]

        await dispatch("generate_image", final, "base")
        assert [action for action, _ in captured] == ["generate_image", "wait_generation", "generate_image"]
        assert captured[-1][1]["refs"] == ["shape:direction-board"]
        assert captured[-1][1]["prompt"].endswith(banner_compose.BASE_CLAUSE)
        assert "banner_stage" not in captured[-1][1]
        generation_results = {block["id"]: json.loads(block["text"]) for block in state.blocks
                              if block.get("type") == "tool_result" and block.get("id") in {"board", "base"}}
        assert generation_results["board"]["banner_stage"] == "board"
        assert generation_results["base"]["banner_stage"] == "base"
        assert bot_asks.latest_youtube_board_receipt(state.chat_id).shape_id == "shape:direction-board"
    finally:
        BOT_CHAT_ID.reset(token)


@pytest.mark.parametrize("scenario,kind", [
    ("pending", "bannerStageRefused"), ("wrong-stage", "bannerStageRefused"),
    ("invalid", "bannerStageRefused"), ("too-long", "bannerTextShorten"),
])
async def test_local_banner_quote_refusal_prices_nothing_and_never_says_start(monkeypatch, scenario, kind):
    state = _live(monkeypatch, _card1_block(delivery="B" if scenario == "too-long" else "A"),
                  _card2_block(text_mode="A", status="answered" if scenario == "wrong-stage" else "pending"))
    args = _stage_args({"pending": "base", "wrong-stage": "direct", "invalid": "poster", "too-long": "base"}[scenario])
    if scenario == "too-long":
        args["tagline"] = "x" * (banner_compose.MAX_FIELD_CHARS + 1)

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn = TurnRequest(chat_id=state.chat_id, user_text="", lang="en", model="fixture")
    run = provider._paid_run_context(turn, window=32768, lang="en", policy=provider._run_policy())
    run.current_skill = SKILL

    async def forbidden(*args, **kwargs):
        pytest.fail("A blocked banner must neither price nor confirm nor send a paid tool")

    monkeypatch.setattr(provider, "_price_one", forbidden)
    monkeypatch.setattr(provider, "_models_for", forbidden)
    monkeypatch.setattr(provider, "_confirm_plan", forbidden)
    monkeypatch.setattr(provider, "_mcp_call_tool", forbidden)
    events = []

    async def emit(event):
        events.append(event)

    def call(name, arguments):
        return {"id": name, "function": {"name": name, "arguments": json.dumps(arguments)}}

    # Even a valid unrelated line before the refused row must not be priced.
    steps = [{"tool": "generate_image", "arguments": {"skill": "style-transfer", "prompt": "Unrelated fixture"}},
             {"tool": "generate_image", "arguments": args}]
    # No MCP ContextVar is set on this server-side Local quote entry point.
    assert not BOT_CHAT_ID.get()
    await provider._dispatch_tools(
        [call("quote_plan", {"steps": steps}), call("generate_image", args)], session=None,
        turn=turn, emit=emit, handle=state.handle, messages=[], done=[], lang="en", skill_cache={},
        loop={"run": run, "repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}},
        gate=_PlanGate(state.chat_id), usage=None, llm_model="fixture",
    )
    results = [json.loads(event.text) for event in events if event.t == "tool_result"]
    assert len(results) == 2 and all(result["kind"] == kind and result["submitted"] is False for result in results)
    if kind == "bannerTextShorten":
        assert results[0]["ask"]["questions"][0]["id"] == "yt_shorten_copy"
    assert run.paid == {} and run.confirmed_image_quote is None


async def test_banner_preflight_quotes_frozen_loose_image_on_each_call(monkeypatch):
    from ComfyArt.api import chat_store

    state = _live(monkeypatch, _card1_block(delivery="B"))
    frozen = "/api/view?filename=frozen.png&type=input"
    live = "/api/view?filename=live.png&type=input"
    chat_store.create_message(
        chat_id=state.chat_id, role="user", status="done",
        blocks=[{"type": "image", "shape": "loose:0", "url": live}],
    )
    args = _stage_args("base", refs=["loose:0"], ref_modes=["content"])
    steps = [{"tool": "generate_image", "arguments": args}]
    original = json.loads(json.dumps(steps))
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    routes = []
    prices = []
    quote_route = canvas.quote_route

    def track_route(tool, arguments, *positional, **kwargs):
        routes.append((tool, list(arguments["refs"]), kwargs.get("position"), kwargs.get("chat_id")))
        return quote_route(tool, arguments, *positional, **kwargs)

    async def price(model, inputs):
        prices.append((model, inputs["images"]))
        return 0.20

    monkeypatch.setattr(canvas, "quote_route", track_route)
    monkeypatch.setattr(wavespeed, "cached_models", lambda: FIXTURE)
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_threshold", lambda: 0.10)

    for call_count in (1, 2):
        quote = await provider._quote_steps(
            steps, "en", chat_id=state.chat_id, input_source=("loose:0", frozen),
        )
        assert routes == [("generate_image", [frozen], 0, state.chat_id)] * call_count
        assert prices == [(SUNBURST_EDIT, ["ref-1"])] * call_count
        assert quote.ask and quote.image_units == 1 and quote.total == 0.20
        assert steps == original
