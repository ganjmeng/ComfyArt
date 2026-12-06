"""The shared upload-only image policy at the Local plan and Send boundaries."""
from __future__ import annotations

import pytest
from test_generated_choice_1100 import _run
from test_single_image_source import _call, _dispatch

from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate


def _studio(prompt="One studio apparel still", **overrides):
    return {"tool": "generate_image", "text": prompt, "arguments": {
        "skill": "studio-model", "prompt": prompt, "count": 1, **overrides,
    }}


@pytest.mark.parametrize("proposal", ["missing", "producer", "unattached-shape", "direct"])
async def test_upload_only_plan_never_prices_without_the_bound_input(bot_client, monkeypatch, proposal):
    run, turn, handle, _clock = await _run(bot_client, monkeypatch, project="studio-source")
    run.current_skill = "studio-model"
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")
    effects = []

    async def price(*_args, **_kwargs):
        effects.append("price")
        raise AssertionError("unexpected price")

    async def submit(*_args, **_kwargs):
        effects.append("submit")
        raise AssertionError("unexpected submit")

    monkeypatch.setattr(provider, "_quote_steps", price)
    monkeypatch.setattr(provider, "_mcp_call_tool", submit)
    step = (_studio(stage=1) if proposal == "producer" else
            _studio(refs=["shape:ordinary-garment"], ref_modes=["content"]) if proposal == "unattached-shape"
            else _studio())
    action = (_call("generate_image", step["arguments"]) if proposal == "direct" else
              _call("quote_plan", {"steps": [step]}))
    messages = await _dispatch(provider, run, turn, handle, _PlanGate(turn.chat_id), action)
    assert not effects and not run.confirmed_image_rows and not run.paid
    assert len(messages) == 1 and messages[0]["content"].startswith("[tool error]")


@pytest.mark.parametrize("attachment_id", ["shape:garment", "loose:0"])
async def test_upload_only_plan_quotes_one_edit_with_the_authenticated_source(bot_client, monkeypatch, fresh_user_dir,
                                                                     attachment_id):
    import json
    from dataclasses import replace
    from hashlib import sha256

    from PIL import Image
    from test_approved_image_placement import _open
    from test_studio_model_911 import SUNBURST_EDIT

    from ComfyArt.api import mcp_commands
    from ComfyArt.api.bot_turns import ACTIVE_TURNS, QUEUED
    from ComfyArt.bot.skill_output import image_source_policy

    goal = "Use my garment for one studio look at 1:1."
    run, turn, handle, _clock = await _run(bot_client, monkeypatch, project="studio-source-valid", goal=goal)
    run.current_skill = "studio-model"
    assert image_source_policy("studio-model", "full") is None
    assert image_source_policy("studio-model", "unknown-template") is not None
    assert image_source_policy("product-website").producer_stage == 1
    assert image_source_policy("ordinary-workflow") is None
    await _open(bot_client, turn.project_id, "garment-tab")
    path = fresh_user_dir / "input" / "garment.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 48), "navy").save(path)
    locator = "/api/view?filename=garment.png&type=input"
    digest = sha256(path.read_bytes()).hexdigest()
    path.with_name("other.png").write_bytes(path.read_bytes())
    is_shape = attachment_id.startswith("shape:")
    asset_id = "asset:garment" if is_shape else ""
    response = await bot_client.post(f"/comfyart/bot/chats/{turn.chat_id}/send", json={
        "skill": "studio-model", "text": goal, "lang": "en",
        "refs": [{"src": locator, "kind": "image", "id": attachment_id, "asset_id": asset_id}],
    })
    assert response.status == 200 and (await response.json())["queued"]
    [entry] = QUEUED.pop(turn.chat_id)
    source = entry["input_image_source"]
    assert source["ref_id"] == attachment_id and source["digest"] == digest
    assert source["producer_stage"] is None and source["delivery_count"] == 1
    run.input_image_source = source
    run.checkpoint()
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")
    run.pricer = None
    prices, approvals, attempts = [], [], []

    async def canvas(action, args, project, *, chat, active, expected_client):
        assert action == "verify_approved_image_source" and project == turn.project_id and chat == turn.chat_id
        assert expected_client == "garment-tab" and active()
        return {"current": args == {"shape_id": attachment_id, "asset_id": asset_id, "src": locator}}

    async def price(model, args):
        assert model == SUNBURST_EDIT and args["images"] == ["ref-1"]
        assert args["ratio"] == "1:1"
        prices.append(model)
        return 0.04, "quote", ""

    async def start(spec, *_args, **_kwargs):
        assert len(spec["lines"]) == 1
        spec["confirmation_id"] = "studio-approved"
        approvals.append(spec["confirmation_id"])
        return "start"

    async def submit(_session, _url, name, args):
        assert name == "generate_image" and args["count"] == 1
        assert (args["ratio"], args["width"], args["height"]) == ("1:1", 1024, 1024)
        admission = mcp_commands.take_image_admission(turn.chat_id, turn.project_id, args["_approved_image"])
        assert admission and admission.active() and admission.model == SUNBURST_EDIT and admission.max_usd == 0.04
        assert not admission.reference_free and args["refs"] == [attachment_id] and args["ref_modes"] == ["content"]
        assert admission.placement == mcp_commands.ImagePlacement(
            attachment_id if is_shape else "", asset_id, locator, digest, "garment-tab",
            sole_reference=True, ref_id=attachment_id)
        holder = "shape:studio-output"
        ACTIVE_TURNS[turn.chat_id].approved_image_receipts[(turn.project_id, holder)] = (
            mcp_commands.ApprovedImageReceipt("garment-tab", "ws:studio-job"))
        attempts.append(holder)
        return json.dumps({"ids": [holder], "submitted": True}), []

    monkeypatch.setattr(mcp_commands, "submit_command", canvas)
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_confirm_plan", start)
    monkeypatch.setattr(provider, "_mcp_call_tool", submit)
    gate = _PlanGate(turn.chat_id)
    opts = {"refs": [attachment_id], "ref_modes": ["content"], "ratio": "16:9"}
    step = _studio(count=2, **opts)  # Existing geometry preparation clamps each row to one image.
    refused = [
        [_studio(refs=["shape:wrong"], ref_modes=["content"])],
        [_studio(refs=[attachment_id], ref_modes=["style"])],
        [step, _studio("A second image", **opts)],
    ]
    for rows in refused:
        messages = await _dispatch(provider, run, turn, handle, gate, _call("quote_plan", {"steps": rows}))
        assert len(messages) == 1 and messages[0]["content"].startswith("[tool error]")
    assert not prices and not approvals and not attempts
    await _dispatch(provider, run, turn, handle, gate, _call("quote_plan", {"steps": [step]}, "quote"))
    saved = run.store.get_run(run.run_id)
    assert saved["goal"] == goal and saved["state"]["confirmed_image_quote"] == ["studio-approved", 1]
    run.store.release_lease(run.run_id, run.lease_owner)
    run = replace(run, lease_owner="studio-source-continue", input_image_source=None, goal=saved["goal"])
    assert run.store.acquire_lease(run.run_id, run.lease_owner, 60)
    run.load_persisted_counters(saved["state"])
    assert run.input_image_source == source
    turn = replace(turn, user_text="", goal_text="", attachments=[], resume_run_id=run.run_id,
                   lease_owner=run.lease_owner)
    gate = _PlanGate(turn.chat_id, run.confirmed_plan_scope)
    await _dispatch(provider, run, turn, handle, gate, _call("generate_image", step["arguments"], "generate"))
    await _dispatch(provider, run, turn, handle, gate,
                    _call("quote_plan", {"steps": [_studio("Another angle", **opts)]}, "extra"))
    assert prices == [SUNBURST_EDIT] and approvals == ["studio-approved"] and attempts == ["shape:studio-output"]
    assert not run.generated_choice and run.count_table_sent == {"studio-approved": 1}


@pytest.mark.parametrize("skill,preset_id", [("studio-model", "full"), ("product-website", "hero")])
@pytest.mark.parametrize("selection", ["registered", "editable-text", "unknown-id"])
async def test_authenticated_template_scope_survives_continue(bot_client, monkeypatch, skill, preset_id, selection):
    from dataclasses import replace

    from ComfyArt.api.bot_turns import QUEUED
    from ComfyArt.bot.agent_loop import current_preset_from_messages

    legacy_note = f"First make the requested image.\nOutput lock: template={preset_id}"
    run, turn, handle, _clock = await _run(bot_client, monkeypatch, project="trusted-template", goal=legacy_note)
    run.current_skill = skill
    body = {"skill": skill, "text": legacy_note, "lang": "en"}
    if selection != "editable-text":
        body["preset"] = {"id": preset_id if selection == "registered" else "unregistered",
                          "prompt": "Use the selected template."}
    response = await bot_client.post(f"/comfyart/bot/chats/{turn.chat_id}/send", json=body)
    assert response.status == 200 and (await response.json())["queued"]
    [entry] = QUEUED.pop(turn.chat_id)
    assert current_preset_from_messages([{"role": "user", "content": entry["provider_text"]}]) == preset_id
    assert entry["input_image_source"] is None
    expected = {"registered": preset_id, "editable-text": "", "unknown-id": "unregistered"}[selection]
    assert entry["source_preset_id"] == expected
    run.current_preset = preset_id
    run.source_preset_id = entry["source_preset_id"]
    run.checkpoint()
    saved = run.store.get_run(run.run_id)["state"]
    run.store.release_lease(run.run_id, run.lease_owner)
    run = replace(run, lease_owner="template-continuation", source_preset_id="")
    assert run.store.acquire_lease(run.run_id, run.lease_owner, 60)
    run.load_persisted_counters(saved)
    assert run.source_preset_id == expected
    turn = replace(turn, user_text="", goal_text="", resume_run_id=run.run_id, lease_owner=run.lease_owner)
    priced = []
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")

    async def price(*_args, **_kwargs):
        priced.append(skill)
        return None

    monkeypatch.setattr(provider, "_quote_steps", price)
    step = {"tool": "generate_image", "text": "Prepared output",
            "arguments": {"skill": skill, "prompt": "Prepared output", "count": 1, "preset": preset_id}}
    [result] = await _dispatch(provider, run, turn, handle, _PlanGate(turn.chat_id),
                               _call("quote_plan", {"steps": [step]}))
    if selection == "registered":
        assert priced == [skill]
    else:
        assert not priced and result["content"].startswith("[tool error]")


@pytest.mark.parametrize("source_saved", [True, False])
async def test_paused_upload_requirement_survives_a_newer_skill_chip(bot_client, monkeypatch, source_saved):
    import asyncio
    from dataclasses import replace

    from ComfyArt.api import bot_turns, chat_store, providers
    from ComfyArt.api.mcp_tools.canvas import missing_image_admission
    from ComfyArt.bot.local_llm import _run_image_source_policy

    run, turn, _handle, _clock = await _run(bot_client, monkeypatch, project="portrait-resume")
    run.requires_verified_image = True
    if source_saved:
        run.input_image_source = {
            "user": "default", "chat": turn.chat_id, "project": turn.project_id, "producer_stage": None,
            "uploaded": True, "digest": "a" * 64, "ref_id": "loose:0", "shape_id": "", "asset_id": "",
            "src": "/api/view?filename=portrait.png&type=input",
        }
    run.checkpoint(status="paused")
    run.store.release_lease(run.run_id, run.lease_owner)
    bot_turns.ACTIVE_TURNS.pop(turn.chat_id)
    chat_store.create_message(chat_id=turn.chat_id, role="user", blocks=[{
        "type": "skill", "name": "studio-model",
    }])
    monkeypatch.setattr(providers, "ensure_run_store", lambda: run.store)
    seen = asyncio.Future()

    async def on_start(_chat, _text, state, **options):
        seen.set_result((state, options))
    monkeypatch.setattr(bot_turns, "_run_turn", on_start)

    response = await bot_client.post(f"/comfyart/bot/runs/{run.run_id}/continue", json={"lang": "en"})
    assert response.status == 200
    state, options = await asyncio.wait_for(seen, 2)
    assert state.requires_verified_image
    assert options["input_image_source"] == run.input_image_source
    assert missing_image_admission(turn.chat_id)
    resumed = replace(run, requires_verified_image=False, input_image_source=None)
    resumed.load_persisted_counters(run.store.get_run(run.run_id)["state"])
    assert resumed.input_image_source == run.input_image_source
    assert _run_image_source_policy(resumed, "studio-model").delivery_count is None
