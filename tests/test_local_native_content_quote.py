"""A single-reference edit keeps the exact approved provider contract."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import folder_paths
import pytest

from ComfyArt.api import mcp, paid_handoff, wavespeed
from ComfyArt.api.mcp import BOT_CHAT_ID
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate, _quoted_native_content_key
from test_fallback_provider_handoff import _png, approved, owned_refs, run as browser_run  # noqa: F401
from test_quote_resubmit_1144 import _run
from test_wavespeed import ws  # noqa: F401


FLARE = "openai/gpt-image-2.6-flare/edit"
SEEDREAM = "bytedance/seedream-v5.0-pro/edit"


@pytest.mark.parametrize("frame", [{"ratio": "3:4", "resolution": "2k"}, {"width": 1536, "height": 2048}])
@pytest.mark.parametrize("modes,required,units,protected", [
    (["content", "content", "content"], True, 1, True),
    (["content", "content", "content"], False, 1, False),
    (["content", "style", "content"], True, 1, False),
    (["content"], True, 1, False),
    (["content", "content", "content"], True, 2, False),
])
def test_ordered_content_quote_scope(frame, modes, required, units, protected):
    args = {"prompt": "Edit the reference photographs", "refs": ["loose:0", "loose:1", "loose:2"],
            "ref_modes": modes, "count": units, **frame}
    key = ("generate_image", FLARE, json.dumps(args))
    quote = SimpleNamespace(lines=[SimpleNamespace(key=key, units=units)])
    result = _quoted_native_content_key(quote, True, require_confirmation=required)
    assert result == (key if protected else None)


@pytest.mark.parametrize("scenario", [
    "stable", "higher-price", "higher-price-start", "changed-reference", "changed-model", "mapped-tier-drift",
    "unowned", "implicit", "ordinary-quote", "multiple-rows",
])
@pytest.mark.parametrize("frame", [{"ratio": "3:4", "resolution": "2k"}, {"width": 1536, "height": 2048}],
                         ids=["aspect-and-tier", "pixel-dimensions"])
async def test_local_native_content_quote(monkeypatch, ws, approved, owned_refs, scenario, frame):
    _, handle, active = approved
    source, _, originals = owned_refs
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, active.chat_id, "gallery-field-card-qa")
    catalog = json.loads((Path(__file__).parent / "fixtures/wavespeed_catalog_subset.json").read_text())
    ws["prices"].update({FLARE: .1035, SEEDREAM: .08})
    plan = {"skill": "gallery-field-card-qa", "prompt": "Keep their face in a crayon portrait.",
            "refs": ["shape:unowned"] if scenario == "unowned" else [source["refs"][0]], "ref_modes": ["content"],
            "count": 1, **frame}
    confirms, relay_rows, browser_status, uploads = [], [], [], []
    original_upload = wavespeed._upload
    original_build_payload = wavespeed.build_payload

    async def track_upload(session, path, data=None, name=None):
        uploads.append(sha256(data).hexdigest() if data is not None else sha256(Path(path).read_bytes()).hexdigest())
        return await original_upload(session, path, data, name)

    async def build_payload(session, schema, inputs, model):
        payload = await original_build_payload(session, schema, inputs, model)
        if scenario == "mapped-tier-drift" and "ratio" in frame and any(str(image).startswith("https://cdn.test/")
                                                    for image in payload.get("images", [])):
            payload["resolution"] = "1k"
        return payload

    async def confirm(spec, *_args, **_kwargs):
        assert (spec["price_state"], len(spec["lines"])) == ("quote", 2 if scenario == "multiple-rows" else 1)
        confirms.append(spec["total"])
        if len(confirms) == 2:
            assert scenario in {"higher-price", "higher-price-start"} and not ws["submits"]
            if scenario == "higher-price":
                return "cancel"
            spec["confirmation_id"] = "native-reprice-start"
            return "start"
        assert len(ws["quotes"]) == 1 and not ws["submits"] and ws["uploads"] == 0
        spec["confirmation_id"] = "owned-native-start"
        if scenario in {"higher-price", "higher-price-start"}:
            ws["prices"][FLARE] = .17
        if scenario == "changed-reference":
            Path(folder_paths.get_input_directory(), "first.png").write_bytes(_png("green"))
        return "start"

    async def relay(action, args, project, timeout, *, chat):
        assert (action, project, chat) == ("generate_image", "p", active.chat_id)
        relay_rows.append(deepcopy(args))
        seal = args.get(paid_handoff.KEY, {})
        payload = {"feature": "image_edit", "prompt": args["prompt"],
                   "width": frame.get("width", 768), "height": frame.get("height", 1024),
                   "images": ["first.png [input]"], "confirmed": True}
        if scenario == "changed-model":
            payload["model"] = SEEDREAM
        elif args.get("edit_model"):
            payload["model"] = args["edit_model"]
        if scenario == "mapped-tier-drift" and "width" in frame:
            payload["width"] -= 64
        if args.get("edit_resolution"):
            payload["resolution"] = args["edit_resolution"]
        result = await browser_run(seal.get("token"), payload)
        browser_status.append(result.status)
        body = json.loads(result.body)
        if result.status == 200:
            return {"ids": ["shape:placed"], "model": payload.get("model")}
        return {"status": "failed", "submitted": False, "fallback_blocked": True, **body["error"]}

    async def call(_session, _endpoint, name, args):
        path = f"/comfyart/mcp?bot_chat={active.chat_id}&bot_turn={active.message_id}"
        request = make_mocked_request("POST", path)
        request.json = AsyncMock(return_value={"jsonrpc": "2.0", "id": "local", "method": "tools/call",
                                               "params": {"name": name, "arguments": args}})
        result = json.loads((await mcp.mcp_post(request)).body)["result"]
        return result["content"][0]["text"], []

    async def emit(_event):
        pass

    monkeypatch.setattr(mcp, "internal_request", lambda request: True)
    monkeypatch.setattr(mcp, "mcp_enabled", lambda: True)
    monkeypatch.setattr(wavespeed, "catalog", AsyncMock(return_value=catalog))
    monkeypatch.setattr(wavespeed, "_upload", track_upload)
    monkeypatch.setattr(wavespeed, "build_payload", build_payload)
    monkeypatch.setattr(canvas, "submit_command", relay)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", call)
    monkeypatch.setattr(provider, "_threshold", lambda: .05 if scenario == "ordinary-quote" else 10.0)
    options = dict(session=None, turn=turn, emit=emit, handle=handle, messages=[], done=[], lang="en",
                   skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
                   gate=_PlanGate(turn.chat_id), usage=None, llm_model="fixture")

    async def dispatch(tool, args):
        await provider._dispatch_tools(
            [{"id": tool, "function": {"name": tool, "arguments": json.dumps(args)}}], **options)

    token = BOT_CHAT_ID.set(active.chat_id)
    try:
        if scenario != "implicit":
            steps = [{"tool": "generate_image", "arguments": plan}]
            if scenario == "multiple-rows":
                steps.append({"tool": "generate_image", "arguments": {**plan, "prompt": "Show an alternative."}})
            await dispatch("quote_plan", {"require_confirmation": scenario != "ordinary-quote", "steps": steps})
        if scenario != "unowned":
            await dispatch("generate_image", plan)
        if scenario == "stable":
            await dispatch("generate_image", plan)
    finally:
        BOT_CHAT_ID.reset(token)

    assert ws["quotes"][0]["model_id"] == FLARE
    assert ws["quotes"][0]["input"]["resolution"] == "2k"
    if scenario == "multiple-rows" and "ratio" in frame:
        assert confirms and not relay_rows and not ws["submits"]
    elif scenario in {"implicit", "multiple-rows"} or (scenario == "ordinary-quote" and "width" in frame):
        [(model, _)] = ws["submits"]
        assert bool(confirms) == (scenario != "implicit")
        assert model == SEEDREAM and not relay_rows[0].get(paid_handoff.KEY)
    elif scenario in {"stable", "higher-price-start", "ordinary-quote"}:
        [(model, payload)] = ws["submits"]
        assert browser_status == ([400, 200] if scenario == "higher-price-start" else [200])
        assert model == FLARE and run.budget.used.credits == (.17 if scenario == "higher-price-start" else .1035)
        assert payload["aspect_ratio"] == "3:4" and payload["resolution"] == "2k"
        assert ws["quotes"][-1]["input"] == payload
        assert uploads == [sha256(originals[1]).hexdigest()] * len(browser_status)
        assert relay_rows[0]["edit_model"] == FLARE
        assert relay_rows[0].get("edit_resolution") == frame.get("resolution")
    else:
        assert not ws["submits"] and run.budget.used.credits == 0
        if scenario in {"changed-reference", "unowned"}:
            assert not relay_rows and not uploads
        if scenario == "unowned":
            assert not confirms
        if scenario == "changed-model":
            assert browser_status == [400] and not uploads
        if scenario == "higher-price":
            assert browser_status == [400] and confirms == ["11 credits", "17 credits"]
        if scenario == "mapped-tier-drift":
            assert browser_status == [400] and len(ws["quotes"]) == 1
