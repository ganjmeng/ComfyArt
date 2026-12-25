import json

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
@pytest.mark.parametrize("interrupted", [False, True], ids=["saved", "before-block-write"])
async def test_restored_question_answers_reach_next_turn(bot_client, fake_provider, interrupted, monkeypatch):
    response = await bot_client.post("/comfyart/bot/chats", json={
        "provider": fake_provider.id, "project": "bakery-brand",
    })
    assert response.status == 200
    chat_id = (await response.json())["chat"]["id"]
    chat_url = f"/comfyart/bot/chats/{chat_id}"
    intro = [{"type": "text", "text": "Choose a direction for the bakery."}]
    message = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=intro, status="streaming")
    spec = bot_asks.validate_spec({"questions": [DIRECTION, TAGLINE]})
    assert spec["kind"] == bot_asks.QUESTION_KIND
    ask = bot_asks.create_ask(chat_id, message["id"], spec)
    if not interrupted:
        chat_store.update_message(chat_id, message["id"], blocks=intro + [bot_asks.pending_ask_to_block(ask)])
    chat_store.abort_unfinished()

    assert bot_asks.reload_pending_from_store() == 1
    restored = bot_asks.PENDING[ask.id]
    assert restored is not ask and restored.abandoned
    tagline = "Bread for the slow mornings"
    url = f"{chat_url}/asks/{ask.id}/answer"
    body = {"answers": {"direction": {"selected": ["linen"]}, "tagline": {"other_text": tagline}}}
    # Neither legacy first-question payloads nor blank required text
    # should consume a restored card or broadcast a partial decision.
    for invalid, status in [
        ({"selected": ["linen"]}, 422),
        ({"answers": {"direction": {"selected": ["linen"]}, "tagline": {"other_text": "  "}}}, 422),
        ({"answers": {"direction": {"selected": "linen"}, "tagline": {"other_text": tagline}}}, 400),
    ]:
        assert (await bot_client.post(url, json=invalid)).status == status
        assert bot_asks.PENDING[ask.id] is restored
    if interrupted:
        # The UI can still display this card via /asks. A competing message
        # update must not consume it or prevent a subsequent submission.
        with monkeypatch.context() as patch:
            patch.setattr(chat_store, "compare_message_blocks", lambda *args: False)
            assert (await bot_client.post(url, json=body)).status == 409
        pending, = (await (await bot_client.get(f"{chat_url}/asks")).json())["asks"]
        assert pending["ask_id"] == ask.id
    answer = await bot_client.post(url, json=body)
    assert answer.status == 202
    assert ask.id not in bot_asks.PENDING
    chat = await (await bot_client.get(chat_url)).json()
    assert [row["id"] for row in chat["messages"]] == [message["id"]]
    first, card = chat["messages"][0]["blocks"]
    assert first == intro[0] and card["ask_id"] == ask.id and card["status"] == "answered"
    assert card["questions"] == spec["questions"]
    if interrupted:
        # Crash after committing the answer but before cleaning up AskStore.
        bot_asks.get_store().put(restored.to_record())
        assert bot_asks.reload_pending_from_store() == 0
        assert bot_asks.get_store().list_all() == []
        assert (await bot_client.post(url, json=body)).status == 409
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


def test_review_replays_with_its_question_and_later_edit(monkeypatch):
    spec = bot_asks.validate_spec({"questions": [
        {**DIRECTION, "collect_option_reasons": True}, TAGLINE,
    ]})
    card = {"type": "ask", **spec, "ask_id": "review", "status": "answered", "answers": {
        "direction": {"selected": ["linen"], "option_reasons": {
            "linen": "Quiet edges", "chrome_default": "Glare obscures the title"}},
        "tagline": {"other_text": "Morning bread"},
    }}
    rows = [{"role": "user", "blocks": [{"type": "text", "text": "brief " * 15000}]},
            {"role": "assistant", "blocks": [card]},
            {"role": "user", "blocks": [{"type": "text", "text": "Keep the title, omit the border"}]}]
    rows.extend({"role": "user", "blocks": [{"type": "text", "text": f"step {i}"}]} for i in range(6))
    monkeypatch.setattr(chat_store, "list_messages", lambda _: [dict(r, id=str(i), status="done") for i, r in enumerate(rows)])
    history = bot_turns._replay_history("chat", "next")
    review, copy = history[1]["question_answers"]
    assert review["prompt"] == DIRECTION["prompt"] and copy["other_text"] == "Morning bread"
    assert [(o["selected"], o["reason"]) for o in review["choices"]] == [
        (True, "Quiet edges"), (False, "Glare obscures the title")]
    assert "Quiet edges" in bot_turns.blocks_text([card])
    assert "Quiet edges" not in history[1]["text"]
    replay, evicted, _ = _fit_history(history, 6000, 0, 0)
    assert evicted and "Quiet edges" not in str(_render_turns(evicted))
    assert replay[1]["role"] == "assistant" and "Quiet edges" in replay[1]["content"]
    assert replay[2]["role"] == "user" and "omit the border" in replay[2]["content"]
    for messages in (fit_history(history), replay):
        assert str(messages).count("Glare obscures") == 1


@pytest.mark.parametrize("edit", ["去掉棉麻纹理。", "Remove the linen texture."])
def test_later_removal_stays_after_the_original_choice(edit):
    card = {"type": "ask", **bot_asks.validate_spec(DIRECTION), "status": "answered", "selected": ["linen"]}
    answers = bot_turns._recorded_question_answers(card)
    history = [{"role": "user", "text": "brief " * 5000},
               {"role": "assistant", "text": "", "question_answers": answers},
               {"role": "user", "text": "Show the layout."},
               {"role": "assistant", "text": "Here is the layout."},
               {"role": "user", "text": edit}]
    history.extend({"role": "user", "text": f"step {i}"} for i in range(6))
    replay, evicted, _ = _fit_history(history, 6000, 0, 0)
    assert edit not in replay[0]["content"] and edit not in str(_render_turns(evicted))
    assert "Warm linen" in replay[1]["content"]
    assert replay[3]["role"] == "user" and edit in replay[3]["content"]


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


def test_thumbnail_selection_survives_summary_and_history():
    from ComfyArt.api.mcp_tools.bot_tools import question_result
    from ComfyArt.bot.agent_loop import _summarize_ask_answers

    options = [{"id": i, "label": i.upper(), "image_url": f"/api/view?filename={i}.png"} for i in ("a", "b")]
    args = {"questions": [{"id": "cover", "prompt": "Pick one cover", "options": options}]}
    spec = bot_asks.validate_spec(args)
    results = [{"status": "done", "urls": [o["image_url"]], "shapes": ["shape:" + o["id"]]}
               for o in reversed(options)]
    bot_asks.pin_option_shapes(spec, [{"type": "tool_result", "name": "mcp__art__wait_generation",
                                      "text": json.dumps({"results": results})}])
    outcome = {"status": "answered", "answers": {"cover": {"selected": ["b"]}}}
    result = question_result(spec, outcome, "")
    assert result["selected_images"] == [{"question_id": "cover", "option_id": "b", "shape_id": "shape:b"}]
    line, = _summarize_ask_answers({"arguments": json.dumps(args)}, json.dumps(result))
    replay, = bot_turns._recorded_question_answers({"type": "ask", **spec, **outcome})
    assert replay["selected"] == [{"id": "b", "label": "B", "shape_id": "shape:b"}]
    assert "shape:b" in line and "shape:a" not in line
    assert "/api/view" not in json.dumps([line, replay, result])


def test_batch_thumbnail_uses_later_canvas_sources_instead_of_the_first_shape():
    from ComfyArt.api.mcp_tools.bot_tools import question_result
    from ComfyArt.bot.generation_bind import annotate_wait_generation_results

    options = [{"id": i, "label": i, "image_url": f"/api/view?filename={i}.png"} for i in ("red", "blue")]
    urls = [o["image_url"] for o in options]
    row = {"id": "shape:holder", "status": "done", "urls": urls, "shapes": ["shape:x", "shape:y"]}
    payload = annotate_wait_generation_results({"results": [row]}, [])
    assert "shape_id" not in row
    wait = {"type": "tool_result", "name": "wait_generation", "text": json.dumps(payload)}
    layers = [{"id": "shape:x", "type": "image", "url": urls[1]},
              {"id": "shape:y", "type": "image", "url": urls[0]}]

    def canvas(items):
        return {"type": "tool_result", "name": "get_canvas", "text": json.dumps({"shapes": items})}

    def selected(blocks):
        spec = bot_asks.validate_spec({"prompt": "Pick a cover", "options": options})
        bot_asks.pin_option_shapes(spec, blocks)
        return question_result(spec, {"status": "answered", "selected": ["blue"]}, "").get("selected_images")

    assert [item["shape_id"] for item in selected([wait, canvas(layers)])] == ["shape:x"]
    assert not selected([canvas(layers), wait])
    assert not selected([wait, canvas(layers[:1])])
    assert not selected([wait, canvas([layers[0], dict(layers[1], url=urls[1])])])
    assert not selected([wait, canvas(layers), canvas([dict(layers[0], url=urls[0])])])


def test_replaced_image_keeps_answer_without_replaying_stale_layer():
    from ComfyArt.api.mcp_tools.bot_tools import question_result

    options = [{"id": key, "label": key, "image_url": f"/{key}.png"} for key in ("oak", "ink")]
    rows = [{"status": "done", "shapes": ["shape:" + o["id"]], "urls": [o["image_url"]]} for o in options]
    wait = {"type": "tool_result", "name": "wait_generation", "text": json.dumps({"results": rows})}
    changed = {"type": "tool_result", "name": "get_canvas", "text": json.dumps({"shapes": [
        {"id": "shape:oak", "type": "image", "url": "/new.png"},
        {"id": "shape:ink", "type": "image", "url": "/ink.png"},
    ]})}
    args = {"questions": [{"id": "cover", "prompt": "Select a cover", "options": options}]}
    spec = bot_asks.validate_spec(args)
    bot_asks.pin_option_shapes(spec, [wait, changed])
    assert bot_asks.option_shapes(spec["questions"][0]["options"]) == {"ink": "shape:ink"}
    outcome = {"status": "answered", "answers": {"cover": {"selected": ["oak"]}}}
    assert "selected_images" not in question_result(spec, outcome, "")
    replay, = bot_turns._recorded_question_answers({"type": "ask", **spec, **outcome})
    assert replay["selected"] == [{"id": "oak", "label": "oak"}]

    fresh = bot_asks.validate_spec(args)
    bot_asks.pin_option_shapes(fresh, [changed, wait])
    assert question_result(fresh, outcome, "")["selected_images"][0]["shape_id"] == "shape:oak"


def test_replay_invalidates_only_changed_choices_after_answer(monkeypatch):
    url = "/linen.png"
    spec = bot_asks.validate_spec({"questions": [{**DIRECTION, "options": [
        {**DIRECTION["options"][0], "image_url": url}, DIRECTION["options"][1],
    ]}]})
    wait = {"type": "tool_result", "name": "wait_generation", "text": json.dumps({"results": [
        {"status": "done", "shapes": ["shape:cover"], "urls": [url]},
    ]})}
    bot_asks.pin_option_shapes(spec, [wait])
    card = {"type": "ask", **spec, "status": "answered", "answers": {"direction": {"selected": ["linen"]}}}
    changed = {"type": "tool_result", "name": "get_canvas", "text": json.dumps({"shapes": [
        {"id": "shape:cover", "type": "image", "url": "/new.png"},
    ]})}
    rows = [{"id": "first", "role": "assistant", "status": "done", "blocks": [wait, card]},
            {"id": "second", "role": "assistant", "status": "done", "blocks": []}]
    monkeypatch.setattr(chat_store, "list_messages", lambda _: rows)

    def replay(*later):
        rows[1]["blocks"] = list(later)
        return json.dumps(bot_turns._replay_history("chat", "next"))

    assert "shape:cover" in replay(dict(changed, status="error"))
    changed_history = replay(changed)
    assert "needs_reference_check" in changed_history and "shape:cover" not in changed_history
    assert "shape:cover" not in replay({"type": "tool_result", "name": "delete_shapes",
                                         "text": json.dumps({"deleted": ["shape:cover"]})})
    rows[0]["blocks"].append(changed)
    assert "Warm linen" in replay() and "shape:cover" not in replay()
    assert card["questions"][0]["options"][0]["shape_id"] == "shape:cover"


def test_replay_drops_obsolete_placement_from_before_reselection(monkeypatch):
    options = [{"id": k, "label": k, "image_url": f"/{k}.png", "shape_id": f"shape:{k}"}
               for k in ("lime", "violet")]

    def card(key):
        return {"type": "ask", "kind": "question", "status": "answered",
                "questions": [{"id": "cover", "prompt": "Pick a cover", "options": options}],
                "answers": {"cover": {"selected": [key]}}}

    def wait(*keys):
        return {"type": "tool_result", "name": "wait_generation", "text": json.dumps({"results": [
            {"status": "done", "shapes": [f"shape:{k}"], "urls": [f"/{k}.png"]} for k in keys
        ]})}

    removed = {"type": "tool_result", "name": "delete_shapes", "text": '{"deleted":["shape:violet"]}'}
    rows = [{"id": "first", "role": "assistant", "status": "done",
             "blocks": [wait("lime", "violet", "seal"), card("lime")]},
            {"id": "second", "role": "assistant", "status": "done", "blocks": [card("violet"), removed]}]
    monkeypatch.setattr(chat_store, "list_messages", lambda _: rows)
    first, second = bot_turns._replay_history("chat", "next")
    assert [s["id"] for s in first["result"]["shapes"]] == ["shape:lime", "shape:seal"]
    assert second["question_answers"][0]["selected"] == [
        {"id": "violet", "label": "violet", "needs_reference_check": True}]
    # Empty legacy statuses still count when deletion succeeded.
    removed.update(status="", text='{"status":"","deleted":["shape:violet"]}')
    assert bot_turns._replay_history("chat", "next") == [first, second]
    removed["text"] = '{"success":false,"deleted":["shape:violet"]}'
    selected = bot_turns._replay_history("chat", "next")[1]["question_answers"][0]["selected"]
    assert selected[0]["shape_id"] == "shape:violet"
    removed["text"] = '{"deleted":["shape:violet"]}'
    # A replacement placed after the answer may reuse the ID, even in the same turn.
    rows[1]["blocks"].append(wait("violet"))
    assert bot_turns._replay_history("chat", "next")[1]["result"]["shapes"][0]["id"] == "shape:violet"


def test_ambiguous_thumbnails_never_guess_a_reference():
    urls = ["board", "board", "batch", "copy", "removed", "unknown"]
    options = [{"id": str(i), "label": str(i), "image_url": url, "shape_id": "shape:forged"}
               for i, url in enumerate(urls)]
    spec = bot_asks.validate_spec({"prompt": "Choose a layout", "options": options})
    rows = [{"status": "done", "urls": sources, "shapes": shapes} for sources, shapes in [
        (["board"], ["shape:board"]), (["batch", "other"], ["shape:first", "shape:last"]),
        (["copy"], ["shape:left"]), (["copy"], ["shape:right"]), (["removed"], ["shape:old"]),
    ]]
    bot_asks.pin_option_shapes(spec, [
        {"type": "tool_result", "name": "wait_generation", "text": json.dumps({"results": rows})},
        {"type": "tool_result", "name": "delete_shapes", "text": json.dumps({"deleted": ["shape:old"]})},
    ])
    assert all("shape_id" not in o for o in spec["options"])


@pytest.mark.asyncio
async def test_choice_without_a_turn_transcript_retains_text_only(monkeypatch):
    from ComfyArt.api.mcp_tools import bot_tools

    async def reply(chat_id, state, spec):
        return {"status": "answered", "selected": ["fog"]}

    monkeypatch.setattr(bot_tools, "bot_turn_state", lambda: ("external", object()))
    monkeypatch.setattr(bot_tools, "_active_skill", lambda _: "")
    monkeypatch.setattr(bot_tools, "_await_ask", reply)
    result = await bot_tools.ask_user({"prompt": "Choose a finish", "options": [
        {"id": "fog", "label": "Frosted", "image_url": "/api/view?filename=fog.png"},
        {"id": "gloss", "label": "Glossy"},
    ]})
    assert result["selected"] == ["fog"] and "selected_images" not in result


@pytest.mark.asyncio
async def test_reselect_prior_thumbnail_requires_fresh_unique_canvas_match(monkeypatch):
    from ComfyArt.api.mcp_tools import bot_tools

    options = [{"id": k, "label": k, "image_url": f"/{k}.png"} for k in ("dawn", "dusk")]
    args = {"questions": [{"id": "sky", "prompt": "Which cover?", "options": options}]}
    spec = bot_asks.validate_spec(args)
    wait = {"type": "tool_result", "name": "wait_generation", "text": json.dumps({"results": [
        {"status": "done", "urls": [o["image_url"]], "shapes": ["shape:" + o["id"]]} for o in options
    ]})}
    bot_asks.pin_option_shapes(spec, [wait])
    first = {"type": "ask", **spec, "status": "answered", "answers": {"sky": {"selected": ["dawn"]}}}
    rows = [{"id": "one", "role": "assistant", "blocks": [wait, first], "status": "done"}]
    monkeypatch.setattr(chat_store, "list_messages", lambda _: rows)
    state = bot_turns._TurnState(None, "test", "two")
    history = bot_turns._replay_with_thumbnails("test", "two", prior=state.prior_thumbnails)
    assert "/dusk.png" not in str(history)

    def canvas(*layers):
        return {"type": "tool_result", "name": "get_canvas", "text": json.dumps({"shapes": list(layers)})}

    layer = {"type": "image", "id": "shape:dusk", "url": "/dusk.png"}
    changed = canvas(dict(layer, url="/other.png"))
    later = []

    async def choose(*_):
        state.blocks.extend(later)
        return {"status": "answered", "answers": {"sky": {"selected": ["dusk"]}}}

    monkeypatch.setattr(bot_tools, "bot_turn_state", lambda: ("test", state))
    monkeypatch.setattr(bot_tools, "_active_skill", lambda _: "")
    monkeypatch.setattr(bot_tools, "_await_ask", choose)
    state.blocks = [canvas(layer)]
    result = await bot_tools.ask_user(args)
    assert result["selected_images"] == [{"question_id": "sky", "option_id": "dusk", "shape_id": "shape:dusk"}]
    assert "/dusk.png" not in str(result)
    for blocks in ([], [changed], [canvas(layer, dict(layer, id="shape:duplicate"))]):
        state.blocks = blocks
        assert "selected_images" not in await bot_tools.ask_user(args)
    state.blocks = [canvas(layer)]
    later.append(changed)
    assert "selected_images" not in await bot_tools.ask_user(args)
