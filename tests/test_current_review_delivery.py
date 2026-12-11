import json
from types import SimpleNamespace

import pytest

from ComfyArt.api import reviewed_artboard
from ComfyArt.api.bot_turns import ACTIVE_TURNS
from test_agent_budget_391 import Rig, calls, reply, stop_of
from test_native_artboard_self_check import CURRENT_RECEIPT, FRAME, REQUEST, TOOL


@pytest.mark.parametrize("change", ["none", "pending", "chosen", "delivered", "same-frame", "ordinary"])
async def test_review_replace_invalidates_old_delivery(monkeypatch, change):
    chat_id, message_id = "c", "assistant-message"
    selected_before, selected_after = FRAME, "shape:replace"
    owner, project = "review-owner", "review-project"
    question = "direction"
    scope = {
        "chat_id": chat_id, "owner": owner, "project": project,
        "options": {"a": {"id": selected_before}, "b": {"id": selected_after}},
    }
    original = {
        "type": "ask", "kind": "question", "status": "answered", "ask_id": "original",
        "questions": [{"id": question, "reviewed_artboards": True}],
        "answers": {question: {"selected": ["a"]}}, reviewed_artboard.PINS: scope,
    }
    blocks = []
    state = SimpleNamespace(message_id=message_id, blocks=blocks)
    monkeypatch.setitem(ACTIVE_TURNS, chat_id, state)
    monkeypatch.setattr(reviewed_artboard.chat_store, "get_chat", lambda _: {"user": owner, "project": project})
    monkeypatch.setattr(reviewed_artboard.chat_store, "list_messages", lambda _: [
        {"role": "assistant", "id": "prior-review", "blocks": [original]},
        {"role": "assistant", "id": message_id, "blocks": []},
    ])

    def export(frame, ask):
        return {**REQUEST, "id": frame, "reviewed_artboard": {"ask_id": ask, "question_id": question}}

    def transport(name, args, index):
        if name == TOOL:
            if args["id"] == selected_after:
                blocks.append({**original, "ask_id": "replacement", "answers": {question: {"selected": ["b"]}}})
            return json.dumps({**CURRENT_RECEIPT, "id": args["id"]})
        assert name == "get_canvas"
        if not blocks and change != "none":
            next_review = {**original, "ask_id": "replacement",
                           "answers": {question: {"selected": ["a" if change == "same-frame" else "b"]}}}
            if change == "pending":
                next_review["status"] = "pending"
            if change == "ordinary":
                del next_review[reviewed_artboard.PINS]
            blocks.append(next_review)
        return json.dumps({
            "shapes": [{**REQUEST, "id": frame, "type": "frame"} for frame in (selected_before, selected_after)],
            "export_revisions": {frame: {field: CURRENT_RECEIPT[field] for field in
                                         ("width", "height", "content_revision")}
                                 for frame in (selected_before, selected_after)},
        })

    steps = [calls((TOOL, export(selected_before, "original")))]
    if change == "delivered":
        steps.append(calls((TOOL, export(selected_after, "replacement"))))
    closing = "Your approved artboard is ready."
    rig = Rig(monkeypatch, [*steps, reply(closing)], mcp=transport)
    result, events = await rig.send("Deliver only the approved artboard as PNG.")

    expected = ([selected_after] if change == "delivered" else [selected_before]
                if change in ("none", "ordinary") else [])
    assert result.run["self_check"]["placed_ids"] == expected
    assert stop_of(result)["code"] == ("done" if expected else "stuck:self_check_failed")
    assert any(event.t == "delta" and event.text == closing for event in events) is bool(expected)
    assert not rig.paid_mcp()
