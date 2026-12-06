"""#1108 confirmed crop scope for the shared image preflight."""

from types import SimpleNamespace

import pytest

from ComfyArt.api import chat_store, portrait_studio as portrait
from ComfyArt.api.bot_turns import ACTIVE_TURNS
from ComfyArt.api.mcp_tools import portrait as portrait_tools
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID

SOURCE = "shape:subject"
PLAN_INPUT = {"refs": [SOURCE], "locked": ["face and hairstyle"]}


def _new_chat():
    return chat_store.create_chat(user="default", project="portrait-scope", provider="local-llm")["id"]


def _answer(option, *, lang="en", question=None, other_text=""):
    return {"type": "ask", "status": "answered",
            "questions": [question] if question is not None else portrait.card_questions(lang),
            "answers": {portrait.PS_SHOTS: {"selected": [option], "other_text": other_text}}}


def _generate(shot, **extra):
    return {"skill": portrait.SKILL, "shot": shot, "refs": [SOURCE], **extra}


@pytest.mark.parametrize("option,scope", [
    ("A", ["closeup", "half", "three_quarter"]),
    ("B", ["closeup", "half", "three_quarter", "full"]),
    ("C", ["half"]),
])
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_native_archived_choice_limits_crops(option, scope, lang):
    cid = _new_chat()
    chat_store.create_message(chat_id=cid, role="user", blocks=[{"type": "text", "text": "Portrait set"}])
    chat_store.create_message(chat_id=cid, role="assistant", blocks=[_answer(option, lang=lang)])
    for shot in portrait.SHOT_KEYS:
        refusal = portrait.shot_scope_refusal(_generate(shot), cid, lang=lang)
        if shot in scope:
            assert refusal is None
        else:
            assert refusal["kind"] == portrait.SHOT_SCOPE_REFUSAL and refusal["allowed_shots"] == scope
            assert refusal["lang"] == lang and refusal["submitted"] is False and refusal["charged"] is False


def test_current_half_scope_ignores_past_card_and_later_unrelated_questions(monkeypatch):
    cid = _new_chat()
    chat_store.create_message(chat_id=cid, role="assistant", blocks=[_answer("B")])
    scene = portrait.card_questions("en")[-1]
    monkeypatch.setitem(ACTIVE_TURNS, cid, SimpleNamespace(message_id="current", blocks=[
        _answer("C"), {"type": "ask", "status": "answered", "questions": [scene], "selected": ["A"]},
    ]))
    assert portrait.shot_scope_refusal(_generate("full"), cid)["allowed_shots"] == ["half"]
    assert portrait.shot_scope_refusal(_generate("half", fallback_for="old/edit"), cid) is None


def test_custom_crops_are_read_from_the_option_the_user_saw(monkeypatch):
    cid = _new_chat()
    custom = {"id": portrait.PS_SHOTS, "options": [
        {"id": "A", "label": "Half body + Full body"}, {"id": "C", "label": "Full body"},
    ]}
    turn = SimpleNamespace(message_id="current", blocks=[_answer("C", question=custom)])
    monkeypatch.setitem(ACTIVE_TURNS, cid, turn)
    assert portrait.shot_scope_refusal(_generate("full"), cid) is None
    assert portrait.shot_scope_refusal(_generate("half"), cid)["allowed_shots"] == ["full"]
    turn.blocks.append(_answer("A", question=custom))
    assert portrait.shot_scope_refusal(_generate("closeup"), cid)["allowed_shots"] == ["half", "full"]


@pytest.mark.parametrize("block", [
    _answer("C", other_text="Two or three different crops"),
    _answer("C", question={"id": portrait.PS_SHOTS, "options": [
        {"id": "C", "label": "Something cropped creatively for my campaign"},
    ]}),
])
def test_new_freeform_or_unrecognized_answer_stays_open(monkeypatch, block):
    cid = _new_chat()
    monkeypatch.setitem(ACTIVE_TURNS, cid, SimpleNamespace(message_id="current", blocks=[_answer("C"), block]))
    assert portrait.shot_scope_refusal(_generate("full"), cid) is None


async def test_custom_plan_is_scoped_to_its_turn_and_user_card_beats_it(monkeypatch):
    cid = _new_chat()
    turn = SimpleNamespace(message_id="current", blocks=[])
    monkeypatch.setitem(ACTIVE_TURNS, cid, turn)
    token = BOT_CHAT_ID.set(cid)
    try:
        plan = await portrait_tools.portrait_studio_plan({**PLAN_INPUT, "shots": ["full", "half"]})
        assert [slot["shot"] for slot in plan["slots"]] == ["full", "half"]
        assert portrait.shot_scope_refusal(_generate("closeup"), cid)["allowed_shots"] == ["full", "half"]
        turn.blocks.append(_answer("C"))
        assert portrait.shot_scope_refusal(_generate("full"), cid)["allowed_shots"] == ["half"]
        plan = await portrait_tools.portrait_studio_plan({**PLAN_INPUT, "shots": ["full", "half"]})
        assert [slot["shot"] for slot in plan["slots"]] == ["half"]
        turn.blocks.clear()
        turn.message_id = "new-send"
        assert portrait.shot_scope_refusal(_generate("closeup"), cid) is None
        monkeypatch.delitem(ACTIVE_TURNS, cid)
        assert portrait.shot_scope_refusal(_generate("closeup"), cid) is None
    finally:
        BOT_CHAT_ID.reset(token)
        portrait.PLANS.pop(cid, None)


@pytest.mark.parametrize("shots", [[], ["half", "half"], ["full", "unknown"], [{"shot": "full"}]])
def test_structured_shot_lists_validate_without_reinterpreting_legacy_text(shots):
    with pytest.raises(portrait.PlanError, match="distinct shot keys"):
        portrait.make_plan({**PLAN_INPUT, "shots": shots}, "en")
    legacy = portrait.make_plan({**PLAN_INPUT, "shots": "Something custom"}, "en")
    assert legacy["shots"] == list(portrait.SHOTS_BY_OPTION["A"])
    assert legacy["shot_scope"] == []


def test_legacy_redo_followup_and_other_skills_keep_existing_crops(monkeypatch):
    cid = _new_chat()
    legacy = portrait.make_plan({**PLAN_INPUT, "shots": "C"}, "en")
    legacy["images"][1] = "shape:original"
    monkeypatch.setitem(portrait.PLANS, cid, legacy)
    assert portrait.shot_scope_refusal(portrait.redo_args(legacy, 1), cid) is None
    assert portrait.shot_scope_refusal(portrait.followup_args(legacy, 1, "landscape"), cid) is None
    assert portrait.shot_scope_refusal(_generate("full", skill="studio-model"), cid) is None
    assert portrait.shot_scope_refusal(_generate("unknown"), cid) is None
    monkeypatch.delitem(portrait.PLANS, cid)
    chat_store.create_message(chat_id=cid, role="assistant", blocks=[_answer("C")])
    chat_store.create_message(chat_id=cid, role="user", blocks=[{"type": "text", "text": "new set"}])
    assert portrait.shot_scope_refusal(_generate("full"), cid) is None


def _quote_step(shot, prompt="Portrait test fixture"):
    return {"tool": "generate_image", "text": prompt,
            "arguments": _generate(shot, prompt=prompt, count=1)}


def _local_turn(cid, **overrides):
    from ComfyArt.bot.providers import TurnRequest

    return TurnRequest(chat_id=cid, user_text="Make a portrait set", lang="en", model="m",
                       mcp_endpoint="http://x/mcp", requires_verified_image=True, **overrides)


async def test_repeated_crop_stops_local_quote_before_price(monkeypatch):
    from test_agent_budget_391 import Rig, calls, reply
    from ComfyArt.api.bot_turns import _TurnState
    from ComfyArt.bot.providers import TurnHandle

    cid, handle = _new_chat(), TurnHandle()
    state = _TurnState(handle, cid, "active")
    state.blocks.append(_answer("A"))
    monkeypatch.setitem(ACTIVE_TURNS, cid, state)
    steps = [_quote_step("half", "First portrait"), _quote_step("HALF", "Second portrait")]
    steps[1]["arguments"]["skill"] = "PORTRAIT-STUDIO"
    rig = Rig(monkeypatch, [calls(("quote_plan", {"steps": steps})), reply("Reviewing scope")])
    effects, events = [], []

    async def forbidden(*args, **kwargs):
        effects.append("unexpected quote side effect")
        raise AssertionError(effects[-1])

    async def emit(event):
        events.append(event)

    monkeypatch.setattr(rig.p, "_quote_steps", forbidden)
    monkeypatch.setattr(rig.p, "_confirm_plan", forbidden)
    await rig.p.send(_local_turn(cid), emit, handle)
    assert not effects and not rig.mcp
    assert any("List each confirmed shot size once" in str(event) for event in events)
    assert portrait.portrait_quote_refusal([_generate("half"), _generate("closeup")], cid, "en") == ""
    state.blocks.append(_answer("C", other_text="Surprise me with crops"))
    assert portrait.portrait_quote_refusal([step["arguments"] for step in steps], cid, "en") == ""


@pytest.mark.parametrize("prompts", [
    ["Studio portrait of the person in the original outfit.", "Studio portrait in a suit."],
    ["Studio portrait from waist up on the same warm-gray backdrop."] * 2,
    ["头肩特写，保持原来的服装和暖灰背景。"] * 2,
])
async def test_shared_portrait_crop_conflict_stops_before_price(monkeypatch, prompts):
    from test_agent_budget_391 import Rig, calls, reply
    from ComfyArt.api.bot_turns import _TurnState
    from ComfyArt.bot.providers import TurnHandle

    cid, handle = _new_chat(), TurnHandle()
    turn = _TurnState(handle, cid, "active")
    turn.blocks.append(_answer("A"))
    monkeypatch.setitem(ACTIVE_TURNS, cid, turn)
    steps = [_quote_step(shot, prompt) for shot, prompt in zip(("closeup", "half"), prompts)]
    rig = Rig(monkeypatch, [calls(("quote_plan", {"steps": steps})), reply("Revising the brief")])
    effects, events = [], []

    async def forbidden(*args, **kwargs):
        effects.append("quote or confirmation")
        raise AssertionError(effects[-1])

    async def emit(event):
        events.append(event)

    monkeypatch.setattr(rig.p, "_quote_steps", forbidden)
    monkeypatch.setattr(rig.p, "_confirm_plan", forbidden)
    await rig.p.send(_local_turn(cid), emit, handle)
    assert not effects and not rig.mcp
    assert any("Reuse one identical prompt" in str(event) for event in events)


@pytest.mark.parametrize("capture_tool", ["ask_user", "portrait_studio_plan"])
async def test_current_scope_survives_only_owned_continue(monkeypatch, capture_tool):
    from dataclasses import replace
    import json

    from test_agent_budget_391 import calls, reply, Rig
    from ComfyArt.api.bot_turns import _TurnState
    from ComfyArt.api.run_store_sqlite import SqliteRunStore
    from ComfyArt.bot.providers import TurnHandle

    cid, first_handle = _new_chat(), TurnHandle()
    first = _TurnState(first_handle, cid, "first")
    monkeypatch.setitem(ACTIVE_TURNS, cid, first)
    store = SqliteRunStore()
    wrong_crop = calls(("quote_plan", {"steps": [_quote_step("full")]}))
    rig = Rig(monkeypatch, [calls((capture_tool, {})), wrong_crop, reply("Another turn")],
              store=store, policy={"hard_cap_steps": 1})
    events, effects = [], []

    async def emit(event):
        events.append(event)

    async def capture(_session, _endpoint, name, _args):
        assert name == capture_tool
        if name == "ask_user":
            first.blocks.append(_answer("C"))
            return json.dumps({"status": "answered"}), []
        token = BOT_CHAT_ID.set(cid)
        try:
            plan = await portrait_tools.portrait_studio_plan({**PLAN_INPUT, "shots": ["half"]})
            assert plan["status"] == "planned"
            return json.dumps(plan), []
        finally:
            BOT_CHAT_ID.reset(token)

    async def price(*args, **kwargs):
        effects.append("unexpected price")
        raise AssertionError(effects[-1])

    monkeypatch.setattr(rig.p, "_mcp_call_tool", capture)
    monkeypatch.setattr(rig.p, "_quote_steps", price)
    turn = _local_turn(cid)
    try:
        result = await rig.p.send(turn, emit, first_handle)
        assert result.run["stop"]["reason"] == "hard_cap"
        run_id = result.run["run_id"]
        saved = store.get_run(run_id)
        assert saved["state"]["portrait_shot_scope"] == ["half"]
        assert saved["state"]["requires_verified_image"] is True

        # A new assistant message has neither the original live card nor its plan.
        portrait.PLANS.pop(cid, None)
        chat_store.create_message(chat_id=cid, role="assistant", blocks=[_answer("B")])
        next_handle = TurnHandle()
        next_state = _TurnState(next_handle, cid, "continue")
        monkeypatch.setitem(ACTIVE_TURNS, cid, next_state)
        assert portrait.shot_scope_refusal(_generate("full"), cid) is None
        resumed = replace(turn, user_text="", resume_run_id=run_id, lease_owner="continue-fixture")
        unrelated = await rig.p.send(replace(resumed, chat_id=_new_chat()), emit, next_handle)
        assert unrelated.error == "run not found" and not next_state.blocks
        wrong_owner = await rig.p.send(replace(resumed, owner_id="another-owner"), emit, next_handle)
        assert wrong_owner.error == "run not found"
        await rig.p.send(resumed, emit, next_handle)
        assert not effects
        refusal = portrait.shot_scope_refusal(_generate("full"), cid)
        assert refusal["allowed_shots"] == ["half"]
        assert any(event.t == "tool_result" and refusal["error"] in event.text for event in events)
        assert portrait.shot_scope_refusal(_generate("half"), cid) is None
        assert store.get_run(run_id)["state"]["portrait_shot_scope"] == ["half"]

        fresh_handle = TurnHandle()
        monkeypatch.setitem(ACTIVE_TURNS, cid, _TurnState(fresh_handle, cid, "unrelated-send"))
        assert portrait.shot_scope_refusal(_generate("full"), cid) is None
        await rig.p.send(turn, emit, fresh_handle)
        assert portrait.shot_scope_refusal(_generate("full"), cid) is None
    finally:
        portrait.PLANS.pop(cid, None)


async def test_portrait_done_accepts_slots_dispatched_on_either_side_of_continue(
        bot_client, fresh_user_dir, monkeypatch):
    from dataclasses import replace
    from hashlib import sha256
    import json

    from PIL import Image
    from test_approved_image_placement import _open
    from test_generated_choice_1100 import _run
    from test_single_image_source import _call, _dispatch

    from ComfyArt.api import bot_turns, mcp_commands, providers
    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate

    run, turn, handle, _clock = await _run(bot_client, monkeypatch, project="portrait-continue",
                                           goal="Make a half-body and a three-quarter portrait.")
    cid, project = turn.chat_id, turn.project_id
    first_message_id = ACTIVE_TURNS[cid].message_id
    page = "portrait-continue-page"
    await _open(bot_client, project, page)
    path = fresh_user_dir / "input" / "original-portrait.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 48), "navy").save(path)
    source = {"chat": cid, "project": project, "user": "default", "producer_stage": None,
              "uploaded": True, "ref_id": SOURCE, "shape_id": SOURCE, "asset_id": "asset:uploaded-portrait",
              "src": "/api/view?filename=original-portrait.png&type=input",
              "digest": sha256(path.read_bytes()).hexdigest()}
    run.input_image_source = source
    run.current_skill = portrait.SKILL
    run.requires_verified_image = True
    ACTIVE_TURNS[cid].requires_verified_image = True
    turn = replace(turn, input_image_source=source, requires_verified_image=True)
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")
    run.pricer = None
    shots = ["half", "three_quarter"]
    steps = [_quote_step(shot) for shot in shots]
    for step in steps:
        step["arguments"]["ref_modes"] = ["content"]
    submitted, priced, starts, resumed_turns = [], [], [], []

    async def verify(action, args, project_id, *, chat, active, expected_client):
        assert action == "verify_approved_image_source" and project_id == project and chat == cid
        assert expected_client == page and active()
        return {"current": args == {key: source[key] for key in ("shape_id", "asset_id", "src")}}

    async def price(model, args):
        assert model == "openai/gpt-image-2.6-sunburst/edit" and args["images"] == ["ref-1"]
        priced.append(model)
        return 0.05, "quote", ""

    async def start(spec, *_args, **_kwargs):
        assert len(spec["lines"]) == len(shots)
        spec["confirmation_id"] = "first-portrait-start"
        starts.append(spec["confirmation_id"])
        return "start"

    async def mcp(_session, _endpoint, name, args):
        if name == "generate_image":
            assert args["refs"] == [SOURCE] and args["ref_modes"] == ["content"]
            admission = mcp_commands.take_image_admission(cid, project, args["_approved_image"])
            assert admission and admission.active() and admission.placement.digest == source["digest"]
            shot = args["shot"]
            holder = f"shape:holder-{shot}"
            ACTIVE_TURNS[cid].approved_image_receipts[(project, holder)] = mcp_commands.ApprovedImageReceipt(
                page, f"ws:task-{shot}", active=admission.active)
            submitted.append(shot)
            return json.dumps({"ids": [holder], "submitted": True}), []
        tool = {"portrait_studio_plan": portrait_tools.portrait_studio_plan,
                "portrait_studio_done": portrait_tools.portrait_studio_done}[name]
        token = BOT_CHAT_ID.set(cid)
        try:
            return json.dumps(await tool(args)), []
        finally:
            BOT_CHAT_ID.reset(token)

    async def wait(_session, _endpoint, args, _model, _handle):
        assert args["_approved_receipt"] is True
        results = []
        for holder in args["ids"]:
            receipt = mcp_commands.accepted_image_receipt(cid, project, holder, user="default")
            assert receipt and receipt.active()
            shot = holder.removeprefix("shape:holder-")
            image = f"shape:portrait-{shot}"
            placement = mcp_commands.ImagePlacement(image, f"asset:{shot}", source["src"], source["digest"])
            ACTIVE_TURNS[cid].approved_image_receipts[(project, holder)] = replace(receipt, placement=placement)
            results.append({"id": holder, "status": "done", "placed": True,
                            "generation_succeeded": True, "shapes": [image]})
        return json.dumps({"status": "done", "results": results})

    async def capture_resumed_turn(_chat, _text, state, **request):
        resumed_turns.append((state, request))

    monkeypatch.setattr(mcp_commands, "submit_command", verify)
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_confirm_plan", start)
    monkeypatch.setattr(provider, "_mcp_call_tool", mcp)
    monkeypatch.setattr(provider, "_wait_stage_done", wait)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: run.store)
    monkeypatch.setattr(bot_turns, "_run_turn", capture_resumed_turn)
    monkeypatch.setitem(portrait.PLANS, cid, {})
    gate = _PlanGate(cid)
    await _dispatch(provider, run, turn, handle, gate,
                    _call("portrait_studio_plan", {**PLAN_INPUT, "shots": shots}, "plan"))
    plan = portrait.PLANS[cid]
    assert plan["scope_message_id"] == first_message_id and plan["approved_source"] == source
    await _dispatch(provider, run, turn, handle, gate, _call("quote_plan", {"steps": steps}, "quote"))
    await _dispatch(provider, run, turn, handle, gate, _call("generate_image", steps[0]["arguments"], "first"))
    assert submitted == ["half"] and plan["approved_holders"] == {"half": "shape:holder-half"}
    run.checkpoint(status="paused")
    saved = run.store.get_run(run.run_id)["state"]
    assert saved["confirmed_image_quote"] == ["first-portrait-start", 2]
    assert sorted(row["remaining"] for row in saved["confirmed_image_rows"]) == [0, 1]
    run.store.release_lease(run.run_id, run.lease_owner)
    ACTIVE_TURNS.pop(cid)

    response = await bot_client.post(f"/comfyart/bot/runs/{run.run_id}/continue", json={"lang": "en"})
    assert response.status == 200, await response.text()
    payload = await response.json()
    resumed_state = ACTIVE_TURNS[cid]
    assert payload["run_id"] == run.run_id and resumed_state.message_id != first_message_id
    [(state, request)] = resumed_turns
    assert state is resumed_state and request["resume_run_id"] == run.run_id
    assert request["input_image_source"] == source and request["attachments"] == []
    run = replace(run, lease_owner=request["lease_owner"], input_image_source=None)
    run.load_persisted_counters(saved)
    assert run.owns_lease() and run.input_image_source == source
    turn = replace(turn, user_text="", attachments=[], resume_run_id=run.run_id, lease_owner=run.lease_owner)
    gate = _PlanGate(cid, run.confirmed_plan_scope)
    handle = resumed_state.handle
    await _dispatch(provider, run, turn, handle, gate, _call("generate_image", steps[1]["arguments"], "second"))
    assert submitted == shots and len(priced) == 2 and starts == ["first-portrait-start"]
    run.checkpoint()
    holders = [f"shape:holder-{shot}" for shot in shots]
    images = [f"shape:portrait-{shot}" for shot in shots]
    await _dispatch(provider, run, turn, handle, gate, _call("wait_generation", {"ids": holders}, "wait-all"))
    assert all(mcp_commands.placed_image_receipt(cid, project, holder, user="default") for holder in holders)
    [result] = await _dispatch(provider, run, turn, handle, gate,
                               _call("portrait_studio_done", {"images": images}, "done"))
    done = json.loads(result["content"])
    assert done["status"] == "done", (done, plan.get("approved_holders"))
    assert list(plan["images"].values()) == images


async def test_local_portrait_without_photo_waits_for_upload_before_pricing(bot_client, monkeypatch):
    import json

    from test_generated_choice_1100 import _run
    from test_single_image_source import _call, _dispatch

    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate

    run, turn, handle, _ = await _run(bot_client, monkeypatch, project="portrait-no-photo")
    run.current_skill = portrait.SKILL
    run.requires_verified_image = True
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")

    async def unexpected(*_args, **_kwargs):
        pytest.fail("A missing portrait photo should not reach pricing or MCP dispatch")

    monkeypatch.setattr(provider, "_quote_steps", unexpected)
    monkeypatch.setattr(provider, "_mcp_call_tool", unexpected)
    [result] = await _dispatch(provider, run, turn, handle, _PlanGate(turn.chat_id),
                               _call("generate_image", {"skill": portrait.SKILL, "prompt": "studio portrait"}))
    assert json.loads(result["content"]) == portrait.needs_reference_result("en")
