"""Exact external CLI quote boundary through the real handlers and loopback supplier."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import folder_paths
import pytest

from ComfyArt.api import bot_asks, bot_turns, chat_store, mcp_commands, paid_handoff, wavespeed
from ComfyArt.api.mcp_tools import canvas
from test_external_meta_placement import GENERATION, external_chat  # noqa: F401
from test_fallback_provider_handoff import _png
from test_wavespeed import EDIT, MODELS, T2I, uncurated, ws  # noqa: F401
from server import PromptServer


@pytest.mark.parametrize("scenario", ["equal", "raise", "cancel", "unquoted-start", "forged-cap", "retry",
                                      "content-replaced", "refs-reversed", "placement-changed", "unsupported-style"])
async def test_external_content_quote(external_chat, ws, uncurated, monkeypatch, scenario):
    begin, call, placement, pending, choose, _unused = external_chat
    turn = begin(mode="ask")
    state = next(state for state in bot_turns.ACTIVE_TURNS.values() if state.message_id == turn)
    await placement(turn, "A")
    names = ("external-first", "external-last")
    paths = [Path(folder_paths.get_input_directory(), f"{name}.png") for name in names]
    paths[0].parent.mkdir(parents=True, exist_ok=True)
    originals = [_png(color) for color in ("red", "blue")]
    replacements = _png("green")
    locators = [f"/api/view?filename={name}.png&type=input" for name in names]
    for path, data in zip(paths, originals, strict=True):
        path.write_bytes(data)
    aliases = ["loose:0", "shape:external-linked"]
    chat_store.create_message(chat_id=state.chat_id, role="user", blocks=[
        {"type": "image", "shape": alias, "url": url}
        for alias, url in zip(aliases, locators, strict=True)
    ])
    # Keep the standard fake supplier and give its registered Edit exact-size support.
    # This config is synthetic and deliberately identical for all five cases.
    catalog = {}
    for row in MODELS:
        if row["model_id"] in (T2I, EDIT):
            catalog[row["model_id"]] = json.loads(json.dumps(row))
    catalog[EDIT]["api_schema"]["api_schemas"][0]["request_schema"]["properties"]["size"] = {"type": "string"}
    monkeypatch.setattr(wavespeed, "catalog", AsyncMock(return_value=catalog))
    monkeypatch.setattr(wavespeed, "needs_confirm", lambda price: True)
    ws["prices"][EDIT] = .75
    uploaded, evidence, browser_tasks = [], [], []
    upload = wavespeed._upload

    async def track_upload(session, path, data=None, name=None):
        uploaded.append(sha256(data if data is not None else Path(path).read_bytes()).hexdigest())
        return await upload(session, path, data, name)

    monkeypatch.setattr(wavespeed, "_upload", track_upload)

    async def run(payload):
        request = make_mocked_request("POST", "/comfyart/wavespeed/run")
        request.json = AsyncMock(return_value=payload)
        return await wavespeed.wavespeed_run(request)

    async def relay(action, args, project, timeout, *, chat):
        assert (action, project, chat) == ("generate_image", "p", state.chat_id)
        assert args["refs"] == [locators[0], aliases[1]]
        assert args["ref_modes"] == (["style", "content"] if scenario == "unsupported-style" else ["content", "content"])
        assert args["ratio"] == "4:5"
        assert args["width"] * 5 == pytest.approx(args["height"] * 4, abs=10)
        ticket = args.get(paid_handoff.KEY)
        if ticket:
            assert ticket["browser_approval"] is True and ticket["feature"] == "image_edit"
            assert ticket["model"] == args["edit_model"] == EDIT
        request_carry = {paid_handoff.KEY: ticket["token"]} if ticket else {}
        inputs = {key: args[key] for key in ("width", "height", "prompt", "ratio")}
        inputs.update(feature="image_edit", model=EDIT, images=[f"{name}.png [input]" for name in names])
        if scenario == "unquoted-start":
            response = await run({**request_carry, "inputs": {**inputs, "confirmed": True}, "confirmed_quote_usd": .75})
            evidence.append({"http_after_start": response.status, "provider_posts": len(ws["submits"]),
                             "provider_uploads": ws["uploads"], "ticket": bool(ticket)})
            return {"submitted": False}
        first = await run({**request_carry, "inputs": inputs})
        assert first.status == 409
        initial_quote = json.loads(first.body)["error"]["confirm_usd"]
        assert initial_quote == .75
        assert ws["uploads"] == 0 and not ws["submits"]
        if scenario == "cancel":
            evidence.append({"http_after_start": None, "provider_posts": 0, "provider_uploads": 0, "ticket": bool(ticket)})
            return {"cancelled": True}
        if scenario == "raise":
            ws["prices"][EDIT] = 1.20
        elif scenario == "content-replaced":
            paths[0].write_bytes(replacements)
        elif scenario == "refs-reversed":
            inputs["images"] = list(reversed(inputs["images"]))
        elif scenario == "placement-changed":
            await placement(turn, "B")
        approved = 1.2 if scenario == "forged-cap" else initial_quote
        confirm = {**request_carry, "inputs": {**inputs, "confirmed": True}, "confirmed_quote_usd": approved}
        second = await run(confirm)
        repeat_status = (await run(confirm)).status if scenario == "retry" else None
        match = args["width"], args["height"]
        evidence.append({"initial_status": first.status, "initial_cap_usd": initial_quote,
                         "http_after_start": second.status, "prepared_geometry": match, "ticket": bool(ticket),
                         "repeat_http": repeat_status,
                         "provider_uploads": ws["uploads"], "provider_posts": len(ws["submits"]),
                         "provider_prices": len(ws["quotes"]),
                         "exact_price_body_matches_post": bool(ws["submits"] and
                             ws["quotes"][-1]["input"] == ws["submits"][-1][1]),
                         "uploaded_sha256": uploaded,
                         "body": json.loads(second.body)})
        if second.status == 200:
            return {"ids": ["shape:fixture"], "status": "submitted"}
        return {"submitted": False, "status": "failed", "fallback_blocked": True}

    async def browser_command(command):
        result = await relay(command["action"], command["args"], command["project"], None, chat=command["chat"])
        response = make_mocked_request("POST", "/comfyart/mcp_command_result")
        response.json = AsyncMock(return_value={"command_id": command["id"], "ok": True, "result": result})
        assert (await mcp_commands.post_command_result(response)).status == 200

    def send(event, payload, client=None):
        if event != mcp_commands.COMMAND_EVENT:
            return
        assert event == mcp_commands.COMMAND_EVENT and client == "fixture-tab"
        browser_tasks.append(asyncio.create_task(browser_command(payload)))

    monkeypatch.setattr(canvas, "submit_command", mcp_commands.submit_command)
    monkeypatch.setattr(PromptServer.instance, "sockets", {"fixture-tab": object()}, raising=False)
    monkeypatch.setattr(PromptServer.instance, "send_sync", send, raising=False)
    monkeypatch.setattr(mcp_commands, "_pages", {})
    register = make_mocked_request("POST", "/comfyart/mcp_page")
    register.json = AsyncMock(return_value={"client_id": "fixture-tab", "project": "p"})
    assert (await mcp_commands.register_page(register)).status == 200
    modes = ["style", "content"] if scenario == "unsupported-style" else ["content", "content"]
    transport = asyncio.create_task(call(turn, "generate_image", {**GENERATION, "model": T2I,
        "refs": aliases, "ref_modes": modes, "ratio": "9:16"}))
    approval = await pending(bot_asks.RUN_APPROVAL_KIND)
    assert not ws["quotes"] and not ws["submits"] and ws["uploads"] == 0
    assert "confirm_usd" not in bot_asks.PENDING[approval].spec
    await choose(approval, "run")
    # Let mocked browser assertion exceptions surface without waiting for tool timeouts.
    for _ in range(200):
        if browser_tasks:
            await asyncio.gather(*browser_tasks)
            break
        await asyncio.sleep(0)
    outcome = await asyncio.wait_for(transport, 5)
    assert not outcome["isError"], outcome
    (receipt,) = evidence
    print("RECEIPT", json.dumps({"case": scenario, **receipt}, sort_keys=True))
    if scenario in ("equal", "retry", "unsupported-style"):
        assert receipt["http_after_start"] == 200 and receipt["provider_posts"] == 1
        assert receipt["exact_price_body_matches_post"]
        assert uploaded == [sha256(data).hexdigest() for data in originals]
        if scenario == "retry":
            assert receipt["repeat_http"] == 400
        elif scenario == "unsupported-style":
            assert not receipt["ticket"]
    elif scenario == "raise":
        assert receipt["http_after_start"] in (400, 409) and receipt["provider_posts"] == 0
        assert receipt["provider_prices"] == 2
    elif scenario == "cancel":
        assert receipt["provider_posts"] == 0 and receipt["provider_uploads"] == 0
    else:
        assert receipt["http_after_start"] in (400, 409) and receipt["provider_posts"] == 0
        assert receipt["provider_uploads"] == 0
