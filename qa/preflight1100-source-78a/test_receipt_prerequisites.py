"""Demonstrate prerequisite behavior on the sealed source trees without sockets."""

import asyncio
import json
import socket
from pathlib import Path


def deny_network(*_args, **_kwargs):
    raise AssertionError("Network is disabled for prerequisite evidence")


def test_exact_78a_checkpoint_fence_needs_expiry_for_selection(monkeypatch, fresh_user_dir):
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    monkeypatch.setattr(socket.socket, "connect", deny_network)
    monkeypatch.setattr(socket.socket, "connect_ex", deny_network)
    clock = [100.0]
    store = SqliteRunStore(clock=lambda: clock[0])
    store.create_run(run_id="scope-test", chat_id="chat", message_id="", mode="interactive", goal="test",
                     owner_id="owner", workspace_id="workspace", project_id="project")
    assert store.acquire_lease("scope-test", "lease-1", 5)
    clock[0] = 106.0
    old_writer_saved = store.save_checkpoint("scope-test", "lease-1", status="paused", step=0, state={"test": 1})
    assert old_writer_saved
    assert store.acquire_lease("scope-test", "lease-2", 5)
    old_writer_after_reacquire_saved = store.save_checkpoint("scope-test", "lease-1", status="paused", step=0,
                                                            state={"test": 2})
    assert not old_writer_after_reacquire_saved
    assert store.get_run("scope-test", owner_id="other") is None
    assert store.get_run("scope-test", owner_id="owner", workspace_id="other") is None
    print(json.dumps({"expired_original_checkpoint_saved": old_writer_saved,
                      "superseded_original_checkpoint_saved": old_writer_after_reacquire_saved}))


def test_exact_78a_frozen_multi_question_intake_remains_generic():
    from ComfyArt.api.bot_asks import validate_answer, validate_spec

    evidence = Path(__file__).with_name("paired-78a-first") / "evidence.json"
    archive = json.loads(evidence.read_text())
    cards = [event["arguments"] for event in archive["model_fixture"] if event["tool"] == "ask_user"]
    assert len(cards) == 3 and len(archive["intake_answers"]) == 2
    for raw, sent in zip(cards[:2], archive["intake_answers"], strict=True):
        spec = validate_spec(raw)
        assert len(spec["questions"]) == 3 and sent["status"] == 202
        answer = sent["body"]
        validate_answer(spec, answer["selected"], answer["other_text"], answer["answers"])
    assert archive["intake_answers"][1]["body"]["answers"]["columns"]["selected"] == ["A", "B", "C"]


async def test_exact_218d965_matched_image_receipt_strips_provider_identity(monkeypatch):
    from ComfyArt.api.mcp_commands import ImageSubmission, _settle_image_receipt

    monkeypatch.setattr(socket.socket, "connect", deny_network)
    future = asyncio.get_running_loop().create_future()
    accepted = ImageSubmission("loopback-tab", "fixture-project", "fixture-image", 0.03, future,
                               phase="accepted", holder="shape:fixture", task_id="ws:fixture-task")
    assert _settle_image_receipt(accepted, {"ok": True, "result": {
        "ids": ["shape:fixture"], "task_id": "ws:fixture-task", "submitted": True,
    }})
    result = await future
    assert result["ids"] == ["shape:fixture"] and result["submitted"] is True
    assert "task_id" not in result
    print(json.dumps({"accepted_provider_task_retained_for_tool": "task_id" in result, "holder": result["ids"][0]}))
