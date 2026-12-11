"""External MCP through the real browser price and supplier payload guards."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import folder_paths
import pytest

from ComfyArt.api import bot_asks, bot_turns, chat_store, paid_handoff, wavespeed
from ComfyArt.api.mcp_tools import canvas
from test_external_meta_placement import external_chat  # noqa: F401
from test_fallback_provider_handoff import _png


def reference_case():
    archive = os.environ.get("ORDERED_REFERENCE_ARCHIVE")
    if not archive:
        return "Keep the composition while applying the two other content references", .0594, [
            (f"ref-{index}.png", _png(color)) for index, color in enumerate(("red", "blue", "green"))
        ]
    case_path = Path(archive) / "qa/1082-person-swap-originals/receipt.json"
    case = json.loads(case_path.read_text())
    sources = []
    for row in case["source"]["references"]:
        original = (case_path.parent / row["path"]).resolve()
        content = original.read_bytes()
        assert sha256(content).hexdigest() == row["sha256"]
        sources.append((original.name, content))
    return case["frozen_brief"], case["payment"]["official_skill_usd"], sources


@pytest.mark.parametrize("scenario", [
    "stable", "ask-stable", "cancel", "changed-source", "reorder", "raised-price",
    "missing", "mixed-modes", "default", "expired-turn",
])
async def test_external_ordered_reference_approval(monkeypatch, external_chat, scenario):
    begin, call, _, pending, choose, _old_submitted = external_chat
    asking = scenario == "ask-stable"
    turn = begin(mode="ask" if asking else "auto")
    state = next(item for item in bot_turns.ACTIVE_TURNS.values() if item.message_id == turn)
    brief, expected_price, sources = reference_case()
    folder = Path(folder_paths.get_input_directory())
    folder.mkdir(parents=True, exist_ok=True)
    ids, paths, original_hashes, blocks = [], [], [], []
    for index, (name, content) in enumerate(sources):
        file = folder / name
        file.write_bytes(content)
        paths.append(file)
        original_hashes.append(sha256(content).hexdigest())
        alias = f"loose:{index}"
        ids.append(alias)
        blocks.append({"type": "image", "shape": alias, "name": name,
                       "url": f"/api/view?filename={name}&type=input"})
    chat_store.create_message(chat_id=state.chat_id, role="user", blocks=blocks)
    if scenario == "missing":
        paths[1].unlink()

    catalog = json.loads((Path(__file__).parent / "fixtures/wavespeed_catalog_subset.json").read_text())
    relays, quotes, exact_quotes, uploads, posts, statuses = [], [], [], [], [], []
    keys = []

    async def pricing(model, inputs):
        quotes.append({"model": model, "refs": len(inputs["images"])})
        return expected_price, "quote"

    async def reprice(_session, model, payload):
        exact_quotes.append({"model": model, "input": payload})
        return expected_price + .10 if scenario == "raised-price" else expected_price

    async def upload(_session, path, data=None, name=None):
        assert data is not None, "a protected call must upload the captured original bytes"
        uploads.append(sha256(data).hexdigest())
        return f"https://fixture.invalid/upload/{Path(path).name}"

    class FakeResponse:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        async def json(self, **_opts):
            return {"code": 200, "data": {"id": "approved-fixture-image"}}

    class FakeSupplier:
        def __init__(self, **_opts):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        def post(self, endpoint, *, json, allow_redirects):
            assert not allow_redirects and endpoint.startswith("https://fixture.invalid/api/v3/")
            posts.append({"model": endpoint.split("/api/v3/", 1)[1], "input": json})
            return FakeResponse()

    async def local_file_task(callback, *args, **kwargs):
        return callback(*args, **kwargs)

    monkeypatch.setattr(wavespeed.asyncio, "to_thread", local_file_task)
    monkeypatch.setattr(wavespeed, "catalog", AsyncMock(return_value=catalog))
    monkeypatch.setattr(wavespeed, "quote", pricing)
    monkeypatch.setattr(wavespeed, "_quote_provider_payload", reprice)
    monkeypatch.setattr(wavespeed, "_upload", upload)
    monkeypatch.setattr(wavespeed, "_base", lambda: "https://fixture.invalid")
    monkeypatch.setattr(wavespeed, "_headers", lambda: {})
    monkeypatch.setattr(wavespeed, "_submits", [])
    monkeypatch.setattr(wavespeed, "_jobs", {})
    monkeypatch.setattr(wavespeed.aiohttp, "ClientSession", FakeSupplier)

    async def run_browser(body):
        request = make_mocked_request("POST", "/comfyart/wavespeed/run")
        request.json = AsyncMock(return_value=body)
        return await wavespeed.wavespeed_run(request)

    async def relay(action, args, project, timeout, *, chat):
        assert action == "generate_image" and project == "p" and chat == state.chat_id
        ticket = args.get(paid_handoff.KEY)
        relays.append({"ticket": bool(ticket), "refs": args["refs"], "geometry": [args.get("width"), args.get("height")]})
        if not ticket:
            return {"ids": ["shape:unprotected-fixture"]}
        assert ticket["browser_approval"] is True and ticket["model"] == args["edit_model"]
        assert "require_confirmation" not in args
        keys.append(ticket["token"])
        fields = ("prompt", "width", "height", "ratio")
        inputs = {field: args[field] for field in fields if field in args}
        inputs.update(model=ticket["model"], feature="image_edit",
                      images=[f"{item.name} [input]" for item in paths])
        if ticket.get("resolution"):
            inputs["resolution"] = ticket["resolution"]
        carried = {paid_handoff.KEY: ticket["token"]}
        assert not quotes and not uploads and not posts
        first = await run_browser({**carried, "inputs": inputs})
        statuses.append(first.status)
        assert first.status == 409, first.text
        quote = json.loads(first.text)["error"]["confirm_usd"]
        assert quote == expected_price and not uploads and not posts
        if scenario == "cancel":
            return {"cancelled": True}
        if scenario == "changed-source":
            paths[1].write_bytes(paths[2].read_bytes())
        if scenario == "reorder":
            inputs["images"][0], inputs["images"][1] = inputs["images"][1], inputs["images"][0]
        if scenario == "expired-turn":
            begin()
        approved = {**carried, "inputs": {**inputs, "confirmed": True}, "confirmed_quote_usd": quote}
        second = await run_browser(approved)
        statuses.append(second.status)
        if scenario == "stable":
            statuses.append((await run_browser(approved)).status)
        if second.status == 200:
            return {"ids": ["shape:approved-fixture"], "status": "submitted"}
        return {"status": "failed", "submitted": False}

    monkeypatch.setattr(canvas, "submit_command", relay)
    modes = ["style", "content", "content"] if scenario == "mixed-modes" else ["content"] * 3
    arguments = {
        "prompt": brief, "skill": "external-portable-design-fixture",
        "count": 1, "ratio": "3:4", "width": 1536, "height": 2048,
        "refs": ids, "ref_modes": modes, "model": "google/nano-banana-2.1/text-to-image",
    }
    if scenario != "default":
        arguments["require_confirmation"] = True
    if asking:
        job = asyncio.create_task(call(turn, "generate_image", arguments))
        approval_id = await pending(bot_asks.RUN_APPROVAL_KIND)
        assert not quotes and not uploads and not posts
        assert "confirm_usd" not in bot_asks.PENDING[approval_id].spec
        await choose(approval_id, "run")
        result = await job
    else:
        result = await call(turn, "generate_image", arguments)

    evidence = {"scenario": scenario, "call_had_error": result.get("isError"), "relays": relays,
                "browser_statuses": statuses, "preflight_prices": quotes, "final_prices": exact_quotes,
                "uploaded_sha256": uploads, "fixture_posts": posts, "supplier_calls": 0}
    if directory := os.environ.get("ORDERED_REFERENCE_REPORT"):
        (Path(directory) / f"{scenario}.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
    assert all(key not in paid_handoff._pending for key in keys)
    if scenario == "default":
        assert len(relays) == 1 and not relays[0]["ticket"] and not quotes and not uploads and not posts
    elif scenario in {"missing", "mixed-modes"}:
        assert not relays and not quotes and not uploads and not posts
    else:
        assert len(relays) == 1 and relays[0]["ticket"], evidence
        assert len(quotes) == 1 and quotes[0]["refs"] == 3
        if scenario in {"stable", "ask-stable"}:
            assert statuses == ([409, 200, 400] if scenario == "stable" else [409, 200]), evidence
            assert uploads == original_hashes and posts == exact_quotes and len(posts) == 1
        else:
            assert not posts
            if scenario == "raised-price":
                assert statuses == [409, 400] and uploads == original_hashes and len(exact_quotes) == 1
            else:
                assert statuses == ([409] if scenario == "cancel" else [409, 400]), evidence
                assert not uploads and not exact_quotes
