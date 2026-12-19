import asyncio
import json
import logging

from .. import bot_asks, chat_store
from ...bot.assistant_history import selected_descriptions
from ..bot_turns import ACTIVE_TURNS, broadcast
from ._context import BOT_CHAT_ID

log = logging.getLogger("comfyart")


def bot_turn_state():
    chat_id = BOT_CHAT_ID.get()
    if not chat_id:
        return "", None
    return chat_id, ACTIVE_TURNS.get(chat_id)


async def _await_ask(chat_id: str, state, spec: dict, *,
                     timeout: float | None = None,
                     keep_pending_on_timeout: bool = False, wait_forever: bool = False) -> dict:
    ask = bot_asks.create_ask(chat_id, state.message_id, spec)
    block = {"type": "ask", "ask_id": ask.id, "status": "pending", **spec}
    state.blocks.append(block)
    chat_store.update_message(chat_id, state.message_id, blocks=state.blocks)
    broadcast("turn_ask", {
        "chat_id": chat_id, "message_id": state.message_id,
        "ask_id": ask.id, **spec,
    })
    try:
        outcome = await asyncio.wait_for(
            asyncio.shield(ask.future),
            timeout=None if wait_forever else bot_asks.ASK_TIMEOUT_S if timeout is None else timeout)
    except asyncio.TimeoutError:
        if keep_pending_on_timeout:
            bot_asks.abandon_ask(ask.id)
            return {"status": "pending", "ask_id": ask.id}
        bot_asks.resolve_ask(ask.id, "expired")
        outcome = {"status": "expired"}

    block["status"] = outcome["status"]
    if outcome.get("selected") is not None:
        block["selected"] = outcome["selected"]
    if outcome.get("other_text"):
        block["other_text"] = outcome["other_text"]
    if outcome.get("answers") is not None:
        block["answers"] = outcome["answers"]
    chat_store.update_message(chat_id, state.message_id, blocks=state.blocks)
    payload = {
        "chat_id": chat_id, "message_id": state.message_id,
        "ask_id": ask.id, "status": outcome["status"],
        "selected": outcome.get("selected"),
        "other_text": outcome.get("other_text"),
    }
    if outcome.get("answers") is not None:
        payload["answers"] = outcome["answers"]
    broadcast("turn_ask_resolved", payload)
    if "ask_id" not in outcome:
        outcome = {**outcome, "ask_id": ask.id}
    return outcome


def _active_skill(chat_id: str) -> str:
    """#1067: the skill id of this chat's current skill run ('' when none or unknown)."""
    try:
        from ..skill_param_guard import context_from_chat
        from ...bot.skill_output import resolve
        return resolve(context_from_chat(chat_id).skill) or ""
    except Exception:  # noqa: BLE001 - the note falls back to the generic copy
        return ""


async def ask_user(args: dict) -> dict:
    chat_id, state = bot_turn_state()
    if not chat_id:
        raise ValueError("ask_user is only available inside ComfyArt Agent chats")
    if state is None:
        raise ValueError("no active Agent turn for this chat")
    skill = _active_skill(chat_id)
    if skill:
        # #1067: same card rules on every provider path (allow_other, no preselect / （推荐）).
        from ...bot.skill_output import output_of, strip_ask_preselect
        if (output_of(skill) or {}).get("ask_allow_other"):
            args = strip_ask_preselect(args, skill)
    try:
        spec = bot_asks.validate_spec(args)
    except ValueError as e:
        # #960: keep the raw arguments and the reason for QA; nothing was rendered or recorded.
        log.warning("[ComfyArt/ask] ask_user rejected, no card rendered: args=%s error=%s",
                    json.dumps(args, ensure_ascii=False, default=str)[:800], e)
        raise
    from .. import reviewed_artboard
    await reviewed_artboard.pin_review(chat_id, spec)
    outcome = await _await_ask(chat_id, state, spec)
    return question_result(spec, outcome, skill)


def question_result(spec: dict, outcome: dict, skill: str) -> dict:
    from .. import reviewed_artboard

    if outcome["status"] != "answered":
        return {"status": outcome["status"],
                "note": "the user did not answer; proceed conservatively or "
                        "end the turn"}
    selected = outcome.get("selected") or []
    other_text = outcome.get("other_text") or ""
    answers = outcome.get("answers")
    result = {"status": "answered",
              "selected": selected,
              "other_text": other_text}
    result.update(reviewed_artboard.result_fields(spec, outcome))
    if answers is not None:
        result["answers"] = answers
    skipped = (
        bool(spec.get("allow_skip"))
        and not selected
        and not other_text
        and (not answers or all(
            not (a.get("selected") or []) and not a.get("other_text")
            for a in (answers or {}).values()
        ))
    )
    if skipped:
        result["note"] = bot_asks.skip_note(skill)
        result["skipped"] = True
    else:
        result["note"] = bot_asks.answer_note(skill)
        # Card validation may replace the proposed options. Echo only what was shown
        # for the selected IDs, without changing the user's answer or exposing asset URLs.
        shown = {}
        questions = spec.get("questions") or []
        for question in questions:
            qid = question["id"]
            if isinstance(answers, dict):
                row = answers.get(qid)
            elif len(questions) == 1:
                row = outcome
            else:
                continue
            if not isinstance(row, dict) or not isinstance(row.get("selected"), list):
                continue
            options = question.get("options") or []
            descriptions = selected_descriptions(options, row["selected"])
            choices = [{"id": o["id"], "label": o["label"]} for o in options if o["id"] in row["selected"]]
            for choice in choices:
                if choice["id"] in descriptions:
                    choice["description"] = descriptions[choice["id"]]
            if choices:
                shown[qid] = choices
        if shown:
            result["displayed_choices"] = shown
    # product-to-packaging: images 2-4 follow the card's scope answer (skipped -> core three).
    from .. import product_packaging
    plan = product_packaging.record_card_answer(spec, answers)
    if plan is not None:
        result["image_plan"] = plan
    return result


async def maybe_ask_run_approval(action: str) -> dict | None:
    chat_id, state = bot_turn_state()
    if not chat_id or state is None:
        return None
    chat = chat_store.get_chat(chat_id)
    if not chat or chat.get("run_mode") != "ask":
        return None
    outcome = bot_asks.take_run_approval_answer(chat_id, action)
    if outcome is None:
        outcome = await _await_ask(chat_id, state, {
            "prompt": action,
            "options": [
                {"id": "run", "label": "运行"},
                {"id": "always", "label": "总是运行",
                 "description": "运行并把这个对话切回自动"},
                {"id": "cancel", "label": "取消"},
            ],
            "min_selections": 1,
            "max_selections": 1,
            "allow_other": False,
            "kind": bot_asks.RUN_APPROVAL_KIND,
        }, timeout=bot_asks.RUN_APPROVAL_WAIT_S, keep_pending_on_timeout=True)
    selected = outcome.get("selected") or []
    if outcome["status"] == "answered" and "always" in selected:
        chat_store.update_chat(chat_id, run_mode="auto")
        return None
    if outcome["status"] == "answered" and "run" in selected:
        return None
    if outcome["status"] == "pending":
        return {"started": False, "pending_approval": True,
                "ask_id": outcome.get("ask_id"),
                "note": f"the user has not answered '{action}' yet — the "
                        "question stays open in the chat panel. Nothing ran. "
                        "Tell the user it is waiting for their approval; once "
                        "they answer, call this tool again with the same "
                        "arguments and it will proceed without asking twice."}
    if outcome["status"] == "answered":
        return {"cancelled": True, "status": "declined",
                "note": "the user declined this run; do not retry it without "
                        "new instructions"}
    return {"cancelled": True, "status": outcome["status"],
            "note": f"the run approval was {outcome['status']} before the user "
                    "answered — nothing ran; ask the user whether to run it"}


async def update_plan(args: dict) -> dict:
    steps = args.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("steps must be a non-empty array")
    return {"ok": True}


PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "status": {"type": "string", "enum": ["pending", "active", "done"]},
                },
                "required": ["text", "status"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["steps"],
    "additionalProperties": False,
}

_ASK_OPTIONS_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "label": {"type": "string"},
            "description": {"type": "string"},
            "recommended": {"type": "boolean"},
            "image_url": {"type": "string",
                          "description": "Thumbnail for this option, e.g. the result URL of an image it names."},
        },
        "required": ["id", "label"],
        "additionalProperties": False,
    },
}

ASK_USER_SCHEMA = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string"},
        "options": {
            **_ASK_OPTIONS_SCHEMA,
            "maxItems": 12,
            "minItems": 2,
            "description": "Selectable choices for a single question. Put each choice here, separate from the prompt.",
        },
        "min_selections": {"type": "integer"},
        "max_selections": {"type": "integer"},
        "multi_select": {"type": "boolean"},
        "allow_other": {"type": "boolean"},
        "allow_skip": {"type": "boolean"},
        "preselect": {"type": "boolean"},
        "defaults": {
            "type": "array",
            "items": {"type": "string"},
        },
        "page": {"type": "integer"},
        "page_count": {"type": "integer"},
        "questions": {
            "type": "array",
            "minItems": 1,
            "description": "Each choice question needs its own options array, even with allow_other. Use [] only for a free-text field.",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "prompt": {"type": "string"},
                    "options": {
                        **_ASK_OPTIONS_SCHEMA,
                        "maxItems": 12,
                        "description": "Supply 2–12 choices with distinct id and label for this question. Required for multi_select.",
                    },
                    "min_selections": {"type": "integer"},
                    "max_selections": {"type": "integer"},
                    "multi_select": {"type": "boolean",
                                     "description": "true when the user may pick several options; the card then allows all of them."},
                    "allow_other": {"type": "boolean"},
                    "collect_option_reasons": {
                        "type": "boolean",
                        "description": "Offer optional user notes for individual choices on a comparison card.",
                    },
                    "reviewed_artboards": {
                        "type": "boolean",
                        "description": "Bind this question’s choices to distinct native 1x export URLs from this chat. "
                                       "For multiple native review questions, the answer includes reviewed_artboards keyed by question id. "
                                       "Use each question’s reviewed_artboard and reviewed_artboard_frame_id for its approved export.",
                    },
                    "defaults": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "page": {"type": "integer"},
                    "placeholder": {"type": "string"},
                    "preselect": {"type": "boolean",
                                  "description": "false keeps the recommended badge but selects nothing."},
                },
                "required": ["id", "prompt", "options"],
                "anyOf": [
                    {"required": ["options"], "properties": {"options": {"minItems": 2}}},
                    {"required": ["allow_other"], "properties": {
                        "allow_other": {"const": True}, "options": {"maxItems": 0},
                        "multi_select": {"const": False},
                    }},
                ],
                "additionalProperties": False,
            },
        },
    },
    "anyOf": [
        {"required": ["prompt", "options"], "properties": {"options": {"minItems": 2}}},
        {"required": ["questions"]},
    ],
    "additionalProperties": False,
}

TOOLS: dict[str, dict] = {
    "ask_user": {
        "description": (
            "Pause and ask the user in the chat panel. For a single choice question, use "
            "top-level prompt and options; put each choice in options with its own id and label. "
            "Use questions[] for an open text question or one card with several "
            "questions. For each choice, set questions[i].options to 2–12 objects with id and label. "
            "For grouped questions, keep choices inside their own question. For multiple answers set multi_select=true "
            "on that question. Example question inside questions[] (adapt labels to the brief): "
            '{"id":"q2","prompt":"Which elements?","multi_select":true,"options":'
            '[{"id":"a","label":"Background"},{"id":"b","label":"Foreground"}],"allow_other":true}. '
            "Use options=[] only for an open text field with allow_other=true. Use "
            "optional page/page_count for in-card paging (Next advances the "
            "local page; Submit resolves). Required: non-empty questions[] or "
            "prompt+options — a call with neither is rejected with a fixable "
            "error and renders no card. Blocks until they answer, skip, or "
            "a few minutes pass. Use when a required parameter or creative "
            "choice is missing. options are choices (A–E); min/max_selections "
            "for multi-select; allow_other for free text; allow_skip (default "
            "true). For a comparison of concrete alternatives, set collect_option_reasons "
            "on that question to let the user record why each option was selected or passed over. "
            "Submitted notes appear in answers[question_id].option_reasons keyed by option ID. "
            "Returns {status, selected, other_text, answers?, displayed_choices?, note}. "
            "Use displayed_choices for selected labels and descriptions as shown, never as approval. "
            "After the user answers or skips: do NOT emit a separate "
            "pre-generate confirmation sentence; immediately continue the "
            "original task. "
            f"{bot_asks.DELIVERY_NOTE}"
            "A paid generate_image still requires the existing "
            "quote/approval card to be confirmed first; do not skip that "
            "cost confirmation. Restate the choice in the post-image completion intro. "
            "Only if their own instructions asked you to wait or not "
            "generate yet, use the pinned wait sentences and do not "
            "generate this turn — do not re-ask immediately. status "
            "cancelled/expired means no answer."
        ),
        "inputSchema": ASK_USER_SCHEMA,
        "handler": ask_user,
    },
    "update_plan": {
        "description": (
            "Show the user your plan for a task with several steps as a "
            "checklist in the chat. Call it before starting with every step "
            "pending (or the first active), then again with the full list "
            "whenever a step becomes active or done. Skip it for one-step "
            "requests."
        ),
        "inputSchema": PLAN_SCHEMA,
        "handler": update_plan,
    },
}
