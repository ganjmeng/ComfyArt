"""#952: a chat-uploaded image is exposed as loose:N; generate_image must accept that id.

The model is told to use shape id loose:0 as a generation ref, but the page only
resolves canvas shape ids and URLs. The server rewrites loose:N to the upload's
file URL (from the chat display block) before the command is relayed, so the
mock generate call receives the file. $0: submit_command and run approval are
mocked; no WaveSpeed, no Playwright.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from ComfyArt.api import chat_store, paid_guard
from ComfyArt.api.bot_turns import _replay_history, loose_src_map, resolve_loose_ref, resolve_loose_refs
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, MCP_EXTERNAL
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.providers import TurnHandle, TurnRequest

UPLOAD_URL = "/api/view?filename=chat-upload-952.png&type=input"
UPLOAD_URL_1 = "/api/view?filename=chat-upload-952-b.png&type=input"

SENT: list = []


@pytest.fixture(autouse=True)
def _clean_paid_guard_turns():
    # generate_image's paid wrap may open __noturn__:anonymous (lang=en).
    # Leave it in TURNS and later ask-card tests pick up English placeholders.
    before = set(paid_guard.TURNS)
    yield
    for k in list(paid_guard.TURNS):
        if k not in before:
            paid_guard.TURNS.pop(k, None)


@pytest.fixture
def relay(monkeypatch):
    SENT.clear()

    async def submit(action, args, project, timeout, chat=""):
        SENT.append((action, dict(args), chat))
        return {"ids": ["shape:gen952"], "submitted": True, "model": args.get("edit_model") or args.get("model") or "mock"}

    async def approval(label):
        return None

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approval)


def _chat_with_uploads(*urls_and_ids):
    """One user message with image display blocks (shape + url), as api/bot.py writes them."""
    chat = chat_store.create_chat(user="default", project="p952", provider="local-llm")
    blocks = []
    for shape, url, name in urls_and_ids:
        blocks.append({"type": "image", "url": url, "shape": shape, "name": name})
    blocks.append({"type": "text", "text": "用这张图做前后对比"})
    chat_store.create_message(chat_id=chat["id"], role="user", blocks=blocks)
    return chat


def _run(chat_id, args, tool="generate_image"):
    token = BOT_CHAT_ID.set(chat_id)

    async def go():
        return await canvas.TOOLS[tool]["handler"](dict(args))

    try:
        return asyncio.run(go())
    finally:
        BOT_CHAT_ID.reset(token)


def test_loose_src_map_latest_message_wins():
    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "a.png"))
    chat_store.create_message(
        chat_id=chat["id"], role="user",
        blocks=[{"type": "image", "url": UPLOAD_URL_1, "shape": "loose:0", "name": "b.png"}],
    )
    assert loose_src_map(chat["id"]) == {"loose:0": UPLOAD_URL_1}
    assert loose_src_map("") == {}


def test_queued_message_cannot_replace_reference_in_the_active_turn():
    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "photo.png"))
    queued = chat_store.create_message(
        chat_id=chat["id"], role="user", status="queued",
        blocks=[{"type": "image", "url": UPLOAD_URL_1, "shape": "loose:0"}],
    )
    assert loose_src_map(chat["id"]) == {"loose:0": UPLOAD_URL}
    assert all(ref["src"] == UPLOAD_URL for item in _replay_history(chat["id"], "") for ref in item.get("refs", []))
    chat_store.update_message(chat["id"], queued["id"], status="done")
    assert loose_src_map(chat["id"]) == {"loose:0": UPLOAD_URL_1}


def test_replayed_upload_ids_follow_their_own_turn_even_in_reverse_order(relay):
    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "a.png"), ("loose:1", UPLOAD_URL_1, "b.png"))
    cid = chat["id"]
    fresh = ["/api/view?filename=c.png", "/api/view?filename=d.png"]
    current = chat_store.create_message(chat_id=cid, role="user", blocks=[
        {"type": "image", "url": url, "shape": f"loose:{i}"} for i, url in enumerate(fresh)])
    reply = chat_store.create_message(chat_id=cid, role="assistant", parent_id=current["id"], blocks=[])
    [old] = _replay_history(cid, reply["id"])
    ids = [ref["id"] for ref in old["refs"]]
    assert all(f"shape id {key} — {url}" in old["text"] for key, url in zip(ids, [UPLOAD_URL, UPLOAD_URL_1]))
    assert resolve_loose_refs({"refs": ids[::-1]}, cid)["refs"] == [UPLOAD_URL_1, UPLOAD_URL]
    assert resolve_loose_refs({"refs": ["loose:0", "loose:1"]}, cid)["refs"] == fresh
    _run(cid, {"ids": [ids[0]]}, "view_canvas")
    _run(cid, {"id": ids[1]}, "place_image")
    assert [sent[1]["_attached_image"] for sent in SENT] == [UPLOAD_URL, UPLOAD_URL_1]
    _run(cid, {"prompt": "replay", "refs": ids[::-1]})
    assert SENT[-1][1]["refs"] == [UPLOAD_URL_1, UPLOAD_URL]
    for status in ("queued", "aborted"):
        chat_store.create_message(chat_id=cid, role="user", status=status, blocks=[
            {"type": "image", "shape": ids[0], "url": "/api/view?filename=pending.png"}])
        history = _replay_history(cid, "")
        assert history[0] == old and len(history) == 2
        assert resolve_loose_refs({"refs": ids}, cid)["refs"] == [UPLOAD_URL, UPLOAD_URL_1]
    other = _chat_with_uploads(("loose:0", UPLOAD_URL, "a.png"))
    with pytest.raises(ValueError, match="no loose upload"):
        resolve_loose_refs({"refs": ids}, other["id"])


def test_preview_and_placement_use_only_the_delivered_upload(relay):
    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "photo.png"))
    chat_store.create_message(
        chat_id=chat["id"], role="user", status="queued",
        blocks=[{"type": "image", "url": UPLOAD_URL_1, "shape": "loose:0"}],
    )
    args = {"id": "loose:0", "_attached_image": UPLOAD_URL_1}
    _run(chat["id"], {"ids": ["loose:0"], "_attached_image": UPLOAD_URL_1}, "view_canvas")
    _run(chat["id"], args, "place_image")
    _run(chat["id"], {**args, "id": "shape:abc"}, "place_image")
    assert SENT == [
        ("view_canvas", {"ids": ["loose:0"], "_attached_image": UPLOAD_URL}, chat["id"]),
        ("place_image", {"id": "loose:0", "_attached_image": UPLOAD_URL}, chat["id"]),
        ("place_image", {"id": "shape:abc"}, chat["id"]),
    ]


def test_place_image_refuses_unavailable_and_mixed_uploads(relay):
    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "photo.png"),
                              ("loose:1", "https://example.org/image.png", "remote.png"))
    for args in ({"id": "loose:9", "_attached_image": UPLOAD_URL},
                 {"id": "loose:1"}, {"id": "loose:0", "skill_image": {}}):
        assert _run(chat["id"], args, "place_image")["submitted"] is False
    for ids in (["shape:a", "loose:0"], ["loose:0", "loose:1"], ["loose:9"]):
        assert _run(chat["id"], {"ids": ids}, "view_canvas")["submitted"] is False
    token = MCP_EXTERNAL.set(True)
    try:
        assert _run(chat["id"], {"id": "loose:0"}, "place_image")["submitted"] is False
        assert _run(chat["id"], {"ids": ["loose:0"]}, "view_canvas")["submitted"] is False
    finally:
        MCP_EXTERNAL.reset(token)
    chat_store.create_message(
        chat_id=chat["id"], role="user",
        blocks=[{"type": "video", "url": "/api/view?filename=a.mp4", "shape": "loose:0"}],
    )
    assert _run(chat["id"], {"id": "loose:0"}, "place_image")["submitted"] is False
    assert SENT == []


@pytest.mark.parametrize("cropped, metadata", [
    (False, "confirmed"), (True, "confirmed"), (False, "legacy"), (True, "missing_width"),
])
async def test_contact_sheet_mixes_delivered_upload_and_canvas(relay, monkeypatch, cropped, metadata):
    import base64
    import io
    from PIL import Image

    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "photo.png"))
    chat_store.create_message(chat_id=chat["id"], role="user", status="queued", blocks=[
        {"type": "image", "url": UPLOAD_URL_1, "shape": "loose:0"}])
    ids = ["loose:0", "shape:x"]
    args = {"contact_sheet": True, "ids": ids}
    paper = "#faf0e6"
    margins = dict(left=1, top=2, right=3, bottom=1)
    if cropped:
        args["tile_crops"] = [dict(x=i, y=0, width=8, height=8) for i in range(2)]
        args["tile_crops"][0]["contrast_against"] = paper
    png = io.BytesIO()
    Image.new("RGB", (8, 8)).save(png, "PNG")

    async def submit(action, options, project, timeout, chat=""):
        SENT.append((action, options, chat))
        reply = {"png": base64.b64encode(png.getvalue()).decode()}
        if metadata != "legacy":
            reply.update(id=options["ids"][0], source_width=16, source_height=24)
        if metadata == "missing_width":
            del reply["source_width"]
        if "crop" in options:
            reply["crop"] = dict(options["crop"])
            if reply["crop"].pop("contrast_against", None) is not None:
                reply["contrast_margins_px"] = margins
        return reply

    monkeypatch.setattr(canvas, "submit_command", submit)
    token = BOT_CHAT_ID.set(chat["id"])
    try:
        view = canvas.TOOLS["view_canvas"]["handler"]
        if metadata != "confirmed":
            with pytest.raises(ValueError, match="Unconfirmed attachment"):
                await view(args)
            assert len(SENT) == 1
            return
        result = await view(args)
    finally:
        BOT_CHAT_ID.reset(token)
    assert [tile["id"] for tile in result["tiles"]] == ids
    assert [(tile["source_width"], tile["source_height"]) for tile in result["tiles"]] == [(16, 24)] * 2
    assert [tile.get("contrast_against") for tile in result["tiles"]] == [paper if cropped else None, None]
    assert [tile.get("contrast_margins_px") for tile in result["tiles"]] == [margins if cropped else None, None]
    assert all(url not in json.dumps(result) for url in (UPLOAD_URL, UPLOAD_URL_1))
    assert [options.get("_attached_image") for _, options, _ in SENT] == [UPLOAD_URL, None]
    assert [(action, options["ids"], cid) for action, options, cid in SENT] == [
        ("view_canvas", [sid], chat["id"]) for sid in ids]
    assert [options.get("crop") for _, options, _ in SENT] == args.get("tile_crops", [None, None])


def test_contact_sheet_validates_all_attachments_before_relay(relay):
    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "photo.png"),
                              ("loose:1", "https://example.org/image.png", "remote.png"))
    chat_store.create_message(chat_id=chat["id"], role="user", blocks=[
        {"type": "video", "url": "/api/view?filename=a.mp4", "shape": "loose:2"}])
    for cid, index, external, extra in [
        (chat["id"], 0, True, {}), (chat["id"], 0, False, {"_attached_image": UPLOAD_URL_1}),
        ("", 0, False, {}), (_chat_with_uploads()["id"], 0, False, {}),
        *((chat["id"], i, False, {}) for i in (1, 2, 9)),
    ]:
        token = MCP_EXTERNAL.set(external)
        try:
            with pytest.raises(ValueError):
                _run(cid, {"contact_sheet": True, "ids": ["shape:x", f"loose:{index}"], **extra}, "view_canvas")
        finally:
            MCP_EXTERNAL.reset(token)
        assert not SENT


def test_resolve_loose_ref_unknown_index_errors():
    with pytest.raises(ValueError, match=r'no loose upload "loose:9"'):
        resolve_loose_ref("loose:9", {"loose:0": UPLOAD_URL})
    assert resolve_loose_ref("loose:0", {"loose:0": UPLOAD_URL}) == UPLOAD_URL
    assert resolve_loose_ref("shape:abc", {"loose:0": UPLOAD_URL}) == "shape:abc"
    assert resolve_loose_ref(UPLOAD_URL, {}) == UPLOAD_URL


def test_resolve_loose_refs_rewrites_generate_fields():
    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "a.png"), ("loose:1", UPLOAD_URL_1, "b.png"))
    out = resolve_loose_refs(
        {"prompt": "p", "refs": ["loose:0", "shape:canvas"], "base": "loose:1"},
        chat["id"],
    )
    assert out["refs"] == [UPLOAD_URL, "shape:canvas"]
    assert out["base"] == UPLOAD_URL_1
    assert out["prompt"] == "p"


def test_generate_image_loose_0_reaches_mock_generate_as_upload_url(relay):
    """The id the model is given (loose:0) is resolved to the upload file on the generate call."""
    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "photo.png"))
    result = _run(chat["id"], {"prompt": "before after card from the attached photo", "refs": ["loose:0"]})
    assert SENT, result
    action, args, passed_chat = SENT[0]
    assert action == "generate_image"
    assert args["refs"] == [UPLOAD_URL]
    assert "loose:0" not in json.dumps(args)
    assert passed_chat == chat["id"]
    assert result.get("submitted") is True
    assert result.get("ids") == ["shape:gen952"]


def test_generate_image_unknown_loose_index_is_refused(relay):
    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "photo.png"))
    result = _run(chat["id"], {"prompt": "p", "refs": ["loose:9"]})
    assert SENT == []
    assert result["submitted"] is False
    assert result["generation_succeeded"] is False
    assert result["error"] == 'no loose upload "loose:9"'


def test_generate_image_unknown_loose_index_without_chat_is_refused(relay):
    result = _run("", {"prompt": "p", "refs": ["loose:0"]})
    assert SENT == []
    assert result["submitted"] is False
    assert result["error"] == 'no loose upload "loose:0"'


def test_quote_rejects_an_unknown_loose_reference():
    model, info = canvas.quote_route("generate_image", {"prompt": "p", "refs": ["loose:9"]})
    assert model == ""
    refusal = info["param_blocked"]
    assert refusal["kind"] == "invalidReference"
    assert not refusal["submitted"]


@pytest.mark.parametrize("historical", [False, True])
async def test_local_quote_resolves_prepared_reference_from_the_current_chat(monkeypatch, historical):
    chat = _chat_with_uploads(("loose:0", UPLOAD_URL, "photo.png"))
    other = _chat_with_uploads(("loose:0", UPLOAD_URL_1, "other.png"))
    provider = LocalLlmProvider(base_url=lambda: "http://mock-no-network/v1")
    prices = []
    if historical:
        chat_store.create_message(chat_id=chat["id"], role="user", blocks=[
            {"type": "image", "url": UPLOAD_URL_1, "shape": "loose:0"}])
    ref = _replay_history(chat["id"], "")[0]["refs"][0]["id"]
    args = {"prompt": "Draw the uploaded portrait", "refs": [ref]}
    plan = {"steps": [{"text": "Portrait", "tool": "generate_image", "arguments": args}]}
    calls = [{"id": "quote-952", "function": {"name": "quote_plan", "arguments": json.dumps(plan)}}]

    async def request(_session, _method, url, **_kwargs):
        if url.endswith("/chat/completions"):
            return {"choices": [{"message": {"content": "", "tool_calls": calls}}]}
        return {"result": {"tools": [{"name": "generate_image"}]}}

    def select(action, opts, **_kwargs):
        assert action == "generate_image"
        assert opts["refs"] == [UPLOAD_URL]
        return {"edit_model": "reference-edit", "category": "references"}

    async def price(model, inputs):
        prices.append((model, inputs["images"]))
        return 0.10, "exact", ""

    async def cancel(*_args, **_kwargs):
        return "cancel"

    async def emit(_event):
        pass

    async def unexpected_submit(*_args, **_kwargs):
        pytest.fail("the cancelled quote must not submit")

    monkeypatch.setattr(canvas, "select_model", select)
    monkeypatch.setattr(provider, "_request_json", request)
    monkeypatch.setattr(provider, "_threshold", lambda: 0.01)
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_confirm_plan", cancel)
    monkeypatch.setattr(provider, "_mcp_call_tool", unexpected_submit)
    token = BOT_CHAT_ID.set(other["id"])
    try:
        result = await provider.send(TurnRequest(
            chat_id=chat["id"], user_text="Draw the uploaded portrait", lang="en",
            mcp_endpoint="http://mock-no-network/mcp", model="mock",
        ), emit, TurnHandle())
        assert not result.error
        assert prices == [("reference-edit", ["ref-1"])]
        assert BOT_CHAT_ID.get() == other["id"]
        assert args["refs"] == [ref]
    finally:
        BOT_CHAT_ID.reset(token)
