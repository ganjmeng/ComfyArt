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


@pytest.mark.parametrize("head_content", [
    "",
    '<!-- <meta charset="utf-8"> -->',
    '<meta charset="windows-1252">',
    '<meta charset="utf&#45;8">',
    '<!-- ' + '磨' * 320 + ' --><meta charset="utf-8">',
], ids=["missing", "comment-only", "wrong", "escaped", "late-after-csp"])
def test_protected_html_declares_utf8_early_for_standalone_download(head_content):
    markup = document(extra='<h1 id="grinder">刀盘细节</h1>').replace("<head>", "<head>" + head_content)
    source = bot_turns._review_view_identity(SOURCES["b"])
    output = reviewed_html._Markup(markup, {"detail": source}).inject({"detail": "data:image/png;base64,AAAA"})
    assert '<head><meta charset="utf-8">' in output
    assert output.encode("utf-8").index(b'<meta charset="utf-8">') < 1024
    assert output.count('Content-Security-Policy') == 1
    assert '刀盘细节' in output and 'data:image/png;base64,AAAA' in output


def test_protected_html_preserves_an_early_utf8_declaration_and_handles_a_late_head():
    source = bot_turns._review_view_identity(SOURCES["b"])
    images = {"detail": "data:image/png;base64,AAAA"}
    declared = document().replace("<head>", '<head><META CHARSET="UTF-8">')
    output = reviewed_html._Markup(declared, {"detail": source}).inject(images)
    assert output == declared.replace("<head>", "<head>" + reviewed_html._CSP).replace(
        SOURCES["b"], images["detail"],
    ).replace('" ></body>', '"></body>')

    late_head = document().replace("<html>", "<html><!-- " + "磨" * 360 + " -->")
    output = reviewed_html._Markup(late_head, {"detail": source}).inject(images)
    assert output.encode("utf-8").startswith(b"\xef\xbb\xbf<!doctype html>")
    assert output.count('Content-Security-Policy') == 1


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


async def ask(bot_client, chat, state, *, skip=False, stale_file=None, notes=True, check_conflict=False):
    question = {
        "id": "direction", "prompt": "Choose the image for the preview",
        "reviewed_html_slot": "detail", "options": [
            {"id": key, "label": key.upper(), "image_url": SOURCE} for key, SOURCE in SOURCES.items()
        ],
    }
    if notes is not None:
        question["collect_option_reasons"] = notes
    task = asyncio.create_task(tool(bot_client, chat, state, "ask_user", {"questions": [question]}))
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
        if check_conflict:
            mismatch = await bot_client.post(url, json={"selected": ["a"], **answer})
            assert mismatch.status == 422 and pending.id in bot_asks.PENDING
            assert state.blocks[0]["status"] == "pending"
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


@pytest.mark.parametrize("notes", [True, False, None], ids=["notes", "no-notes", "default"])
async def test_reviewed_place_html_blocks_wrong_missing_stale_and_proves_cold_b(bot_client, fake_provider, monkeypatch, notes):
    chat = chat_store.create_chat(user="default", project="design", provider=fake_provider.id)
    files = save_sources(chat)
    first = begin(chat)
    binding = await ask(bot_client, chat, first, stale_file=files["b"], notes=notes, check_conflict=True)
    expected = files["b"].read_bytes()
    chat_store.update_message(chat["id"], first.message_id, status="done")
    # A new native turn starts from the persisted answer, without the first live state.
    second = begin(chat)
    history = bot_turns._replay_history(chat["id"], second.message_id)[0]["text"]
    prefix = "[Historical user option review; no new action or approval: "
    [line] = history.splitlines()
    assert line.startswith(prefix)
    review = json.loads(line.removeprefix(prefix).removesuffix("]"))
    assert {key: review[field] for key, field in (
        ("ask_id", "ask_id"), ("question_id", "question_id"), ("slot", "reviewed_html_slot"),
    )} == binding
    assert review["choices"] == [
        {"id": "a", "label": "A", "selected": False, "reason": None},
        {"id": "b", "label": "B", "selected": True, "reason": None, "image_shape_id": "shape:b"},
    ]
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
    obsolete_turn = await tool(bot_client, chat, first, "place_html", args)
    assert obsolete_turn["reason"] == "scope" and not commands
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


def slot_question(question_id, slot, selected_source, alternate_source):
    return {
        "id": question_id, "prompt": f"Choose the {slot} image",
        "collect_option_reasons": True, "reviewed_html_slot": slot,
        "options": [
            {"id": "pick", "label": "Preferred", "image_url": SOURCES[selected_source]},
            {"id": "alt", "label": "Alternate", "image_url": SOURCES[alternate_source]},
        ],
    }


def multi_slot_questions():
    # Option IDs only need to be unique within a question, so each `pick`
    # deliberately points to different bytes even on the same review card.
    return [slot_question("header", "hero", "a", "b"),
            slot_question("zoom", "detail", "b", "a")]


def multi_slot_document(*, hero=SOURCES["a"], detail=SOURCES["b"], extra=""):
    return ('<!doctype html><html><head><title>Review</title></head><body>'
            f'<img data-comfyart-slot="hero" src="{hero}">'
            f'<img data-comfyart-slot="detail" src="{detail}">{extra}</body></html>')


@pytest.mark.parametrize("other_review", ["same-slot", "artboard"])
def test_same_card_refuses_duplicate_html_slots_or_mixed_native_reviews(other_review):
    first, second = multi_slot_questions()
    if other_review == "same-slot":
        second["reviewed_html_slot"] = first["reviewed_html_slot"]
    else:
        second.pop("reviewed_html_slot")
        second["reviewed_artboards"] = True
    with pytest.raises(ValueError):
        bot_asks.validate_spec({"questions": [first, second]})


async def test_multi_slot_preview_requires_question_id_and_checks_each_owned_pin(monkeypatch):
    chat = chat_store.create_chat(user="local", project="design", provider="local-llm")
    other_chat = chat_store.create_chat(user="local", project="other", provider="local-llm")
    files = save_sources(chat)
    row = chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[])
    spec = bot_asks.validate_spec({"questions": multi_slot_questions()})
    monkeypatch.setattr(reviewed_html, "_active_turn", lambda _chat_id: None)
    reviewed_html.pin_review(chat["id"], spec)
    pending = bot_asks.create_ask(chat["id"], row["id"], spec)
    monkeypatch.setattr(bot, "bot_enabled", lambda: True)
    monkeypatch.setattr(bot, "request_user", lambda request: request.user)

    def request(question_id=None, *, chat_id=chat["id"], user="local"):
        query = {"option_id": "pick"}
        if question_id is not None:
            query["question_id"] = question_id
        return SimpleNamespace(match_info={"cid": chat_id, "aid": pending.id}, query=query, user=user)

    try:
        assert (await bot.bot_review_image(request())).status == 404
        assert (await bot.bot_review_image(request("unknown"))).status == 404
        header = await bot.bot_review_image(request("header"))
        zoom = await bot.bot_review_image(request("zoom"))
        assert header.status == zoom.status == 200
        assert header.content_type == zoom.content_type == "image/png"
        assert header.headers["Cache-Control"] == zoom.headers["Cache-Control"] == "private, no-store"
        assert header.body == files["a"].read_bytes()
        assert zoom.body == files["b"].read_bytes() != header.body
        with pytest.raises(web.HTTPNotFound):
            await bot.bot_review_image(request("header", user="stranger"))
        assert (await bot.bot_review_image(request("header", chat_id=other_chat["id"]))).status == 404
        Image.new("RGB", (8, 8), "green").save(files["b"])
        assert (await bot.bot_review_image(request("zoom"))).status == 409
        assert (await bot.bot_review_image(request("header"))).body == header.body
    finally:
        bot_asks.resolve_ask(pending.id, "cancelled")


async def test_multi_slot_approval_binds_each_chosen_source_to_one_native_dispatch(bot_client, fake_provider, monkeypatch):
    chat = chat_store.create_chat(user="default", project="design", provider=fake_provider.id)
    files = save_sources(chat)
    original = {key: path.read_bytes() for key, path in files.items()}
    total_bytes = sum(map(len, original.values()))
    first = begin(chat)
    questions = multi_slot_questions()
    questions[0].pop("collect_option_reasons")
    ask_task = asyncio.create_task(tool(bot_client, chat, first, "ask_user", {"questions": questions}))
    try:
        for _ in range(100):
            if bot_asks.PENDING:
                break
            if ask_task.done():
                pytest.fail(f"ask_user returned before painting both review questions: {ask_task.result()}")
            await asyncio.sleep(0.01)
        [pending] = bot_asks.PENDING.values()
        answer_url = f"/comfyart/bot/chats/{chat['id']}/asks/{pending.id}/answer"
        selection = {"answers": {
            question["id"]: {"selected": ["pick"]} for question in questions
        }}
        Image.new("RGB", (8, 8), "green").save(files["b"])
        response = await bot_client.post(answer_url, json=selection)
        assert response.status == 409 and pending.id in bot_asks.PENDING
        files["b"].write_bytes(original["b"])
        with monkeypatch.context() as limits:
            limits.setattr(reviewed_html, "_MAX_REVIEWED_ASSET_BYTES", total_bytes - 1)
            response = await bot_client.post(answer_url, json=selection)
            assert response.status == 409 and pending.id in bot_asks.PENDING
        response = await bot_client.post(answer_url, json=selection)
        assert response.status == 202
        outcome = await ask_task
    finally:
        if not ask_task.done():
            ask_task.cancel()
    expected_bindings = [{"ask_id": pending.id, "question_id": q["id"], "slot": q["reviewed_html_slot"]}
                         for q in questions]
    assert "reviewed_html" not in outcome
    bindings = outcome["reviewed_html_slots"]
    assert sorted(bindings, key=lambda b: b["question_id"]) == expected_bindings
    assert all(set(binding) == {"ask_id", "question_id", "slot"} for binding in bindings)
    chat_store.update_message(chat["id"], first.message_id, status="done")
    second = begin(chat)
    prefix = "[Historical user option review; no new action or approval: "
    lines = bot_turns._replay_history(chat["id"], second.message_id)[0]["text"].splitlines()
    assert len(lines) == 2 and all(line.startswith(prefix) for line in lines)
    reviews = [json.loads(line.removeprefix(prefix).removesuffix("]")) for line in lines]
    assert [(entry["ask_id"], entry["question_id"], entry["reviewed_html_slot"]) for entry in reviews] == [
        (pending.id, "header", "hero"), (pending.id, "zoom", "detail"),
    ]
    assert [entry["choices"][0]["image_shape_id"] for entry in reviews] == ["shape:a", "shape:b"]
    commands = []

    async def relay(action, data, project, _timeout, *, chat, owner):
        assert (action, project, owner) == ("place_html", "design", "default")
        assert chat and "reviewed_html_slots" not in data and reviewed_html.BINDING not in data
        proofs = data[reviewed_html.BRIDGE]
        assert len(proofs) == 2 and sorted(proofs, key=lambda p: p["image_shape_id"]) == [
            {"image_shape_id": f"shape:{key}", "source_url": SOURCES[key], "sha256": sha256(raw).hexdigest()}
            for key, raw in original.items()
        ]
        html = data["html"]
        assert html.index("Content-Security-Policy") < html.index("<title>")
        assert all(source not in html for source in SOURCES.values())
        encoded_images = dict(re.findall(
            r'<img\b[^>]*data-comfyart-slot="([^"]+)"[^>]*src="data:image/png;base64,([A-Za-z0-9+/=]+)"', html,
        ))
        assert {slot: base64.b64decode(encoded) for slot, encoded in encoded_images.items()} == {
            "hero": original["a"], "detail": original["b"],
        }
        commands.append(data)
        return {"id": "shape:preview", "reviewed_html_verified": True}

    monkeypatch.setattr(reviewed_html, "submit_command", relay)
    hero, detail = expected_bindings
    args = {"html": multi_slot_document(), "reviewed_html_slots": [detail, hero]}
    bad_args = [
        {"html": args["html"]},
        {"html": args["html"], "reviewed_html": hero},
        {**args, "reviewed_html": hero},
        {**args, "reviewed_html_slots": [detail]},
        {**args, "reviewed_html_slots": [hero, hero]},
        {**args, "reviewed_html_slots": [hero, detail, {**detail, "slot": "footer"}]},
        {**args, "reviewed_html_slots": [hero, {**detail, "ask_id": "stale"}]},
        {**args, "html": multi_slot_document(hero=SOURCES["b"], detail=SOURCES["a"])},
        {**args, "html": multi_slot_document(extra=f'<img data-comfyart-slot="hero" src="{SOURCES["a"]}">')},
    ]
    for payload in bad_args:
        result = await tool(bot_client, chat, second, "place_html", payload)
        assert result["status"] == "error" and result["reviewed_html_status"] == "unverified", payload
    external = await tool(bot_client, chat, second, "place_html", args, native=False)
    assert external["reason"] == "scope" and not commands
    Image.new("RGB", (8, 8), "green").save(files["b"])
    stale = await tool(bot_client, chat, second, "place_html", args)
    assert stale["reason"] == "source" and not commands
    files["b"].write_bytes(original["b"])

    with monkeypatch.context() as limits:
        limits.setattr(reviewed_html, "_MAX_REVIEWED_ASSET_BYTES", total_bytes - 1)
        too_large = await tool(bot_client, chat, second, "place_html", args)
        assert too_large["reason"] == "payload" and too_large["reviewed_html_status"] == "unverified"
        assert not commands
        limits.setattr(reviewed_html, "_MAX_REVIEWED_ASSET_BYTES", total_bytes)
        good = await tool(bot_client, chat, second, "place_html", args)
    expected_receipt = {"ask_id": pending.id, "html_shape_id": "shape:preview", "slots": {
        binding["slot"]: {**binding, "option_id": "pick", "image_shape_id": f"shape:{key}",
                          "html_shape_id": "shape:preview", "sha256": sha256(original[key]).hexdigest()}
        for binding, key in zip(expected_bindings, ("a", "b"))
    }}
    assert good == {"id": "shape:preview", "reviewed_html_status": "verified", "reviewed_html": expected_receipt}
    row = next(message for message in chat_store.list_messages(chat["id"]) if message["id"] == second.message_id)
    assert row["blocks"] == [{"type": reviewed_html.RECEIPT, **expected_receipt}]
    assert (await tool(bot_client, chat, second, "place_html", args))["reason"] == "used"
    assert len(commands) == 1
