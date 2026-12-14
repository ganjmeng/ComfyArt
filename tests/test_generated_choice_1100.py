"""Real authenticated Ask route and SQLite for the run-owned source selection."""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import aiohttp
import pytest
from conftest import write_settings
from test_agent_budget_391 import Clock
from test_skill_tool_463 import pytestmark as requires_node

from ComfyArt.api import bot_asks, chat_store
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState
from ComfyArt.api.mcp_commands import ApprovedImageReceipt, ImagePlacement, take_image_admission
from ComfyArt.api.mcp_tools.canvas import approved_image_refusal
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot import generated_choice
from ComfyArt.bot.agent_loop import hard_quantity_refusal
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate, _choice_known_zero, _choice_source_refusal
from ComfyArt.bot.plan_quote import Line, Quote, canon_key, normalize_steps
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from ComfyArt.bot.run_budget import resolve_policy


async def _run(client, monkeypatch, project="local"):
    write_settings(**{"enable-bot": True})
    response = await client.post("/comfyart/bot/chats", json={"provider": "local-llm", "project": project})
    assert response.status == 200
    chat_id = (await response.json())["chat"]["id"]
    message = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[])
    turn = TurnRequest(chat_id, "", lang="en", project_id=project)
    handle = TurnHandle()
    state = _TurnState(handle, chat_id, message["id"])
    monkeypatch.setitem(ACTIVE_TURNS, chat_id, state)
    policy = resolve_policy(env={})
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/test")
    run = provider._paid_run_context(turn, window=32000, lang="en", policy=policy)
    clock = Clock()
    run.store = SqliteRunStore(clock=clock)
    run.chat_id = chat_id
    run.store.create_run(run_id=run.run_id, chat_id=chat_id, message_id=message["id"],
                         mode=run.mode, goal="", state=run.state(), project_id=project)
    assert run.store.acquire_lease(run.run_id, run.lease_owner, 60)
    return run, turn, handle, clock


def _rows(*ids):
    return [{"row_id": key, "label": f"Direction {key}"} for key in ids]


def _placement(key):
    return {"holder_id": f"shape:holder-{key}", "task_id": f"ws:verified-{key}",
            "shape_id": f"shape:placed-{key}", "asset_id": f"asset:{key}",
            "src": f"/api/view?filename={key}.png&type=output&subfolder=fixture", "digest": key.lower() * 64}


async def _offer(run, turn, handle, **kwargs):
    waiter = asyncio.create_task(generated_choice.ask(run, turn, handle, **kwargs))
    for _ in range(40):
        pending = [ask for ask in bot_asks.list_pending_for_chat(turn.chat_id)
                   if getattr(ask.generated_choice_owner, "handle", None) is handle]
        if pending:
            [ask] = pending
            return waiter, ask, f"/comfyart/bot/chats/{turn.chat_id}/asks/{ask.id}/answer"
        if waiter.done():
            pytest.fail(f"choice not offered: {waiter.result()}")
        await asyncio.sleep(0)
    pytest.fail("choice not offered")


async def test_prepared_choice_commits_exact_live_answer_before_resolving_it(bot_client, monkeypatch):
    run, turn, handle, _ = await _run(bot_client, monkeypatch)
    assert not generated_choice.configure(run, "approved-boards", _rows("a", "b"), producer_stage=True)
    assert generated_choice.configure(run, "approved-boards", _rows("a", "b"), user_refs=["shape:user-logo"],
                                      producer_stage=2)
    before_start = run.store.get_run(run.run_id)["state"]
    assert before_start["generated_choice"] is None and before_start["confirmed_image_quote"] is None
    run.confirmed_image_quote = ("approved-boards", 2)
    run.confirmed_image_rows = [{"choice_role": "producer", "choice_row_id": key} for key in ("a", "b")]
    run.checkpoint()
    after_start = run.store.get_run(run.run_id)["state"]
    assert after_start["generated_choice"]["batch_id"] == after_start["confirmed_image_quote"][0]
    assert [row["row_id"] for row in after_start["generated_choice"]["rows"]] == [
        row["choice_row_id"] for row in after_start["confirmed_image_rows"]]
    assert generated_choice.record_placement(run, "approved-boards", "a", **_placement("A"))
    assert await generated_choice.ask(run, turn, handle) == {"status": "unavailable"}
    assert not generated_choice.record_placement(run, "approved-boards", "b", **_placement("A"))
    assert generated_choice.record_placement(run, "approved-boards", "b", **_placement("B"))
    waiter, ask, route = await _offer(run, turn, handle)
    saved = run.store.get_run(run.run_id)
    assert saved["status"] == "awaiting_confirm"
    assert saved["state"]["generated_choice"]["ask_id"] == ask.id
    assert [(opt["id"], opt["image_url"]) for opt in ask.spec["options"]] == [
        (letter, _placement(letter)["src"]) for letter in ("A", "B")]
    await_response = await bot_client.post(route, json={"selected": ["B"]}, headers={"comfy-user": "alice"})
    assert await_response.status == 404
    inconsistent = await bot_client.post(route, json={"selected": ["B"], "answers": {"_": {"selected": ["A"]}}})
    assert inconsistent.status == 422 and generated_choice.selected_source(run) is None
    observed = []
    ask.future.add_done_callback(lambda _future: observed.append(run.store.get_run(run.run_id)["state"]["generated_choice"]))
    ok = await bot_client.post(route, json={"selected": ["B"], "answers": {"_": {"selected": ["B"]}}})
    assert ok.status == 202
    assert await waiter == {"status": "answered", "selected": ["B"],
                           "source": {key: _placement("B")[key] for key in ("shape_id", "asset_id", "src")}}
    assert [choice["selected"] for choice in observed] == ["B"]
    board = _placement("B")["shape_id"]
    alternate = _placement("A")["shape_id"]
    assert not _choice_source_refusal(run, {"refs": [board, "shape:user-logo"], "ref_modes": ["content", "style"]}, "en")
    assert _choice_source_refusal(run, {"refs": [board, alternate], "ref_modes": ["content", "style"]}, "en")
    assert _choice_source_refusal(run, {"refs": [board], "ref_modes": ["style"]}, "en")
    replay = await bot_client.post(route, json={"selected": ["A"]})
    assert replay.status == 409
    assert generated_choice.selected_source(run) == _placement("B")

    saved = run.store.get_run(run.run_id)
    run.store.release_lease(run.run_id, run.lease_owner)
    resumed = replace(run, lease_owner="continue-owner", generated_choice=None)
    assert run.store.acquire_lease(run.run_id, resumed.lease_owner, 60)
    resumed.load_persisted_counters(saved["state"])
    assert resumed.owns_lease() and not run.owns_lease()
    assert generated_choice.selected_source(resumed) == _placement("B")
    assert resumed.generated_choice["user_refs"] == ["shape:user-logo"]
    assert resumed.generated_choice["producer_stage"] == 2
    assert not generated_choice.configure(resumed, "consumer-start", _rows("a", "b"))


@requires_node
@pytest.mark.parametrize("candidates,board,zipped", [
    ("A", False, False), ("AB", False, True), ("A", True, False), ("A", True, True),
])
async def test_imported_skill_declares_choice_and_waits_for_an_answer(bot_client, monkeypatch, candidates, board, zipped):
    panels = ["Top sky", "Middle sea", "Bottom ice"] if board else None
    from test_mcp import _open
    from test_single_image_source import _call, _dispatch, _start_quote, _step

    from test_skill_tool_463 import report
    from ComfyArt.api.bot_send import compose_provider_text
    from ComfyArt.bot.local_llm import _resolve_active_skill

    run, turn, handle, _ = await _run(bot_client, monkeypatch, project="paper-and-shadow-project")
    md, archive = report("reference")["referencePackages"]
    assert md["custom"] and archive["custom"] and md["id"] != archive["id"]
    assert md["instructions"] == archive["instructions"] and "folded paper" in md["instructions"]
    skill = archive if zipped else md
    turn = replace(turn, user_text=compose_provider_text("Explore paper folds", skill_id=skill["id"], review=True))
    run.current_skill = _resolve_active_skill(None, [{"role": "user", "content": turn.user_text}])
    assert run.current_skill == skill["id"]
    await _open(bot_client, turn.project_id, "paper-and-shadow-page")
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")

    async def price(steps, lang, *, active_skill, force_confirm):
        if panels and steps[0]["arguments"]["stage"] == 2:
            assert "panel B (Middle sky)" in steps[0]["arguments"]["prompt"]
        assert active_skill == run.current_skill and force_confirm
        lines = [Line(step["text"], "", 0.03, False, False,
                      canon_key(step["tool"], step["arguments"], step["model"], plan=True),
                      raw_key=step["_raw_key"], routed_model="fixture/approved")
                 for step in normalize_steps(steps)]
        return Quote(lines, 0.03 * len(lines), len(lines), True, lang, "Approve", "Total", "", [line.key for line in lines],
                     "cancelled", units=len(lines))

    monkeypatch.setattr(provider, "_quote_steps", price)
    steps = [_step(f"Direction {letter}", skill=run.current_skill, stage=1) for letter in candidates]
    declaration = {"steps": steps, "reference_mode": "choose"}
    if panels:
        declaration["board_panels"] = panels
    proposal = _call("quote_plan", declaration)
    gate = _PlanGate(turn.chat_id)
    batch = await _start_quote(bot_client, run, _dispatch(provider, run, turn, handle, gate, proposal), first=True)
    saved = run.store.get_run(run.run_id)["state"]
    assert saved["input_image_source"] is None
    choice = saved["generated_choice"]
    assert choice["batch_id"] == batch and choice["producer_stage"] == 1
    assert choice.get("mode", "choose") == "choose"
    assert len(choice["rows"]) == len(candidates)
    for row, letter in zip(choice["rows"], candidates):
        assert generated_choice.record_placement(run, batch, row["row_id"], **_placement(letter))
    assert generated_choice.selected_source(run) is None
    observed = ["Top ice", "Middle sky", "Bottom sea"]
    options = [{"id": key, "label": label, "image_url": "untrusted"} for key, label in zip("ABC", observed)]
    waiter, ask, route = await _offer(run, turn, handle, options=options, previews={"single:1024:shape:placed-A"})
    expected_options = list(candidates) if len(candidates) > 1 else ["A", "revise"]
    if panels:
        expected_options = ["A", "B", "C"]
        assert [o["label"] for o in ask.spec["options"]] == observed
        assert {o["image_url"] for o in ask.spec["options"]} == {_placement("A")["src"]}
    assert [option["id"] for option in ask.spec["options"]] == expected_options
    selected = "B" if panels else candidates[-1]
    assert (await bot_client.post(route, json={"selected": [selected]})).status == 202
    result = await waiter
    assert result["selected"] == [selected]
    if panels:
        assert result["panel"] == observed[1]
        run.generated_choice = generated_choice.restore(run.store.get_run(run.run_id)["state"]["generated_choice"])
        assert run.generated_choice["board_panels"] == panels
        assert run.generated_choice["observed_panels"] == observed
    source = generated_choice.selected_source(run)
    assert source == _placement(candidates[-1])

    async def verify(_run, _turn, _handle):
        return ImagePlacement(source["shape_id"], source["asset_id"], source["src"], source["digest"])

    monkeypatch.setattr(provider, "_verify_chosen_image", verify)
    consumer = _step("Finish the selected direction", skill=run.current_skill, stage=2,
                     refs=[source["shape_id"]], ref_modes=["content"])
    proposal = _call("quote_plan", {"steps": [consumer]}, "consumer-quote")
    approved = await _start_quote(bot_client, run, _dispatch(provider, run, turn, handle, gate, proposal))
    assert run.confirmed_image_quote == (approved, 1)
    assert run.confirmed_image_rows[-1]["choice_role"] == "consumer"
    assert generated_choice.selected_source(run) == source

    if panels:
        sent = []

        async def capture(_session, _endpoint, _name, args):
            sent.append(args)
            return json.dumps(approved_image_refusal("approved_price_changed")), []

        run.pricer = None
        monkeypatch.setattr(provider, "_mcp_call_tool", capture)
        await _dispatch(provider, run, turn, handle, gate, _call("generate_image", consumer["arguments"], "final"))
        assert len(sent) == 1 and sent[0]["refs"] == [source["shape_id"]]
        assert sent[0]["prompt"].count("panel B (Middle sky)") == 1


@pytest.mark.parametrize("refusal", ["approved_price_changed", "approved_model_changed", "disconnect"])
async def test_only_known_zero_direction_gets_a_new_start(bot_client, monkeypatch, refusal):
    run, turn, handle, _ = await _run(bot_client, monkeypatch, project="creator-requote")
    run.current_skill = "creator-identity"
    run.hard_quantity_limit = 2
    turn_state = ACTIVE_TURNS[turn.chat_id]
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")
    priced, starts, accepted = [], [], []
    live_model = "fixture/original"
    b_attempted = False

    async def price_call(_name, _args):
        return 0.03

    async def quote_steps(steps, lang, *, active_skill, force_confirm):
        assert active_skill == "creator-identity" and force_confirm
        steps = normalize_steps(steps)
        priced.append([step["text"] for step in steps])
        lines = [Line(step["text"], "", 0.03, False, False,
                      canon_key(step["tool"], step["arguments"], step["model"], plan=True),
                      raw_key=step["_raw_key"], routed_model=live_model) for step in steps]
        return Quote(lines, 0.03 * len(lines), len(lines), True, lang, "Approve", "Total", "", [line.key for line in lines],
                     "cancelled", units=len(lines))

    async def confirm(spec, _turn, _handle, **_kw):
        starts.append(f"start-{len(starts) + 1}")
        spec["confirmation_id"] = starts[-1]
        return "start"

    async def mcp(_session, _endpoint, name, args):
        nonlocal b_attempted
        assert name == "generate_image"
        admission = take_image_admission(turn.chat_id, turn.project_id, args["_approved_image"])
        assert admission is not None and admission.model == live_model
        board = args["prompt"][-1]
        if board == "B" and not b_attempted:
            b_attempted = True
            if refusal == "disconnect":
                raise aiohttp.ServerDisconnectedError()
            return json.dumps(approved_image_refusal(refusal)), []
        accepted.append(board)
        holder, task = f"shape:holder-{board}", f"ws:task-{board}"
        turn_state.approved_image_receipts[(turn.project_id, holder)] = ApprovedImageReceipt("page", task)
        return json.dumps({"ids": [holder], "submitted": True}), []

    async def emit(_event):
        pass

    run.pricer = price_call
    monkeypatch.setattr(provider, "_quote_steps", quote_steps)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", mcp)
    gate = _PlanGate(turn.chat_id)

    def direction(board):
        return {"skill": "creator-identity", "stage": 1, "prompt": f"Board {board}", "count": 1}

    def step(board, **extra):
        return {"tool": "generate_image", "text": f"Direction {board}", "arguments": direction(board), **extra}

    def call(name, args, identifier):
        return {"id": identifier, "function": {"name": name, "arguments": json.dumps(args)}}

    async def dispatch(*calls):
        messages = []
        await provider._dispatch_tools(
            calls, session=None, turn=turn, emit=emit, handle=handle, messages=messages, done=[], lang="en",
            skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
            gate=gate, usage=None, llm_model="fixture",
        )
        return messages

    await dispatch(call("quote_plan", {"steps": [step("A"), step("X", fallback=True), step("B")]}, "quote-original"))
    expected_choices = [("A", "Direction A"), ("B", "Direction B")]
    assert [(row["option_id"], row["label"]) for row in run.generated_choice["rows"]] == expected_choices
    await dispatch(call("generate_image", direction("A"), "a-original"), call("generate_image", direction("B"), "b-original"))
    assert accepted == ["A"] and starts == ["start-1"]
    assert run.confirmed_image_rows[0]["choice_task"] == "ws:task-A"
    assert run.confirmed_image_rows[0]["choice_holder"] == "shape:holder-A"
    assert len([row for row in run.paid.values() if row["status"] == "done"]) == 1
    assert generated_choice.record_placement(run, "start-1", "1", **(_placement("A") | {"task_id": "ws:task-A"}))

    if refusal == "disconnect":
        assert hard_quantity_refusal(run)
        assert any(row["status"] == "unknown" for row in run.paid.values())
        await dispatch(call("quote_plan", {"steps": [step("B")]}, "quote-unknown"))
        assert priced == [["Direction A", "Direction B"]] and starts == ["start-1"] and accepted == ["A"]
        return

    assert not hard_quantity_refusal(run) and hard_quantity_refusal(run, 2)
    assert run.confirmed_image_rows[1]["remaining"] == 0
    assert run.confirmed_image_rows[1]["choice_status"] == "requote"
    assert run.count_table_sent["start-1"] == 1
    assert "pending" not in run.quote_submit_charge["start-1"]["frames"].values()
    saved = run.store.get_run(run.run_id)["state"]
    assert saved["confirmed_image_rows"][1]["choice_status"] == "requote"
    assert saved["count_table_sent"]["start-1"] == 1

    await dispatch(call("quote_plan", {"steps": [step("A"), step("B")]}, "quote-too-wide"))
    assert priced == [["Direction A", "Direction B"]] and starts == ["start-1"]
    live_model = "fixture/revalidated"
    await dispatch(call("quote_plan", {"steps": [step("B")]}, "quote-retry"))
    assert priced == [["Direction A", "Direction B"], ["Direction B"]] and starts == ["start-1", "start-2"]
    assert run.generated_choice["batch_id"] == "start-1"
    assert [(row["option_id"], row["label"]) for row in run.generated_choice["rows"]] == expected_choices
    assert run.generated_choice["rows"][0]["placement"]["shape_id"] == "shape:placed-A"
    assert run.confirmed_image_rows[0]["choice_task"] == "ws:task-A"
    assert run.confirmed_image_rows[0]["choice_holder"] == "shape:holder-A"
    assert run.confirmed_image_rows[1]["choice_row_id"] == "2"
    await dispatch(call("generate_image", direction("A"), "a-again"), call("generate_image", direction("B"), "b-retry"))
    await dispatch(call("generate_image", direction("B"), "b-again"))
    assert accepted == ["A", "B"] and starts == ["start-1", "start-2"]
    assert run.count_table_sent == {"start-1": 1, "start-2": 1}
    assert hard_quantity_refusal(run)


async def test_selected_consumer_requote_keeps_the_exact_source(bot_client, monkeypatch):
    run, turn, handle, _ = await _run(bot_client, monkeypatch)
    assert generated_choice.configure(run, "initial", _rows("a", "b"))
    for row in ("a", "b"):
        assert generated_choice.record_placement(run, "initial", row, **_placement(row.upper()))
    waiter, _, route = await _offer(run, turn, handle)
    assert (await bot_client.post(route, json={"selected": ["B"]})).status == 202
    await waiter
    source = generated_choice.selected_source(run)
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")

    async def verify(_run, _turn, _handle):
        return ImagePlacement(source["shape_id"], source["asset_id"], source["src"], source["digest"])

    async def refuse(_session, _endpoint, _name, args):
        admission = take_image_admission(turn.chat_id, turn.project_id, args["_approved_image"])
        assert admission.placement.shape_id == source["shape_id"]
        assert admission.model == "fixture/fresh-edit" and admission.max_usd == 0.02
        return json.dumps(approved_image_refusal("approved_price_changed")), []

    async def emit(_event):
        pass

    monkeypatch.setattr(provider, "_verify_chosen_image", verify)
    monkeypatch.setattr(provider, "_mcp_call_tool", refuse)
    run.pricer = None
    args = {"stage": 2, "prompt": "Continue with direction B", "refs": [source["shape_id"]]}
    key = canon_key("generate_image", args, plan=True)
    run.confirmed_image_quote = ("stage-two-start", 1)
    run.confirmed_image_rows = [{"key": key, "remaining": 1, "choice_role": "consumer", "choice_row_id": "1",
                                 "unit_price": 0.03, "routed_model": "fixture/edit"}]
    async def quote_steps(steps, lang, **_options):
        [step] = normalize_steps(steps)
        line = Line(step["text"], "", 0.02, False, False, key, routed_model="fixture/fresh-edit")
        return Quote([line], 0.02, 1, True, lang, "Approve", "Total", "", [key], "cancelled", units=1)

    async def confirm(spec, _turn, _handle, **_kw):
        spec["confirmation_id"] = "fresh-stage-two-start"
        return "start"

    monkeypatch.setattr(provider, "_quote_steps", quote_steps)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    await provider._dispatch_tools(
        [{"id": "requote", "function": {"name": "quote_plan", "arguments": json.dumps({"steps": [
            {"tool": "generate_image", "text": "Direction B", "arguments": args},
        ]})}}],
        session=None, turn=turn, emit=emit, handle=handle, messages=[], done=[], lang="en",
        skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=_PlanGate(turn.chat_id), usage=None, llm_model="fixture",
    )
    assert run.confirmed_image_quote == ("fresh-stage-two-start", 1)
    [new_row] = run.confirmed_image_rows
    assert new_row["unit_price"] == 0.02
    item = {"name": "generate_image", "id": "second", "args": args, "skill_key": "", "cached": False,
            "choice_role": "consumer"}
    await provider._emit_mcp(item, session=None, turn=turn, emit=emit, handle=handle, done=[], lang="en",
                             skill_cache={}, llm_model="fixture", run=run)
    assert run.confirmed_image_rows[0]["choice_status"] == "requote"
    step = {"tool": "generate_image", "arguments": args}
    assert await provider._check_choice_quote(run, turn, handle, "en", 1, [step]) == ("consumer", "")
    changed = {**step, "arguments": {**args, "refs": ["shape:placed-A"]}}
    assert (await provider._check_choice_quote(run, turn, handle, "en", 1, [changed]))[1]
    assert generated_choice.selected_source(run) == source
    assert not _choice_known_zero(approved_image_refusal("approved_price_changed") | {"task_id": "ws:accepted"})


@pytest.mark.parametrize("changed", ["lease", "step", "turn", "project", "ask_deadline", "restored"])
async def test_stale_choice_answer_never_grants_a_source(bot_client, monkeypatch, changed):
    run, turn, handle, clock = await _run(bot_client, monkeypatch)
    assert generated_choice.configure(run, "approved-boards", _rows("a"))
    assert generated_choice.record_placement(run, "approved-boards", "a", **_placement("A"))
    waiter, ask, route = await _offer(run, turn, handle)
    if changed == "lease":
        clock.t = run.store.get_run(run.run_id)["lease_expires_at"]
    elif changed == "step":
        assert run.store.save_checkpoint(run.run_id, run.lease_owner, status="awaiting_confirm",
                                         status_detail="generated_choice", step=1, state=run.state())
    elif changed == "turn":
        monkeypatch.setitem(ACTIVE_TURNS, turn.chat_id, _TurnState(TurnHandle(), turn.chat_id, ask.message_id))
    elif changed == "project":
        chat_store.update_chat(turn.chat_id, project="switched-project")
    elif changed == "ask_deadline":
        ask.spec["expires_at"] = 0
    else:
        monkeypatch.setitem(bot_asks.PENDING, ask.id, bot_asks.PendingAsk.from_record(ask.to_record()))
    response = await bot_client.post(route, json={"selected": ["A"]})
    assert response.status == 409
    assert generated_choice.selected_source(run) is None
    assert run.store.get_run(run.run_id)["state"]["generated_choice"]["status"] == "offered"
    if not ask.future_done():
        ask.future.set_result({"status": "cancelled"})
    await waiter


async def test_one_source_revise_keeps_no_authority_and_requires_a_fresh_batch(bot_client, monkeypatch):
    run, turn, handle, _ = await _run(bot_client, monkeypatch)
    assert generated_choice.configure(run, "first", _rows("a"))
    assert generated_choice.record_placement(run, "first", "a", **_placement("A"))
    waiter, _ask, route = await _offer(run, turn, handle)
    response = await bot_client.post(route, json={"selected": ["revise"]})
    assert response.status == 202
    assert await waiter == {"status": "revise", "selected": []}
    assert run.store.get_run(run.run_id)["state"]["generated_choice"]["status"] == "revise"
    assert generated_choice.selected_source(run) is None
    assert not generated_choice.configure(run, "first", _rows("a"))
    assert generated_choice.configure(run, "second", _rows("a"))
    assert not generated_choice.record_placement(run, "first", "a", **_placement("A"))


async def test_resumed_offer_invalidates_previous_message_while_preserving_candidates(bot_client, monkeypatch):
    run, turn, handle, clock = await _run(bot_client, monkeypatch)
    assert generated_choice.configure(run, "preserved-boards", _rows("a", "b"))
    for key in ("a", "b"):
        assert generated_choice.record_placement(run, "preserved-boards", key, **_placement(key.upper()))
    old_waiter, old_ask, old_route = await _offer(run, turn, handle)
    saved = run.store.get_run(run.run_id)
    clock.t = saved["lease_expires_at"]
    assert run.store.acquire_lease(run.run_id, "continue-owner", 60)
    resumed = replace(run, lease_owner="continue-owner", generated_choice=None)
    resumed.load_persisted_counters(saved["state"])
    new_handle = TurnHandle()
    message = chat_store.create_message(chat_id=turn.chat_id, role="assistant", blocks=[])
    monkeypatch.setitem(ACTIVE_TURNS, turn.chat_id, _TurnState(new_handle, turn.chat_id, message["id"]))
    prior = await bot_client.post(old_route, json={"selected": ["A"]})
    assert prior.status == 409
    new_waiter, new_ask, new_route = await _offer(resumed, turn, new_handle)
    assert new_ask.id != old_ask.id and new_ask.message_id != old_ask.message_id
    assert new_ask.spec["options"] == old_ask.spec["options"]
    assert await old_waiter == {"status": "cancelled"}
    assert (await bot_client.post(old_route, json={"selected": ["A"]})).status == 409
    assert (await bot_client.post(new_route, json={"selected": ["B"]})).status == 202
    assert (await new_waiter)["selected"] == ["B"]
    assert generated_choice.selected_source(resumed) == _placement("B")


def test_restore_selected_source_requires_distinct_placement_proofs():
    from types import SimpleNamespace

    run = SimpleNamespace(generated_choice=None, owns_lease=lambda: True, checkpoint=lambda **kw: None)
    rows = [{"row_id": key, "label": key} for key in "AB"]
    assert generated_choice.configure(run, "batch", rows, user_refs=["shape:portrait"])
    for key in "AB":
        assert generated_choice.record_placement(
            run, "batch", key, holder_id="shape:holder" + key, task_id="task" + key,
            shape_id="shape:" + key, asset_id="asset:" + key, src=key + ".png")
    run.generated_choice.update(status="selected", selected="B", expires_at=20, answered_at=19,
                                ask_id="ask", message_id="msg")
    payload = json.dumps(run.generated_choice)
    run.generated_choice = generated_choice.restore(json.loads(payload))
    assert generated_choice.selected_source(run)["shape_id"] == "shape:B"
    assert not _choice_source_refusal(run, {"refs": ["shape:B", "shape:portrait"]}, "en")
    assert _choice_source_refusal(run, {"refs": ["shape:A", "shape:portrait"]}, "en")
    for field in ("holder_id", "task_id", "shape_id", "asset_id", "src"):
        copy = json.loads(payload)
        a, b = copy["rows"]
        b["placement"][field] = a["placement"][field]
        assert generated_choice.restore(copy) is None


@pytest.mark.parametrize("single", [False, True])
def test_one_row_mode_is_preserved(single):
    from types import SimpleNamespace
    from ComfyArt.bot.agent_loop import RunContext

    run = SimpleNamespace(generated_choice=None, owns_lease=lambda: True, checkpoint=lambda **kw: None,
                          confirmed_image_rows=[])
    rows = _rows("A")
    assert generated_choice.configure(run, "batch", rows, single=single)
    assert not generated_choice.configure(run, "batch", rows, single=not single)
    if single:
        assert not generated_choice.record_placement(run, "batch", "A", **{**_placement("A"), "digest": ""})
    assert generated_choice.record_placement(run, "batch", "A", **_placement("A"))
    saved = json.loads(json.dumps(run.generated_choice))
    assert RunContext._restore_sources(run, saved, None)
    args = {"refs": ["shape:placed-A"], "ref_modes": ["content"]}
    assert bool(generated_choice.selected_source(run)) == single
    assert bool(_choice_source_refusal(run, args, "en")) != single
    assert not RunContext._restore_sources(run, dict(saved, mode="unknown"), None)
    assert not RunContext._restore_sources(run, saved, {"ref_id": "loose:0"})
    assert run.generated_choice is run.input_image_source is None
    run.confirmed_image_rows = [{"choice_role": "consumer"}]
    assert not RunContext._restore_sources(run, None, None)
    assert RunContext._restore_sources(run, saved, None) == single
    ambiguous = dict(user="a", project="p", chat="c", producer_stage=1, ambiguous=True)
    run.project_id, run.chat_id = "p", "c"
    assert not RunContext._restore_sources(run, None, ambiguous)
    run.confirmed_image_rows = []
    assert RunContext._restore_sources(run, None, ambiguous)
    assert generated_choice.selected_source(run) is None
    assert _choice_source_refusal(run, args, "en")


def test_reference_proposals_cannot_rebind_or_mix_source_steps():
    from types import SimpleNamespace
    from ComfyArt.bot.local_llm import _reference_proposal_valid, _QUOTE_PLAN_TOOL

    modes = _QUOTE_PLAN_TOOL["function"]["parameters"]["properties"]["reference_mode"]
    assert set(modes["enum"]) == {"choose", "single"}
    run = SimpleNamespace(store=object(), input_image_source=None)
    step = {"tool": "generate_image", "arguments": {"stage": 1, "count": 1}}

    def valid(mode, steps, *, choice=None, source=None, attachments=()):
        return _reference_proposal_valid(mode, steps, run, "unlisted", "project",
                                         choice_stage=choice, source_stage=source, attachments=attachments)

    assert valid("choose", [step])
    assert valid("single", [step])
    assert not valid("single", [step], choice=1)
    assert not valid("choose", [step], choice=1, source=1)
    assert not valid("single", [step], attachments=[{"id": "loose:0"}])
    assert not valid("single", [step, step])
    assert not valid("auto", [step])
    for args in ({}, {"stage": True}, {"stage": 2}, {"stage": 1, "count": 2}):
        assert not valid("choose", [step, dict(step, arguments=args)])
    run.input_image_source = {"ref_id": "shape:existing"}
    assert not valid("choose", [step])


def test_board_panel_keeps_one_proof_and_the_chosen_direction_on_restore():
    from types import SimpleNamespace
    from ComfyArt.bot.local_llm import _bind_selected_panel

    run = SimpleNamespace(generated_choice=None, owns_lease=lambda: True, checkpoint=lambda **kw: None)
    panels = ["Top sky", "Middle sea", "Bottom ice"]
    for bad in (["A"], ["A", "a"], ["A", " "], "AB", ["A", 2]):
        assert not generated_choice.configure(run, "batch", _rows("A"), board_panels=bad)
    assert not generated_choice.configure(run, "batch", _rows("A", "B"), board_panels=panels)
    assert not generated_choice.configure(run, "batch", _rows("A"), board_panels=panels, single=True)
    assert generated_choice.configure(run, "batch", _rows("A"), board_panels=panels)
    assert generated_choice.record_placement(run, "batch", "A", **_placement("A"))
    assert generated_choice.selected_source(run) is None
    saved = dict(run.generated_choice, status="selected", ask_id="ask", message_id="msg",
                 expires_at=100, answered_at=99, selected="B")
    assert generated_choice.restore(dict(saved, selected="D")) is None
    assert generated_choice.restore(dict(saved, board_panels=["Top", "Top"])) is None
    run.generated_choice = generated_choice.restore(json.loads(json.dumps(saved)))
    assert generated_choice.selected_source(run) == _placement("A")
    args = _bind_selected_panel(run, {"prompt": "Poster", "refs": ["shape:placed-A"]})
    assert "panel B (Middle sea)" in args["prompt"]
    assert _bind_selected_panel(run, args) == args


def test_panel_corrections_require_the_board_and_freeze_at_offer():
    record = {"status": "collecting", "board_panels": ["Left ice", "Right sea"],
              "rows": [{"placement": _placement("A")}]}
    options = [{"id": "A", "label": "Left sea"}, {"id": "B", "label": "Right ice"}]
    offer = generated_choice._panel_offer
    assert offer(record, options, {"page", "single:1024:shape:placed-B"}) is record
    view = {"single:1024:shape:placed-A"}
    for invalid in (None, options[:1], options[::-1], [options[0], dict(options[1], label="Left sea")]):
        assert offer(record, invalid, view) is None
    corrected = offer(record, options, view)
    assert corrected["observed_panels"] == ["Left sea", "Right ice"]
    assert "observed_panels" not in record
    saved = dict(corrected, status="offered")
    assert offer(saved, options[::-1], view) is saved


async def test_same_batch_repaint_cannot_authorize_panel_descriptions(monkeypatch):
    from test_single_image_source import _call

    provider = LocalLlmProvider(base_url=lambda: "")
    turn = TurnRequest("board", "Choose a direction", project_id="design")
    run = provider._paid_run_context(turn, window=32000, lang="en", policy=resolve_policy(env={}))
    run.chat_id = turn.chat_id
    run.generated_choice = {"status": "collecting", "producer_stage": 1, "board_panels": ["Top", "Bottom"]}
    views = []

    async def ask(*args, **kwargs):
        views.append(kwargs["previews"])
        return {"status": "pending"}

    async def mcp(session, endpoint, name, args):
        import base64
        import io
        from PIL import Image

        if name != "view_canvas":
            return "{}", []
        png = io.BytesIO()
        Image.new("RGB", size).save(png, "PNG")
        return "{}", ["data:image/png;base64," + base64.b64encode(png.getvalue()).decode()]

    async def emit(event):
        pass

    monkeypatch.setattr(generated_choice, "ask", ask)
    monkeypatch.setattr(provider, "_mcp_call_tool", mcp)
    loop = dict(run=run, repeat=0, last_key="", cache_hits=0, gens={})
    messages = []
    for size, batch in [
        ((1, 1), ["view_canvas"]), ((1, 1), ["ask_user"]),
        ((128, 96), ["update_shapes", "view_canvas", "ask_user"]), ((128, 96), ["ask_user"]),
        ((512, 1), ["update_shapes", "view_canvas"]), ((512, 1), ["ask_user"]),
    ]:
        calls = [_call(name, {"ids": ["shape:board"]}, f"{len(messages)}-{name}") for name in batch]
        await provider._dispatch_tools(calls, session=None, turn=turn, emit=emit, handle=TurnHandle(),
                                       messages=messages, done=[], lang="en", skill_cache={}, llm_model="fixture",
                                       usage=None, loop=loop, gate=_PlanGate())
    assert views == [set(), set(), {"single:1024:shape:board"}, set()], messages
