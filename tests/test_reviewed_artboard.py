from unittest.mock import AsyncMock

import pytest

from ComfyArt.api import bot_asks
from ComfyArt.api.mcp_tools import canvas


def review_card(**changes):
    return {"questions": [{
        "id": "direction", "prompt": "Choose the final artboard.",
        "options": [
            {"id": "a", "label": "Amber", "image_url": "/api/view?filename=a.png&subfolder=comfyart&type=input"},
            {"id": "b", "label": "Paper", "image_url": "/api/view?filename=b.png&subfolder=comfyart&type=input"},
        ],
        "reviewed_artboards": True, **changes,
    }]}


def test_reviewed_artboard_card_keeps_opt_in_and_disables_preselection():
    [question] = bot_asks.validate_spec(review_card(defaults=["a"]))["questions"]
    assert question["reviewed_artboards"] is True
    assert question["collect_option_reasons"] is True
    assert question["preselect"] is False
    assert not question.get("defaults")


@pytest.mark.asyncio
async def test_fabricated_binding_never_relays_an_export(monkeypatch):
    relay = AsyncMock(return_value={})
    monkeypatch.setattr(canvas, "_relay_run", relay)
    with pytest.raises(ValueError, match="review"):
        await canvas._export_artboard({
            "id": "shape:same-name", "width": 100, "height": 150,
            "reviewed_artboard": {"ask_id": "forged", "question_id": "direction"},
        })
    relay.assert_not_awaited()


@pytest.fixture
def review_exports(monkeypatch, tmp_path):
    from hashlib import sha256
    from types import SimpleNamespace

    from PIL import Image

    from ComfyArt.api import reviewed_artboard

    chat_id = "chat"
    chat = {"user": "review-owner", "project": "review-project"}
    state = SimpleNamespace(message_id="review-message", blocks=[])
    options = review_card()["questions"][0]["options"]
    urls = {item["id"]: item["image_url"] for item in options}
    files = {key: tmp_path / f"{key}.png" for key in urls}
    exports = {}
    for key, color in (("a", "brown"), ("b", "ivory")):
        Image.new("RGB", (100, 150), color).save(files[key])
        exports[key] = {
            "id": f"shape:{key}", "status": "done", "format": "png", "width": 100, "height": 150,
            "url": urls[key], "content_revision": key * 64, "sha256": sha256(files[key].read_bytes()).hexdigest(),
        }
    import json

    for key, exported in exports.items():
        state.blocks.extend([
            {"type": "tool_use", "id": key, "name": "export_artboard",
             "input": {field: exported[field] for field in ("id", "width", "height")}},
            {"type": "tool_result", "name": "export_artboard", "id": key,
             "status": "success", "text": json.dumps(exported)},
        ])

    def view_path(url):
        return next(str(files[key]) for key, candidate in urls.items() if url == candidate)

    async def relay(action, args, project, timeout=20.0, chat=None, *, owner=None):
        assert (chat, project, owner) == (chat_id, "review-project", "review-owner")
        if action == "get_canvas":
            assert args["export_revisions_for"] == ["shape:a", "shape:b"]
            return {"export_revisions": {
                item["id"]: {field: item[field] for field in ("width", "height", "content_revision")}
                for item in exports.values()
            }}
        assert action == "deliver_reviewed_artboard" and args["id"] == "shape:b"
        assert args[reviewed_artboard.BRIDGE] == {
            "revision": exports["b"]["content_revision"], "sha256": exports["b"]["sha256"],
            "url": exports["b"]["url"],
        }
        return exports["b"]

    saved = [{"role": "assistant", "id": state.message_id, "blocks": state.blocks}]
    monkeypatch.setattr(reviewed_artboard, "_owned_turn", lambda chat_id: (state, chat))
    monkeypatch.setattr(reviewed_artboard.chat_store, "get_chat", lambda id: chat if id == chat_id else None)
    monkeypatch.setattr(reviewed_artboard.chat_store, "list_messages", lambda id: saved)
    monkeypatch.setattr(canvas, "view_path", view_path)
    monkeypatch.setattr(canvas, "BOT_CHAT_ID", SimpleNamespace(get=lambda: chat_id))
    send = AsyncMock(side_effect=relay)
    monkeypatch.setattr(reviewed_artboard, "submit_command", send)
    return reviewed_artboard, state, files, exports, send


@pytest.mark.asyncio
async def test_native_review_keeps_the_authorized_durable_ask_id(review_exports, monkeypatch):
    from types import SimpleNamespace

    from ComfyArt.api import paid_guard
    from ComfyArt.api.mcp_tools import bot_tools

    review, state, _, exports, send = review_exports
    state.run_ask_id = "saved-review"
    monkeypatch.setattr(bot_tools, "bot_turn_state", lambda: ("chat", state))
    monkeypatch.setattr(bot_tools, "_active_skill", lambda _chat: "")
    monkeypatch.setattr(paid_guard, "mcp_turn_is_current", lambda: True)
    scope = paid_guard.MCP_TURN.set(("chat", SimpleNamespace(message_id=state.message_id)))
    answers = {"direction": {"selected": ["b"]}}

    async def answer(chat_id, active, spec, *, ask_id):
        assert (chat_id, active, ask_id) == ("chat", state, "saved-review")
        send.assert_awaited_once()
        assert spec[review.PINS]["options"]["b"]["sha256"] == exports["b"]["sha256"]
        return {"status": "answered", "ask_id": ask_id, "selected": ["b"], "answers": answers}

    monkeypatch.setattr(bot_tools, "_await_ask", answer)
    try:
        result = await bot_tools.ask_user({**review_card(), bot_asks.RUN_ASK_ID_KEY: "saved-review"})
    finally:
        paid_guard.MCP_TURN.reset(scope)
    assert state.run_ask_id == ""
    assert result["answers"] == answers
    assert result["reviewed_artboard"] == {"ask_id": "saved-review", "question_id": "direction"}
    assert result["reviewed_artboard_frame_id"] == "shape:b"


@pytest.mark.asyncio
async def test_approved_delivery_uses_selected_revision_and_checks_saved_preview(review_exports):
    from PIL import Image

    review, state, files, exports, send = review_exports
    spec = bot_asks.validate_spec(review_card())
    await review.pin_review("chat", spec)
    assert review.preview_image("chat", spec, "b") == files["b"].read_bytes()
    with pytest.raises(ValueError, match="not bound"):
        review.preview_image("other-chat", spec, "b")
    answer = {"direction": {"selected": ["b"]}}
    review.verify_answer("chat", spec, answer)
    saved = {**spec, "type": "ask", "status": "answered", "ask_id": "confirmed", "answers": answer}
    state.blocks.append(saved)
    binding, frame = review.binding(saved, saved)
    assert frame == "shape:b"
    args = {"id": frame, "width": 100, "height": 150, "reviewed_artboard": binding}
    with pytest.raises(ValueError, match="selected artboard"):
        await canvas._export_artboard({**args, "id": "shape:a"})
    with pytest.raises(ValueError, match="current artboard review"):
        await canvas._export_artboard({**args, "reviewed_artboard": {**binding, "ask_id": "other"}})
    original = files["b"].read_bytes()
    Image.new("RGB", (100, 150), "plum").save(files["b"])
    with pytest.raises(ValueError, match="preview is missing or changed"):
        await canvas._export_artboard(args)
    assert send.await_count == 1  # Only the read-only canvas inspection during pinning.
    files["b"].write_bytes(original)
    assert await canvas._export_artboard(args) == exports["b"]
    assert send.await_count == 2


@pytest.mark.asyncio
async def test_review_rejects_two_choices_for_one_export(review_exports):
    review, _, _, exports, send = review_exports
    spec = bot_asks.validate_spec(review_card())
    spec["questions"][0]["options"][1]["image_url"] = exports["a"]["url"]
    with pytest.raises(ValueError, match="distinct"):
        await review.pin_review("chat", spec)
    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_approved_delivery_rejects_another_url_even_with_identical_bytes(review_exports, monkeypatch):
    review, state, files, exports, send = review_exports
    spec = bot_asks.validate_spec(review_card())
    await review.pin_review("chat", spec)
    answer = {"direction": {"selected": ["b"]}}
    saved = {**spec, "type": "ask", "status": "answered", "ask_id": "confirmed", "answers": answer}
    state.blocks.append(saved)
    binding, frame = review.binding(saved, saved)

    alias = "/api/view?filename=duplicate.png&subfolder=comfyart&type=input"
    resolve = canvas.view_path
    monkeypatch.setattr(canvas, "view_path", lambda url: str(files["b"]) if url == alias else resolve(url))
    send.side_effect = None
    send.return_value = {**exports["b"], "url": alias}
    with pytest.raises(ValueError, match="approved review"):
        await canvas._export_artboard({
            "id": frame, "width": 100, "height": 150, "reviewed_artboard": binding,
        })


@pytest.mark.asyncio
async def test_reviewed_delivery_rechecks_pinned_bytes_after_browser_response(review_exports):
    from PIL import Image

    review, state, files, exports, send = review_exports
    spec = bot_asks.validate_spec(review_card())
    await review.pin_review("chat", spec)
    answer = {"direction": {"selected": ["b"]}}
    saved = {**spec, "type": "ask", "status": "answered", "ask_id": "confirmed", "answers": answer}
    state.blocks.append(saved)
    binding, frame = review.binding(saved, saved)

    async def tamper(_action, _args, *_params, **_options):
        Image.new("RGB", (100, 150), "pink").save(files["b"])
        return exports["b"]

    send.side_effect = tamper
    with pytest.raises(ValueError, match="saved PNG bytes do not match"):
        await canvas._export_artboard({
            "id": frame, "width": 100, "height": 150, "reviewed_artboard": binding,
        })


@pytest.mark.asyncio
async def test_reviewed_delivery_rechecks_latest_review_after_browser_response(review_exports):
    review, state, _, exports, send = review_exports
    spec = bot_asks.validate_spec(review_card())
    await review.pin_review("chat", spec)
    answer = {"direction": {"selected": ["b"]}}
    saved = {**spec, "type": "ask", "status": "answered", "ask_id": "confirmed", "answers": answer}
    state.blocks.append(saved)
    binding, frame = review.binding(saved, saved)

    async def supersede(_action, _args, *_params, **_options):
        state.blocks.append({**saved, "ask_id": "fresh", "status": "pending"})
        return exports["b"]

    send.side_effect = supersede
    with pytest.raises(ValueError, match="review changed during delivery"):
        await canvas._export_artboard({
            "id": frame, "width": 100, "height": 150, "reviewed_artboard": binding,
        })


@pytest.mark.asyncio
async def test_reviewed_delivery_asks_old_frontend_to_reopen_without_fallback(review_exports, monkeypatch):
    review, state, _, _, send = review_exports
    spec = bot_asks.validate_spec(review_card())
    await review.pin_review("chat", spec)
    answer = {"direction": {"selected": ["b"]}}
    saved = {**spec, "type": "ask", "status": "answered", "ask_id": "confirmed", "answers": answer}
    state.blocks.append(saved)
    binding, frame = review.binding(saved, saved)
    send.side_effect = ValueError("unknown command deliver_reviewed_artboard")
    ordinary = AsyncMock()
    monkeypatch.setattr(canvas, "_relay_run", ordinary)
    with pytest.raises(ValueError, match="Reopen the canvas"):
        await canvas._export_artboard({
            "id": frame, "width": 100, "height": 150, "reviewed_artboard": binding,
        })
    assert send.await_count == 2
    ordinary.assert_not_awaited()


@pytest.mark.asyncio
async def test_review_card_routes_duplicate_option_ids_by_question_and_preserves_legacy_shape(review_exports):
    import json

    from ComfyArt.api.bot_turns import _recorded_option_reviews
    from ComfyArt.api.mcp_tools.bot_tools import question_result

    review, state, files, exports, send = review_exports
    first = review_card()["questions"][0]
    second = review_card(id="detail")["questions"][0]
    for option, reversed_option in zip(second["options"], reversed(first["options"]), strict=True):
        option["image_url"] = reversed_option["image_url"]
    mixed = review_card(id="html", collect_option_reasons=True, reviewed_artboards=False,
                        reviewed_html_slot="layout")["questions"][0]
    with pytest.raises(ValueError, match="protected HTML"):
        bot_asks.validate_spec({"questions": [first, mixed]})
    spec = bot_asks.validate_spec({"questions": [first, second], "allow_skip": False})

    await review.pin_review("chat", spec)
    send.assert_awaited_once()
    assert review.preview_image("chat", spec, "b", "direction") == files["b"].read_bytes()
    assert review.preview_image("chat", spec, "b", "detail") == files["a"].read_bytes()
    for question_id in (None, "unknown"):
        with pytest.raises(ValueError, match="question"):
            review.preview_image("chat", spec, "b", question_id)

    answers = {"direction": {"selected": ["b"]}, "detail": {"selected": ["b"]}}
    original = files["a"].read_bytes()
    files["a"].write_bytes(files["b"].read_bytes())
    with pytest.raises(ValueError, match="preview is missing or changed"):
        review.verify_answer("chat", spec, answers)
    files["a"].write_bytes(original)
    review.verify_answer("chat", spec, answers)
    saved = {**spec, "type": "ask", "status": "answered", "ask_id": "two-reviews", "answers": answers}
    state.blocks.append(saved)
    fields = question_result(spec, saved, "")
    assert "reviewed_artboard" not in fields
    approvals = fields["reviewed_artboards"]
    assert approvals == {
        question_id: {
            "reviewed_artboard": {"ask_id": "two-reviews", "question_id": question_id},
            "reviewed_artboard_frame_id": exports[option]["id"],
        }
        for question_id, option in (("direction", "b"), ("detail", "a"))
    }
    for line, answer in zip(_recorded_option_reviews(saved), approvals.values(), strict=True):
        history = json.loads(line[line.index("{"):-1])
        assert {key: history[key] for key in answer} == answer
    assert not review.result_fields(spec, {**saved, "answers": {}})

    def export_args(question_id, frame):
        return {"id": frame, "width": 100, "height": 150,
                "reviewed_artboard": approvals[question_id]["reviewed_artboard"]}

    with pytest.raises(ValueError, match="selected artboard"):
        await canvas._export_artboard(export_args("detail", exports["b"]["id"]))
    assert await canvas._export_artboard(export_args("direction", exports["b"]["id"])) == exports["b"]

    async def deliver(action, args, *_context, **_owner):
        assert action == review.DELIVER
        assert args[review.BRIDGE]["url"] == exports["a"]["url"]
        return exports["a"]

    send.side_effect = deliver
    args = export_args("detail", exports["a"]["id"])
    assert await canvas._export_artboard(args) == exports["a"]
    state.blocks.append({**saved, "ask_id": "superseding", "status": "pending"})
    for question_id, value in approvals.items():
        with pytest.raises(ValueError, match="pending or missing"):
            await canvas._export_artboard(export_args(question_id, value["reviewed_artboard_frame_id"]))
