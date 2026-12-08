"""Use overlapping local requests to verify each Canvas click retains its own approved price."""
import asyncio
import json
import os
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from ComfyArt.api import wavespeed
from test_wavespeed import T2I, uncurated, ws  # noqa: F401


async def test_canvas_approval_ceiling_is_isolated_between_overlapping_requests(ws, monkeypatch):
    import server

    ws["prices"][T2I] = 1.20
    reached_quote = asyncio.Event()
    release_low_cap = asyncio.Event()
    original_quote = wavespeed.quote

    async def hold_first_quote(model, inputs):
        if inputs.get("prompt") == "first canvas request" and not release_low_cap.is_set():
            reached_quote.set()
            await release_low_cap.wait()
        return await original_quote(model, inputs)

    monkeypatch.setattr(wavespeed, "quote", hold_first_quote)
    app = web.Application()
    app.router.add_routes(server.PromptServer.instance.routes)
    path = "/comfyart/wavespeed/run"

    def payload(prompt, cap):
        return {"inputs": {"feature": "text_to_image", "model": T2I,
                           "prompt": prompt, "confirmed": True}, "confirmed_quote_usd": cap}

    async with TestClient(TestServer(app)) as client:
        low = asyncio.create_task(client.post(path, json=payload("first canvas request", .62)))
        try:
            await asyncio.wait_for(reached_quote.wait(), 3)
            high = await client.post(path, json=payload("second canvas request", 1.2))
            assert high.status == 200, await high.text()
            assert (await high.json())["prompt_id"].startswith("ws:")
        finally:
            release_low_cap.set()
        denied = await low
        body = await denied.json()
        assert denied.status == 409, body
        assert body["error"]["quote_changed"] is True
        assert body["error"]["confirm_usd"] == 1.2
        assert [inputs["prompt"] for _, inputs in ws["submits"]] == ["second canvas request"]
        assert not ws["uploads"]

    result = {
        "older_approved_usd": .62, "separate_approved_usd": 1.2, "exact_usd": 1.2,
        "older_approval_http": 409, "separate_approval_http": 200,
        "quote_changed": True, "loopback_submissions": 1, "real_supplier_calls": 0,
        "submitted_prompt": "second canvas request", "uploads": 0,
    }
    Path(os.environ["CROSS_QUOTE_RECEIPT"]).write_text(json.dumps(result, indent=2) + "\n")
