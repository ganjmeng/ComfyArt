"""Canonical assistant history shared by the budget and legacy loops.

No provider or loop imports: this module must remain safe for either caller.
"""
from __future__ import annotations


def replay_tool_calls(tool_calls):
    """Tool calls as they are stored for the next supplier request.

    A legitimate sequence ``index`` is the call's own position: a real ``int``
    equal to that slot (``True`` is not an int here). That one key is omitted
    from the replay. This does not say where a stored ``index`` came from.

    ``id``, ``type``, and the ``function`` name and arguments value are copied
    through. The arguments value is not re-encoded. The ``function`` object is
    a new dict, so a later in-place rewrite of the provider object's arguments
    does not change the replayed string. This function runs when the assistant
    row is first serialized, which is before that rewrite.

    Any other extra key is left in place. An ``index`` of the wrong type, or an
    int that is not this slot's position, is left in place. The request
    validator still rejects those shapes. The input list and its dicts are not
    mutated. A list that needs no change is returned as the same object.

    Already-stored history is not rewritten here. A checkpoint that already
    contains ``index`` does not pass through this function on resume.
    """
    if type(tool_calls) is not list:
        return tool_calls
    replayed = [_replay_tool_call(call, position) for position, call in enumerate(tool_calls)]
    if all(replayed[i] is tool_calls[i] for i in range(len(tool_calls))):
        return tool_calls
    return replayed


def _replay_tool_call(call, position: int):
    if type(call) is not dict or "index" not in call:
        return call
    index = call.get("index")
    # Legitimate sequence metadata only. Bool is an int subclass and is not a position.
    if type(index) is not int or index != position:
        return call
    replay = {key: value for key, value in call.items() if key != "index"}
    function = replay.get("function")
    if type(function) is dict:
        replay["function"] = dict(function)
    return replay


def assistant_history_message(message: dict, content, tool_calls=None) -> dict:
    """Assistant message appended to history for the next official request.

    Canonical ``reasoning_content`` is preserved when the server sent it. Official
    thinking+tools requires that field to be echoed; this does not disable thinking.
    Supplier replay of ``tool_calls`` drops only a legitimate sequence ``index``.
    """
    row = {"role": "assistant", "content": content or (None if tool_calls else "")}
    if tool_calls:
        row["tool_calls"] = replay_tool_calls(tool_calls)
    if isinstance(message, dict) and "reasoning_content" in message:
        rc = message.get("reasoning_content")
        if type(rc) is str:
            row["reasoning_content"] = rc
    return row

import json
import re

_ASK_CHOICE_KEYS = ("questions", "options", "defaults", "recommended")


def _tool_name(call) -> str:
    if type(call) is not dict:
        return ""
    function = call.get("function")
    if type(function) is dict and function.get("name"):
        return str(function.get("name") or "")
    return str(call.get("name") or "")


def _is_ask_user(name) -> bool:
    return re.sub(r"^mcp__\w+__", "", str(name or "").split(".")[-1]) == "ask_user"


def _parse_json(value):
    if type(value) is dict:
        return value
    if type(value) is not str or not value.strip():
        return None
    try:
        parsed = json.loads(value)
    except Exception:
        return None
    return parsed if type(parsed) is dict else None


INCOMPLETE_ASK = '{"status":"incomplete","note":"Answer exceeds context. Stop. Do not infer choices or repeat this card."}'


def compact_ask_result(text: str, limit: int = 0) -> str | None:
    """Fit a question receipt without cutting JSON or treating partial choices as consent."""
    data = _parse_json(text)
    if not data or data.get("status") != "answered":
        return None
    packed = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(packed) <= limit:
        return packed
    shown = data.get("displayed_choices")
    if isinstance(shown, dict):
        # This is a fresh parse. Only remove optional explanations, never user text,
        # selected labels, review bindings, or instructions for the next step.
        for choices in shown.values():
            if isinstance(choices, list):
                for choice in choices:
                    if isinstance(choice, dict):
                        choice.pop("description", None)
        packed = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # A context refit can fold the whole call. Only the hard tool limit needs a marker.
    return INCOMPLETE_ASK if limit and len(packed) > limit else packed


def selected_descriptions(options: list, selected: list) -> dict[str, str]:
    """Only displayed context for explicitly chosen options, separate from user input."""
    return {
        option["id"]: text.strip()
        for option in options
        if isinstance(option, dict) and isinstance(option.get("id"), str) and option["id"] in selected
        and isinstance(option.get("label"), str)
        and isinstance(text := option.get("description"), str) and text.strip() and len(text) <= 500
        and not any(marker in text.lower() for marker in ("://", "data:image/", ";base64,", "/api/view"))
    }


def _choices_empty(value) -> bool:
    if not value:
        return True
    if type(value) is list:
        return not [item for item in value if item not in (None, "", [])]
    return False


def ask_result_unanswered(content) -> bool:
    """True when the user skipped, timed out, or otherwise left every answer empty.

    A real Skip stores ``skipped: true`` with ``status: answered`` and empty
    ``selected``. A timeout stores a non-answered status and the shared
    "the user did not answer" note. Either way the card's own options are
    not an answer. Any non-empty selected / other_text is an answer.
    No tool result yet is not unanswered: the call is still open.
    """
    if content is None:
        return False
    data = _parse_json(content)
    if data is None:
        text = str(content or "").lower()
        return "the user did not answer" in text or "user skipped this question" in text
    if data.get("skipped") is True:
        return True
    if not _choices_empty(data.get("selected")) or str(data.get("other_text") or "").strip():
        return False
    answers = data.get("answers")
    if type(answers) is dict:
        rows = list(answers.values())
    elif type(answers) is list:
        rows = answers
    else:
        rows = []
    for row in rows:
        if type(row) is not dict:
            continue
        if not _choices_empty(row.get("selected")) or str(row.get("other_text") or "").strip():
            return False
    status = str(data.get("status") or "").lower()
    if status and status not in ("answered", "ok"):
        return True
    note = str(data.get("note") or "").lower()
    if "the user did not answer" in note or "user skipped this question" in note:
        return True
    # Every selected / other_text is empty. That is Skip or an equivalent no-answer.
    return True


def _drop_ask_choices(value):
    if type(value) is dict:
        return {k: _drop_ask_choices(v) for k, v in value.items() if k not in _ASK_CHOICE_KEYS}
    if type(value) is list:
        return [_drop_ask_choices(v) for v in value]
    return value


def _tool_results_by_id(messages) -> dict:
    found = {}
    if type(messages) is not list:
        return found
    for message in messages:
        if type(message) is not dict or message.get("role") != "tool":
            continue
        call_id = message.get("tool_call_id")
        if call_id:
            found[call_id] = message.get("content")
    return found


def _hide_ask_call(call, result_content):
    if type(call) is not dict or not _is_ask_user(_tool_name(call)):
        return call
    if not ask_result_unanswered(result_content):
        return call
    function = call.get("function")
    raw = function.get("arguments") if type(function) is dict else call.get("arguments")
    parsed = _parse_json(raw)
    if parsed is None:
        return call
    hidden = _drop_ask_choices(parsed)
    if hidden == parsed:
        return call
    encoded = json.dumps(hidden, ensure_ascii=False)
    out = dict(call)
    if type(function) is dict:
        new_fn = dict(function)
        new_fn["arguments"] = encoded
        out["function"] = new_fn
    else:
        out["arguments"] = encoded
    return out


def hide_unanswered_ask_choices(messages):
    """#1048: the next model request must not see questions / options /
    defaults / recommended of an ask_user card the user skipped or did not
    answer. Stems go with questions; leftover prompts must not remain.

    Stored history is not rewritten. Tool results, the Skip note, and tool_call
    ids stay as they are. An answered card keeps its questions and options so
    the selected ids still make sense. quote_plan and every other tool are
    unchanged.
    """
    if type(messages) is not list:
        return messages
    results = _tool_results_by_id(messages)
    out = []
    changed = False
    for message in messages:
        if type(message) is not dict or message.get("role") != "assistant":
            out.append(message)
            continue
        calls = message.get("tool_calls")
        if type(calls) is not list or not calls:
            out.append(message)
            continue
        new_calls = []
        call_changed = False
        for call in calls:
            hidden = _hide_ask_call(call, results.get(call.get("id") if type(call) is dict else None))
            new_calls.append(hidden)
            if hidden is not call:
                call_changed = True
        if not call_changed:
            out.append(message)
            continue
        changed = True
        row = dict(message)
        row["tool_calls"] = new_calls
        out.append(row)
    return out if changed else messages
