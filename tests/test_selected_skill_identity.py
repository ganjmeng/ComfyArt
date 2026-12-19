import asyncio

import pytest

from ComfyArt.api.bot_send import compose_provider_text
from ComfyArt.bot.skill_output import apply_generate, single_image_skip


@pytest.mark.parametrize(("alias", "canonical"), [
    ("角色设定表", "character-sheet-design"),
    ("包装设计", "packaging-design-director"),
])
def test_output_lock_uses_selected_id_or_legacy_name(alias, canonical):
    brief = "Make a study"
    personal = compose_provider_text(brief, skill_id=alias)
    assert f"id={alias!r}" in personal
    assert "Output lock:" not in personal
    assert "Output lock:" in compose_provider_text(brief, skill_id=canonical)
    assert "Output lock:" in compose_provider_text(brief, skill_name=alias)


def test_selected_skill_identity_is_task_local():
    from ComfyArt.bot.skill_output import selected_skill_id

    alias = "角色设定表"
    canonical = "character-sheet-design"
    preset = "turnaround"

    async def generate(selected):
        token = selected_skill_id.set(selected)
        try:
            await asyncio.sleep(0)
            pixels = apply_generate({"skill": alias, "width": 1536, "height": 1024,
                                     "count": 2, "preset": preset}, alias)
            ratio = apply_generate({"ratio": "4:3", "count": 2, "preset": preset}, alias)
            skip = single_image_skip("generate_image", alias, "en", 1, preset)
            other = apply_generate({"skill": canonical, "preset": preset}, alias)
            return pixels, ratio, skip, other
        finally:
            selected_skill_id.reset(token)

    async def overlap():
        return await asyncio.gather(generate(alias), generate(canonical))

    (pixels, ratio, skip, other), (legacy, _, legacy_skip, _) = asyncio.run(overlap())
    assert (pixels["skill"], pixels["width"], pixels["height"], pixels["count"]) == (
        alias, 1536, 1024, 2,
    )
    assert (ratio["skill"], ratio["ratio"], ratio["count"]) == (alias, "4:3", 2)
    assert skip is None
    assert other["skill"] == canonical
    assert legacy["skill"] == alias
    assert other["count"] == legacy["count"] == 1
    assert legacy_skip is not None


def test_follow_up_keeps_delivered_selection_until_queued_chip_is_sent(monkeypatch):
    from ComfyArt.api import bot_turns, chat_store, skill_param_guard
    from ComfyArt.bot.agent_loop import current_skill_from_chat

    alias = "餐厅网站创建器"
    rows = [
        {"id": "u", "role": "user", "status": "done",
         "blocks": [{"type": "skill", "name": "Lunch", "skill_id": alias}]},
        {"id": "follow", "role": "user", "status": "done",
         "blocks": [{"type": "text", "text": "Use the same menu."}]},
        {"id": "next", "role": "user", "status": "queued",
         "blocks": [{"type": "skill", "name": alias}]},
    ]
    monkeypatch.setattr(chat_store, "list_messages", lambda chat_id: rows)
    state = bot_turns._TurnState(None, "c", "reply")
    bot_turns._replay_history("c", "reply", state=state)
    assert state.skill_id == current_skill_from_chat("c") == alias
    assert skill_param_guard.context_from_chat("c").skill_id == alias

    rows[-1]["status"] = "done"
    bot_turns._replay_history("c", "reply", state=state)
    assert state.skill_id == ""
    assert current_skill_from_chat("c") == "restaurant-website"
