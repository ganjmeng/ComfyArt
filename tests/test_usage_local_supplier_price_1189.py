"""Use the accepted supplier task to attribute linked Local estimates."""
import asyncio
import socket
from types import SimpleNamespace

import pytest
from server import PromptServer

from ComfyArt.api import bot_turns, chat_store, gen_ledger, mcp_commands, provider_admin, providers, wavespeed
from ComfyArt.api.mcp_tools._context import APPROVED_LOCAL_USAGE
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.api.tool_routing import FLARE
from ComfyArt.bot.providers import TurnHandle


@pytest.mark.parametrize(("route", "expected_amount"), [
    ("known-fallback", 0.04), ("route-changed", 0.04), ("supplier-unpriced", None), ("supplier-zero", 0.0),
])
async def test_usage_meters_the_wavespeed_task_using_its_price(monkeypatch, route, expected_amount):
    def no_socket(*_args, **_kwargs):
        raise AssertionError("Fixture may not use sockets")

    monkeypatch.setattr(socket.socket, "connect", no_socket)
    monkeypatch.setattr(socket.socket, "connect_ex", no_socket)
    project, tab, run_id = "metered-project", "metered-tab", "metered-run"
    store = SqliteRunStore()
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    store.add_usage_event(run_id=run_id, kind="paid_call", tool="generate_image",
                          reason="admission estimate", amount_usd=0.20, status="done")
    [admission] = store.list_usage_events()
    chat = chat_store.create_chat(user="default", project=project, provider="local-llm")
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat["id"], SimpleNamespace(handle=TurnHandle()))
    monkeypatch.setitem(mcp_commands._pages, tab, project)
    monkeypatch.setitem(PromptServer.instance.sockets, tab, object())
    commands = asyncio.Queue()
    monkeypatch.setattr(PromptServer.instance, "send_sync", lambda _, cmd, _tab: commands.put_nowait(cmd))
    routing_doc = {"revision": 1, "previous": None, "active": {
        "primary": {"provider": "replicate", "model": FLARE},
        "backup": {"provider": "wavespeed", "model": "existing"}, "fallback": True,
    }}
    model = "offline/wavespeed-model"
    seen = []
    native_quotes = []

    async def known_route_quote(model, _capability, _inputs):
        return (0.07 if model == FLARE else 0.04), "quote"

    async def primary_refused(*_args):
        seen.append("replicate-refusal")
        raise wavespeed.WaveSpeedError("Offline rate limit", 429, kind="rate_limit")

    if route == "known-fallback":
        provider_admin._write_tool("generate_image", routing_doc)
        monkeypatch.setattr(provider_admin, "_quote_override", known_route_quote)
        monkeypatch.setattr(provider_admin, "_post_prediction", primary_refused)
        monkeypatch.setattr(provider_admin, "_env_configured", lambda _: True)

    async def catalog():
        return {model: {}}

    async def native_quote(selected, _inputs, **_kwargs):
        assert selected == model
        native_quotes.append(selected)
        return expected_amount, "unpriced" if expected_amount is None else "quote"

    async def prepare(_session, _model, inputs):
        return inputs

    async def build(_session, _schema, inputs, _model):
        return {"prompt": inputs["prompt"]}

    class Response:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            pass

        async def json(self, **_kwargs):
            if route == "route-changed":
                provider_admin._write_tool("generate_image", routing_doc)
            return {"data": {"id": "offline-wavespeed-task"}}

    class Session:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            pass

        def post(self, _url, *, json):
            seen.append("wavespeed-accepted")
            assert json == {"prompt": "Blue graphic"}
            return Response()

    monkeypatch.setattr(wavespeed, "resolve_model_choice", lambda *_args: (model, None))
    monkeypatch.setattr(wavespeed, "_headers", lambda: {})
    monkeypatch.setattr(wavespeed, "catalog", catalog)
    monkeypatch.setattr(wavespeed, "_quote", native_quote)
    monkeypatch.setattr(wavespeed, "_prepare", prepare)
    monkeypatch.setattr(wavespeed, "build_payload", build)
    monkeypatch.setattr(wavespeed.aiohttp, "ClientSession", Session)
    relay = APPROVED_LOCAL_USAGE.set((run_id, admission["id"]))
    try:
        command = asyncio.create_task(mcp_commands.submit_command("generate_image", {}, project, chat=chat["id"]))
    finally:
        APPROVED_LOCAL_USAGE.reset(relay)
    try:
        event = await asyncio.wait_for(commands.get(), 2)

        async def body():
            return {"usage_command_id": event["id"], "usage_holder_id": "shape:still", "inputs": {
                "tool": "generate_image", "feature": "text_to_image", "model": model,
                "prompt": "Blue graphic", "confirmed": True,
            }}

        response = await wavespeed.wavespeed_run(SimpleNamespace(json=body, headers={}))
        assert response.status == 200
        assert seen == (["replicate-refusal"] if route == "known-fallback" else []) + ["wavespeed-accepted"]
        ledger = gen_ledger.run("offline-wavespeed-task")
        rows = store.list_usage_events()
        assert ledger["provider"] == "wavespeed" and ledger["quoted_usd"] == expected_amount
        assert native_quotes == [model]
        if expected_amount is None:
            assert rows == [admission]
        else:
            assert len(rows) == 2
            assert rows[1]["linked_admission_id"] == admission["id"]
            assert rows[1]["amount_usd"] == expected_amount
    finally:
        command.cancel()
        await asyncio.gather(command, return_exceptions=True)
