"""Persist option reasons on restored questions without treating them as a choice."""

import json

from ComfyArt.api import bot_asks, bot_turns, chat_store


async def test_restored_option_reasons_follow_the_question_and_answer(bot_client, fake_provider):
    created = await bot_client.post("/comfyart/bot/chats", json={"project": "review", "provider": "fake-test"})
    chat = (await created.json())["chat"]
    spec = bot_asks.validate_spec({"questions": [{
        "id": "direction",
        "prompt": "Choose the direction",
        "options": [{"id": "a", "label": "Warm"}, {"id": "b", "label": "Clear"}],
        "collect_option_reasons": True,
        "allow_other": True,
    }]})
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
    assert json.loads(replay.split(": ", 1)[1][:-1]) == {
        "ask_id": ask.id, "question_id": "direction", "choices": [
            {"id": "a", "label": "Warm", "selected": False, "reason": "Small type"},
            {"id": "b", "label": "Clear", "selected": True, "reason": "Clear hierarchy"},
        ],
    }
    legacy = {"type": "ask", "status": "answered", "questions": [None], "answers": {}}
    assert not bot_turns.blocks_text([legacy])
    no_reason = {**block, "answers": {"direction": {"selected": ["b"]}}}
    assert '"id": "b", "label": "Clear", "selected": true' in bot_turns.blocks_text([no_reason])
    assert not bot_turns.blocks_text([{**block, "answers": {"direction": {"selected": []}}}])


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
