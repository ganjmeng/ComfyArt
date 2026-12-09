"""Persist option reasons on restored questions without treating them as a choice."""

import json

import pytest

from ComfyArt.api import bot_asks, bot_turns, chat_store, project_store


SOURCE_A = "/api/view?filename=warm.png&subfolder=comfyart&type=input"
SOURCE_B = "/api/view?filename=clear+type.png&subfolder=comfyart%2Freviews&type=input"
SAVED_SOURCE_B = "/view?rand=123&type=input&subfolder=comfyart/reviews&filename=clear%20type.png"


def _snapshot(*images):
    records = {}
    for index, (sid, src) in enumerate(images):
        aid = f"asset:review-{index}"
        records[aid] = {"id": aid, "typeName": "asset", "type": "image", "props": {"src": src}}
        records[sid] = {"id": sid, "typeName": "shape", "type": "image", "props": {"assetId": aid}}
    return json.dumps({"document": {"store": records}, "session": {}})


def _review_spec():
    return bot_asks.validate_spec({"questions": [{
        "id": "direction",
        "prompt": "Choose the direction",
        "options": [
            {"id": "a", "label": "Warm", "image_url": SOURCE_A},
            {"id": "b", "label": "Clear", "image_url": SOURCE_B},
        ],
        "collect_option_reasons": True,
        "allow_other": True,
    }]})


def _decode_review(text):
    return json.loads(text.split(": ", 1)[1][:-1])


async def test_restored_option_reasons_follow_the_question_and_answer(bot_client, fake_provider):
    created = await bot_client.post("/comfyart/bot/chats", json={"project": "review", "provider": "fake-test"})
    chat = (await created.json())["chat"]
    spec = _review_spec()
    message = chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[], status="done")
    ask = bot_asks.create_ask(chat["id"], message["id"], spec)
    chat_store.update_message(chat["id"], message["id"], blocks=[bot_asks.pending_ask_to_block(ask)])
    bot_asks.reload_pending_from_store()
    assert bot_asks.PENDING[ask.id].abandoned
    answer_url = f"/comfyart/bot/chats/{chat['id']}/asks/{ask.id}/answer"
    valid = {"selected": ["b"], "option_reasons": {"a": "Small type", "b": " Clear hierarchy "}}
    for invalid, flat in (
        ({**valid, "option_reasons": {"future": "Wrong ask"}}, {}),
        ({**valid, "option_reasons": {"a": ["Not text"]}}, {}),
        ({**valid, "option_reasons": {"a": "x" * 501}}, {}),
        ({**valid, "selected": []}, {}),
        ({**valid, "selected": [], "other_text": "  "}, {}),
        (valid, {"selected": ["a"]}),
        (valid, {"selected": []}),
        ({"selected": ["b"]}, {"selected": ["a"]}),
    ):
        rejected = await bot_client.post(answer_url, json={"answers": {"direction": invalid}, **flat})
        assert rejected.status == 422
        assert ask.id in bot_asks.PENDING

    accepted = await bot_client.post(answer_url, json={"answers": {"direction": valid}})
    assert accepted.status == 202
    current = await bot_client.get(f"/comfyart/bot/chats/{chat['id']}")
    block = (await current.json())["messages"][0]["blocks"][0]
    assert block["ask_id"] == ask.id and block["status"] == "answered"
    assert block["selected"] == ["b"]
    assert block["answers"]["direction"]["option_reasons"] == {"a": "Small type", "b": "Clear hierarchy"}
    assert not bot_turns.blocks_text([{**block, "status": "pending"}])
    replay = bot_turns.blocks_text([block])
    assert "no new action or approval" in replay
    expected = {
        "ask_id": ask.id, "question_id": "direction", "choices": [
            {"id": "a", "label": "Warm", "selected": False, "reason": "Small type"},
            {"id": "b", "label": "Clear", "selected": True, "reason": "Clear hierarchy"},
        ],
    }
    assert _decode_review(replay) == expected
    project_store.save_project(chat["user"], chat["project"],
                               _snapshot(("shape:warm", SOURCE_A), ("shape:clear", SAVED_SOURCE_B)), "Review", [])
    [history] = bot_turns._replay_history(chat["id"], "new-turn")
    assert set(history) == {"role", "text"}
    assert "no new action or approval" in history["text"]
    assert not any(url in history["text"] for url in (SOURCE_A, SOURCE_B, SAVED_SOURCE_B))
    expected["choices"][1]["image_shape_id"] = "shape:clear"
    assert _decode_review(history["text"]) == expected
    legacy = {"type": "ask", "status": "answered", "questions": [None], "answers": {}}
    assert not bot_turns.blocks_text([legacy])
    no_reason = {**block, "answers": {"direction": {"selected": ["b"]}}}
    assert '"id": "b", "label": "Clear", "selected": true' in bot_turns.blocks_text([no_reason])
    assert not bot_turns.blocks_text([{**block, "answers": {"direction": {"selected": []}}}])


@pytest.mark.parametrize("status", ["missing", "stale", "duplicate", "shared", "foreign-owner", "foreign-project",
                                    "malformed", "pending", "non-review", "multiple", "foreign-src", "preview"])
def test_review_image_requires_an_answer_and_a_unique_owned_shape(fresh_user_dir, status):
    chat = chat_store.create_chat(user="alice", project="design", provider="fake-test")
    spec = _review_spec()
    block = {"type": "ask", "ask_id": "review-ask", "status": "answered", **spec,
             "answers": {"direction": {"selected": ["b"], "option_reasons": {"b": "clearer title"}}}}
    snapshot = _snapshot(("shape:clear", SAVED_SOURCE_B))
    owner, project = chat["user"], chat["project"]
    if status == "stale":
        snapshot = _snapshot(("shape:clear", SOURCE_A))
    elif status == "duplicate":
        snapshot = _snapshot(("shape:clear", SAVED_SOURCE_B), ("shape:copy", SOURCE_B))
    elif status == "shared":
        spec["questions"][0]["options"][0]["image_url"] = SAVED_SOURCE_B
    elif status == "foreign-owner":
        owner = "bob"
    elif status == "foreign-project":
        project = "other-design"
    elif status == "malformed":
        snapshot = '{"document":{"store":[]}}'
    elif status == "pending":
        block["status"] = "pending"
    elif status == "non-review":
        block["kind"] = bot_asks.RUN_APPROVAL_KIND
    elif status == "multiple":
        block["answers"]["direction"]["selected"] = ["a", "b"]
    elif status == "foreign-src":
        spec["questions"][0]["options"][1]["image_url"] = f"https://outside.example{SOURCE_B}"
    elif status == "preview":
        spec["questions"][0]["options"][1]["image_url"] += "&preview=webp"
    if status != "missing":
        project_store.save_project(owner, project, snapshot, "Directions", [])
    chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[block], status="done")
    previous = bot_turns.blocks_text([block])
    expected = [{"role": "assistant", "text": previous}] if previous else []
    assert bot_turns._replay_history(chat["id"], "new-turn") == expected


@pytest.mark.parametrize("source", [
    "//outside.example/api/view?filename=clear.png",
    "/comfyart/thumb?url=/api/view%3Ffilename%3Dclear.png",
    "/view?filename=clear.png&channel=a",
    "/view?filename=clear.png&type=input&type=output",
    "/view?filename=..%2Fclear.png&type=input",
    "/view?filename=clear.png&subfolder=tmp%2F..",
    "/view?filename=clear.png%20%5Binput%5D",
    "/view?filename=bad%00.png",
    "/view?filename=bad%zz.png",
    "/view?filename=clear.png#fragment",
])
def test_review_identity_rejects_noncanonical_view_locators(source):
    assert bot_turns._review_view_identity(source) is None


async def test_regular_question_still_accepts_legacy_skip(bot_client, fake_provider):
    created = await bot_client.post("/comfyart/bot/chats", json={"project": "review", "provider": "fake-test"})
    chat = (await created.json())["chat"]
    spec = bot_asks.validate_spec({"prompt": "Choose", "options": [
        {"id": "a", "label": "Warm"}, {"id": "b", "label": "Clear"},
    ]})
    ask = bot_asks.create_ask(chat["id"], "", spec)
    url = f"/comfyart/bot/chats/{chat['id']}/asks/{ask.id}/answer"
    rejected = await bot_client.post(url, json={
        "answers": {"_": {"selected": ["b"], "option_reasons": {"b": "Extra field"}}},
    })
    assert rejected.status == 422 and ask.id in bot_asks.PENDING
    skipped = await bot_client.post(url, json={"answers": {"_": {"selected": []}}})
    assert skipped.status == 202 and ask.id not in bot_asks.PENDING
