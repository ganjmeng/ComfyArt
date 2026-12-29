"""Bind an optional artboard review to native export receipts in the owner's chat."""
from . import bot_asks, chat_store
from .mcp_commands import submit_command
from ..bot.self_check import ReviewFrames, _artboard_exports, _local_export_url


FIELD = "reviewed_artboards"
PINS = "_reviewed_artboard_pins"
BINDING = "reviewed_artboard"
BRIDGE = "_verified_reviewed_artboard"
DELIVER = "deliver_reviewed_artboard"


def _owned_turn(chat_id: str):
    from .bot_turns import ACTIVE_TURNS
    from .mcp_tools._context import BOT_CHAT_ID, MCP_EXTERNAL, PROJECT

    state = ACTIVE_TURNS.get(chat_id)
    if MCP_EXTERNAL.get() or not state or state.handle.stop_requested or BOT_CHAT_ID.get() != chat_id:
        raise ValueError("Use an active native chat to review or export an approved artboard")
    chat = chat_store.get_chat(chat_id)
    if not chat or not chat["user"] or not chat["project"] or PROJECT.get() not in ("", chat["project"]):
        raise ValueError("The artboard review has no owned project")
    return state, chat


def _blocks(chat_id: str, state):
    for row in chat_store.list_messages(chat_id):
        if row["role"] == "assistant":
            yield from state.blocks if state and row["id"] == state.message_id else row["blocks"]


def _review_questions(spec: dict) -> list[dict]:
    return [question for question in spec.get("questions", []) if question.get(FIELD)]


def _read_pin(pin: dict) -> bytes:
    from .mcp_tools.canvas import verified_artboard_png

    try:
        data, _ = verified_artboard_png(pin["url"], tuple(pin["size"]), pin["sha256"])
    except ValueError:
        raise ValueError("The reviewed artboard preview is missing or changed; create a fresh review") from None
    return data


async def pin_review(chat_id: str, spec: dict) -> None:
    questions = _review_questions(spec)
    if not questions:
        return
    state, chat = _owned_turn(chat_id)
    exports = _artboard_exports(list(_blocks(chat_id, state))) or {}
    by_url = {}
    for frame_id, receipt in exports.items():
        if receipt.saved_png and receipt.content_revision:
            url, digest = receipt.saved_png
            by_url[url] = None if url in by_url else {
                "id": frame_id, "url": url, "size": list(receipt.size),
                "revision": receipt.content_revision, "sha256": digest,
            }
    by_question = {}
    pins_by_frame = {}
    for question in questions:
        pins = {option["id"]: by_url.get(option.get("image_url")) for option in question["options"]}
        if None in pins.values() or len({pin["id"] for pin in pins.values()}) != len(pins):
            raise ValueError("Review distinct 1x artboard exports from this chat")
        # Independent exports can have different URLs and frame IDs but show
        # the same PNG. Reusing a proposal in another question is intentional.
        if len({pin["sha256"] for pin in pins.values()}) != len(pins):
            raise ValueError(
                f"Question {question['id']!r} has identical PNG previews. "
                "Use different artboard exports or ask about text choices without reviewed_artboards."
            )
        by_question[question["id"]] = pins
        pins_by_frame.update((pin["id"], pin) for pin in pins.values())

    command = {"export_revisions_for": list(pins_by_frame)}
    result = await submit_command("get_canvas", command, chat["project"], chat=chat_id)
    current, owner = _owned_turn(chat_id)
    if current is not state or (owner["user"], owner["project"]) != (chat["user"], chat["project"]):
        raise ValueError("The artboard review turn changed")
    live = result.get("export_revisions") or {}
    for pin in pins_by_frame.values():
        width, height = pin["size"]
        if live.get(pin["id"]) != {"width": width, "height": height, "content_revision": pin["revision"]}:
            raise ValueError("An artboard changed since export; refresh its preview before review")
        _read_pin(pin)
    scope = {"chat_id": chat_id, "owner": chat["user"], "project": chat["project"]}
    if len(by_question) == 1:
        scope["options"] = next(iter(by_question.values()))
    else:
        scope["questions"] = by_question
    spec[PINS] = scope


def _question_options(spec: dict) -> dict:
    scope = spec.get(PINS) or {}
    if "questions" in scope:
        return scope["questions"]
    questions = _review_questions(spec)
    if "options" in scope and len(questions) == 1:
        return {questions[0]["id"]: scope["options"]}
    return {}


def _check_owner(chat_id: str, spec: dict) -> None:
    scope = spec.get(PINS) or {}
    chat = chat_store.get_chat(chat_id)
    if (not chat or (scope.get("chat_id"), scope.get("owner"), scope.get("project"))
            != (chat_id, chat["user"], chat["project"])):
        raise ValueError("The reviewed artboard is not bound to this chat and project")


def preview_image(chat_id: str, spec: dict, option_id: str, question_id: str | None = None) -> bytes:
    _check_owner(chat_id, spec)
    questions = _question_options(spec)
    if question_id is None and len(questions) == 1:
        question_id = next(iter(questions))
    options = questions.get(question_id)
    if options is None:
        raise ValueError("The reviewed artboard question was not found")
    pin = options.get(option_id)
    if pin is None:
        raise ValueError("The reviewed artboard option was not found")
    return _read_pin(pin)


def _selected_pins(spec: dict, answers: object) -> dict:
    if not isinstance(answers, dict):
        return {}
    pins = {}
    for question_id, options in _question_options(spec).items():
        selected = (answers.get(question_id) or {}).get("selected") or []
        if len(selected) == 1 and (pin := options.get(selected[0])):
            pins[question_id] = pin
    return pins


def verify_answer(chat_id: str, spec: dict, answers: dict | None) -> None:
    if PINS not in spec:
        return
    _check_owner(chat_id, spec)
    for pin in _selected_pins(spec, answers).values():
        _read_pin(pin)


def binding(spec: dict, outcome: dict, question_id: str | None = None) -> tuple[dict, str] | None:
    if question_id is None:
        questions = _review_questions(spec)
        if len(questions) != 1:
            return None
        question_id = questions[0]["id"]
    pin = _selected_pins(spec, outcome.get("answers")).get(question_id)
    if pin and outcome.get("ask_id"):
        return {"ask_id": outcome["ask_id"], "question_id": question_id}, pin["id"]
    return None


def result_fields(spec: dict, outcome: dict) -> dict:
    ask_id = outcome.get("ask_id")
    if not ask_id:
        return {}
    fields = {
        question_id: {
            "reviewed_artboard": {"ask_id": ask_id, "question_id": question_id},
            "reviewed_artboard_frame_id": pin["id"],
        }
        for question_id, pin in _selected_pins(spec, outcome.get("answers")).items()
    }
    if not fields:
        return {}
    if len(_review_questions(spec)) == 1:
        return next(iter(fields.values()))
    return {"reviewed_artboards": fields}


def _latest_review(chat_id: str, state) -> dict | None:
    return next((block for block in reversed(list(_blocks(chat_id, state)))
                 if block.get("type") == "ask" and block.get("kind") == bot_asks.QUESTION_KIND
                 and PINS in block), None)


def current_frames(chat_id: str) -> ReviewFrames:
    """Read the current native review for the owning chat's terminal delivery check."""
    from .bot_turns import ACTIVE_TURNS

    state = ACTIVE_TURNS.get(chat_id)
    if state is None:
        return {}
    ask = _latest_review(chat_id, state)
    if not ask or ask.get("status") != "answered" or not ask.get("ask_id"):
        return {}
    try:
        _check_owner(chat_id, ask)
    except ValueError:
        return {}
    return {(ask["ask_id"], question_id): pin["id"]
            for question_id, pin in _selected_pins(ask, ask.get("answers")).items()}


async def export(chat_id: str, args: dict, supplied: object, timeout: float) -> tuple[dict, dict]:
    state, chat = _owned_turn(chat_id)
    ask = _latest_review(chat_id, state)
    if not ask or ask.get("status") != "answered":
        raise ValueError("The artboard review is pending or missing")
    _check_owner(chat_id, ask)
    ask_id = ask.get("ask_id")
    question_id = supplied.get("question_id") if isinstance(supplied, dict) else None
    if not ask_id or not isinstance(question_id, str) or supplied != {"ask_id": ask_id, "question_id": question_id}:
        raise ValueError("Use the answered binding from the current artboard review")
    pin = _selected_pins(ask, ask.get("answers")).get(question_id)
    if pin is None:
        raise ValueError("Use the answered binding from the current artboard review")
    if (args.get("id") != pin["id"] or [args.get("width"), args.get("height")] != pin["size"]
            or not _local_export_url(pin["url"])):
        raise ValueError("Export only the selected artboard at its reviewed size")
    _read_pin(pin)
    expected = {"revision": pin["revision"], "sha256": pin["sha256"], "url": pin["url"]}
    try:
        result = await submit_command(DELIVER, {**args, BRIDGE: expected}, chat["project"], timeout,
                                      chat=chat_id)
    except ValueError as error:
        if str(error) != f"unknown command {DELIVER}":
            raise
        raise ValueError("Reopen the canvas in the updated ComfyArt browser before delivering the reviewed artboard") from None
    current, owner = _owned_turn(chat_id)
    if current is not state or (owner["user"], owner["project"]) != (chat["user"], chat["project"]):
        raise ValueError("The artboard review turn changed")
    latest = _latest_review(chat_id, current)
    if not latest or latest.get("status") != "answered" or latest.get("ask_id") != ask_id:
        raise ValueError("The artboard review changed during delivery")
    _check_owner(chat_id, latest)
    if _selected_pins(latest, latest.get("answers")).get(question_id) != pin:
        raise ValueError("The artboard review changed during delivery")
    return result, pin
