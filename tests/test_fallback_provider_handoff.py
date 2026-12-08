"""Browser-to-provider fallback approval checks using the loopback WaveSpeed fixture."""
import asyncio
import copy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

from aiohttp.test_utils import make_mocked_request
import folder_paths
from PIL import Image
import pytest

from ComfyArt.api import bot_turns, chat_store, paid_guard, paid_handoff, provider_admin, wavespeed
from ComfyArt.bot.providers import TurnHandle
from test_wavespeed import EDIT, T2I, uncurated, ws  # noqa: F401
from test_region_pasteback import fake_result, finish, noise, output, png

FAILED_MODEL = "bytedance/seedream-v5.0-pro"
INPUTS = {
    "feature": "text_to_image", "model": T2I, "prompt": "Fallback model handoff",
    "width": 1024, "height": 1024, "confirmed": True,
}


@pytest.fixture
def approved():
    chat_id = chat_store.create_chat(user="default", project="p", provider="local-llm")["id"]
    handle = TurnHandle()
    state = bot_turns._TurnState(handle, chat_id, "turn-original")
    bot_turns.ACTIVE_TURNS[chat_id] = state
    paid_guard.begin_turn(chat_id, text="Make a sample", provider_text="Make a sample",
                          message_id=state.message_id, lang="en")
    issued = []

    def approve(amount=.17, *, refs=None, model=T2I, rect_args=None):
        tool = "edit_region" if rect_args else "generate_image"
        args = rect_args or {"width": 1024, "height": 1024, "count": 1, **(refs or {})}
        sealed = paid_handoff.seal_references(paid_handoff.reference_paths(chat_id, args, tool))
        region = paid_handoff.plan_region(args, sealed[0]) if rect_args else None
        key = paid_handoff.issue(chat_id, handle, FAILED_MODEL, model, amount, sealed, region)
        issued.append(key)
        handoff = paid_handoff.forward(key, chat_id, tool, FAILED_MODEL, model, args)
        return handoff["token"]

    try:
        yield approve, handle, state
    finally:
        for key in issued:
            paid_handoff.finish(key)
        bot_turns.ACTIVE_TURNS.pop(chat_id, None)
        paid_guard.end_turn(chat_id)


async def run(key, inputs=INPUTS):
    request = make_mocked_request("POST", "/comfyart/wavespeed/run")
    async def body():
        return {"inputs": inputs, **({"_paid_handoff": key} if key is not None else {})}

    request.json = body
    return await wavespeed.wavespeed_run(request)


@pytest.mark.parametrize("amount, current", [(.17, .25), (0, .03), (.17, None)])
async def test_changed_or_missing_live_price_refuses_and_consumes_quote(ws, approved, amount, current):
    approve, _, _ = approved
    ws["prices"][T2I] = amount
    assert await wavespeed.quote(T2I, INPUTS) == (amount, "quote")
    key = approve(amount)
    ws["prices"][T2I] = current
    denied, replay = await run(key), await run(key)
    assert denied.status == replay.status == 400
    assert json.loads(denied.body)["error"]["kind"] == "fallbackQuoteChanged"
    assert len(ws["quotes"]) == 2  # one cached-card fixture and one fresh handoff, no replay quote
    assert not ws["submits"] and ws["uploads"] == 0


async def test_same_handoff_concurrent_requests_post_once_with_the_fresh_payload(ws, approved):
    approve, _, _ = approved
    ws["prices"][T2I] = .16
    key = approve()
    a, b = await asyncio.gather(run(key), run(key))
    assert sorted((a.status, b.status)) == [200, 400]
    [(model, payload)] = ws["submits"]
    assert ws["quotes"] == [{"model_id": model, "input": payload}]
    assert wavespeed._jobs["task1"]["quoted"] == .16


@pytest.mark.parametrize("edit", [
    {"model": "wavespeed-ai/z-image/turbo"},
    {"custom": "generate"},
    {"width": 1280},
    {"images": ["/api/view?filename=fixture.png"]},
    {"scenes": [{"prompt": "A storyboard"}]},
])
async def test_browser_substitution_does_not_reach_pricing_or_submit(ws, approved, edit):
    key = approved[0]()
    response = await run(key, {**INPUTS, **edit})
    assert response.status == 400
    assert not ws["quotes"] and not ws["submits"] and ws["uploads"] == 0


@pytest.mark.parametrize("interrupt", ["stop", "lease", "turn", "revoke", "provider", "placement"])
async def test_inflight_late_price_cannot_post_after_active_scope_changes(ws, approved, monkeypatch, interrupt):
    approve, handle, state = approved
    entered = asyncio.Event()
    release = asyncio.Event()

    async def price(*args):
        entered.set()
        await release.wait()
        return .17

    monkeypatch.setattr(wavespeed, "_quote_provider_payload", price)
    current_placement = "feed"
    if interrupt == "placement":
        key = paid_handoff.issue(state.chat_id, handle, "", T2I, .17, frame=paid_handoff.primary_frame(INPUTS),
                                 scope_current=lambda: current_placement == "feed")
        paid_handoff.forward(key, state.chat_id, "generate_image", "", T2I, INPUTS)
    else:
        key = approve()
    pending = asyncio.create_task(run(key))
    await asyncio.wait_for(entered.wait(), 3)
    if interrupt == "stop":
        handle.stop_requested = True
    elif interrupt == "lease":
        state.run_lease_check = lambda: False
    elif interrupt == "turn":
        bot_turns.ACTIVE_TURNS.pop(state.chat_id)
    elif interrupt == "revoke":
        paid_handoff.finish(key)
    elif interrupt == "placement":
        current_placement = "story"
    else:
        monkeypatch.setattr(provider_admin, "_tool_record", lambda tool: {
            "revision": 1, "active": {"primary": {"provider": "replicate"}},
        })
    release.set()
    reply = await pending
    assert reply.status == 400
    if interrupt == "placement":
        assert json.loads(reply.body)["error"]["kind"] == "approvedQuoteChanged"
        paid_handoff.finish(key)
    assert not ws["submits"] and ws["uploads"] == 0


async def test_provider_settings_cannot_redirect_a_wave_approval(ws, approved, monkeypatch):
    key = approved[0]()
    monkeypatch.setattr(provider_admin, "_snapshot", lambda inputs: {
        "passthrough": False, "primary": {"provider": "replicate"},
    })
    response = await run(key)
    assert response.status == 400
    assert json.loads(response.body)["error"]["kind"] == "fallbackQuoteChanged"
    assert not ws["submits"] and not ws["quotes"]


async def test_expired_handoff_or_wrong_user_cannot_trigger_pricing(ws, approved, monkeypatch):
    from ComfyArt.api import _common
    key = approved[0]()
    monkeypatch.setattr(_common, "request_user", lambda request: "another-user")
    assert (await run(key)).status == 400
    monkeypatch.setattr(_common, "request_user", lambda request: "default")
    monkeypatch.setattr(paid_handoff, "time", type("ExpiredClock", (), {"monotonic": lambda: float("inf")}))
    assert (await run(key)).status == 400
    assert not ws["quotes"] and not ws["submits"]


async def test_missing_provider_task_id_does_not_make_the_handoff_reusable(ws, approved):
    key = approved[0]()
    ws["prices"][T2I] = .17
    ws["no_id"] = True
    failed = await run(key)
    assert json.loads(failed.body)["error"]["kind"] == "noTaskId"
    assert (await run(key)).status == 400
    assert len(ws["submits"]) == len(ws["quotes"]) == 1


def _png(color):
    stream = BytesIO()
    Image.new("RGB", (8, 8), color).save(stream, "PNG", compress_level=0)
    return stream.getvalue()


@pytest.fixture
def owned_refs(approved):
    folder = Path(folder_paths.get_input_directory())
    folder.mkdir(parents=True, exist_ok=True)
    base, first, last = "base", "first", "last"
    locators = [f"/api/view?filename={name}.png&type=input" for name in (base, first, last)]
    roles = [base, first, last]
    original_bytes = tuple(_png(color) for color in ("red", "yellow", "blue"))
    for filename, data in zip(roles, original_bytes, strict=True):
        (folder / f"{filename}.png").write_bytes(data)
    refs = dict(base=locators[0], refs=["loose:1", "shape:linked"])
    msg_ids = ["shape:base", *refs["refs"]]
    chat_store.create_message(chat_id=approved[2].chat_id, role="user", blocks=[
        {"type": "image", "shape": ref_id, "url": locator}
        for ref_id, locator in zip(msg_ids, locators, strict=True)
    ])
    inputs = {**INPUTS, "feature": "image_edit", "model": EDIT, "images": [f"{role}.png [input]" for role in roles]}
    return refs, inputs, original_bytes


@pytest.mark.parametrize("typed", [True, False], ids=["typed-schema", "schema-without-explicit-type"])
async def test_ref_fallback_uploads_approved_bytes_and_quotes_the_same_ordered_payload(ws, approved, owned_refs,
                                                                                      monkeypatch, typed):
    refs, inputs, original = owned_refs
    uploaded = []
    upload = wavespeed._upload
    if not typed:
        catalog = copy.deepcopy(await wavespeed.catalog())
        images = catalog[EDIT]["api_schema"]["api_schemas"][0]["request_schema"]["properties"]["images"]
        images.pop("type")

        async def sparse_catalogue():
            return catalog

        monkeypatch.setattr(wavespeed, "catalog", sparse_catalogue)

    async def observe(session, path, data=None, name=None):
        uploaded.append(sha256(data).hexdigest())
        return await upload(session, path, data, name)

    monkeypatch.setattr(wavespeed, "_upload", observe)
    ws["prices"][EDIT] = .16
    key = approved[0](refs=refs, model=EDIT)
    assert (await run(key, inputs)).status == 200
    assert uploaded == [sha256(data).hexdigest() for data in original]
    [(picked, payload)] = ws["submits"]
    assert picked == EDIT and payload["images"] == [f"https://cdn.test/up{i}.png" for i in (1, 2, 3)]
    assert ws["quotes"] == [{"model_id": picked, "input": payload}]
    assert (await run(key, inputs)).status == 400


@pytest.mark.parametrize("change", ["bytes", "order", "source", "truncated", "override", "prep", "cap"])
async def test_ref_scope_changes_fail_before_any_upload_or_provider_post(ws, approved, owned_refs, monkeypatch, change):
    refs, inputs, original = owned_refs
    key = approved[0](refs=refs, model=EDIT)
    ws["prices"][EDIT] = .16
    if change == "bytes":
        file = Path(folder_paths.get_input_directory(), "first.png")
        prior = file.stat()
        replacement = _png("green")
        assert len(replacement) == len(original[1])
        file.write_bytes(replacement)
        os.utime(file, ns=(prior.st_atime_ns, prior.st_mtime_ns))
    elif change == "order":
        inputs["images"] = list(reversed(inputs["images"]))
    elif change == "source":
        inputs["images"][1] = "last.png [input]"
    elif change == "truncated":
        inputs["images"].pop()
    elif change == "override":
        inputs["params"] = {"images": ["last.png [input]"]}
    elif change == "prep":
        inputs["prep"] = ["color", None, None]
    else:
        catalog = copy.deepcopy(await wavespeed.catalog())
        catalog[EDIT]["api_schema"]["api_schemas"][0]["request_schema"]["properties"]["images"]["maxItems"] = 2

        async def smaller_schema():
            return catalog

        monkeypatch.setattr(wavespeed, "catalog", smaller_schema)
    result = await run(key, inputs)
    assert result.status == 400
    assert json.loads(result.body)["error"]["kind"] == "fallbackQuoteChanged"
    assert ws["uploads"] == 0 and not ws["submits"] and not ws["quotes"]


def test_only_delivered_image_urls_and_current_shape_ids_can_seed_a_reference_seal(approved, owned_refs):
    for ref in ("shape:unknown", "loose:2", "/api/view?filename=first.png&type=output", "https://example.com/a.png"):
        with pytest.raises(paid_handoff.HandoffRefused):
            paid_handoff.reference_paths(approved[2].chat_id, {"refs": [ref]})
    with pytest.raises(paid_handoff.HandoffRefused):
        paid_handoff.reference_paths(approved[2].chat_id, {"refs": ["loose:1"], "ref_modes": ["canny"]})


@pytest.fixture
def owned_region(approved):
    folder = Path(folder_paths.get_input_directory())
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "region-original.png"
    original = noise(600, 800)
    path.write_bytes(png(original))
    args = {"id": "shape:original", "x": 250, "y": 220, "width": 280, "height": 90, "prompt": "Make the selected area burgundy"}
    chat_store.create_message(chat_id=approved[2].chat_id, role="user", blocks=[
        {"type": "image", "shape": args["id"], "url": "/api/view?filename=region-original.png&type=input"},
    ])
    inputs = {"feature": "image_edit", "model": EDIT, "image": "region-original.png [input]", "confirmed": True,
              "region": {"x": 250, "y": 220, "w": 280, "h": 90}, "prompt": args["prompt"]}
    return path, original, args, inputs


async def test_region_fallback_posts_only_the_priced_crop_and_pastes_on_the_original(ws, approved, owned_region, monkeypatch):
    import numpy as np

    _, original, args, inputs = owned_region
    upload = wavespeed._upload
    crops = []

    async def inspect_crop(session, path, data=None, name=None):
        crops.append(data)
        return await upload(session, path, data, name)

    monkeypatch.setattr(wavespeed, "_upload", inspect_crop)
    fake_result(monkeypatch, np.full((512, 512, 3), 7, np.uint8))
    ws["prices"][EDIT] = .16
    key = approved[0](model=EDIT, rect_args=args)
    response = await run(key, inputs)
    assert response.status == 200
    group = json.loads(response.body)["prompt_id"].removeprefix("ws:")
    assert group == "pb-task1"
    box = {"x": 182, "y": 73, "w": 416, "h": 384}
    assert wavespeed._jobs[group]["box"] == box
    (image,) = crops
    assert np.array_equal(np.asarray(Image.open(BytesIO(image))), original[73:457, 182:598])
    [(model, payload)] = ws["submits"]
    assert model == EDIT and payload["images"] == ["https://cdn.test/up1.png"] and "mask_image" not in payload
    assert ws["quotes"] == [{"model_id": model, "input": payload}]
    mask = np.zeros(original.shape[:2], dtype=bool)
    mask[73:457, 182:598] = wavespeed.mask_array(wavespeed._jobs[group]["mask"]) > 0
    rendered = output(await finish(group))
    assert rendered.shape == original.shape
    assert np.array_equal(rendered[~mask], original[~mask])
    assert (rendered[260:270, 380:400] == 7).all()
    assert (await run(key, inputs)).status == 400 and len(ws["submits"]) == 1


@pytest.mark.parametrize("change", ["source-bytes", "region", "prompt", "mask", "price", "missing-receipt"])
async def test_region_fallback_rejects_changes_and_never_retries_unresolved_acceptance(ws, approved, owned_region, change):
    path, original, args, inputs = owned_region
    key = approved[0](model=EDIT, rect_args=args)
    ws["prices"][EDIT] = .16
    if change == "source-bytes":
        path.write_bytes(png(original[::-1]))
    elif change == "region":
        inputs["region"]["x"] += 1
    elif change == "prompt":
        inputs["prompt"] += " differently"
    elif change == "mask":
        inputs["mask"] = inputs["image"]
    elif change == "price":
        ws["prices"][EDIT] = .25
    elif change == "missing-receipt":
        ws["no_id"] = True
    response = await run(key, inputs)
    assert (await run(key, inputs)).status == 400
    assert json.loads(response.body)["error"]["kind"] == ("noTaskId" if change == "missing-receipt" else "fallbackQuoteChanged")
    assert len(ws["submits"]) == int(change == "missing-receipt")
    assert ws["uploads"] == len(ws["quotes"]) == int(change in {"price", "missing-receipt"})


async def test_raw_region_inputs_without_authorization_cannot_send_the_full_image(ws, owned_region):
    _, _, _, inputs = owned_region
    result = await run(None, inputs)
    assert result.status == 400
    assert json.loads(result.body)["error"]["kind"] == "fallbackQuoteChanged"
    assert not ws["submits"] and not ws["quotes"] and ws["uploads"] == 0
