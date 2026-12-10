"""Bind an optional artboard review to native export receipts in the owner's chat."""
from . import bot_asks, chat_store, reviewed_html
from .mcp_commands import submit_command
from ..bot.self_check import _artboard_exports, _local_export_url


FIELD = "reviewed_artboards"
PINS = "_reviewed_artboard_pins"
BINDING = "reviewed_artboard"
BRIDGE = "_verified_reviewed_artboard"
DELIVER = "deliver_reviewed_artboard"


def _owned_turn(chat_id: str):
    try:
        state = reviewed_html._active_turn(chat_id)
    except reviewed_html.Refused:
        raise ValueError("Use an active native chat to review or export an approved artboard") from None
    chat = chat_store.get_chat(chat_id)
    if not chat or not chat["user"] or not chat["project"]:
        raise ValueError("The artboard review has no owned project")
    return state, chat


def _blocks(chat_id: str, state):
    for row in chat_store.list_messages(chat_id):
        if row["role"] == "assistant":
            yield from state.blocks if state and row["id"] == state.message_id else row["blocks"]


def _question(spec: dict) -> dict | None:
    return next((question for question in spec.get("questions", []) if question.get(FIELD)), None)


def _read_pin(pin: dict) -> bytes:
    from .mcp_tools.canvas import verified_artboard_png

    try:
        data, _ = verified_artboard_png(pin["url"], tuple(pin["size"]), pin["sha256"])
    except ValueError:
        raise ValueError("The reviewed artboard preview is missing or changed; create a fresh review") from None
    return data


async def pin_review(chat_id: str, spec: dict) -> None:
    question = _question(spec)
    if question is None:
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
    pins = {option["id"]: by_url.get(option.get("image_url")) for option in question["options"]}
    if None in pins.values() or len({pin["id"] for pin in pins.values()}) != len(pins):
        raise ValueError("Review distinct 1x artboard exports from this chat")
    command = {"export_revisions_for": [pin["id"] for pin in pins.values()]}
    result = await submit_command("get_canvas", command, chat["project"], chat=chat_id, owner=chat["user"])
    current, owner = _owned_turn(chat_id)
    if current is not state or (owner["user"], owner["project"]) != (chat["user"], chat["project"]):
        raise ValueError("The artboard review turn changed")
    live = result.get("export_revisions") or {}
    for pin in pins.values():
        width, height = pin["size"]
        if live.get(pin["id"]) != {"width": width, "height": height, "content_revision": pin["revision"]}:
            raise ValueError("An artboard changed since export; refresh its preview before review")
        _read_pin(pin)
    spec[PINS] = {"chat_id": chat_id, "owner": chat["user"], "project": chat["project"], "options": pins}


def _pin_options(chat_id: str, spec: dict) -> dict:
    scope = spec.get(PINS) or {}
    chat = chat_store.get_chat(chat_id)
    if (not chat or (scope.get("chat_id"), scope.get("owner"), scope.get("project"))
            != (chat_id, chat["user"], chat["project"])):
        raise ValueError("The reviewed artboard is not bound to this chat and project")
    return scope["options"]


def preview_image(chat_id: str, spec: dict, option_id: str) -> bytes:
    pin = _pin_options(chat_id, spec).get(option_id)
    if pin is None:
        raise ValueError("The reviewed artboard option was not found")
    return _read_pin(pin)


def _selected_pin(spec: dict, answers: object) -> tuple[str, dict] | None:
    question = _question(spec)
    if question and isinstance(answers, dict):
        selected = (answers.get(question["id"]) or {}).get("selected") or []
        if len(selected) == 1:
            pin = spec[PINS]["options"].get(selected[0])
            if pin:
                return question["id"], pin
    return None


def verify_answer(chat_id: str, spec: dict, answers: dict | None) -> None:
    if PINS not in spec:
        return
    _pin_options(chat_id, spec)
    if answers:
        selected = _selected_pin(spec, answers)
        if selected:
            _read_pin(selected[1])


def binding(spec: dict, outcome: dict) -> tuple[dict, str] | None:
    if PINS in spec and outcome.get("ask_id"):
        selected = _selected_pin(spec, outcome.get("answers"))
        if selected:
            question_id, pin = selected
            return {"ask_id": outcome["ask_id"], "question_id": question_id}, pin["id"]
    return None


def _latest_review(chat_id: str, state) -> dict | None:
    return next((block for block in reversed(list(_blocks(chat_id, state)))
                 if block.get("type") == "ask" and block.get("kind") == bot_asks.QUESTION_KIND
                 and PINS in block), None)


async def export(chat_id: str, args: dict, supplied: object, timeout: float) -> tuple[dict, dict]:
    state, chat = _owned_turn(chat_id)
    ask = _latest_review(chat_id, state)
    if not ask or ask.get("status") != "answered":
        raise ValueError("The artboard review is pending or missing")
    _pin_options(chat_id, ask)
    authorization = binding(ask, ask)
    if not authorization or supplied != authorization[0]:
        raise ValueError("Use the answered binding from the current artboard review")
    _, pin = _selected_pin(ask, ask["answers"])
    if (args.get("id") != pin["id"] or [args.get("width"), args.get("height")] != pin["size"]
            or not _local_export_url(pin["url"])):
        raise ValueError("Export only the selected artboard at its reviewed size")
    _read_pin(pin)
    expected = {"revision": pin["revision"], "sha256": pin["sha256"], "url": pin["url"]}
    try:
        result = await submit_command(DELIVER, {**args, BRIDGE: expected}, chat["project"], timeout,
                                      chat=chat_id, owner=chat["user"])
    except ValueError as error:
        if str(error) != f"unknown command {DELIVER}":
            raise
        raise ValueError("Reopen the canvas in the updated ComfyArt browser before delivering the reviewed artboard") from None
    current, owner = _owned_turn(chat_id)
    if current is not state or (owner["user"], owner["project"]) != (chat["user"], chat["project"]):
        raise ValueError("The artboard review turn changed")
    latest = _latest_review(chat_id, current)
    if not latest or latest.get("status") != "answered" or binding(latest, latest) != authorization:
        raise ValueError("The artboard review changed during delivery")
    _pin_options(chat_id, latest)
    if _selected_pin(latest, latest["answers"])[1] != pin:
        raise ValueError("The artboard review changed during delivery")
    return result, pin
