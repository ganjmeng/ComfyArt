"""Reviewed HTML placement binds a real answer to owned original bytes."""

import asyncio
import base64
from hashlib import sha256
import json
from pathlib import Path
import re
from types import SimpleNamespace

import folder_paths
from aiohttp import web
from PIL import Image
import pytest

from ComfyArt.api import bot, bot_asks, bot_turns, chat_store, mcp, paid_guard, project_store, reviewed_html
from ComfyArt.bot import TurnHandle

SOURCES = {key: f"/api/view?filename={key}.png&subfolder=reviews&type=input" for key in ("a", "b")}


def document(source=SOURCES["b"], *, extra="", attributes=""):
    return ('<!doctype html><html><head><title>Review</title></head><body>'
            f'<img data-comfyart-slot="detail" src="{source}" {attributes}>{extra}</body></html>')


def save_sources(chat):
    store = {}
    folder = Path(folder_paths.get_input_directory()) / "reviews"
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for key, color in (("a", "red"), ("b", "blue")):
        files[key] = folder / f"{key}.png"
        Image.new("RGB", (8, 8), color).save(files[key])
        aid, sid = f"asset:{key}", f"shape:{key}"
        store[aid] = {"id": aid, "typeName": "asset", "type": "image", "props": {"src": SOURCES[key]}}
        store[sid] = {"id": sid, "typeName": "shape", "type": "image", "props": {"assetId": aid}}
    snapshot = json.dumps({"document": {"store": store}})
    project_store.save_project(chat["user"], chat["project"], snapshot, "Design", [])
    return files


def begin(chat):
    row = chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[], status="streaming")
    state = bot_turns._TurnState(TurnHandle(), chat["id"], row["id"])
    bot_turns.ACTIVE_TURNS[chat["id"]] = state
    paid_guard.begin_turn(chat["id"], text="A reviewed web preview", provider_text="A reviewed web preview",
                          lang="en", message_id=row["id"])
    return state


async def ask(bot_client, chat, state, *, skip=False, stale_file=None):
    task = asyncio.create_task(tool(bot_client, chat, state, "ask_user", {"questions": [{
        "id": "direction", "prompt": "Choose the image for the preview", "collect_option_reasons": True,
        "reviewed_html_slot": "detail", "options": [
            {"id": key, "label": key.upper(), "image_url": SOURCE} for key, SOURCE in SOURCES.items()
        ],
    }]}))
    try:
        for _ in range(100):
            if bot_asks.PENDING:
                break
            if task.done():
                pytest.fail(f"ask_user returned before painting the reviewed card: {task.result()}")
            await asyncio.sleep(0.01)
        [pending] = bot_asks.PENDING.values()
        assert pending.spec["questions"][0]["reviewed_html_slot"] == "detail"
        assert set(pending.spec[reviewed_html.PINS]) == {"a", "b"}
        assert pending.spec[reviewed_html.PIN_CHAT] == chat["id"]
        url = f"/comfyart/bot/chats/{chat['id']}/asks/{pending.id}/answer"
        selected = [] if skip else ["b"]
        answer = {"answers": {"direction": {"selected": selected}}}
        if stale_file:
            original = stale_file.read_bytes()
            Image.new("RGB", (8, 8), "green").save(stale_file)
            refused = await bot_client.post(url, json=answer)
            assert refused.status == 409
            assert (await refused.json())["error"]
            assert pending.id in bot_asks.PENDING and state.blocks[0]["status"] == "pending"
            stale_file.write_bytes(original)
        accepted = await bot_client.post(url, json=answer)
        assert accepted.status == 202
        outcome = await task
        if skip:
            assert outcome["skipped"] and "reviewed_html" not in outcome
        return outcome.get("reviewed_html")
    finally:
        if not task.done():
            task.cancel()


async def tool(bot_client, chat, state, name, arguments, *, native=True):
    headers = {mcp.INTERNAL_HEADER: mcp.INTERNAL_TOKEN} if native else {}
    url = f"/comfyart/mcp?bot_chat={chat['id']}&bot_turn={state.message_id}"
    response = await bot_client.post(url, headers=headers, json={"jsonrpc": "2.0", "id": 1,
        "method": "tools/call", "params": {"name": name, "arguments": arguments}})
    envelope = await response.json()
    content = envelope["result"]["content"][0]["text"]
    payload = json.loads(content)
    if payload.get("reviewed_html_status") == "unverified":
        assert envelope["result"]["isError"], content
    else:
        assert not envelope["result"]["isError"], content
    return payload


async def test_reviewed_place_html_blocks_wrong_missing_stale_and_proves_cold_b(bot_client, fake_provider, monkeypatch):
    chat = chat_store.create_chat(user="default", project="design", provider=fake_provider.id)
    files = save_sources(chat)
    first = begin(chat)
    binding = await ask(bot_client, chat, first, stale_file=files["b"])
    expected = files["b"].read_bytes()
    chat_store.update_message(chat["id"], first.message_id, status="done")
    # A new native turn starts from the persisted answer, without the first live state.
    second = begin(chat)
    assert '"reviewed_html_slot": "detail"' in bot_turns._replay_history(chat["id"], second.message_id)[0]["text"]
    commands = []

    async def relay(action, data, project, _timeout, *, chat, owner):
        assert action == "place_html" and project == "design" and owner == "default"
        assert chat and reviewed_html.BINDING not in data
        assert data[reviewed_html.BRIDGE] == {"source_url": SOURCES["b"], "image_shape_id": "shape:b",
                                             "sha256": sha256(expected).hexdigest()}
        html = data["html"]
        assert html.index("Content-Security-Policy") < html.index("<title>")
        assert "img-src data:" in html and SOURCES["a"] not in html and SOURCES["b"] not in html
        [encoded] = re.findall(r"data:image/png;base64,([A-Za-z0-9+/=]+)", html)
        assert base64.b64decode(encoded) == expected
        commands.append(data)
        return {"id": "shape:preview", "reviewed_html_verified": True}

    monkeypatch.setattr(reviewed_html, "submit_command", relay)
    args = {"html": document(), "reviewed_html": binding}
    invalid_calls = [
        ({"html": document()}, "binding"),
        ({**args, "reviewed_html": {**binding, "ask_id": "stale"}}, "binding"),
        ({**args, "html": document(SOURCES["a"])}, "slot"),
        ({**args, "html": document().replace(' data-comfyart-slot="detail"', '')}, "slot"),
        ({**args, "html": document(attributes=f'srcset="{SOURCES["a"]}"')}, "slot"),
        ({**args, "html": document(extra="<script>replaceSelected()</script>")}, "markup"),
        ({**args, "x": float("inf")}, "geometry"),
        ({**args, "width": 0}, "geometry"),
    ]
    for payload, reason in invalid_calls:
        answer = await tool(bot_client, chat, second, "place_html", payload)
        assert answer["status"] == "error" and answer["reviewed_html_status"] == "unverified"
        assert answer["reason"] == reason
    external = await tool(bot_client, chat, second, "place_html", args, native=False)
    assert external["reason"] == "scope"
    Image.new("RGB", (8, 8), "green").save(files["b"])
    stale = await tool(bot_client, chat, second, "place_html", args)
    assert stale["reason"] == "source" and not commands
    files["b"].write_bytes(expected)
    good = await tool(bot_client, chat, second, "place_html", args)
    assert good == {"id": "shape:preview", "reviewed_html_status": "verified", "reviewed_html": {
        **binding, "option_id": "b", "image_shape_id": "shape:b", "html_shape_id": "shape:preview",
        "sha256": sha256(expected).hexdigest(),
    }}
    assert len(commands) == 1
    assert (await tool(bot_client, chat, second, "place_html", {"html": document()}))["reason"] == "used"
    row = next(m for m in chat_store.list_messages(chat["id"]) if m["id"] == second.message_id)
    assert row["blocks"] == [{"type": reviewed_html.RECEIPT, **good["reviewed_html"]}]
    branch = chat_store.branch_chat(chat["id"], first.message_id)
    fork = begin(branch)
    denied = await tool(bot_client, branch, fork, "place_html", args)
    assert denied["reason"] == "choice" and len(commands) == 1


async def test_skipped_review_cannot_place_plain_html_until_new_turn(bot_client, fake_provider):
    chat = chat_store.create_chat(user="default", project="design", provider=fake_provider.id)
    save_sources(chat)
    state = begin(chat)
    await ask(bot_client, chat, state, skip=True)
    blocked = await tool(bot_client, chat, state, "place_html", {"html": document()})
    assert blocked["reviewed_html_status"] == "unverified" and blocked["reason"] == "choice"
    chat_store.update_message(chat["id"], state.message_id, status="done")
    begin(chat)
    assert await reviewed_html.place(chat["id"], {"html": "<p>Ordinary next turn</p>"}, 20) is None


@pytest.mark.parametrize("failure", ["no-owned-tab", "browser-error", "cancelled"])
async def test_reviewed_place_records_uncertainty_only_after_dispatch(bot_client, fake_provider, monkeypatch, failure):
    chat = chat_store.create_chat(user="default", project="design", provider=fake_provider.id)
    save_sources(chat)
    state = begin(chat)
    binding = await ask(bot_client, chat, state)
    monkeypatch.setattr(reviewed_html, "_active_turn", lambda _chat_id: state)

    async def relay(*_args, **_kwargs):
        if failure == "no-owned-tab":
            raise reviewed_html.OwnedBrowserTabUnavailable("no owned page")
        if failure == "cancelled":
            raise asyncio.CancelledError
        raise ValueError("browser callback failed")

    monkeypatch.setattr(reviewed_html, "submit_command", relay)
    params = {"html": document(), "reviewed_html": binding}
    if failure == "cancelled":
        with pytest.raises(asyncio.CancelledError):
            await reviewed_html.place(chat["id"], params, 20)
    else:
        result = await reviewed_html.place(chat["id"], params, 20)
        assert result["reason"] == ("scope" if failure == "no-owned-tab" else "uncertain")
    [row] = chat_store.list_messages(chat["id"])
    receipts = [b for b in row["blocks"] if b["type"] == reviewed_html.UNCERTAIN]
    assert receipts == ([] if failure == "no-owned-tab" else [{"type": reviewed_html.UNCERTAIN, **binding}])
    assert not state.reviewed_html_inflight


async def test_unbound_html_cannot_forge_native_attestation():
    args = {"html": "ordinary", reviewed_html.BRIDGE: {"image_shape_id": "shape:pretend"}}
    assert await reviewed_html.place("", args, 20) is None
    assert args == {"html": "ordinary"}


async def test_pending_review_card_serves_only_its_pinned_original(monkeypatch):
    chat = chat_store.create_chat(user="local", project="design", provider="local-llm")
    other_chat = chat_store.create_chat(user="local", project="other", provider="local-llm")
    files = save_sources(chat)
    row = chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[])
    spec = bot_asks.validate_spec({"questions": [{
        "id": "direction", "prompt": "Choose the image for the preview",
        "collect_option_reasons": True, "reviewed_html_slot": "detail",
        "options": [{"id": key, "label": key.upper(), "image_url": url}
                    for key, url in SOURCES.items()],
    }]})
    monkeypatch.setattr(reviewed_html, "_active_turn", lambda _chat_id: None)
    reviewed_html.pin_review(chat["id"], spec)
    ask = bot_asks.create_ask(chat["id"], row["id"], spec)
    ordinary = bot_asks.create_ask(chat["id"], row["id"], bot_asks.validate_spec({
        "prompt": "Pick a color", "options": [
            {"id": key, "label": key.upper(), "image_url": url} for key, url in SOURCES.items()
        ],
    }))
    monkeypatch.setattr(bot, "bot_enabled", lambda: True)
    monkeypatch.setattr(bot, "request_user", lambda request: request.user)
    original = files["b"].read_bytes()

    def request(*, chat_id=chat["id"], user="local", ask_id=ask.id, option_id="b"):
        return SimpleNamespace(match_info={"cid": chat_id, "aid": ask_id},
                               query={"option_id": option_id}, user=user)

    try:
        first = await bot.bot_review_image(request())
        assert first.status == 200 and first.content_type == "image/png"
        assert first.headers["Cache-Control"] == "private, no-store"
        assert first.headers["X-Content-Type-Options"] == "nosniff"
        assert first.body == original
        a = await bot.bot_review_image(request(option_id="a"))
        assert a.status == 200 and a.body == files["a"].read_bytes() != original
        with pytest.raises(web.HTTPNotFound):
            await bot.bot_review_image(request(user="stranger"))
        assert (await bot.bot_review_image(request(chat_id=other_chat["id"]))).status == 404
        assert (await bot.bot_review_image(request(option_id=SOURCES["b"]))).status == 404
        assert (await bot.bot_review_image(request(ask_id=ordinary.id))).status == 404

        Image.new("RGB", (8, 8), "green").save(files["b"])
        changed = await bot.bot_review_image(request())
        assert changed.status == 409 and changed.content_type == "application/json"
        assert changed.headers["Cache-Control"] == "private, no-store"
        assert first.body == original
        assert (await bot.bot_review_image(request(option_id="a"))).body == a.body

        files["b"].write_bytes(original)
        bot_asks.reload_pending_from_store()
        restored = await bot.bot_review_image(request())
        assert restored.status == 200 and restored.body == first.body
        bot_asks.resolve_ask(ask.id, "cancelled")
        assert (await bot.bot_review_image(request())).status == 404
    finally:
        for ask_id in (ask.id, ordinary.id):
            bot_asks.resolve_ask(ask_id, "cancelled")


@pytest.mark.parametrize("extra_question", [False, True])
async def test_flat_review_answer_is_verified_and_persisted_by_question(monkeypatch, extra_question):
    """Invoke the answer route without a network listener."""
    chat = chat_store.create_chat(user="local", project="design", provider="local-llm")
    files = save_sources(chat)
    first = chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[])
    questions = [{
        "id": "direction", "prompt": "Choose the image for the preview",
        "collect_option_reasons": True, "reviewed_html_slot": "detail",
        "options": [{"id": key, "label": key.upper(), "image_url": url}
                    for key, url in SOURCES.items()],
    }]
    if extra_question:
        questions.append({"id": "language", "prompt": "Choose the language",
                          "options": [{"id": "en", "label": "English"}, {"id": "zh", "label": "Chinese"}]})
    spec = bot_asks.validate_spec({"questions": questions})
    monkeypatch.setattr(reviewed_html, "_active_turn", lambda _chat_id: SimpleNamespace(reviewed_html_inflight=False))
    reviewed_html.pin_review(chat["id"], spec)
    ask = bot_asks.create_ask(chat["id"], first["id"], spec)
    ask.abandoned = True  # cold ask: the answer route itself persists the response
    chat_store.update_message(chat["id"], first["id"], blocks=[bot_asks.pending_ask_to_block(ask)])
    monkeypatch.setattr(bot, "bot_enabled", lambda: True)
    monkeypatch.setattr(bot, "_owned_chat", lambda _request: chat)

    async def answer():
        return {"selected": ["b"]}

    request = SimpleNamespace(match_info={"aid": ask.id}, json=answer)
    try:
        original = files["b"].read_bytes()
        Image.new("RGB", (8, 8), "green").save(files["b"])
        response = await bot.bot_answer_ask(request)
        assert response.status == (422 if extra_question else 409)
        assert ask.id in bot_asks.PENDING
        [row] = chat_store.list_messages(chat["id"])
        assert row["blocks"][0]["status"] == "pending"
        if not extra_question:
            files["b"].write_bytes(original)
            response = await bot.bot_answer_ask(request)
            assert response.status == 202
            [row] = chat_store.list_messages(chat["id"])
            [block] = row["blocks"]
            assert block["status"] == "answered" and block["selected"] == ["b"]
            assert block["answers"] == {"direction": {"selected": ["b"]}}
            followup = await reviewed_html.place(chat["id"], {"html": document()}, 20)
            assert followup["reason"] == "binding"
    finally:
        bot_asks.resolve_ask(ask.id, "cancelled")


async def test_preexisting_flat_selection_requires_a_new_review():
    chat = chat_store.create_chat(user="local", project="design", provider="local-llm")
    chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[{
        "type": "ask", "kind": bot_asks.QUESTION_KIND, "status": "answered", "ask_id": "old",
        "questions": [{"id": "direction", "reviewed_html_slot": "detail"}],
        "selected": ["b"],
        reviewed_html.PINS: {"b": {"image_shape_id": "shape:b", "sha256": "b" * 64}},
        reviewed_html.PIN_CHAT: chat["id"],
    }])
    result = await reviewed_html.place(chat["id"], {"html": document()}, 20)
    assert result is not None and result["reason"] == "choice"
