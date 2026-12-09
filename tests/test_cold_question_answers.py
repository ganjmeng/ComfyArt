"""Restore ordinary user answers in the cold provider history."""

from hashlib import sha256
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiohttp.test_utils import make_mocked_request
import pytest

from ComfyArt.api import bot, bot_asks, bot_turns, chat_store
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.providers import TurnHandle, TurnResult


DIRECTION = {
    "id": "direction",
    "prompt": "选择 AEROBREW 终稿的创意方向",
    "options": [{"id": "A", "label": "01 极简棚拍"}, {"id": "B", "label": "02 晨间生活场景"}],
}
TITLE = {
    "id": "copy",
    "prompt": "哪一句投放文案必须逐字保留？",
    "options": [{"id": "A", "label": "仅优惠标题"}, {"id": "B", "label": "优惠标题和说明"}],
    "allow_other": True,
}
COPY = "限时立减 $20 · 30天无忧退换"
HISTORY_LABEL = "[Historical user answer; no new action or approval: "


def recorded_answers(history):
    return [
        json.loads(line.removeprefix(HISTORY_LABEL).removesuffix("]"))
        for message in history
        for line in message["text"].splitlines()
        if line.startswith(HISTORY_LABEL)
    ]


@pytest.mark.parametrize("saved_card", [True, False], ids=["card-saved", "ask-only"])
async def test_cold_reopened_question_preserves_exact_answer_and_original_refs(monkeypatch, fresh_user_dir, saved_card):
    monkeypatch.setattr(bot, "bot_enabled", lambda: True)
    monkeypatch.setattr(bot, "_owned_chat", lambda request: chat_store.get_chat(request.match_info["cid"]))
    chat = chat_store.create_chat(user="default", project="p", provider="local-llm")
    chat_id = chat["id"]
    source_row = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[])
    archive = os.environ.get("AEROBREW_ARCHIVE")
    names = ("archived-anchor.jpeg", "archived-board.png")
    if archive:
        root = Path(archive) / "1058-meta-ads-originals"
        case = json.loads((root / "receipt.json").read_text())["comfyart"]
        files = [case[stage]["original"] for stage in ("stage1a", "stage1b")]
        for original in files:
            blob = (root / original["path"]).read_bytes()
            assert sha256(blob).hexdigest() == original["sha256"]
        names = tuple(Path(item["path"]).name for item in files)
    shapes = ("shape:product-anchor", "shape:direction-board")
    sources = [
        {"type": "image", "shape": shape, "url": f"/api/view?filename={name}&type=input"}
        for shape, name in zip(shapes, names, strict=True)
    ]
    chat_store.update_message(chat_id, source_row["id"], blocks=sources)

    assistant = chat_store.create_message(chat_id=chat_id, role="assistant",
                                          blocks=[{"type": "text", "text": "请选择方向和文案。"}])
    spec = bot_asks.validate_spec({"questions": [DIRECTION, TITLE]})
    ask = bot_asks.create_ask(chat_id, assistant["id"], spec)
    if saved_card:
        chat_store.update_message(chat_id, assistant["id"], blocks=[
            *assistant["blocks"], bot_asks.pending_ask_to_block(ask),
        ])
    assert bot_asks.reload_pending_from_store() == 1
    assert bot_asks.PENDING[ask.id].abandoned

    current = TurnHandle()
    new_row = chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[], status="streaming")
    state = bot_turns._TurnState(current, chat_id, new_row["id"])
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat_id, state)
    request = make_mocked_request("POST", "/answer", match_info={"cid": chat_id, "aid": ask.id})
    request.json = AsyncMock(return_value={
        "answers": {"direction": {"selected": ["A"]}, "copy": {"selected": [], "other_text": COPY}},
    })

    assert (await bot.bot_answer_ask(request)).status == 202
    assert (await bot.bot_answer_ask(request)).status == 409
    restored = next(row for row in chat_store.list_messages(chat_id) if row["id"] == assistant["id"])
    assert restored["blocks"][0]["text"] == "请选择方向和文案。"
    [restored_ask] = [block for block in restored["blocks"] if block.get("ask_id") == ask.id]
    assert restored_ask["status"] == "answered"
    assert restored_ask["answers"]["copy"]["other_text"] == COPY

    assert LocalLlmProvider._turn_placement_ratio(chat_id, current, "meta-ads-creative-director") is None
    planner = AsyncMock(return_value=TurnResult(aborted=True))
    monkeypatch.setattr(bot_turns, "get_provider", lambda _: SimpleNamespace(send=planner))
    await bot_turns._run_turn(chat, "请再次核对已确认的广告文案", state, lang="zh")
    planner.assert_awaited_once()
    history = planner.await_args.args[0].history
    assert recorded_answers(history) == [
        {"question": DIRECTION["prompt"], "selected": [{"id": "A", "label": "01 极简棚拍"}]},
        {"question": TITLE["prompt"], "other_text": COPY},
    ]
    assert "02 晨间生活场景" not in json.dumps(history, ensure_ascii=False)
    assert [ref["id"] for row in history for ref in row.get("refs", [])] == list(shapes)


def test_cold_history_replays_flat_ordinary_answers_only():
    spec = bot_asks.validate_spec(DIRECTION)
    answered = {"type": "ask", "status": "answered", **spec, "selected": ["A"]}
    pending = {**answered, "status": "pending", "selected": ["B"]}
    skipped = {**answered, "selected": []}
    approval = {**answered, "kind": bot_asks.RUN_APPROVAL_KIND}
    expired = {**answered, "status": "expired"}
    rejected = {**answered, "selected": ["missing"]}
    text = bot_turns.blocks_text([answered, pending, skipped, approval, expired, rejected])
    assert recorded_answers([{"text": text}]) == [
        {"question": DIRECTION["prompt"], "selected": [{"id": "A", "label": "01 极简棚拍"}]},
    ]
