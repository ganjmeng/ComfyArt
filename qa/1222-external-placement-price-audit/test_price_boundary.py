"""Offline boundary checks using actual JSON-RPC placement and WaveSpeed HTTP handlers."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from ComfyArt.api import bot_asks, wavespeed
from ComfyArt.api.mcp_tools import canvas
from test_external_meta_placement import external_chat, GENERATION  # noqa: F401
from test_wavespeed import MODELS, T2I


@pytest.mark.parametrize(("case", "new_price", "expected_status", "expected_posts"), [
    ("external-cached-up", 1.2, 409, 0),
    ("external-expired-up", 1.2, 409, 0),
    ("external-unchanged", .75, 200, 1),
    ("stage-approved-up", 1.2, 409, 0),
])
async def test_final_price_uses_the_approved_stage_cap(
        external_chat, monkeypatch, case, new_price, expected_status, expected_posts):
    begin, call, placement, pending, choose, _submitted = external_chat
    rate = .75
    prices, posts, observations = [], [], []
    monkeypatch.setattr(wavespeed, "_quotes", {})
    monkeypatch.setattr(wavespeed, "_headers", lambda: {})
    monkeypatch.setattr(wavespeed, "has_key", lambda: True)
    monkeypatch.setattr(wavespeed, "load_curated", lambda: {})
    monkeypatch.setattr(wavespeed, "needs_confirm", lambda _price: True)
    monkeypatch.setattr(wavespeed, "catalog", AsyncMock(return_value={m["model_id"]: m for m in MODELS}))

    class Response:
        status = 200

        def __init__(self, body):
            self.body = body

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            pass

        async def json(self, **_kwargs):
            return self.body

    class Supplier:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            pass

        def post(self, url, *, json, **_kwargs):
            if url.endswith("/model/price"):
                prices.append({"price": rate, "body": json})
                return Response({"code": 200, "data": {
                    "discounted_price": rate, "currency": "USD", "model_id": json["model_id"],
                }})
            assert url.endswith("/api/v3/" + T2I)
            posts.append(json)
            return Response({"data": {"id": "offline-stage-2"}})

    monkeypatch.setattr(wavespeed.aiohttp, "ClientSession", Supplier)

    async def run(payload):
        return await wavespeed.wavespeed_run(SimpleNamespace(json=AsyncMock(return_value=payload), headers={}))

    async def final_relay(action, args, _project, _timeout, *, chat):
        nonlocal rate
        assert action == "generate_image" and chat
        assert (args["ratio"], args["width"], args["height"]) == ("16:9", 2048, 1152)
        job = {"feature": "text_to_image", "model": T2I,
               **{key: args[key] for key in ("prompt", "ratio", "width", "height")}}
        retry = {"inputs": {**job, "confirmed": True}}
        if case == "stage-approved-up":
            # Locally authorized plan reaches provider through planBypassNow's confirmed-only body.
            assert await wavespeed.quote(T2I, job) == (.75, "quote")
        else:
            first = await run({"inputs": job})
            assert first.status == 409 and not posts
            assert json.loads(first.body)["error"]["confirm_usd"] == .75
            retry["confirmed_quote_usd"] = .75
        if case == "external-expired-up":
            for key, (amount, stamp) in wavespeed._quotes.items():
                wavespeed._quotes[key] = amount, stamp - wavespeed.QUOTE_TTL - 1
        rate = new_price
        response = await run(retry)
        observations.append((response.status, json.loads(response.body)))
        return {"ids": ["shape:fixture"]} if response.status == 200 else {"submitted": False}

    monkeypatch.setattr(canvas, "submit_command", final_relay)
    turn = begin(mode="ask")
    await placement(turn, "A")
    request = asyncio.create_task(call(turn, "generate_image", {**GENERATION, "stage": 2, "ratio": "4:5"}))
    approval = await pending(bot_asks.RUN_APPROVAL_KIND)
    assert not posts and not prices
    assert "confirm_usd" not in bot_asks.PENDING[approval].spec
    await choose(approval, "run")
    assert not (await request)["isError"]
    [(status, body)] = observations
    print(json.dumps({"case": case, "status": status, "result": body, "prices": prices, "posts": posts}, sort_keys=True))
    assert (status, len(posts)) == (expected_status, expected_posts)
    if posts:
        assert posts[0]["size"] in ("2048*1152", "2048x1152")
