"""Local Start binds delivered image-edit reference bytes and provider pricing."""

import json
from hashlib import sha256
from pathlib import Path
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import folder_paths
import pytest

from ComfyArt.api import gen_ledger, mcp, paid_handoff, wavespeed
from ComfyArt.api.mcp import BOT_CHAT_ID
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
from test_fallback_provider_handoff import _png, approved, owned_refs, run as browser_run  # noqa: F401
from test_local_placement_price import LOCAL_PENDING
from test_quote_resubmit_1144 import _run
from test_wavespeed import EDIT, T2I, uncurated, ws  # noqa: F401


@pytest.mark.parametrize("scenario", [
    "equal", "lower", "rise", "quote-bytes", "relay-bytes", "relay-missing", "relay-order", "modes",
    "expired", "503", "legacy-style", "legacy-structure", "legacy-base", "legacy-unowned",
    "normalized-single", "fresh-equal", "fresh-lower", "fresh-rise", "fresh-503", "fresh-bytes",
    "fresh-order", "fresh-expired",
])
async def test_local_placement_refs_keep_a_single_approved_submit(monkeypatch, ws, approved, owned_refs, scenario):
    _, handle, active = approved
    refs, _old_inputs, originals = owned_refs
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, active.chat_id, "meta-ads-creative-director")
    ws["prices"][EDIT] = .75
    image_paths = ["first.png [input]", "last.png [input]"]
    job = {"skill": "meta-ads-creative-director", "stage": 2, "model": T2I,
           "prompt": "Preserve the two products in this launch direction board.",
           "refs": refs["refs"], "ref_modes": ["content", "content"], "count": 1}
    if scenario == "legacy-style":
        job["ref_modes"] = ["style", "content"]
    elif scenario == "legacy-structure":
        job["ref_modes"] = ["canny", "content"]
    elif scenario == "legacy-base":
        job["base"] = refs["base"]
    elif scenario == "legacy-unowned":
        job["refs"] = ["shape:canvas-generated"]
        job["ref_modes"] = ["content"]
    elif scenario == "normalized-single":
        job["count"] = 2
    if scenario in ("503", "fresh-503"):
        ws["submit_responses"] = {EDIT: (503, {"data": {}}, {})}
    fresh = scenario.startswith("fresh-")
    final_price = 1.20 if fresh or scenario == "rise" else .68 if scenario == "lower" else .75
    events, requests, replies, uploaded, confirms = [], [], [], [], []
    upload = wavespeed._upload

    async def observe_upload(session, path, data=None, name=None):
        uploaded.append(sha256(data).hexdigest())
        return await upload(session, path, data, name)

    def replace_source():
        Path(folder_paths.get_input_directory(), "first.png").write_bytes(_png("green"))

    async def confirm(spec, *args, **kwargs):
        confirms.append(spec)
        if len(confirms) == 2:
            assert scenario == "rise" or fresh
            assert spec["price_state"] == "quote" and "120" in spec["total"]
            assert len(spec["lines"]) == 1 and spec["lines"][0]["source"] == "quote"
            assert len(ws["quotes"]) == 2 and ws["uploads"] == 2 and not ws["submits"]
            if scenario == "rise":
                return "cancel"
            spec["confirmation_id"] = "placement-ref-reprice"
            if scenario == "fresh-bytes":
                replace_source()
            elif scenario == "fresh-expired":
                spec["expires_at"] = 0
            ws["prices"][EDIT] = {"fresh-rise": 1.25, "fresh-lower": .85}.get(scenario, 1.20)
            return "start"
        spec["confirmation_id"] = "placement-ref-start"
        assert ws["quotes"][-1]["model_id"] == EDIT
        expected_refs = {"legacy-base": 3, "legacy-unowned": 1}.get(scenario, 2)
        assert len(ws["quotes"][-1]["input"]["images"]) == expected_refs
        assert no_media_activity()
        ws["prices"][EDIT] = final_price
        if scenario == "quote-bytes":
            replace_source()
        return "start"

    async def relay(action, args, project, timeout, *, chat):
        assert (action, project, chat) == ("generate_image", "p", turn.chat_id)
        requests.append(args)
        seal = args.get(paid_handoff.KEY)
        if scenario.startswith("legacy-"):
            assert seal is None
            return {"ids": ["shape:legacy-relay"], "model": EDIT}
        assert seal and seal["primary"] and seal["feature"] == "image_edit"
        assert seal["model"] == args["edit_model"] == EDIT
        if scenario == "relay-bytes":
            replace_source()
        if scenario == "relay-missing":
            Path(folder_paths.get_input_directory(), "first.png").unlink()
        if scenario == "expired":
            paid_handoff._pending[seal["token"]].expires_at = 0
        payload = {"feature": "image_edit", "model": args["edit_model"], "prompt": args["prompt"],
                   "width": args["width"], "height": args["height"], "images": image_paths,
                   "confirmed": True}
        if scenario == "relay-order" or (scenario == "fresh-order" and len(requests) == 2):
            payload["images"] = list(reversed(image_paths))
        if scenario == "modes":
            payload["prompt"] += " Use only the visual style of image 1."
        response = await browser_run(seal["token"], payload)
        body = json.loads(response.body)
        replies.append((response.status, body))
        if response.status == 200:
            return {"ids": ["shape:placed"], "model": EDIT}
        error = body["error"]
        if error["kind"] == "noTaskId":
            return dict(LOCAL_PENDING)
        return {"status": "failed", "submitted": False, "fallback_blocked": True, **error}

    async def call(_session, _endpoint, name, args):
        url = f"/comfyart/mcp?bot_chat={active.chat_id}&bot_turn={active.message_id}"
        request = make_mocked_request("POST", url)
        request.json = AsyncMock(return_value={"jsonrpc": "2.0", "id": "local", "method": "tools/call",
                                                "params": {"name": name, "arguments": args}})
        result = json.loads((await mcp.mcp_post(request)).body)["result"]
        return result["content"][0]["text"], []

    async def emit(event):
        events.append(event)

    def no_media_activity():
        return not ws["submits"] and ws["uploads"] == 0

    monkeypatch.setattr(mcp, "internal_request", lambda request: True)
    monkeypatch.setattr(mcp, "mcp_enabled", lambda: True)
    monkeypatch.setattr(canvas, "submit_command", relay)
    monkeypatch.setattr(wavespeed, "_upload", observe_upload)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", call)
    loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run}
    messages = []
    chat_token = BOT_CHAT_ID.set(active.chat_id)
    try:
        await provider._dispatch_tools(
            [{"id": "board", "function": {"name": "generate_image", "arguments": json.dumps(job)}}],
            session=None, turn=turn, emit=emit, handle=handle, messages=messages, done=[], lang="en",
            skill_cache={}, loop=loop,
            gate=_PlanGate(turn.chat_id), usage=None, llm_model="m",
        )
    finally:
        BOT_CHAT_ID.reset(chat_token)

    if scenario.startswith("legacy-"):
        assert len(requests) == 1 and not replies and no_media_activity()
        assert "reference_proof" not in run.confirmed_image_rows[0]
        return
    assert [proof["sha256"] for proof in run.confirmed_image_rows[0]["reference_proof"]] == [
        sha256(data).hexdigest() for data in originals[1:]]
    if scenario == "quote-bytes":
        assert not requests and not replies and no_media_activity()
        return

    if fresh:
        assert len(confirms) == 2
        assert run.confirmed_image_rows[0]["remaining"] == 0
        assert messages[-1]["tool_call_id"] == "board"
        assert len({event.id for event in events if event.t == "tool_use"
                    and event.name == "generate_image"}) == (1 if scenario == "fresh-expired" else 2)
        assert all(paid_handoff.KEY not in (event.input or {}) for event in events if event.t == "tool_use")
        assert replies[0][0] == 400 and replies[0][1]["error"]["kind"] == "approvedQuoteChanged"
        for request in requests:
            assert (await browser_run(request[paid_handoff.KEY]["token"])).status == 400
        sources = [sha256(data).hexdigest() for data in originals[1:]]
        if scenario in ("fresh-bytes", "fresh-order", "fresh-expired"):
            assert ws["uploads"] == 2 and uploaded == sources
            assert not ws["submits"] and not loop.get("submitted")
            return
        assert len(requests) == 2 and ws["uploads"] == 4 and uploaded == sources * 2
        assert len(ws["quotes"]) == 3
        first, second = (wire["input"] for wire in ws["quotes"][1:])
        assert first["images"] == ["https://cdn.test/up1.png", "https://cdn.test/up2.png"]
        assert second["images"] == ["https://cdn.test/up3.png", "https://cdn.test/up4.png"]
        assert {key: val for key, val in first.items() if key != "images"} == {
            key: val for key, val in second.items() if key != "images"}
        if scenario == "fresh-rise":
            assert not ws["submits"] and not loop.get("submitted")
            assert run.budget.used.credits == 0
        elif scenario == "fresh-503":
            assert ws["submits"] == [(EDIT, second)] and not loop.get("submitted")
            assert run.pending_stop.code == "error:paid_unconfirmed"
            (diagnostic,) = gen_ledger.failures()
            assert diagnostic["quoted_usd"] == 1.20 and diagnostic["cost_usd"] is None
            assert run.budget.used.credits == 0 and len(run.paid) == 1
        else:
            assert ws["submits"] == [(EDIT, second)] and len(loop["submitted"]) == 1
            assert run.budget.used.credits == ws["prices"][EDIT]
            assert run.quote_submit_charge["placement-ref-start"]["last"] == ""
        return

    (request,) = requests
    (status, body), = replies
    assert request["count"] == 1
    assert all(paid_handoff.KEY not in (event.input or {}) for event in events if event.t == "tool_use")
    token = request[paid_handoff.KEY]["token"]
    assert (await browser_run(token)).status == 400
    if scenario in ("relay-bytes", "relay-missing", "relay-order", "modes", "expired"):
        assert (status, body["error"]["kind"]) == (400, "approvedQuoteChanged")
        assert no_media_activity() and not uploaded and len(ws["quotes"]) == 1
        return

    assert ws["uploads"] == 2 and uploaded == [sha256(data).hexdigest() for data in originals[1:]]
    assert ws["quotes"][-1]["input"]["images"] == ["https://cdn.test/up1.png", "https://cdn.test/up2.png"]
    if scenario == "rise":
        assert len(confirms) == 2 and run.pending_stop.code == "user_stop:quote_declined"
        assert not loop.get("submitted")
        assert (status, body["error"]["kind"]) == (400, "approvedQuoteChanged")
        assert ws["submits"] == [] and run.budget.used.credits == 0
        return

    assert ws["submits"] == [(EDIT, ws["quotes"][-1]["input"])]
    if scenario == "503":
        assert status == 502 and run.pending_stop.code == "error:paid_unconfirmed"
        (diagnostic,) = gen_ledger.failures()
        assert diagnostic["quoted_usd"] == final_price and diagnostic["cost_usd"] is None
        assert diagnostic["possibly_billed"] is True and diagnostic["task_id"] is None
    else:
        assert status == 200 and run.budget.used.credits == final_price


def test_primary_handoff_ref_mode_cannot_be_removed_or_switched(approved, owned_refs):
    _, handle, active = approved
    refs, _, _ = owned_refs
    args = {"prompt": "Keep both references", "width": 2048, "height": 1152,
            "refs": refs["refs"], "ref_modes": ["content", "content"]}
    frame = paid_handoff.primary_frame(args)
    seals = paid_handoff.seal_references(paid_handoff.reference_paths(active.chat_id, args))
    assert not paid_handoff.primary_supported({**args, "count": 2})
    for changed in ([], ["style", "content"]):
        key = paid_handoff.issue(active.chat_id, handle, "", EDIT, .75, seals,
                                 frame=frame, ref_modes=tuple(args["ref_modes"]))
        try:
            with pytest.raises(paid_handoff.HandoffRefused):
                paid_handoff.forward(key, active.chat_id, "generate_image", "", EDIT, {**args, "ref_modes": changed})
        finally:
            paid_handoff.finish(key)
