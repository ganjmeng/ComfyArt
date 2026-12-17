"""#730: paid MCP tools stay capped without a valid bot_chat; unknown bot_chat is rejected."""
from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

import pytest
from conftest import wait_bot_done, write_settings

from ComfyArt.api import chat_store, mcp, paid_guard
from ComfyArt.bot.guide import PAID_TOOLS

ZH_STOP = "已生成 4 张仍未完成，已停止，未继续扣费，请告诉我怎么调整"
EN_STOP = ("Generated 4 images and still not done, so I stopped; no further "
           "charges. Tell me how to adjust.")


def _rpc(method, params=None, rid=1):
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}


@pytest.fixture
def submits(monkeypatch):
    log = []

    def fake(name):
        async def handler(args):
            if name in PAID_TOOLS:
                log.append((name, dict(args)))
                return {"ids": [f"gen:{len(log)}"]}
            return {"ok": True}
        return handler

    # Re-wrap after swapping the underlying handler so the paid guard stays on top.
    for name in PAID_TOOLS:
        if name not in mcp.TOOLS:
            continue
        monkeypatch.setitem(
            mcp.TOOLS, name,
            {**mcp.TOOLS[name], "handler": fake(name), "_paid_guarded": False})
    mcp._install_paid_handler_guards()
    yield log
    paid_guard.TURNS.clear()


@pytest.mark.asyncio
async def test_paid_call_without_turn_is_guarded(bot_client, submits):
    write_settings(**{"enable-mcp": True})
    headers = {"Mcp-Session-Id": "sess-730-cap"}
    # DEFAULT_CAP = 4 → 5th call must refuse with the cap text
    results = []
    for i in range(5):
        resp = await bot_client.post(
            "/comfyart/mcp",
            json=_rpc("tools/call", {"name": "generate_image", "arguments": {"prompt": f"p{i}"}}, rid=i),
            headers=headers,
        )
        assert resp.status == 200, await resp.text()
        results.append(await resp.json())
    assert len(submits) == 4
    fifth = results[4]["result"]
    assert fifth["isError"] is True
    assert fifth["content"][0]["text"].startswith(EN_STOP)

    # Reference rule on the same no-turn bucket: seed product refs, then call without them.
    paid_guard.TURNS.clear()
    key = paid_guard.noturn_key("sess-730-ref")
    paid_guard.begin_turn(
        key,
        text="用这张产品图做电商图",
        provider_text="用这张产品图做电商图（图片 id: shape:src） Use the ComfyArt skill 'product'",
        lang="en",
    )
    # Force product refs the same way product_refs would for a product skill line
    paid_guard.TURNS[key].refs = ["shape:src"]
    submits.clear()
    resp = await bot_client.post(
        "/comfyart/mcp",
        json=_rpc("tools/call", {"name": "generate_image", "arguments": {"prompt": "no refs"}}, rid=99),
        headers={"Mcp-Session-Id": "sess-730-ref"},
    )
    body = await resp.json()
    assert body["result"]["isError"] is True
    assert "shape:src" in body["result"]["content"][0]["text"]
    assert "nothing was charged" in body["result"]["content"][0]["text"]
    assert len(submits) == 0


@pytest.mark.asyncio
async def test_unknown_bot_chat_rejected(bot_client, submits):
    write_settings(**{"enable-mcp": True})
    resp = await bot_client.post(
        "/comfyart/mcp?bot_chat=does-not-exist",
        json=_rpc("tools/call", {"name": "generate_image", "arguments": {"prompt": "x"}}),
    )
    assert resp.status == 403
    data = await resp.json()
    assert data["error"]["code"] == -32000
    assert "unknown bot_chat" in data["error"]["message"]
    assert len(submits) == 0


@pytest.mark.parametrize("lang,stop", [("zh", ZH_STOP), ("en", EN_STOP)])
@pytest.mark.parametrize("replacement", [False, True])
async def test_queued_paid_dispatch_cannot_use_an_ended_or_replaced_turn(
        bot_client, submits, monkeypatch, lang, stop, replacement):
    write_settings(**{"enable-mcp": True})
    chat_id = chat_store.create_chat(user="default", project="p", provider="claude-code")["id"]
    paid_guard.begin_turn(chat_id, text="", provider_text="", lang=lang)
    url = f"/comfyart/mcp?bot_chat={chat_id}"
    entered, resume = asyncio.Event(), asyncio.Event()
    dispatch = mcp._dispatch

    async def paused_dispatch(msg, *, external=False):
        if msg["id"] == 6:
            entered.set()
            await asyncio.wait_for(resume.wait(), 4)
        return await dispatch(msg, external=external)

    async def generate(rid):
        response = await bot_client.post(url, json=_rpc(
            "tools/call", {"name": "generate_image", "arguments": {"prompt": f"mock image {rid}"}}, rid))
        return (await response.json())["result"]

    monkeypatch.setattr(mcp, "_dispatch", paused_dispatch)
    for rid in range(4):
        assert not (await generate(rid))["isError"]
    assert (await generate(5))["content"][0]["text"].startswith(stop)

    late = asyncio.create_task(generate(6))
    try:
        await asyncio.wait_for(entered.wait(), 4)
        assert paid_guard.end_turn(chat_id).startswith(stop)
        if replacement:
            current = paid_guard.begin_turn(chat_id, text="", provider_text="", lang=lang)
    finally:
        resume.set()
    result = await late
    assert result["isError"] is True
    assert result["content"][0]["text"].startswith(stop)
    assert len(submits) == 4
    if replacement:
        assert not current.used
        assert not (await generate(7))["isError"]
        assert len(submits) == 5


async def test_saved_chat_without_live_turn_allows_reads_and_refuses_paid(bot_client, submits):
    write_settings(**{"enable-mcp": True})
    chat_id = chat_store.create_chat(user="default", project="p", provider="codex")["id"]
    url = f"/comfyart/mcp?bot_chat={chat_id}"
    read = await bot_client.post(url, json=_rpc("tools/call", {"name": "server_info"}))
    assert (await read.json())["result"]["isError"] is False
    paid = await bot_client.post(url, json=_rpc(
        "tools/call", {"name": "generate_image", "arguments": {"prompt": "mock image"}}))
    result = (await paid.json())["result"]
    assert result["isError"] is True
    assert "Nothing was submitted or charged" in result["content"][0]["text"]
    assert not submits


async def test_old_provider_endpoint_refuses_new_paid_request_during_resumed_turn(
        bot_client, submits, fake_provider, monkeypatch):
    chat_id = chat_store.create_chat(user="default", project="p", provider=fake_provider.id)["id"]
    send_url = f"/comfyart/bot/chats/{chat_id}/send"
    assert (await bot_client.post(send_url, json={"text": "first turn"})).status == 200
    await wait_bot_done(bot_client, chat_id)
    old_url = urlsplit(fake_provider.last_turn.mcp_endpoint)

    ready = asyncio.Event()
    fake_provider.gate = asyncio.Event()
    send = fake_provider.send

    async def resumed_send(turn, emit, handle):
        ready.set()
        return await send(turn, emit, handle)

    monkeypatch.setattr(fake_provider, "send", resumed_send)
    assert (await bot_client.post(send_url, json={"text": "next turn"})).status == 200
    try:
        await asyncio.wait_for(ready.wait(), 4)
        assert fake_provider.last_turn.resume_token == "tok-1"
        new_url = urlsplit(fake_provider.last_turn.mcp_endpoint)
        assert old_url.query != new_url.query

        async def generate(endpoint):
            response = await bot_client.post(f"{endpoint.path}?{endpoint.query}", json=_rpc(
                "tools/call", {"name": "generate_image", "arguments": {"prompt": "mock sample"}}))
            return (await response.json())["result"]

        stale = await generate(old_url)
        assert stale["isError"] is True
        assert "Nothing was submitted or charged" in stale["content"][0]["text"]
        assert not submits and not paid_guard.TURNS[chat_id].used
        current = await generate(new_url)
        assert current["isError"] is False
        assert len(submits) == 1
    finally:
        fake_provider.gate.set()
        await wait_bot_done(bot_client, chat_id)


@pytest.mark.asyncio
async def test_guard_runs_at_handler_level(submits, monkeypatch):
    """Calling the generate_image handler directly (not via _tools_call) still hits before_call."""
    seen: list[str] = []
    real_before = paid_guard.before_call

    def spy(chat_id, name, args, *, external=False):
        seen.append(name)
        return real_before(chat_id, name, args, external=external)

    monkeypatch.setattr(paid_guard, "before_call", spy)
    paid_guard.TURNS.clear()
    handler = mcp.TOOLS["generate_image"]["handler"]
    # First four succeed under anonymous noturn; fifth refuses.
    for i in range(4):
        out = await handler({"prompt": f"h{i}"})
        assert out["ids"]
    assert seen.count("generate_image") == 4
    assert len(submits) == 4
    with pytest.raises(paid_guard.PaidRefused) as e:
        await handler({"prompt": "h4"})
    assert e.value.message.startswith(EN_STOP)
    assert len(submits) == 4
    assert seen.count("generate_image") == 5
