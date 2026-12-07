"""Ordinary reference edits carry the model and spend limit from their active Start."""
import json
from dataclasses import replace

import pytest

from ComfyArt.api.mcp_commands import take_image_admission
from ComfyArt.api.mcp_tools.canvas import approved_image_refusal
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
from test_generated_choice_1100 import _run


@pytest.mark.parametrize(
    ("count", "interruption"),
    [(1, ""), (2, ""), (1, "old_checkpoint"), (1, "model_changed"), (1, "row_model")],
)
async def test_confirmed_reference_edit_uses_only_its_approved_model(bot_client, monkeypatch, count, interruption):
    run, turn, handle, _ = await _run(bot_client, monkeypatch, project="reference-edit")
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/fixture")
    gate = _PlanGate(turn.chat_id)
    model = "fixture/quoted-edit"
    confirmations = []
    attempts = []

    async def price(_model, _inputs):
        return 0.03

    async def price_call(_name, _arguments):
        return 0.03

    async def confirm(spec, _turn, _handle, **_kwargs):
        spec["confirmation_id"] = f"start-{len(confirmations) + 1}"
        confirmations.append(spec["confirmation_id"])
        return "start"

    async def mcp(_session, _endpoint, name, arguments):
        assert name == "generate_image"
        admission = take_image_admission(turn.chat_id, turn.project_id, arguments["_approved_image"])
        assert admission is not None and admission.active()
        assert arguments["refs"] == ["shape:original"]
        assert arguments["count"] == count
        attempts.append((admission.model, admission.max_usd))
        if interruption == "model_changed" and len(attempts) == 1:
            return json.dumps(approved_image_refusal("approved_model_changed")), []
        return json.dumps({"ids": ["shape:output"], "submitted": True}), []

    async def emit(_event):
        pass

    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_threshold", lambda: 0.0)
    def route(_tool, arguments, *_position):
        if interruption == "row_model":
            assert arguments["model"] == "fixture/quoted-edit"
        return model, {}

    monkeypatch.setattr(provider, "_quote_route", route)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", mcp)
    run.pricer = price_call

    args = {"prompt": "Keep the same person in warm gray studio lighting.", "count": count,
            "refs": ["shape:original"], "ref_modes": ["content"]}
    steps = [{"text": "Studio portrait", "tool": "generate_image", "arguments": args}]
    if interruption == "row_model":
        steps[0]["model"] = "fixture/quoted-edit"
        args = {**args, "model": "fixture/quoted-edit"}

    async def dispatch(name, arguments, call_id):
        messages = []
        await provider._dispatch_tools(
            [{"id": call_id, "function": {"name": name, "arguments": json.dumps(arguments)}}],
            session=None, turn=turn, emit=emit, handle=handle, messages=messages, done=[], lang="en",
            skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
            gate=gate, usage=None, llm_model="fixture",
        )
        return messages

    await dispatch("quote_plan", {"steps": steps}, "quote-original")
    [row] = run.confirmed_image_rows
    assert row["routed_model"] == "fixture/quoted-edit"
    assert row["unit_price"] == 0.03

    state = run.state()
    if interruption == "old_checkpoint":
        [saved_row] = state["confirmed_image_rows"]
        saved_row.pop("routed_model")
        saved_row.pop("unit_price")
    run.store.release_lease(run.run_id, run.lease_owner)
    run = replace(run, lease_owner="restored-owner")
    assert run.store.acquire_lease(run.run_id, run.lease_owner, 60)
    run.load_persisted_counters(state)
    gate = _PlanGate(turn.chat_id, run.confirmed_plan_scope)

    model = "fixture/new-catalog-default"
    result = await dispatch("generate_image", args, "generation-original")
    if interruption in ("", "row_model"):
        assert attempts == [("fixture/quoted-edit", 0.03)]
        assert run.count_table_sent == {"start-1": count}
        assert confirmations == ["start-1"]
        return

    assert "Request a new quote" in result[-1]["content"]
    assert attempts == ([("fixture/quoted-edit", 0.03)] if interruption == "model_changed" else [])
    unchanged = await dispatch("generate_image", args, "generation-before-requote")
    assert len(attempts) == int(interruption == "model_changed")
    assert not any("ids" in str(message.get("content")) for message in unchanged)

    await dispatch("quote_plan", {"steps": steps}, "quote-replacement")
    assert confirmations == ["start-1", "start-2"]
    await dispatch("generate_image", args, "generation-replacement")
    assert attempts[-1] == ("fixture/new-catalog-default", 0.03)
    assert run.count_table_sent["start-2"] == count
