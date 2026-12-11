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


@pytest.mark.parametrize("scenario", [
    "same", "changed-ref", "changed-audio", "catalog-drift", "implicit",
    "expired", "expired-without-new-id", "cancelled", "explicit-confirmation",
])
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
        confirmed.append(spec)
        assert not sent
        if scenario in ("expired", "expired-without-new-id") and len(confirmed) == 1:
            spec["confirmation_id"] = "expired-video-card"
            return "expired"
        if scenario == "cancelled":
            return "cancel"
        if scenario != "expired-without-new-id":
            spec["confirmation_id"] = "reference-video-start"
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
        await dispatch(_tc("quote", "quote_plan", {
            "steps": [{"tool": "generate_video", "text": "转绘源视频", "arguments": ARGUMENTS}],
            **({"require_confirmation": True} if scenario == "explicit-confirmation" else {}),
        }))
        assert not sent
    accepted = scenario in ("same", "implicit", "expired", "explicit-confirmation")
    if scenario in ("cancelled", "expired-without-new-id"):
        assert not gate.strict and run.confirmed_plan_scope is None
        assert len(confirmed) == (2 if scenario == "expired-without-new-id" else 1)
        return
    call = dict(ARGUMENTS)
    if scenario == "changed-ref":
        call["reference_videos"] = ["shape:other"]
    elif scenario == "changed-audio":
        call["generate_audio"] = True
    elif scenario == "catalog-drift":
        catalog[WAN] = copy.deepcopy(catalog[WAN])
        catalog[WAN]["api_schema"]["api_schemas"][0]["request_schema"]["properties"].pop("generate_audio")
    await dispatch(_tc("video", "generate_video", call))
    if accepted:
        assert len(sent) == 1 and sent[0]["model"] == WAN
        restored_scope = run.confirmed_plan_scope
        assert restored_scope is not None and restored_scope["keys"] == []
        await dispatch(_tc("new-tool-id", "generate_video", call))
        assert len(sent) == 1 and tool_results[-1] == _PLAN_REFUSE["zh"]
    else:
        assert sent == []
        assert tool_results[-1] == _PLAN_REFUSE["zh"] or json.loads(tool_results[-1])["submitted"] is False
    assert len(confirmed) == (2 if scenario == "expired" else 1)
    if scenario == "expired":
        assert [spec["confirmation_id"] for spec in confirmed] == ["expired-video-card", "reference-video-start"]
    assert confirmed[0]["price_state"] == "estimate"
    assert "110" in confirmed[0]["total"]
    assert quoted and all(model == WAN for model, _ in quoted)
    assert quoted[0][1][reference_video.CONTRACT]["generate_audio"] is False



@pytest.mark.parametrize("lang", ["zh", "en"])
@pytest.mark.parametrize("entry", ["quote_plan", "generate_video"])
async def test_reference_video_format_notice_precedes_confirmation(monkeypatch, mixed_style_inputs, lang, entry):
    import folder_paths
    from PIL import Image

    chat, refs, _ = mixed_style_inputs
    folder = Path(folder_paths.get_input_directory())
    Image.new("RGB", (48, 32), "#906d43").save(folder / "primary.png", "JPEG")
    args = {**ARGUMENTS, "reference_images": refs}
    frozen = reference_video.prepare(args, MODEL_CATALOG, chat)[reference_video.CONTRACT]
    assert frozen["price_cap_usd"] is None
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn, run = _run(provider, chat, "anim-2d")
    gate = _PlanGate(chat)
    events = []
    confirmation_attempts = []

    async def fake_catalog():
        return MODEL_CATALOG

    async def price(model, inputs):
        return await wavespeed.quote_detail(model, inputs)

    async def confirm(spec, *_args, **_kwargs):
        confirmation_attempts.append(spec)
        return "cancel"

    async def invoke(*_args, **_kwargs):
        pytest.fail("A format refusal reached the generation tool")

    async def emit(event):
        events.append(event)

    monkeypatch.setattr(reference_video, "catalog", fake_catalog)
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", invoke)
    run.pricer = provider._price_call

    call = ({"steps": [{"tool": "generate_video", "text": "Convert source video", "arguments": args}]}
            if entry == "quote_plan" else args)
    await provider._dispatch_tools(
        [_tc("format-refusal", entry, call)], session=None, turn=turn, emit=emit,
        handle=TurnHandle(), messages=[], done=[], lang=lang, skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run}, gate=gate, usage=None, llm_model="m",
    )
    assert confirmation_attempts == []
    assert not gate.keys and run.confirmed_plan_scope is None and not run.paid
    [notice] = [event.text for event in events if event.t == "notify"]
    [result] = [event for event in events if event.t == "tool_result" and event.name == entry]
    assert result.is_error and notice in result.text
    assert "JPEG" in notice and "PNG" in notice
    assert ("重新报价" if lang == "zh" else "request a new quote") in notice
    assert ("未提交" if lang == "zh" else "Nothing was submitted") in notice


async def test_reference_video_format_refusal_excludes_only_the_blocked_quote_key(mixed_style_inputs):
    import folder_paths
    from PIL import Image

    from ComfyArt.bot.plan_quote import build_quote

    chat, refs, _ = mixed_style_inputs
    folder = Path(folder_paths.get_input_directory())
    Image.new("RGB", (48, 32), "#906d43").save(folder / "primary.png", "JPEG")
    invalid, qualified = [
        reference_video.prepare({**ARGUMENTS, "reference_images": selected}, MODEL_CATALOG, chat)
        for selected in (refs, refs[1:])
    ]
    priced = []

    async def price(model, inputs):
        priced.append(inputs[reference_video.CONTRACT]["references"]["reference_images"])
        return await wavespeed.quote_detail(model, inputs)

    async def models():
        pytest.fail("A typed native call tried to use a fallback model")

    token = BOT_CHAT_ID.set(chat)
    try:
        quote = await build_quote(
            [{"tool": "generate_video", "text": "Native video", "arguments": args}
             for args in (invalid, qualified)], "en", threshold=0.5, pricer=price, models_for=models,
            router=lambda tool, args: canvas.quote_route(tool, args, catalog=MODEL_CATALOG),
        )
    finally:
        BOT_CHAT_ID.reset(token)

    assert quote.ask and priced == [refs[1:]]
    refused, ready = quote.lines
    assert refused.reason == reference_video.IMAGE_FORMAT_REFUSED and refused.units == 0
    assert "JPEG" in refused.text and "PNG" in refused.text
    assert ready.source == "estimate" and ready.units == 1
    assert quote.keys == [ready.key]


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
@pytest.mark.parametrize("explicit", [False, True])
async def test_active_source_video_skill_cannot_price_or_submit_without_a_source(
    monkeypatch, fresh_user_dir, tool, audio, message_only, explicit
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
        args = {"steps": [{"tool": "generate_video", "text": "Restyle", "arguments": args}],
                "require_confirmation": explicit}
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
    assert reference_video.image_format_refusal(plan) is None



def test_queued_reference_does_not_rebind_a_prepared_video_quote(mixed_style_inputs):
    from ComfyArt.bot.plan_quote import canon_key

    chat, shapes, _paths = mixed_style_inputs
    primary = "/api/view?filename=primary.png&type=input"
    secondary = "/api/view?filename=secondary.png&type=input"
    chat_store.create_message(
        chat_id=chat, role="user", blocks=[{"type": "image", "url": primary, "shape": "loose:0"}])
    args = {**ARGUMENTS, "reference_images": ["loose:0", shapes[1]]}
    before = reference_video.prepare(args, MODEL_CATALOG, chat)
    assert before[reference_video.CONTRACT]["sources"]["reference_images"] == [primary, secondary]
    queued = chat_store.create_message(
        chat_id=chat, role="user", status="queued",
        blocks=[{"type": "image", "url": secondary, "shape": "loose:0"}])
    during = reference_video.prepare(args, MODEL_CATALOG, chat)
    assert during == before
    assert during[reference_video.CONTRACT]["price_cap_usd"] == 1.10

    chat_store.update_message(chat, queued["id"], status="done")
    replacement = reference_video.prepare(args, MODEL_CATALOG, chat)
    assert replacement[reference_video.CONTRACT]["sources"]["reference_images"] == [secondary, secondary]
    assert canon_key("generate_video", replacement, plan=True) != canon_key("generate_video", before, plan=True)



@pytest.mark.parametrize("when", ["before_validation", "after_validation"])
async def test_changed_png_bytes_cannot_use_an_approved_native_quote(
    ws, browser_inputs, mixed_style_inputs, monkeypatch, when
):
    import folder_paths
    from PIL import Image

    chat, shapes, media = mixed_style_inputs
    args = {**ARGUMENTS, "reference_images": shapes}
    original = reference_video.prepare(args, MODEL_CATALOG, chat)[reference_video.CONTRACT]
    sealed = reference_video.sealed(original, chat)
    first_image = Path(folder_paths.get_input_directory()) / "primary.png"

    def replace_image():
        Image.new("RGB", (256, 256), "#b84456").save(first_image)

    if when == "before_validation":
        replace_image()
        replacement = reference_video.prepare(args, MODEL_CATALOG, chat)[reference_video.CONTRACT]
        assert replacement["sources"] == original["sources"]
        assert replacement["source_sha256"] != original["source_sha256"]
    else:
        validate = reference_video.validate_provider_inputs

        def validate_then_replace(*args):
            validate(*args)
            replace_image()

        monkeypatch.setattr(reference_video, "validate_provider_inputs", validate_then_replace)

    with pytest.raises(wavespeed.WaveSpeedError):
        await wavespeed.submit({**browser_inputs, "reference_images": media, reference_video.CONTRACT: sealed})
    assert ws["uploads"] == 0 and not ws["quotes"] and not ws["submits"]


@pytest.mark.parametrize("currency", [None, "", False, "EUR"])
async def test_native_reprice_demands_an_explicit_usd_amount(monkeypatch, currency):
    from types import SimpleNamespace

    class Reply:
        async def __aenter__(self):
            return SimpleNamespace(status=200)

        async def __aexit__(self, *_args):
            return False

    async def quote(_response):
        return {"code": 200, "data": {"currency": currency, "discounted_price": 0.99}}

    monkeypatch.setattr(wavespeed, "_json", quote)
    assert await wavespeed._reprice_reference_video(
        SimpleNamespace(post=lambda *_args, **_kwargs: Reply()), WAN, {"duration": 5}
    ) is None


async def test_native_reprice_rechecks_the_run_lease_before_provider_post(ws, browser_inputs, monkeypatch):
    from time import time
    from ComfyArt.api.run_store_sqlite import SqliteRunStore
    from ComfyArt.bot.agent_loop import RunContext

    original = browser_inputs[reference_video.CONTRACT]
    initial = reference_video._relay_contracts[original["seal"]]
    chat = initial.chat_id
    store = SqliteRunStore()
    run_id, owner = "native-before-submit", "original-process"
    store.create_run(run_id=run_id, chat_id=chat, message_id="video-turn", mode="interactive", goal="Convert clip")
    assert store.acquire_lease(run_id, owner, 60)
    from types import SimpleNamespace
    row = store.get_run(run_id)
    run = SimpleNamespace(store=store, run_id=run_id, lease_owner=owner,
                          owner_id=row["owner_id"], workspace_id=row["workspace_id"])
    initial.turn.run_lease_check = lambda: RunContext.has_live_lease(run)
    sealed = reference_video.sealed(initial.plan, chat)
    assert store.get_run(run_id)["lease_expires_at"] > time()

    async def price_after_takeover(*_args):
        store.release_lease(run_id, owner)
        assert store.acquire_lease(run_id, "next-process", 60)
        return 0.99

    monkeypatch.setattr(wavespeed, "_reprice_reference_video", price_after_takeover)
    with pytest.raises(wavespeed.WaveSpeedError) as rejected:
        await wavespeed.submit({**browser_inputs, reference_video.CONTRACT: sealed})
    assert rejected.value.kind == "referenceVideoUnsupported"
    assert ws["uploads"] == 1 and ws["submits"] == []
    assert not reference_video._relay_contracts[sealed["seal"]].posting


async def test_native_timeout_reports_a_known_task_for_reconciliation(ws, browser_inputs, monkeypatch):
    from ComfyArt.api import gen_ledger

    plan = browser_inputs[reference_video.CONTRACT]
    ws["prices"][WAN] = 0.99

    async def submit_then_timeout(*_args, **_kwargs):
        assert await wavespeed.submit(browser_inputs) == "task1"
        raise asyncio.TimeoutError("Browser did not receive the accepted task")

    monkeypatch.setattr(canvas, "submit_command", submit_then_timeout)
    result = await canvas._relay_reference_video("generate_video", {}, 0, plan)
    assert gen_ledger.run("task1")
    assert result["status"] == "unknown" and result["task_id"] == "task1"
    assert result["possibly_billed"] and result["fallback_blocked"] and "ids" not in result
    assert len(ws["submits"]) == 1
