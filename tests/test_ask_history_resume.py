import pytest

from ComfyArt.api import bot_asks, bot_turns, chat_store
from ComfyArt.bot.local_llm import _fit_history, _render_turns, fit_history
from conftest import wait_bot_done

DIRECTION = {"id": "direction", "prompt": "Which brand direction fits the bakery?",
             "options": [{"id": "linen", "label": "Warm linen", "description": "Natural fibers"},
                         {"id": "chrome_default", "label": "Polished chrome",
                          "description": "Reflective finishes"}],
             "defaults": ["chrome_default"]}
TAGLINE = {"id": "tagline", "prompt": "What tagline should the brand use?",
           "allow_other": True}


@pytest.mark.asyncio
async def test_restored_question_answers_reach_next_turn(bot_client, fake_provider):
    response = await bot_client.post("/comfyart/bot/chats", json={
        "provider": fake_provider.id, "project": "bakery-brand",
    })
    assert response.status == 200
    chat_id = (await response.json())["chat"]["id"]
    chat_url = f"/comfyart/bot/chats/{chat_id}"
    message = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[])
    spec = bot_asks.validate_spec({"questions": [DIRECTION, TAGLINE]})
    assert spec["kind"] == bot_asks.QUESTION_KIND
    ask = bot_asks.create_ask(chat_id, message["id"], spec)
    chat_store.update_message(chat_id, message["id"], blocks=[bot_asks.pending_ask_to_block(ask)])

    assert bot_asks.reload_pending_from_store() == 1
    restored = bot_asks.PENDING[ask.id]
    assert restored is not ask and restored.abandoned
    tagline = "Bread for the slow mornings"
    answer = await bot_client.post(f"{chat_url}/asks/{ask.id}/answer", json={
        "answers": {"direction": {"selected": ["linen"]}, "tagline": {"other_text": tagline}},
    })
    assert answer.status == 202
    assert ask.id not in bot_asks.PENDING
    chat = await (await bot_client.get(chat_url)).json()
    assert [row["id"] for row in chat["messages"]] == [message["id"]]
    assert not chat["chat"]["busy"]
    assert fake_provider.last_turn is None

    follow_up = await bot_client.post(f"{chat_url}/send", json={"text": "Draft the brand brief."})
    assert follow_up.status == 200
    await wait_bot_done(bot_client, chat_id)
    history = fake_provider.last_turn.history
    replay = fit_history(history)
    text = "\n".join(row["content"] for row in replay)
    assert not any(DIRECTION["prompt"] in row["text"] for row in history)
    for expected in (DIRECTION["prompt"], "Warm linen", TAGLINE["prompt"], tagline):
        assert expected in text
    for hidden in ("Polished chrome", "chrome_default", "Reflective finishes", "Natural fibers"):
        assert hidden not in text


def test_flat_question_answer_replays():
    spec = bot_asks.validate_spec(DIRECTION)
    block = {"type": "ask", **spec, "status": "answered", "selected": ["linen"]}
    answers = bot_turns._recorded_question_answers(block)
    replay = fit_history([{"role": "assistant", "text": "", "question_answers": answers}])
    text = "\n".join(row["content"] for row in replay)
    assert DIRECTION["prompt"] in text
    assert "Warm linen" in text
    assert "Polished chrome" not in text
    assert not bot_turns._recorded_question_answers({**block, "answers": {}})
    assert not bot_turns._recorded_question_answers({**block, "selected": ["unknown"]})


def test_summary_preserves_the_whole_card_as_history_only():
    spec = bot_asks.validate_spec({"questions": [DIRECTION, TAGLINE]})
    answers = bot_turns._recorded_question_answers({
        "type": "ask", **spec, "status": "answered",
        "answers": {"direction": {"selected": ["linen"]}, "tagline": {"other_text": "Seed & salt"}},
    })
    history = [{"role": "user", "text": "brief " * 5000},
               {"role": "assistant", "text": "", "question_answers": answers}]
    history.extend({"role": "user", "text": f"step {i}"} for i in range(6))
    replay, evicted, _ = _fit_history(history, 3000, 0, 0)
    assert evicted and replay[0]["role"] == "system" and replay[1]["role"] == "assistant"
    for needle in ("Warm linen", "Seed & salt"):
        assert needle in replay[1]["content"]
        assert needle not in replay[0]["content"] and needle not in str(_render_turns(evicted))
    assert history[1]["question_answers"] == answers


@pytest.mark.parametrize(("kind", "status", "selected"), [
    (bot_asks.QUESTION_KIND, "pending", ["linen"]),
    (bot_asks.QUESTION_KIND, "answered", []),
    ("plan_quote", "answered", ["start"]),
    (bot_asks.RUN_APPROVAL_KIND, "answered", ["start"]),
])
def test_non_answers_stay_out_of_history(kind, status, selected):
    spec = bot_asks.validate_spec(DIRECTION if kind == bot_asks.QUESTION_KIND else {
        "prompt": "Start production?",
        "options": [{"id": "start", "label": "Start"}, {"id": "cancel", "label": "Cancel"}],
    })
    block = {"type": "ask", **spec, "kind": kind, "status": status, "selected": selected}
    assert bot_turns._recorded_question_answers(block) == []
