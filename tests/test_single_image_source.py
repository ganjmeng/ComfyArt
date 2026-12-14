"""Shared quote admission for an agent plan with one verified image source."""
from __future__ import annotations

import asyncio
import json

import pytest
from conftest import write_settings
from test_agent_budget_391 import Clock
from test_continue_quantity_1100 import _pending_ask
from ComfyArt.api import chat_store
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from ComfyArt.bot.run_budget import resolve_policy
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate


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


def _call(name, args, task="tool"):
    return {"id": task, "function": {"name": name, "arguments": json.dumps(args)}}


def _step(prompt, *, stage=None, **args):
    return {"tool": "generate_image", "text": prompt, "arguments": {
        "skill": "product-website", "prompt": prompt, "count": 1,
        **({"stage": stage} if stage is not None else {}), **args,
    }}


async def _dispatch(provider, run, turn, handle, gate, *calls):
    async def emit(_event):
        pass

    messages = []
    await provider._dispatch_tools(calls, session=None, turn=turn, emit=emit, handle=handle, messages=messages,
                                   done=[], lang="en", skill_cache={}, llm_model="fixture", usage=None,
                                   loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
                                   gate=gate)
    return messages


async def _start_quote(client, run, proposal, *, first=False):
    waiter = asyncio.create_task(proposal)
    try:
        ask = await _pending_ask(run.chat_id)
        if first:
            saved = run.store.get_run(run.run_id)["state"]
            assert saved["generated_choice"] is None and saved["confirmed_image_quote"] is None
        response = await client.post(f"/comfyart/bot/chats/{run.chat_id}/asks/{ask.id}/answer",
                                     json={"selected": ["start"]})
        assert response.status == 202, await response.text()
        await asyncio.wait_for(waiter, timeout=2)
        return ask.id
    finally:
        if not waiter.done():
            waiter.cancel()
        await asyncio.gather(waiter, return_exceptions=True)


@pytest.mark.parametrize("proposal", ["sections", "mixed", "two-producers", "direct", "producer-with-ref"])
async def test_unverified_single_image_source_refuses_before_pricing(bot_client, monkeypatch, proposal):
    run, turn, handle, _ = await _run(bot_client, monkeypatch, project="source-test")
    run.current_skill = "product-website"
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")
    observed = []

    async def price(*_args, **_kwargs):
        observed.append("pricing")
        raise AssertionError("Unexpected quote price")

    async def mcp(*_args, **_kwargs):
        observed.append("dispatch")
        raise AssertionError("Unexpected MCP dispatch")

    monkeypatch.setattr(provider, "_quote_steps", price)
    monkeypatch.setattr(provider, "_mcp_call_tool", mcp)
    hero = _step("Product hero", stage=2)
    anchor = _step("Product anchor", stage=1)
    steps = {
        "sections": [hero, _step("Details", stage=2), _step("Results")],
        "mixed": [anchor, hero],
        "two-producers": [anchor, _step("Second anchor", stage=1)],
        "producer-with-ref": [_step("Spoofed anchor", stage=1, refs=["loose:0"])],
    }
    call = (_call("generate_image", anchor["arguments"]) if proposal == "direct"
            else _call("quote_plan", {"steps": steps[proposal]}))
    messages = await _dispatch(provider, run, turn, handle, _PlanGate(turn.chat_id), call)
    assert not observed
    assert len(messages) == 1 and messages[0]["content"].startswith("[tool error]")
    assert not run.paid and not run.confirmed_image_rows


@pytest.mark.parametrize("skill", ["product-website", "paper-and-shadow"])
async def test_single_source_uses_verified_wait_and_persists_through_continue(bot_client, monkeypatch, fresh_user_dir,
                                                                            skill):
    from dataclasses import replace
    from hashlib import sha256

    from PIL import Image
    from test_approved_image_placement import _open

    from ComfyArt.api import mcp_commands
    from ComfyArt.api.bot_turns import ACTIVE_TURNS
    from ComfyArt.bot import generated_choice
    from ComfyArt.bot.plan_quote import Line, Quote, canon_key, normalize_steps

    run, turn, handle, _ = await _run(bot_client, monkeypatch, project="reference-project")
    run.current_skill = skill
    run.pricer = None
    await _open(bot_client, turn.project_id, "reference-page")
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")
    state = ACTIVE_TURNS[turn.chat_id]
    holder, shape, asset, task = "shape:holder", "shape:placed", "asset:original", "ws:accepted-source"
    src = "/api/view?filename=source.png&type=output"
    path = fresh_user_dir / "output" / "source.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 24), "navy").save(path)
    digest = sha256(path.read_bytes()).hexdigest()
    prices, calls = [], []
    waits = 0

    async def price(steps, lang, *, active_skill, force_confirm):
        assert active_skill == run.current_skill and force_confirm
        steps = normalize_steps(steps)
        prices.append([step["text"] for step in steps])
        lines = [Line(step["text"], "", 0.03, False, False,
                      canon_key(step["tool"], step["arguments"], step["model"], plan=True),
                      raw_key=step["_raw_key"], routed_model="fixture/approved") for step in steps]
        return Quote(lines, 0.03 * len(lines), len(lines), True, lang, "Approve", "Total", "", [line.key for line in lines],
                     "cancelled", units=len(lines))

    async def browser_verify(action, payload, project, _timeout=None, *, chat, active, expected_client):
        assert action == "verify_approved_image_source" and project == turn.project_id
        assert chat == turn.chat_id and active() and expected_client == "reference-page"
        return {"current": payload == {"shape_id": shape, "asset_id": asset, "src": src}}

    async def wait(_session, _endpoint, args, _model, _handle):
        nonlocal waits
        waits += 1
        assert args["_approved_receipt"] is True and args["ids"] == [holder]
        # The first browser receipt claims a placement without the server task proof.
        # Only the later authenticated, server-verified receipt is authorized.
        if waits == 2:
            state.approved_image_receipts[(turn.project_id, holder)] = mcp_commands.ApprovedImageReceipt(
                "reference-page", task, mcp_commands.ImagePlacement(shape, asset, src, digest))
        return json.dumps({"status": "done", "results": [{"id": holder, "status": "done", "placed": True,
                                                           "generation_succeeded": True, "shapes": [shape]}]})

    async def dispatch(_session, _endpoint, name, args):
        admission = mcp_commands.take_image_admission(turn.chat_id, turn.project_id, args["_approved_image"])
        assert name == "generate_image" and admission and admission.active()
        assert admission.model == "fixture/approved" and admission.max_usd == 0.03
        calls.append(args["prompt"])
        if args.get("stage") == 1:
            assert admission.reference_free and admission.placement is None
            current_holder, current_task = holder, task
        else:
            assert admission.placement == mcp_commands.ImagePlacement(
                shape, asset, src, digest, "reference-page", sole_reference=True)
            assert args["refs"] == [shape] and args["ref_modes"] == ["content"]
            current_holder, current_task = f"shape:consumer-{len(calls)}", f"ws:consumer-{len(calls)}"
        state.approved_image_receipts[(turn.project_id, current_holder)] = mcp_commands.ApprovedImageReceipt(
            "reference-page", current_task)
        return json.dumps({"ids": [current_holder], "submitted": True}), []

    monkeypatch.setattr(provider, "_quote_steps", price)
    monkeypatch.setattr(provider, "_mcp_call_tool", dispatch)
    monkeypatch.setattr(provider, "_wait_stage_done", wait)
    monkeypatch.setattr(mcp_commands, "submit_command", browser_verify)
    gate = _PlanGate(turn.chat_id)
    producer = _step("Anchor", skill=skill, stage=1, ratio="4:3")
    consumer = [_step(name, skill=skill, stage=2, refs=[shape], ref_modes=["content"], ratio="16:9")
                for name in ("Hero", "Benefits", "Specifications")]

    async def quote(steps, ticket, **options):
        return await _dispatch(provider, run, turn, handle, gate, _call("quote_plan", {"steps": steps, **options}, ticket))

    reference = {"reference_mode": "single"} if skill == "paper-and-shadow" else {}
    producer_id = await _start_quote(bot_client, run, quote([producer], "producer-quote", **reference), first=True)
    saved = run.store.get_run(run.run_id)["state"]
    assert saved["input_image_source"] is None
    assert saved["generated_choice"]["batch_id"] == producer_id
    assert saved["generated_choice"]["mode"] == "single"
    assert saved["generated_choice"]["producer_stage"] == 1
    await _dispatch(provider, run, turn, handle, gate, _call("generate_image", producer["arguments"], "produce"))
    assert run.generated_choice["status"] == "collecting" and len(run.paid) == 1
    await _dispatch(provider, run, turn, handle, gate, _call("wait_generation", {"ids": [holder]}, "unverified"))
    assert generated_choice.selected_source(run) is None
    await quote(consumer, "too-early")
    assert prices == [["Anchor"]] and run.confirmed_image_quote == (producer_id, 1)
    await _dispatch(provider, run, turn, handle, gate, _call("wait_generation", {"ids": [holder]}, "verified"))
    source = generated_choice.selected_source(run)
    assert source["holder_id"] == holder and source["task_id"] == task and source["digest"] == digest
    saved = run.store.get_run(run.run_id)["state"]
    assert saved["generated_choice"]["status"] == "bound" and "ask_id" not in saved["generated_choice"]
    run.store.release_lease(run.run_id, run.lease_owner)
    resumed = replace(run, lease_owner="continue-single-source", generated_choice=None)
    assert run.store.acquire_lease(run.run_id, resumed.lease_owner, 60)
    resumed.load_persisted_counters(saved)
    assert generated_choice.selected_source(resumed) == source and not run.owns_lease()
    run = resumed
    turn = replace(turn, resume_run_id=run.run_id)
    wrong = [_step("Style only", skill=skill, stage=2, refs=[shape], ref_modes=["style"])]
    await quote(wrong, "wrong-modes")
    await _dispatch(provider, run, turn, handle, gate, _call("generate_image", consumer[0]["arguments"], "direct"))
    assert prices == [["Anchor"]] and calls == ["Anchor"]
    consumer_id = await _start_quote(bot_client, run, quote(consumer, "consumer-quote"))
    for i, step in enumerate(consumer):
        await _dispatch(provider, run, turn, handle, gate, _call("generate_image", step["arguments"], f"consume-{i}"))
    assert prices == [["Anchor"], ["Hero", "Benefits", "Specifications"]]
    assert calls == ["Anchor", "Hero", "Benefits", "Specifications"]
    assert run.count_table_sent == {producer_id: 1, consumer_id: 3}


@pytest.mark.parametrize("ambient_chat", [False, True])
async def test_authenticated_send_freezes_only_the_current_uploaded_image(bot_client, monkeypatch, fresh_user_dir,
                                                                         ambient_chat):
    import hashlib

    from PIL import Image
    from test_approved_image_placement import _open
    from test_pdf import _pdf

    from ComfyArt.api import chat_store, skill_param_guard, wavespeed
    from ComfyArt.api.mcp_commands import take_image_admission
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
    from ComfyArt.api.bot_turns import QUEUED, loose_src_map
    from ComfyArt.bot.local_llm import _choice_source_refusal

    run, turn, handle, _ = await _run(bot_client, monkeypatch, project="uploaded-source-project")
    run.current_skill = "product-website"
    await _open(bot_client, turn.project_id, "upload-page")
    source = fresh_user_dir / "input" / "current.png"
    source.parent.mkdir(parents=True, exist_ok=True)
    other = source.with_name("other.png")
    Image.new("RGB", (32, 24), "navy").save(source)
    Image.new("RGB", (32, 24), "red").save(other)
    source.with_name("brief.pdf").write_bytes(_pdf(2))
    current_url, other_url = "/api/view?filename=current.png&type=input", "/api/view?filename=other.png&type=input"
    post = f"/comfyart/bot/chats/{turn.chat_id}/send"
    body = {"text": "Use my uploaded photograph", "skill": "product-website", "lang": "en",
            "refs": [{"id": "loose:0", "kind": "image", "src": current_url}],
            "docs": [{"name": "brief.pdf", "src": "/api/view?filename=brief.pdf&type=input"}]}
    assert (await bot_client.post(post, json=body, headers={"comfy-user": "alice"})).status == 404
    ambiguous = {**body, "refs": [*body["refs"], {"id": "loose:1", "kind": "image", "src": other_url}]}
    assert (await bot_client.post(post, json=ambiguous)).status == 200
    [entry] = QUEUED.pop(turn.chat_id)
    assert entry["input_image_source"]["ambiguous"] is True and len(entry["attachments"]) == 4
    response = await bot_client.post(post, json=body)
    assert response.status == 200 and (await response.json())["queued"]
    [entry] = QUEUED.pop(turn.chat_id)
    assert len(entry["attachments"]) == 3 and "brief.pdf" in entry["provider_text"]
    uploaded = entry["input_image_source"]
    assert uploaded["src"] == current_url and uploaded["digest"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert (uploaded["user"], uploaded["project"], uploaded["chat"]) == ("default", turn.project_id, turn.chat_id)
    assert "asset_id" not in entry["attachments"][0]  # The planner gets a separate downscaled copy.
    chat_store.create_message(chat_id=turn.chat_id, role="user", blocks=[
        {"type": "image", "shape": "loose:0", "url": other_url},
    ])
    assert loose_src_map(turn.chat_id)["loose:0"] == other_url

    run.input_image_source = uploaded
    run.checkpoint()
    run.load_persisted_counters(run.store.get_run(run.run_id)["state"])
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")
    placement = await provider._verify_chosen_image(run, turn, handle)
    assert placement is not None
    assert placement.ref_id == "loose:0" and placement.src == current_url and placement.sole_reference
    assert not _choice_source_refusal(run, {"refs": ["loose:0"], "ref_modes": ["content"]}, "en")
    assert _choice_source_refusal(run, {"refs": ["loose:1"], "ref_modes": ["content"]}, "en")
    assert _choice_source_refusal(run, {"refs": ["loose:0", "loose:1"], "ref_modes": ["content", "content"]}, "en")
    scoped_refs, budget_refs, submitted = [], [], []
    prepare = skill_param_guard.prepare_for_quote

    def prepare_quote(args, *other):
        scoped_refs.append(args["refs"])
        return prepare(args, *other)

    async def price_one(model, inputs):
        assert model == "fixture/edit" and inputs["images"] == ["ref-1"]
        return 0.03, "quote", ""

    async def price_budget(_name, args):
        budget_refs.append(args["refs"])
        return 0.03

    async def start(spec, *_args, **_kwargs):
        spec["confirmation_id"] = "source-start"
        return "start"

    async def relay(_session, _ep, name, args):
        assert name == "generate_image" and args["refs"] == ["loose:0"]
        admission = take_image_admission(turn.chat_id, turn.project_id, args["_approved_image"])
        assert admission and admission.placement == placement
        submitted.append(name)
        return json.dumps({"ids": ["shape:output-holder"], "submitted": True}), []

    monkeypatch.setattr(canvas, "select_model", lambda *_a, **_k: {"edit_model": "fixture/edit"})
    monkeypatch.setattr(canvas, "unregistered_model", lambda *_args: None)
    monkeypatch.setattr(skill_param_guard, "prepare_for_quote", prepare_quote)
    monkeypatch.setattr(provider, "_price_one", price_one)
    monkeypatch.setattr(provider, "_confirm_plan", start)
    monkeypatch.setattr(provider, "_mcp_call_tool", relay)
    run.pricer = price_budget
    step = _step("Edited hero", stage=2, refs=["loose:0"], ref_modes=["content"])
    gate = _PlanGate(turn.chat_id)
    token = BOT_CHAT_ID.set(turn.chat_id if ambient_chat else "")
    try:
        await _dispatch(provider, run, turn, handle, gate, _call("quote_plan", {"steps": [step]}))
        assert scoped_refs == [[current_url]]
        await _dispatch(provider, run, turn, handle, gate, _call("generate_image", step["arguments"], "submit"))
        assert budget_refs == [[current_url]] and submitted == ["generate_image"]
    finally:
        BOT_CHAT_ID.reset(token)

    from types import SimpleNamespace

    approval = SimpleNamespace(placement=placement, reference_free=False)
    await wavespeed._check_single_image_inputs({"feature": "image_edit", "images": [current_url]}, approval)
    with pytest.raises(wavespeed.WaveSpeedError, match="source image changed"):
        await wavespeed._check_single_image_inputs({"feature": "image_edit", "images": [other_url]}, approval)
    source.write_bytes(other.read_bytes())
    assert await provider._verify_chosen_image(run, turn, handle) is None
    with pytest.raises(wavespeed.WaveSpeedError, match="source image changed"):
        await wavespeed._check_single_image_inputs({"feature": "image_edit", "images": [current_url]}, approval)


def test_single_source_is_not_a_placed_section():
    from types import SimpleNamespace

    from ComfyArt.bot.agent_loop import _check_run_deliveries

    def tool_block(name, ident, data, *, request=False):
        return {"name": name, "id": ident, **({"type": "tool_use", "input": data} if request else {
            "type": "tool_result", "status": "success", "text": json.dumps(data),
        })}

    def approval(stage, count):
        ident = f"stage-{stage}"
        steps = [_step(str(row), stage=stage) for row in range(count)]
        return [tool_block("quote_plan", ident, {"steps": steps}, request=True),
                tool_block("quote_plan", ident, {"ok": True, "start": True})]

    def placement(label):
        holder = f"shape:{label}-holder"
        ident = f"generate-{label}"
        return [tool_block("generate_image", ident, {"prompt": label, "count": 1}, request=True),
                tool_block("generate_image", ident, {"ids": [holder], "submitted": True}),
                tool_block("wait_generation", f"wait-{label}", {"results": [
                    {"id": holder, "status": "done", "placed": True,
                     "generation_succeeded": True, "shapes": [f"shape:{label}"]},
                ]})]

    source = {"holder_id": "shape:source-holder", "shape_id": "shape:source"}
    ctx = SimpleNamespace(goal="Generate one source image", blocks=[*approval(1, 1), *placement("source")],
                          generated_choice=None, confirmed_image_rows=[])
    assert _check_run_deliveries(ctx).to_dict()["placed_ids"] == ["shape:source"]

    ctx.goal = "Generate one product website hero image"
    ctx.generated_choice = {"mode": "single", "status": "bound", "rows": [{"placement": source}]}
    ctx.confirmed_image_rows = [{"choice_role": "producer", "choice_status": "accepted",
                                 "choice_holder": source["holder_id"]}]
    assert _check_run_deliveries(ctx).to_dict()["missing"] == 1
    assert _check_run_deliveries(ctx).to_dict()["placed_ids"] == []
    ctx.goal = "Design a homepage with hero, benefits and specs"
    implicit_check = _check_run_deliveries(ctx).to_dict()
    assert implicit_check["expected"] == implicit_check["missing"] == 1
    assert not implicit_check["placed_ids"]

    choice = ctx.generated_choice
    ctx.generated_choice = {**choice, "status": "collecting", "rows": [{}]}
    waiting = _check_run_deliveries(ctx).to_dict()
    assert waiting["missing"] == 1 and not waiting["placed_ids"]

    ctx.generated_choice = choice
    ctx.goal = "Generate three website images"
    ctx.blocks.extend([*approval(2, 3), *placement("hero"), *placement("benefits")])
    ctx.confirmed_image_rows.extend({"choice_role": "consumer"} for _ in range(3))
    result = _check_run_deliveries(ctx, {"shape:source", "shape:hero", "shape:benefits"}).to_dict()
    assert result["expected"] == 3 and result["missing"] == 1
    assert result["generated"] == result["placed"] == 2
    assert result["placed_ids"] == ["shape:hero", "shape:benefits"]
    ctx.blocks.extend(placement("comparison"))
    assert _check_run_deliveries(ctx).to_dict()["missing"] == 0

    ctx.goal = "Design a homepage with hero, benefits and specs"
    ctx.generated_choice = None
    ctx.input_image_source = {"ref_id": "loose:0"}
    ctx.confirmed_image_rows = []
    ctx.blocks = []
    assert not _check_run_deliveries(ctx).applies
    ctx.confirmed_image_rows = [{"choice_role": "consumer"}]
    ctx.blocks = approval(2, 3)
    assert _check_run_deliveries(ctx).to_dict()["missing"] == 3


async def test_video_contact_sheet_is_not_original_image_provenance(bot_client, monkeypatch, fresh_user_dir):
    from test_bot_send import _video
    from ComfyArt.api.bot_turns import QUEUED

    _run_ctx, turn, _handle, _clock = await _run(bot_client, monkeypatch, project="image-source-with-video")
    src = _video(fresh_user_dir)
    ref = {"id": "shape:video", "asset_id": "asset:video", "kind": "image", "src": src}
    path = f"/comfyart/bot/chats/{turn.chat_id}/send"
    body = {"text": "Use this media", "skill": "product-website", "lang": "en", "refs": [ref]}
    response = await bot_client.post(path, json=body)
    assert response.status == 400 and not QUEUED.get(turn.chat_id)
    response = await bot_client.post(path, json={**body, "refs": [{**ref, "kind": "video"}]})
    assert response.status == 200
    [entry] = QUEUED.pop(turn.chat_id)
    assert entry["input_image_source"] is None and entry["attachments"][0]["media_type"] == "image/jpeg"



@pytest.mark.parametrize("case", ["live", "continue", "missing-paid-row"])
async def test_wait_for_an_uploaded_source_consumer_requires_the_accepted_holder(bot_client, monkeypatch, case):
    from dataclasses import replace

    from ComfyArt.api.mcp_commands import ApprovedImageReceipt, accepted_image_receipt
    from test_mcp import _open

    run, turn, handle, _ = await _run(bot_client, monkeypatch, project="uploaded-consumer")
    run.current_skill = "product-website"
    run.input_image_source = {"producer_stage": 1, "chat": turn.chat_id, "project": turn.project_id,
                              "user": "default", "ref_id": "loose:0", "src": "/api/view?filename=ref.png&type=input",
                              "digest": "a" * 64, "shape_id": "", "asset_id": ""}
    client, holder, task = "upload-tab", "shape:specification", "ws:accepted-edit"
    await _open(bot_client, turn.project_id, client)
    run.confirmed_image_rows = [{"choice_holder": holder, "choice_task": task, "choice_client": client,
                                 "choice_paid_key": "paid-spec", "choice_role": "consumer",
                                 "choice_status": "accepted", "remaining": 0}]
    if case != "missing-paid-row":
        run.paid["paid-spec"] = {"status": "done", "tool": "generate_image", "ids": [holder]}
    run.checkpoint()
    state = ACTIVE_TURNS[turn.chat_id]
    assert run.generated_choice is None
    if case == "live":
        state.approved_image_receipts[(turn.project_id, holder)] = ApprovedImageReceipt(client, task)
    else:
        turn = replace(turn, resume_run_id=run.run_id)
    observed = []

    async def wait(_session, _endpoint, args, _model, _handle):
        observed.append(args)
        receipt = accepted_image_receipt(turn.chat_id, turn.project_id, holder, user="default")
        assert receipt and (receipt.client, receipt.task_id) == (client, task)
        return json.dumps({"status": "done", "results": [{"id": holder, "status": "done"}]})

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")
    monkeypatch.setattr(provider, "_wait_stage_done", wait)
    messages = await _dispatch(provider, run, turn, handle, _PlanGate(turn.chat_id),
                               _call("wait_generation", {"ids": [holder]}))
    if case == "missing-paid-row":
        assert not observed and messages[0]["content"].startswith("[tool error]")
    else:
        assert len(observed) == 1 and observed[0]["_approved_receipt"] is True
        assert observed[0]["ids"] == [holder]
