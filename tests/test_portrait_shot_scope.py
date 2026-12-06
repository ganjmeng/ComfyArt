"""#1108 confirmed crop scope for the shared image preflight."""

from types import SimpleNamespace

import pytest

from ComfyArt.api import chat_store, portrait_studio as portrait
from ComfyArt.api.bot_turns import ACTIVE_TURNS
from ComfyArt.api.mcp_tools import portrait as portrait_tools
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID

SOURCE = "shape:subject"
PLAN_INPUT = {"refs": [SOURCE], "locked": ["face and hairstyle"]}


def _new_chat():
    return chat_store.create_chat(user="default", project="portrait-scope", provider="local-llm")["id"]


def _answer(option, *, lang="en", question=None, other_text=""):
    return {"type": "ask", "status": "answered",
            "questions": [question] if question is not None else portrait.card_questions(lang),
            "answers": {portrait.PS_SHOTS: {"selected": [option], "other_text": other_text}}}


def _generate(shot, **extra):
    return {"skill": portrait.SKILL, "shot": shot, "refs": [SOURCE], **extra}


@pytest.mark.parametrize("option,scope", [
    ("A", ["closeup", "half", "three_quarter"]),
    ("B", ["closeup", "half", "three_quarter", "full"]),
    ("C", ["half"]),
])
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_native_archived_choice_limits_crops(option, scope, lang):
    cid = _new_chat()
    chat_store.create_message(chat_id=cid, role="user", blocks=[{"type": "text", "text": "Portrait set"}])
    chat_store.create_message(chat_id=cid, role="assistant", blocks=[_answer(option, lang=lang)])
    for shot in portrait.SHOT_KEYS:
        refusal = portrait.shot_scope_refusal(_generate(shot), cid, lang=lang)
        if shot in scope:
            assert refusal is None
        else:
            assert refusal["kind"] == portrait.SHOT_SCOPE_REFUSAL and refusal["allowed_shots"] == scope
            assert refusal["lang"] == lang and refusal["submitted"] is False and refusal["charged"] is False


def test_current_half_scope_ignores_past_card_and_later_unrelated_questions(monkeypatch):
    cid = _new_chat()
    chat_store.create_message(chat_id=cid, role="assistant", blocks=[_answer("B")])
    scene = portrait.card_questions("en")[-1]
    monkeypatch.setitem(ACTIVE_TURNS, cid, SimpleNamespace(message_id="current", blocks=[
        _answer("C"), {"type": "ask", "status": "answered", "questions": [scene], "selected": ["A"]},
    ]))
    assert portrait.shot_scope_refusal(_generate("full"), cid)["allowed_shots"] == ["half"]
    assert portrait.shot_scope_refusal(_generate("half", fallback_for="old/edit"), cid) is None


def test_custom_crops_are_read_from_the_option_the_user_saw(monkeypatch):
    cid = _new_chat()
    custom = {"id": portrait.PS_SHOTS, "options": [
        {"id": "A", "label": "Half body + Full body"}, {"id": "C", "label": "Full body"},
    ]}
    turn = SimpleNamespace(message_id="current", blocks=[_answer("C", question=custom)])
    monkeypatch.setitem(ACTIVE_TURNS, cid, turn)
    assert portrait.shot_scope_refusal(_generate("full"), cid) is None
    assert portrait.shot_scope_refusal(_generate("half"), cid)["allowed_shots"] == ["full"]
    turn.blocks.append(_answer("A", question=custom))
    assert portrait.shot_scope_refusal(_generate("closeup"), cid)["allowed_shots"] == ["half", "full"]


@pytest.mark.parametrize("block", [
    _answer("C", other_text="Two or three different crops"),
    _answer("C", question={"id": portrait.PS_SHOTS, "options": [
        {"id": "C", "label": "Something cropped creatively for my campaign"},
    ]}),
])
def test_new_freeform_or_unrecognized_answer_stays_open(monkeypatch, block):
    cid = _new_chat()
    monkeypatch.setitem(ACTIVE_TURNS, cid, SimpleNamespace(message_id="current", blocks=[_answer("C"), block]))
    assert portrait.shot_scope_refusal(_generate("full"), cid) is None


async def test_custom_plan_is_scoped_to_its_turn_and_user_card_beats_it(monkeypatch):
    cid = _new_chat()
    turn = SimpleNamespace(message_id="current", blocks=[])
    monkeypatch.setitem(ACTIVE_TURNS, cid, turn)
    token = BOT_CHAT_ID.set(cid)
    try:
        plan = await portrait_tools.portrait_studio_plan({**PLAN_INPUT, "shots": ["full", "half"]})
        assert [slot["shot"] for slot in plan["slots"]] == ["full", "half"]
        assert portrait.shot_scope_refusal(_generate("closeup"), cid)["allowed_shots"] == ["full", "half"]
        turn.blocks.append(_answer("C"))
        assert portrait.shot_scope_refusal(_generate("full"), cid)["allowed_shots"] == ["half"]
        plan = await portrait_tools.portrait_studio_plan({**PLAN_INPUT, "shots": ["full", "half"]})
        assert [slot["shot"] for slot in plan["slots"]] == ["half"]
        turn.blocks.clear()
        turn.message_id = "new-send"
        assert portrait.shot_scope_refusal(_generate("closeup"), cid) is None
    finally:
        BOT_CHAT_ID.reset(token)
        portrait.PLANS.pop(cid, None)


@pytest.mark.parametrize("shots", [[], ["half", "half"], ["full", "unknown"], [{"shot": "full"}]])
def test_structured_shot_lists_validate_without_reinterpreting_legacy_text(shots):
    with pytest.raises(portrait.PlanError, match="distinct shot keys"):
        portrait.make_plan({**PLAN_INPUT, "shots": shots}, "en")
    legacy = portrait.make_plan({**PLAN_INPUT, "shots": "Something custom"}, "en")
    assert legacy["shots"] == list(portrait.SHOTS_BY_OPTION["A"])
    assert legacy["shot_scope"] == []


def test_legacy_redo_followup_and_other_skills_keep_existing_crops(monkeypatch):
    cid = _new_chat()
    legacy = portrait.make_plan({**PLAN_INPUT, "shots": "C"}, "en")
    legacy["images"][1] = "shape:original"
    monkeypatch.setitem(portrait.PLANS, cid, legacy)
    assert portrait.shot_scope_refusal(portrait.redo_args(legacy, 1), cid) is None
    assert portrait.shot_scope_refusal(portrait.followup_args(legacy, 1, "landscape"), cid) is None
    assert portrait.shot_scope_refusal(_generate("full", skill="studio-model"), cid) is None
    assert portrait.shot_scope_refusal(_generate("unknown"), cid) is None
    monkeypatch.delitem(portrait.PLANS, cid)
    chat_store.create_message(chat_id=cid, role="assistant", blocks=[_answer("C")])
    chat_store.create_message(chat_id=cid, role="user", blocks=[{"type": "text", "text": "new set"}])
    assert portrait.shot_scope_refusal(_generate("full"), cid) is None
