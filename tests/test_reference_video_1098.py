"""Shared native reference video quotes and loopback provider admission."""
from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path

import pytest

from ComfyArt.api import chat_store, reference_video, wavespeed
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
from ComfyArt.bot.local_llm import LocalLlmProvider, _PLAN_REFUSE, _PlanGate
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from test_paid_gen_guard import _tc
from test_quote_resubmit_1144 import _run
import test_wavespeed as ws_tests
from test_wavespeed import uncurated, ws  # noqa: F401

WAN = "alibaba/wan-3.0/reference-to-video"
H3 = "wavespeed-ai/minimax-h3/reference-to-video"
KLING = "kwaivgi/kling-video-o3-std/reference-to-video"
CATALOG = json.loads((Path(__file__).parent / "fixtures/wavespeed_catalog_subset.json").read_text())
MODEL_CATALOG = {name: CATALOG[name] for name in (KLING, H3, WAN)}
MODEL_CATALOG[WAN]["api_schema"]["api_schemas"][0]["request_schema"]["properties"]["resolution"]["default"] = "720p"
SHAPE = "shape:source"
SOURCE = "/api/view?filename=m21.mp4&type=input"
ARGUMENTS = {
    "prompt": "<Video 1> is the base footage.", "skill": "anim-2d",
    "reference_videos": [SHAPE], "ratio": "1:1", "duration": 5, "generate_audio": False,
}


def _chat():
    chat = chat_store.create_chat(user="default", project="p-native", provider="local-llm")
    chat_store.create_message(chat_id=chat["id"], role="user", blocks=[
        {"type": "video", "url": SOURCE, "shape": SHAPE},
        {"type": "video", "url": "/api/view?filename=other.mp4&type=input", "shape": "shape:other"},
    ])
    return chat["id"]


@pytest.fixture
def video_catalog(monkeypatch):
    monkeypatch.setattr(ws_tests, "MODELS", [
        *[meta for meta in ws_tests.MODELS if meta["model_id"] not in MODEL_CATALOG],
        *MODEL_CATALOG.values(),
    ])
    monkeypatch.setattr(reference_video, "_relay_contracts", {})


def test_capability_selects_native_refs_and_optional_audio_controls():
    muted = reference_video.select(ARGUMENTS, MODEL_CATALOG)
    assert (muted["model"], muted["ratio"], muted["duration"], muted["generate_audio"]) == (WAN, "1:1", 5, False)
    assert muted["references"]["reference_videos"] == [SHAPE]
    no_audio = {k: v for k, v in ARGUMENTS.items() if k != "generate_audio"}
    assert reference_video.select(no_audio, MODEL_CATALOG)["model"] == H3
    assert reference_video.select(no_audio, MODEL_CATALOG)["generate_audio"] is None
    for changes in (
        {"model": H3}, {"reference_videos": ["shape:x"] * 6},
        {"ratio": "7:5"}, {"resolution": "960p"}, {"reference_videos": []},
        {"generate_audio": "false"}, {"first_frame": "shape:image"},
    ):
        model, payload = canvas.quote_route("generate_video", {**ARGUMENTS, **changes}, catalog=MODEL_CATALOG)
        assert not model and payload["param_blocked"]["submitted"] is False


@pytest.fixture
def local_billing_video(fresh_user_dir, billing_clip):
    import folder_paths
    source_dir = Path(folder_paths.get_input_directory())
    source_dir.mkdir(parents=True, exist_ok=True)
    (source_dir / "m21.mp4").write_bytes(billing_clip)
    (source_dir / "other.mp4").write_bytes(b"different loopback clip")


@pytest.fixture(scope="module")
def billing_clip(tmp_path_factory):
    import av

    path = tmp_path_factory.mktemp("referenced-video") / "video.mp4"
    with av.open(str(path), "w") as container:
        stream = container.add_stream("mpeg4", rate=24)
        stream.width = stream.height = 256
        stream.pix_fmt = "yuv420p"
        frame = av.VideoFrame(256, 256, "yuv420p")
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for index in range(121):
            frame.pts = index
            container.mux(stream.encode(frame))
        container.mux(stream.encode())
    return path.read_bytes()


@pytest.fixture
def browser_inputs(video_catalog, local_billing_video, monkeypatch):
    chat_id = _chat()
    monkeypatch.setitem(ACTIVE_TURNS, chat_id, _TurnState(TurnHandle(), chat_id, "video-turn"))
    plan = reference_video.prepare(ARGUMENTS, MODEL_CATALOG, chat_id)[reference_video.CONTRACT]
    return {
        "feature": reference_video.FEATURE, "model": plan["model"], "ratio": plan["ratio"],
        "_reference_video_holder": "shape:holder",
        "duration": plan["duration"], "resolution": plan["resolution"], "confirmed": True,
        "reference_videos": ["m21.mp4 [input]"], "params": {"generate_audio": False},
        "prompt": ARGUMENTS["prompt"], reference_video.CONTRACT: reference_video.sealed(plan, chat_id),
    }


async def test_approved_native_video_post_and_nonce_are_single_use(ws, browser_inputs):
    ws["prices"][WAN] = 0.99
    plan = browser_inputs[reference_video.CONTRACT]
    assert plan["price_cap_usd"] == 1.10
    assert await wavespeed.quote_detail(WAN, {reference_video.CONTRACT: plan}) == (1.10, "estimate", "list_price")
    assert ws["quotes"] == [] and ws["uploads"] == 0
    results = await asyncio.gather(wavespeed.submit(browser_inputs), wavespeed.submit(browser_inputs),
                                   return_exceptions=True)
    tasks = [result for result in results if isinstance(result, str)]
    errors = [result for result in results if isinstance(result, wavespeed.WaveSpeedError)]
    assert tasks == ["task1"] and len(errors) == 1 and errors[0].kind == "referenceVideoUnsupported"
    [(model, body)] = ws["submits"]
    assert model == WAN and ws["uploads"] == 1
    assert body == {
        "aspect_ratio": "1:1", "duration": 5, "resolution": plan["resolution"], "generate_audio": False,
        "reference_videos": ["https://cdn.test/up1.png"], "prompt": ARGUMENTS["prompt"],
    }
    assert ws["quotes"] == [{"model_id": WAN, "input": body}]
    claim = reference_video._relay_contracts[plan["seal"]]
    assert claim.posting and claim.repriced_usd == 0.99 and not claim.price_rejected
    assert wavespeed._jobs["task1"]["quoted"] == 0.99


@pytest.mark.parametrize("exact_price", [None, "invalid amount", 1.100001])
async def test_native_reprice_unavailable_or_above_cap_never_sends_a_job(ws, browser_inputs, exact_price):
    ws["prices"][WAN] = exact_price
    plan = browser_inputs[reference_video.CONTRACT]
    claim = reference_video._relay_contracts[plan["seal"]]
    with pytest.raises(wavespeed.WaveSpeedError) as exc:
        await wavespeed.submit(browser_inputs)
    assert "Nothing was submitted or charged" in str(exc.value)
    assert ws["uploads"] == 1 and ws["submits"] == []
    assert len(ws["quotes"]) == 1 and ws["quotes"][0]["input"]["reference_videos"] == ["https://cdn.test/up1.png"]
    assert claim.claimed and claim.price_rejected and not claim.posting and claim.repriced_usd is None
    with pytest.raises(wavespeed.WaveSpeedError):
        await wavespeed.submit(browser_inputs)
    assert len(ws["quotes"]) == 1 and ws["uploads"] == 1 and not ws["submits"]


async def test_unmapped_and_unreadable_reference_videos_remain_unpriced(ws, browser_inputs):
    chat_id = reference_video._relay_contracts[browser_inputs[reference_video.CONTRACT]["seal"]].chat_id
    scenarios = [({"resolution": "480p"}, "m21.mp4"), ({"reference_videos": ["shape:other"]}, "other.mp4")]
    for change, filename in scenarios:
        prepared = reference_video.prepare({**ARGUMENTS, **change}, MODEL_CATALOG, chat_id)
        plan = prepared[reference_video.CONTRACT]
        assert plan["price_cap_usd"] is None
        assert await wavespeed.quote_detail(WAN, {reference_video.CONTRACT: plan}) == (None, "unpriced", "")
        with pytest.raises(wavespeed.WaveSpeedError):
            await wavespeed.submit({**browser_inputs, "resolution": plan["resolution"],
                                    "reference_videos": [f"{filename} [input]"],
                                    reference_video.CONTRACT: reference_video.sealed(plan, chat_id)})
    assert ws["quotes"] == [] and ws["uploads"] == 0 and ws["submits"] == []


async def test_unprofiled_native_video_preserves_existing_quote_and_submit(ws, browser_inputs):
    ws["prices"][H3] = 0.39
    original = browser_inputs[reference_video.CONTRACT]
    chat_id = reference_video._relay_contracts[original["seal"]].chat_id
    args = {field: value for field, value in ARGUMENTS.items() if field != "generate_audio"}
    plan = reference_video.prepare(args, MODEL_CATALOG, chat_id)[reference_video.CONTRACT]
    assert plan["model"] == H3 and "price_profile" not in plan and "price_cap_usd" not in plan
    quoted = await wavespeed.quote_detail(H3, {reference_video.CONTRACT: plan, **reference_video.priced_fields(plan)})
    assert quoted == (0.39, "quote", "live")
    inputs = {**browser_inputs, "model": H3, "resolution": plan["resolution"], "params": {},
              reference_video.CONTRACT: reference_video.sealed(plan, chat_id)}
    assert await wavespeed.submit(inputs) == "task1"
    [(model, body)] = ws["submits"]
    assert model == H3 and body["reference_videos"] == ["https://cdn.test/up1.png"]
    assert len(ws["quotes"]) == ws["uploads"] == 1
    assert ws["quotes"][0]["input"]["reference_videos"] == ["ref-1"]
    assert wavespeed._jobs["task1"]["quoted"] == 0.39


@pytest.mark.parametrize("case", ["ref", "audio", "model", "tier", "alternate", "forged", "override", "cap", "declined"])
async def test_approved_native_video_mutations_stop_before_upload(ws, browser_inputs, case):
    inputs = copy.deepcopy(browser_inputs)
    if case == "ref":
        inputs["reference_videos"] = ["other.mp4 [input]"]
    elif case == "audio":
        inputs["params"]["generate_audio"] = True
    elif case == "model":
        inputs["model"] = H3
    elif case == "tier":
        inputs["duration"] = 6
    elif case == "alternate":
        inputs["scenes"] = [{"prompt": "other route", "duration": 5}]
    elif case == "forged":
        inputs[reference_video.CONTRACT]["generate_audio"] = True
        inputs["params"]["generate_audio"] = True
    elif case == "override":
        inputs["params"]["reference_videos"] = ["other.mp4 [input]"]
    elif case == "cap":
        inputs[reference_video.CONTRACT]["price_cap_usd"] = 2.0
    elif case == "declined":
        inputs["confirmed"] = False
    with pytest.raises(wavespeed.WaveSpeedError) as exc:
        await wavespeed.submit(inputs)
    assert exc.value.kind == "referenceVideoUnsupported"
    assert ws["uploads"] == 0 and ws["submits"] == [] and ws["quotes"] == []


@pytest.mark.parametrize("scenario", ["same", "changed-ref", "changed-audio", "catalog-drift", "implicit"])
async def test_only_the_canonical_native_video_start_can_dispatch(monkeypatch, local_billing_video, scenario):
    chat = _chat()
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, chat, "anim-2d")
    sent = []
    quoted = []
    confirmed = []
    tool_results = []
    catalog = dict(MODEL_CATALOG)

    async def fake_catalog():
        return catalog

    async def price(model, inputs):
        quoted.append((model, inputs))
        return await wavespeed.quote_detail(model, inputs)

    async def confirm(spec, _turn, _handle, **_kwargs):
        spec["confirmation_id"] = "reference-video-start"
        confirmed.append(spec)
        assert not sent
        return "start"

    async def invoke(_session, _endpoint, name, args):
        assert name == "generate_video"
        sent.append(args)
        return '{"ids":["shape:holder"],"submitted":true,"status":"submitted"}', []

    async def emit(event):
        if event.t == "tool_result" and event.name == "generate_video":
            tool_results.append(event.text)

    monkeypatch.setattr(reference_video, "catalog", fake_catalog)
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", invoke)
    run.pricer = provider._price_call
    gate = _PlanGate(chat)

    async def dispatch(*calls):
        return await provider._dispatch_tools(
            list(calls), session=None, turn=turn, emit=emit, handle=TurnHandle(), messages=[],
            done=[], lang="zh", skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
            gate=gate, usage=None, llm_model="m",
        )

    if scenario != "implicit":
        await dispatch(_tc("quote", "quote_plan", {"steps": [
            {"tool": "generate_video", "text": "转绘源视频", "arguments": ARGUMENTS},
        ]}))
        assert not sent
    call = dict(ARGUMENTS)
    if scenario == "changed-ref":
        call["reference_videos"] = ["shape:other"]
    elif scenario == "changed-audio":
        call["generate_audio"] = True
    elif scenario == "catalog-drift":
        catalog[WAN] = copy.deepcopy(catalog[WAN])
        catalog[WAN]["api_schema"]["api_schemas"][0]["request_schema"]["properties"].pop("generate_audio")
    await dispatch(_tc("video", "generate_video", call))
    if scenario in ("same", "implicit"):
        assert len(sent) == 1 and sent[0]["model"] == WAN
        restored_scope = run.confirmed_plan_scope
        assert restored_scope is not None and restored_scope["keys"] == []
        await dispatch(_tc("new-tool-id", "generate_video", call))
        assert len(sent) == 1 and tool_results[-1] == _PLAN_REFUSE["zh"]
    else:
        assert sent == []
        assert tool_results[-1] == _PLAN_REFUSE["zh"] or json.loads(tool_results[-1])["submitted"] is False
    assert len(confirmed) == 1
    assert confirmed[0]["price_state"] == "estimate"
    assert "110" in confirmed[0]["total"]
    assert quoted and all(model == WAN for model, _ in quoted)
    assert quoted[0][1][reference_video.CONTRACT]["generate_audio"] is False


@pytest.mark.parametrize("phase", ["early-success", "early-cancel", "posting-cancel", "bad-receipt", "wrong-holder", "wrong-task", "accepted"])
async def test_reference_video_relay_revokes_and_uses_trusted_handoff(browser_inputs, monkeypatch, phase):
    plan = browser_inputs[reference_video.CONTRACT]
    issued = reference_video._relay_contracts[plan["seal"]]
    active = []

    async def reply(*_args, **_kwargs):
        active.append(reference_video.claim(plan))
        if phase in ("posting-cancel", "bad-receipt", "wrong-holder", "wrong-task", "accepted"):
            active[-1].mark_posting("shape:holder")
        if phase in ("bad-receipt", "wrong-holder", "wrong-task", "accepted"):
            issued.task = "task1"
        if phase in ("early-cancel", "posting-cancel"):
            return {"cancelled": True, "submitted": False}
        if phase == "bad-receipt":
            return {"ids": ["shape:alien"], "submitted": False, "charged": False, "status": "failed"}
        return {"ids": ["shape:alien" if phase == "wrong-holder" else "shape:holder"],
                "task_id": "unrelated" if phase == "wrong-task" else "task1"}

    monkeypatch.setattr(canvas, "submit_command", reply)
    result = await canvas._relay_reference_video("generate_video", {}, 0, plan)
    if phase == "early-success":
        assert result["submitted"] is False and not result.get("possibly_billed")
    elif phase == "early-cancel":
        assert result["cancelled"] is True and not result.get("possibly_billed")
    elif phase == "accepted":
        assert result["ids"] == ["shape:holder"]
    else:
        assert result["status"] == "unknown" and result["possibly_billed"] is True
    with pytest.raises(reference_video.ReferenceVideoRefused):
        active[-1].mark_posting("shape:holder")
    assert plan["seal"] not in reference_video._relay_contracts


@pytest.mark.parametrize("stop", ["user-stop", "replacement-turn"])
async def test_stop_or_replacement_after_media_preparation_prevents_post(ws, browser_inputs, monkeypatch, stop):
    issued = reference_video._relay_contracts[browser_inputs[reference_video.CONTRACT]["seal"]]
    prepare = wavespeed._prepare
    uploading = asyncio.Event()
    release = asyncio.Event()

    async def blocked(*args, **kwargs):
        uploading.set()
        await release.wait()
        return await prepare(*args, **kwargs)

    monkeypatch.setattr(wavespeed, "_prepare", blocked)
    pending = asyncio.create_task(wavespeed.submit(browser_inputs))
    await asyncio.wait_for(uploading.wait(), 2)
    if stop == "user-stop":
        issued.turn.handle.stop_requested = True
    else:
        monkeypatch.setitem(ACTIVE_TURNS, issued.chat_id, _TurnState(TurnHandle(), issued.chat_id, "new-turn"))
    release.set()
    with pytest.raises(wavespeed.WaveSpeedError) as exc:
        await pending
    assert exc.value.kind == "referenceVideoUnsupported"
    assert ws["submits"] == [] and not issued.posting


async def test_stop_during_exact_reprice_withholds_the_job(ws, browser_inputs, monkeypatch):
    issued = reference_video._relay_contracts[browser_inputs[reference_video.CONTRACT]["seal"]]
    ws["prices"][WAN] = 0.99
    real_reprice = wavespeed._reprice_reference_video

    async def reprice_and_stop(*args):
        amount = await real_reprice(*args)
        issued.turn.handle.stop_requested = True
        return amount

    monkeypatch.setattr(wavespeed, "_reprice_reference_video", reprice_and_stop)
    with pytest.raises(wavespeed.WaveSpeedError):
        await wavespeed.submit(browser_inputs)
    assert len(ws["quotes"]) == ws["uploads"] == 1 and not ws["submits"] and not issued.posting


@pytest.mark.parametrize("external, new_control", [(True, False), (True, True), (False, True)])
async def test_native_contract_does_not_grant_direct_access(monkeypatch, fresh_user_dir, external, new_control):
    from ComfyArt.api.mcp_tools._context import MCP_EXTERNAL

    calls = []

    async def relay(action, args, _fallback, _timeout):
        calls.append((action, args))
        return {"ids": ["shape:generic"]}

    handler = canvas._relay("generate_video")
    monkeypatch.setattr(canvas, "_relay_run", relay)
    token = MCP_EXTERNAL.set(external)
    chat_token = BOT_CHAT_ID.set(_chat())
    try:
        args = ARGUMENTS if new_control else {k: v for k, v in ARGUMENTS.items() if k != "generate_audio"}
        result = await handler(args)
    finally:
        MCP_EXTERNAL.reset(token)
        BOT_CHAT_ID.reset(chat_token)
    if external and not new_control:
        assert result["ids"] == ["shape:generic"]
        assert calls == [("generate_video", args)]
    else:
        assert result["submitted"] is False
        assert calls == []


def test_managed_native_conversion_does_not_default_geometry_or_unbound_roles(fresh_user_dir):
    chat_id = _chat()
    for field in ("ratio", "duration"):
        with pytest.raises(reference_video.ReferenceVideoRefused):
            reference_video.prepare({k: v for k, v in ARGUMENTS.items() if k != field}, MODEL_CATALOG, chat_id)
    with pytest.raises(reference_video.ReferenceVideoRefused):
        reference_video.prepare({**ARGUMENTS, "reference_images": ["shape:unattached"]}, MODEL_CATALOG, chat_id)


async def test_installed_wavespeed_http_route_checks_owner_and_passes_native_inputs(ws, bot_client, browser_inputs):
    ws["prices"][WAN] = 0.15
    wrong_owner = await bot_client.post("/comfyart/wavespeed/run", json={"inputs": browser_inputs},
                                        headers={"Comfy-User": "alice"})
    assert wrong_owner.status == 400
    assert ws["uploads"] == 0 and ws["submits"] == []
    response = await bot_client.post("/comfyart/wavespeed/run", json={"inputs": browser_inputs},
                                     headers={"Comfy-User": "default"})
    assert response.status == 200, await response.text()
    assert await response.json() == {"prompt_id": "ws:task1"}
    [(model, body)] = ws["submits"]
    assert model == WAN and body["generate_audio"] is False
    assert len(body["reference_videos"]) == 1 and ws["uploads"] == 1


@pytest.mark.parametrize("tool", ["generate_video", "quote_plan"])
@pytest.mark.parametrize("audio", [{}, {"generate_audio": False}])
@pytest.mark.parametrize("message_only", [False, True])
async def test_active_source_video_skill_cannot_price_or_submit_without_a_source(
    monkeypatch, fresh_user_dir, tool, audio, message_only
):
    chat = chat_store.create_chat(user="default", project="p-empty-video", provider="local-llm")["id"]
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, chat, "anim-2d")
    result_blocks = []

    async def unexpected(*_args, **_kwargs):
        pytest.fail("source-free conversion reached catalog, pricing, confirmation, or MCP")

    async def emit(event):
        if event.t == "tool_result":
            result_blocks.append((event.name, json.loads(event.text)))

    monkeypatch.setattr(reference_video, "catalog", unexpected)
    monkeypatch.setattr(provider, "_price_one", unexpected)
    monkeypatch.setattr(provider, "_models_for", unexpected)
    monkeypatch.setattr(provider, "_confirm_plan", unexpected)
    monkeypatch.setattr(provider, "_mcp_call_tool", unexpected)
    # Omitting or changing the skill argument cannot override the selected source-only workflow.
    args = {"prompt": "Restyle the missing footage", "skill": "another-video-skill", **audio}
    if tool == "quote_plan":
        args = {"steps": [{"tool": "generate_video", "text": "Restyle", "arguments": args}]}
    messages = [{"role": "user", "content": "Use the ComfyArt skill 'anim-2d' for this task"}] if message_only else []
    done = []
    await provider._dispatch_tools(
        [_tc("source-missing", tool, args)], session=None, turn=turn, emit=emit,
        handle=TurnHandle(), messages=messages, done=done, lang="zh", skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": None if message_only else run},
        gate=_PlanGate(chat), usage=None, llm_model="m",
    )
    assert result_blocks == [(tool, reference_video.source_needed())]
    assert not done
    assert run.paid == {}


async def test_direct_mcp_source_video_skill_needs_an_attached_source(monkeypatch):
    from ComfyArt.api.mcp_tools._context import MCP_EXTERNAL

    async def unexpected(*_args, **_kwargs):
        pytest.fail("missing source video reached the legacy relay")

    monkeypatch.setattr(canvas, "_relay_run", unexpected)
    handler = canvas._relay("generate_video")
    token = MCP_EXTERNAL.set(True)
    try:
        result = await handler({"skill": "anim-2d", "prompt": "Convert the missing footage"})
    finally:
        MCP_EXTERNAL.reset(token)
    assert result == reference_video.source_needed()


@pytest.fixture
def mixed_style_inputs(browser_inputs):
    import folder_paths
    from PIL import Image

    plan = browser_inputs[reference_video.CONTRACT]
    chat = reference_video._relay_contracts[plan["seal"]].chat_id
    folder = Path(folder_paths.get_input_directory())
    styles = [("primary.png", "#0c2d50"), ("secondary.png", "#d5bb31")]
    for name, color in styles:
        Image.new("RGB", (256, 256), color).save(folder / name)
    shapes = [f"shape:{name}" for name, _ in styles]
    chat_store.create_message(chat_id=chat, role="user", blocks=[
        {"type": "image", "url": f"/api/view?filename={name}&type=input", "shape": shape}
        for shape, (name, _) in zip(shapes, styles, strict=True)
    ])
    return chat, shapes, [f"{name} [input]" for name, _ in styles]


@pytest.mark.parametrize("count", [1, 2])
@pytest.mark.parametrize("exact_price", [0.99, None, 1.100001])
async def test_mixed_reference_price_cap_and_actual_payload(ws, browser_inputs, mixed_style_inputs, monkeypatch, count, exact_price):
    chat, shapes, paths = mixed_style_inputs
    raw = {**ARGUMENTS, "reference_images": shapes[:count]}
    plan = reference_video.prepare(raw, MODEL_CATALOG, chat)[reference_video.CONTRACT]
    assert await wavespeed.quote_detail(WAN, {reference_video.CONTRACT: plan}) == (1.10, "estimate", "list_price")
    assert ws["uploads"] == 0 and not ws["quotes"] and not ws["submits"]
    inputs = {**browser_inputs, "reference_images": paths[:count],
              reference_video.CONTRACT: reference_video.sealed(plan, chat)}
    changed = {**inputs, "reference_images": list(reversed(paths[:count])) if count == 2 else paths[1:]}
    with pytest.raises(wavespeed.WaveSpeedError):
        await wavespeed.submit(changed)
    assert ws["uploads"] == 0 and not ws["quotes"] and not ws["submits"]

    uploads = []
    upload = wavespeed._upload

    async def record_upload(session, path, *args, **kwargs):
        uploads.append(Path(path).name)
        return await upload(session, path, *args, **kwargs)

    monkeypatch.setattr(wavespeed, "_upload", record_upload)
    ws["prices"][WAN] = exact_price
    if exact_price == 0.99:
        first, repeat = await asyncio.gather(wavespeed.submit(inputs), wavespeed.submit(inputs), return_exceptions=True)
        assert sum(result == "task1" for result in (first, repeat)) == 1
        assert sum(isinstance(result, wavespeed.WaveSpeedError) for result in (first, repeat)) == 1
    else:
        with pytest.raises(wavespeed.WaveSpeedError, match="above the confirmed limit"):
            await wavespeed.submit(inputs)
        assert ws["submits"] == []
    [actual_quote] = ws["quotes"]
    actual_payload = actual_quote["input"]
    assert actual_quote["model_id"] == WAN
    assert ws["uploads"] == count + 1
    assert uploads == ["primary.png", "secondary.png"][:count] + ["m21.mp4"]
    assert actual_payload["reference_videos"] == [f"https://cdn.test/up{count + 1}.png"]
    assert actual_payload["reference_images"] == [f"https://cdn.test/up{i}.png" for i in range(1, count + 1)]
    assert actual_payload["generate_audio"] is False
    if exact_price == 0.99:
        assert ws["submits"] == [(WAN, actual_payload)]
    with pytest.raises(wavespeed.WaveSpeedError):
        await wavespeed.submit(inputs)
    assert len(ws["quotes"]) == 1


@pytest.mark.parametrize("change", [{"duration": 6}, {"ratio": "16:9"}, {"resolution": "480p"},
                                     {"reference_videos": [SHAPE, SHAPE]},
                                     {"reference_images": ["shape:primary.png"] * 3}])
def test_unverified_mixed_reference_scope_is_unpriced(mixed_style_inputs, change):
    chat, shapes, _ = mixed_style_inputs
    args = {**ARGUMENTS, "reference_images": shapes, **change}
    plan = reference_video.prepare(args, MODEL_CATALOG, chat)[reference_video.CONTRACT]
    assert plan["price_cap_usd"] is None


def test_video_only_cap_sums_two_ordered_sources(video_catalog, local_billing_video):
    import av
    import folder_paths

    path = Path(folder_paths.get_input_directory()) / "other.mp4"
    with av.open(str(path), "w") as container:
        stream = container.add_stream("mpeg4", rate=24)
        stream.width = stream.height = 16
        stream.pix_fmt = "yuv420p"
        frame = av.VideoFrame(16, 16, "yuv420p")
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for index in range(48):
            frame.pts = index
            container.mux(stream.encode(frame))
        container.mux(stream.encode())

    chat = _chat()
    refs = ["shape:other", SHAPE]
    plan = reference_video.prepare(
        {**ARGUMENTS, "reference_videos": refs}, MODEL_CATALOG, chat
    )[reference_video.CONTRACT]
    assert plan["references"]["reference_videos"] == refs
    assert plan["sources"]["reference_videos"] == [
        "/api/view?filename=other.mp4&type=input", SOURCE,
    ]
    assert plan["price_cap_usd"] == 1.30  # ceil(2 + 121/24) + 5 output seconds


@pytest.mark.parametrize(("extension", "price_cap"), [("png", 1.10), ("jpg", None), ("missing", None)])
def test_mixed_cap_checks_same_image_source_format(
    video_catalog, local_billing_video, extension, price_cap,
):
    import folder_paths
    from PIL import Image

    name = "missing.png" if extension == "missing" else f"style.{extension}"
    if extension != "missing":
        Image.new("RGB", (32, 32), "navy").save(Path(folder_paths.get_input_directory()) / name)
    chat = _chat()
    source = f"/api/view?filename={name}&type=input"
    refs = ["shape:first-style", "shape:second-style"]
    chat_store.create_message(chat_id=chat, role="user", blocks=[
        {"type": "image", "url": source, "shape": ref} for ref in refs
    ])
    plan = reference_video.prepare(
        {**ARGUMENTS, "reference_images": refs}, MODEL_CATALOG, chat
    )[reference_video.CONTRACT]
    assert plan["references"]["reference_images"] == refs
    assert plan["sources"]["reference_images"] == [source, source]
    assert plan["price_cap_usd"] == price_cap


def test_queued_loose_video_cannot_replace_delivered_source(video_catalog, local_billing_video):
    chat = _chat()
    alias = "loose:0"
    chat_store.create_message(chat_id=chat, role="user", blocks=[
        {"type": "video", "url": SOURCE, "shape": alias},
    ])
    chat_store.create_message(chat_id=chat, role="user", status="queued", blocks=[
        {"type": "video", "url": "/api/view?filename=other.mp4&type=input", "shape": alias},
    ])
    plan = reference_video.prepare(
        {**ARGUMENTS, "reference_videos": [alias]}, MODEL_CATALOG, chat
    )[reference_video.CONTRACT]
    assert plan["sources"]["reference_videos"] == [SOURCE]
    assert plan["price_cap_usd"] == 1.10


@pytest.mark.parametrize("tool", ["quote_plan", "generate_video"])
async def test_unusable_style_inputs_do_not_offer_start(monkeypatch, local_billing_video, tool):
    import folder_paths
    from PIL import Image

    chat = _chat()
    Image.new("RGB", (32, 32), "navy").save(Path(folder_paths.get_input_directory()) / "style.jpg")
    refs = ["shape:primary", "shape:secondary"]
    chat_store.create_message(chat_id=chat, role="user", blocks=[
        {"type": "image", "url": "/api/view?filename=style.jpg&type=input", "shape": ref} for ref in refs
    ])
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, chat, "atelier-import")
    events = []

    async def catalog():
        return MODEL_CATALOG

    async def unexpected(*args, **kwargs):
        pytest.fail("Unusable video references reached pricing, Start or submission")

    async def emit(event):
        if event.t == "tool_result":
            events.append(json.loads(event.text))

    monkeypatch.setattr(reference_video, "catalog", catalog)
    for method in ("_price_one", "_confirm_plan", "_mcp_call_tool"):
        monkeypatch.setattr(provider, method, unexpected)
    args = {**ARGUMENTS, "skill": "atelier-import", "reference_images": refs}
    if tool == "quote_plan":
        args = {"steps": [{"tool": "generate_video", "text": "Restyle", "arguments": args}]}
    await provider._dispatch_tools(
        [_tc("style", tool, args)], session=None, turn=turn, emit=emit, handle=TurnHandle(),
        messages=[], done=[], lang="en", skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=_PlanGate(chat), usage=None, llm_model="m",
    )
    result, = events
    assert result["submitted"] is False and result["fallback_blocked"] is True
    assert "PNG" in result["error"] and not result.get("start")
    assert not run.paid


def test_mixed_video_keeps_history_aliases_in_requested_order(mixed_style_inputs):
    from ComfyArt.api.bot_turns import loose_src_map

    chat, _, paths = mixed_style_inputs
    first, second = [f"/api/view?filename={path.removesuffix(' [input]')}&type=input" for path in paths]
    for url in (first, second):
        chat_store.create_message(chat_id=chat, role="user", blocks=[
            {"type": "image", "url": url, "shape": "loose:0"},
        ])
    aliases = loose_src_map(chat, history=True)
    earlier = next(key for key, url in aliases.items() if url == first)
    plan = reference_video.prepare(
        {**ARGUMENTS, "reference_images": ["loose:0", earlier]}, MODEL_CATALOG, chat
    )[reference_video.CONTRACT]
    assert plan["price_cap_usd"] == 1.10
    assert plan["sources"]["reference_images"] == [second, first]
    assert plan["sources"]["reference_videos"] == [SOURCE]
