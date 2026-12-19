"""Option reasons stay advisory and native reviews bind exact artboards."""

import json
import re
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from ComfyArt.api import bot_asks, bot_turns, chat_store, reviewed_artboard
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools.bot_tools import question_result
from ComfyArt.bot import local_llm
from ComfyArt.bot.providers import BotEvent
from test_e2e_ask_card_960 import agent, no_paid_keys, ws_forward  # noqa: F401
from test_e2e_comment_edit import app_url, mock_ws, pw  # noqa: F401
from test_skill_param_guard_e2e_956_957 import _call


def question(options, **fields):
    return {"id": "direction", "prompt": "Choose a direction", "options": options, **fields}


async def test_option_reasons_survive_restore_without_creating_an_approval(bot_client, fake_provider):
    created = await bot_client.post("/comfyart/bot/chats", json={"project": "review", "provider": "fake-test"})
    chat = (await created.json())["chat"]["id"]
    options = [{"id": "a", "label": "Amber"}, {"id": "b", "label": "Paper"}]
    spec = bot_asks.validate_spec({"questions": [question(options, collect_option_reasons=True)]})
    message = chat_store.create_message(chat_id=chat, role="assistant", blocks=[], status="done")
    ask = bot_asks.create_ask(chat, message["id"], spec)
    chat_store.update_message(chat, message["id"], blocks=[bot_asks.pending_ask_to_block(ask)])
    bot_asks.reload_pending_from_store()
    assert bot_asks.PENDING[ask.id].abandoned
    url = f"/comfyart/bot/chats/{chat}/asks/{ask.id}/answer"
    reasons = {"a": "Small type", "b": " Clear hierarchy "}
    for ids, notes in (([], reasons), (["b"], {"unknown": "No"}), (["b"], {"a": "x" * 501})):
        result = await bot_client.post(url, json={"answers": {"direction": {"selected": ids, "option_reasons": notes}}})
        assert result.status == 422 and ask.id in bot_asks.PENDING
    result = await bot_client.post(url, json={"answers": {"direction": {"selected": ["b"], "option_reasons": reasons}}})
    assert result.status == 202
    [block] = chat_store.list_messages(chat)[0]["blocks"]
    assert not bot_turns.blocks_text([{**block, "status": "pending"}])
    history = bot_turns.blocks_text([block])
    assert "no new action or approval" in history
    assert json.loads(history[history.index("{"):-1])["choices"] == [
        {**options[0], "selected": False, "reason": "Small type"},
        {**options[1], "selected": True, "reason": "Clear hierarchy"},
    ]


async def test_restored_ordinary_answers_survive_history_compression(monkeypatch):
    from conftest import write_settings
    from ComfyArt.api import ask_store, bot

    write_settings(**{"enable-bot": True})
    monkeypatch.setattr(bot_asks, "PENDING", {})
    monkeypatch.setattr(ask_store, "_STORE", ask_store.JsonAskStore())
    chat = chat_store.create_chat(user="default", project="review", provider="local-llm")["id"]
    choices = [
        ("count", "How many heroes?", "One hero", "Three heroes"),
        ("audience", "Who is the audience?", "Urban renters", "Suburban owners"),
    ]
    spec = bot_asks.validate_spec({"questions": [
        question([{"id": "a", "label": picked, "description": f"Direction for {qid}",
                   "image_url": "/api/view?filename=preview.png"},
                  {"id": "b", "label": alternate, "description": "Discarded"}], id=qid, prompt=prompt)
        for qid, prompt, picked, alternate in choices
    ]})
    chat_store.create_message(chat_id=chat, role="user", status="done",
                              blocks=[{"type": "text", "text": "Plan a cover. " * 1800}])
    message = chat_store.create_message(chat_id=chat, role="assistant", blocks=[], status="done")
    ask = bot_asks.create_ask(chat, message["id"], spec)
    chat_store.update_message(chat, message["id"], blocks=[bot_asks.pending_ask_to_block(ask)])
    bot_asks.reload_pending_from_store()
    assert bot_asks.PENDING[ask.id].abandoned
    body = {"answers": {qid: {"selected": ["a"]} for qid, *_ in choices}}
    request = SimpleNamespace(headers={}, match_info={"cid": chat, "aid": ask.id}, json=AsyncMock(return_value=body))
    result = await bot.bot_answer_ask(request)
    assert result.status == 202
    for i in range(6):
        chat_store.create_message(chat_id=chat, role="user", status="done",
                                  blocks=[{"type": "text", "text": f"Refinement {i}"}])
    history = bot_turns._replay_history(chat, "")
    recent = history[1:2]
    card = recent[0]["answer_cards"][0]
    core_budget = local_llm.count_tokens(card["core"])
    reserved = local_llm.input_token_budget(4000, 0) - core_budget
    assert local_llm.fit_history(recent, context_window=4000, reserved_tokens=reserved) == [
        {"role": "assistant", "content": card["core"]}]
    for window, compressed in ((32_000, False), (4_000, True)):
        messages = local_llm.fit_history(history, context_window=window)
        assert (messages[0]["role"] == "system") == compressed
        rendered = "\n".join(m["content"] for m in messages)
        for qid, _, picked, alternate in choices:
            assert qid in rendered and rendered.count(picked) == 1
            assert alternate not in rendered and "Discarded" not in rendered
            assert rendered.count(f"Direction for {qid}") == 1
        assert all("Direction for" not in m["content"] for m in messages if m["role"] == "system")
        assert "image_url" not in rendered and "preview.png" not in rendered
        assert "no new action or approval" in rendered.lower()


def test_only_submitted_question_answers_are_replayed():
    options = [{"id": "a", "label": "Amber", "recommended": True}, {"id": "b", "label": "Paper"}]
    spec = bot_asks.validate_spec({"prompt": "Palette?", "options": options, "allow_other": True})
    block = {**spec, "type": "ask", "status": "answered", "selected": [], "other_text": "Ivory"}
    text = bot_turns.blocks_text([block])
    assert "Ivory" in text and "Amber" not in text
    for override in ({"status": "pending"}, {"status": "expired"}, {"other_text": ""},
                     {"kind": bot_asks.RUN_APPROVAL_KIND}, {"kind": "plan_quote"}, {"skipped": True}):
        assert not bot_turns.blocks_text([{**block, **override}])


def exports_at(folder):
    options, exports = [], {}
    for key, label, color in (("a", "Amber", "peru"), ("b", "Paper", "ivory")):
        file = folder / f"{key}.png"
        Image.new("RGB", (480, 640), color).save(file)
        url = f"/api/view?filename={file.name}&subfolder=comfyart&type=input"
        options.append({"id": key, "label": label, "image_url": url})
        exports[key] = {"id": f"shape:{key}", "status": "done", "format": "png", "width": 480, "height": 640,
                        "url": url, "content_revision": key * 64, "sha256": sha256(file.read_bytes()).hexdigest()}
    return options, exports


async def test_reviewed_artboards_bind_colliding_option_ids_by_question(monkeypatch, tmp_path):
    review = reviewed_artboard
    options, exports = exports_at(tmp_path)
    chat = {"user": "owner", "project": "review"}
    state = SimpleNamespace(message_id="m", blocks=[])
    for item in exports.values():
        state.blocks.extend([
            {"type": "tool_use", "id": item["id"], "name": "export_artboard",
             "input": {key: item[key] for key in ("id", "width", "height")}},
            {"type": "tool_result", "id": item["id"], "name": "export_artboard",
             "status": "success", "text": json.dumps(item)},
        ])
    monkeypatch.setattr(review, "_owned_turn", lambda _: (state, chat))
    monkeypatch.setattr(review.chat_store, "get_chat", lambda _: chat)
    monkeypatch.setattr(review.chat_store, "list_messages", lambda _: [{"role": "assistant", "id": "m", "blocks": state.blocks}])
    monkeypatch.setattr(canvas, "view_path", lambda url: str(tmp_path / ("a.png" if url == exports["a"]["url"] else "b.png")))
    monkeypatch.setattr(canvas, "BOT_CHAT_ID", SimpleNamespace(get=lambda: "chat"))
    revisions = {e["id"]: {k: e[k] for k in ("width", "height", "content_revision")} for e in exports.values()}
    send = AsyncMock(return_value={"export_revisions": revisions})
    monkeypatch.setattr(review, "submit_command", send)
    first = question(options, reviewed_artboards=True, defaults=["b"])
    second = question([{**a, "image_url": b["image_url"]} for a, b in zip(options, reversed(options))],
                      id="detail", reviewed_artboards=True)
    spec = bot_asks.validate_spec({"questions": [first, second]})
    assert all(q["collect_option_reasons"] and not q.get("defaults") for q in spec["questions"])
    await review.pin_review("chat", spec)
    send.assert_awaited_once()
    assert review.preview_image("chat", spec, "b", "direction") == (tmp_path / "b.png").read_bytes()
    assert review.preview_image("chat", spec, "b", "detail") == (tmp_path / "a.png").read_bytes()
    with pytest.raises(ValueError, match="question"):
        review.preview_image("chat", spec, "b")
    answers = {qid: {"selected": ["b"]} for qid in ("direction", "detail")}
    original = (tmp_path / "a.png").read_bytes()
    (tmp_path / "a.png").write_bytes((tmp_path / "b.png").read_bytes())
    with pytest.raises(ValueError, match="preview is missing or changed"):
        review.verify_answer("chat", spec, answers)
    (tmp_path / "a.png").write_bytes(original)
    review.verify_answer("chat", spec, answers)
    saved = {**spec, "type": "ask", "status": "answered", "ask_id": "confirmed", "answers": answers}
    state.blocks.append(saved)
    fields = question_result(spec, saved, "")
    assert "reviewed_artboard" not in fields
    for qid, chosen in (("direction", "b"), ("detail", "a")):
        result = fields["reviewed_artboards"][qid]
        assert result["reviewed_artboard_frame_id"] == exports[chosen]["id"]
        args = {"id": exports[chosen]["id"], "width": 480, "height": 640,
                "reviewed_artboard": result["reviewed_artboard"]}
        with pytest.raises(ValueError, match="selected artboard"):
            await canvas._export_artboard({**args, "id": "shape:wrong"})
        send.return_value = exports[chosen]
        assert await canvas._export_artboard(args) == exports[chosen]
        assert send.await_args.args[1][review.BRIDGE]["sha256"] == exports[chosen]["sha256"]


async def test_review_inspection_and_multiline_reasons_do_not_submit(app_url, agent, ws_forward, monkeypatch):
    import folder_paths

    if not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file():
        pytest.skip("needs built dist/")
    folder = Path(folder_paths.get_input_directory()) / "comfyart"
    folder.mkdir(parents=True, exist_ok=True)
    options, exports = exports_at(folder)

    async def pin(chat_id, spec):
        chat = chat_store.get_chat(chat_id)
        spec[reviewed_artboard.PINS] = {"chat_id": chat_id, "owner": chat["user"], "project": chat["project"], "options": {
            key: {"id": item["id"], "url": item["url"], "size": [480, 640],
                  "revision": item["content_revision"], "sha256": item["sha256"]} for key, item in exports.items()
        }}

    async def script(actor, _turn, emit):
        actor.review = await _call(actor, emit, "ask_user", {"questions": [question(options, reviewed_artboards=True)]}, 1)
        await emit(BotEvent(t="delta", text="Review recorded."))

    monkeypatch.setattr(reviewed_artboard, "pin_review", pin)
    agent.steps = script
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(viewport={"width": 390, "height": 780})
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
            await context.add_init_script("localStorage.setItem('comfyart.lang','en')")
            page = await context.new_page()
            await page.goto(app_url + "?project=decision-review&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.locator(".ca-composer").get_by_text(agent.label, exact=True).wait_for()
            composer = page.locator(".ca-composer__input")
            await composer.fill("Review the artboards")
            await composer.press("Enter")
            card = page.get_by_test_id("question-dock").locator(".ca-q")
            inspect = card.get_by_role("button", name="Inspect Amber", exact=True)
            await inspect.click()
            dialog = page.get_by_role("dialog", name="Review artboards")
            image = dialog.get_by_test_id("reviewed-artboard-image")
            await pw.expect(image).to_have_attribute("alt", "Amber")
            await dialog.get_by_role("button", name="B. Paper", exact=True).click()
            await pw.expect(image).to_have_attribute("alt", "Paper")
            png = await image.evaluate("async img => Array.from(new Uint8Array(await (await fetch(img.src)).arrayBuffer()))")
            assert sha256(bytes(png)).hexdigest() == exports["b"]["sha256"]
            await page.keyboard.press("Escape")
            await pw.expect(inspect).to_be_focused()
            await pw.expect(card.locator(".ca-q__submit")).to_be_disabled()
            await card.locator(".ca-q__opt").get_by_text("Paper", exact=True).click()
            await card.get_by_text("Option reasons (optional)", exact=True).click()
            reason = card.get_by_role("textbox", name="Paper", exact=True)
            await reason.fill("Clear hierarchy")
            await reason.press("Enter")
            await reason.press_sequentially("Enough contrast")
            await pw.expect(reason).to_have_value("Clear hierarchy\nEnough contrast")
            assert not hasattr(agent, "review")
            await card.locator(".ca-q__submit").click()
            await page.get_by_text("Review recorded.", exact=True).wait_for()
            assert agent.review["reviewed_artboard_frame_id"] == "shape:b"
            assert agent.review["answers"]["direction"]["option_reasons"] == {"b": "Clear hierarchy\nEnough contrast"}
        finally:
            await browser.close()
