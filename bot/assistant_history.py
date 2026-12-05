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
# Keep in sync with bot/agent_loop.py. A compressed summary is not the user's brief.
_SUMMARY_HEAD = "Earlier steps of this run (compressed):"
_PLAN_TOOLS = ("update_plan", "quote_plan")
# Visual generation tools that can be queued after an emptied quote. Not a skill branch.
_GENERATION_TOOLS = (
    "generate_image", "edit_image", "generate_video", "animate_image",
    "style_transfer", "create_mockup", "image_to_3d",
)
_RATIO_TOKEN = re.compile(r"(?<![\d.])(\d{1,2})\s*[:：]\s*(\d{1,2})(?![\d.])")
_PHRASE_SPLIT = re.compile(r"[\s+/／、，,；;：:（）()\[\]【】·・|]+")
# Joiners between distinct option names. Whitespace and ":" stay, so a description
# such as "两张 3:4 袋面设计" is not cut into a generic fragment like 袋面设计.
_NAME_SPLIT = re.compile(r"\s*[+＋/／、·・|｜]\s*")
# Enumerated description items. Spaces and ratio colons are not splitters.
# Slash is an enumerator here (米白牛皮纸 / 手绘线稿插画, 风味/冲煮), not a space cut.
_ENUM_SPLIT = re.compile(r"\s*[、，,/／]\s*")
# English aliases are added only when the Chinese key is on the unanswered card.
_CARD_EN_ALIASES = (
    ("牛皮纸", ("kraft-paper", "kraft paper")),
    ("手绘", ("hand-drawn", "hand drawn")),
)
_PAREN = re.compile(r"（[^）]*）|\([^)]*\)")
_VARIANT = str.maketrans({"版": "面"})
_CJK = re.compile(r"[\u3400-\u9fff]")
# Whole option labels can be short. Pieces split out of a longer label are not,
# so a two-character fragment does not veto an unrelated plan.
_MIN_SEGMENT = 4


def _tool_name(call) -> str:
    if type(call) is not dict:
        return ""
    function = call.get("function")
    if type(function) is dict and function.get("name"):
        return str(function.get("name") or "")
    return str(call.get("name") or "")


def _is_ask_user(name) -> bool:
    return str(name or "").split(".")[-1] == "ask_user"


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


def _bare_tool(name) -> str:
    name = re.sub(r"^mcp__\w+__", "", str(name or ""))
    return name.split(".")[-1]


def guarded_unanswered_call(name) -> bool:
    """Plan, quote, and a later visual generation on the same path."""
    return _bare_tool(name) in _PLAN_TOOLS or _bare_tool(name) in _GENERATION_TOOLS


def _call_arguments(call):
    if type(call) is not dict:
        return None
    function = call.get("function")
    raw = function.get("arguments") if type(function) is dict else call.get("arguments")
    return _parse_json(raw)


def _user_brief(messages) -> str:
    """The user's own words. Skill-start text, the output lock, and a compressed
    summary are not the brief, so a ratio table in that lock is not permission."""
    from .skill_output import own_user_text
    parts = []
    for message in messages or []:
        if type(message) is not dict or message.get("role") != "user":
            continue
        content = message.get("content")
        chunks = []
        if type(content) is str:
            chunks = [content]
        elif type(content) is list:
            for part in content:
                if type(part) is str:
                    chunks.append(part)
                elif type(part) is dict and type(part.get("text")) is str:
                    chunks.append(part["text"])
        for chunk in chunks:
            if chunk.startswith(_SUMMARY_HEAD):
                continue
            parts.append(own_user_text(chunk))
    return "\n".join(parts)


def _ratio_tokens(text: str) -> set[str]:
    return {f"{a}:{b}" for a, b in _RATIO_TOKEN.findall(text or "")}


def _squash(text: str) -> str:
    return _PHRASE_SPLIT.sub("", text or "")


def _fold(text: str) -> str:
    """Drop separators and treat 面/版 as the same character.

    「背面信息版」 and 「背面信息面」 are one name. Order is handled separately.
    """
    return _squash(text).translate(_VARIANT)


def _in_text(phrase: str, text: str) -> bool:
    if not phrase or not text:
        return False
    if phrase in text:
        return True
    if phrase.isascii() and phrase.casefold() in text.casefold():
        return True
    folded_phrase = _fold(phrase)
    folded_text = _fold(text)
    if len(folded_phrase) < 2:
        return False
    if folded_phrase in folded_text:
        return True
    # 「场景/货架效果图」 and 「货架场景效果图」 use the same characters.
    # Only a CJK name long enough to be a delivery, and only a window of that length.
    if len(folded_phrase) < _MIN_SEGMENT or not _CJK.search(folded_phrase):
        return False
    n = len(folded_phrase)
    if n > len(folded_text):
        return False
    target = sorted(folded_phrase)
    for i in range(len(folded_text) - n + 1):
        if sorted(folded_text[i:i + n]) == target:
            return True
    return False


def _delivery_phrases(payload) -> list[str]:
    """Option labels and descriptions on a card. Question stems are not delivery names.

    A parenthetical annotation is peeled off a label, so 「背面信息版（标签/说明）」
    also yields the core name. Labels then split on + / 、 ·. A description is
    not cut on spaces or ratio colons. Items it lists with 、, a comma, or /
    are kept, including a 2-character CJK piece such as 「风味」 or 「冲煮」,
    while 「袋面设计」 inside 「两张 3:4 袋面设计」 is not its own fragment.
    """
    found = []

    def add_whole(text):
        if type(text) is not str:
            return
        raw = text.strip()
        if len(raw) >= 2:
            found.append(raw)

    def add_core(text):
        if type(text) is not str:
            return
        raw = text.strip()
        if len(raw) < 2:
            return
        found.append(raw)
        core = _PAREN.sub("", raw).strip()
        if len(core) >= _MIN_SEGMENT:
            found.append(core)
        for seg in _NAME_SPLIT.split(core or raw):
            seg = seg.strip()
            if len(seg) >= _MIN_SEGMENT:
                found.append(seg)

    def add_description(text):
        add_whole(text)
        if type(text) is not str:
            return
        parts = _ENUM_SPLIT.split(text.strip())
        if len(parts) < 2:
            return
        for seg in parts:
            seg = _PAREN.sub("", seg).strip()
            # Slash and comma pieces can be two CJK characters (风味 / 冲煮).
            # That floor is only for an enumerated piece, not a space cut.
            if _CJK.search(seg):
                if len(seg) >= 2:
                    found.append(seg)
            elif len(seg) >= _MIN_SEGMENT:
                found.append(seg)

    def walk(node):
        if type(node) is dict:
            options = node.get("options")
            if type(options) is list:
                for opt in options:
                    if type(opt) is not dict:
                        continue
                    add_core(opt.get("label"))
                    add_description(opt.get("description"))
                    if type(opt.get("recommended")) is str:
                        add_core(opt.get("recommended"))
            for key, value in node.items():
                if key == "options":
                    continue
                if key in ("questions", "recommended") or type(value) in (dict, list):
                    walk(value)
        elif type(node) is list:
            for item in node:
                walk(item)

    walk(payload)
    return found


def _unanswered_payloads(messages) -> list[dict]:
    results = _tool_results_by_id(messages)
    found = []
    if type(messages) is not list:
        return found
    for message in messages:
        if type(message) is not dict or message.get("role") != "assistant":
            continue
        calls = message.get("tool_calls")
        if type(calls) is not list:
            continue
        for call in calls:
            if type(call) is not dict or not _is_ask_user(_tool_name(call)):
                continue
            if not ask_result_unanswered(results.get(call.get("id"))):
                continue
            parsed = _call_arguments(call)
            if type(parsed) is dict:
                found.append(parsed)
    return found


def _card_english_aliases(phrases) -> list[str]:
    """English wording for a card term, and only when that term is on the card."""
    extra = []
    for phrase in phrases:
        if type(phrase) is not str:
            continue
        for key, aliases in _CARD_EN_ALIASES:
            if key in phrase:
                extra.extend(aliases)
    return extra


def _unanswered_constraints(messages):
    """None when nothing was skipped. Otherwise phrases the brief did not use,
    and the ratios the brief did state."""
    payloads = _unanswered_payloads(messages)
    if not payloads:
        return None
    brief = _user_brief(messages)
    phrases = []
    for payload in payloads:
        phrases.extend(_delivery_phrases(payload))
    phrases.extend(_card_english_aliases(phrases))
    phrases = [phrase for phrase in phrases if phrase and not _in_text(phrase, brief)]
    phrases = sorted(set(phrases), key=len, reverse=True)
    return phrases, _ratio_tokens(brief)


def _string_values(value) -> str:
    parts = []

    def walk(node):
        if type(node) is str:
            parts.append(node)
        elif type(node) is dict:
            for item in node.values():
                walk(item)
        elif type(node) is list:
            for item in node:
                walk(item)

    walk(value)
    return "\n".join(parts)


def plan_reuses_unanswered(messages, args) -> bool:
    """True when a plan, quote, or queued generation, after Skip or an unanswered
    card, reuses that card's delivery or style wording or states a ratio the
    user's brief did not."""
    constraints = _unanswered_constraints(messages)
    if constraints is None:
        return False
    phrases, allowed_ratios = constraints
    blob = _string_values(args) if type(args) is not str else args
    if any(_in_text(phrase, blob) for phrase in phrases):
        return True
    return any(token not in allowed_ratios for token in _ratio_tokens(blob))


# Post-refusal rewrite hint. Tell the model to restate the brief. Do not list
# near-synonym faces; the phrase matcher is not a denylist of those faces.
_PLAN_BLOCK = {
    "zh": "[tool error] 用户没有回答时，获批的计划、报价和生成只能复述用户原话里的主体：品牌、克重、袋型、受众、调性。「包装图」或「包装画面」这种不点明交付面的泛称可以写。不要另造原话里没有的正面、背面或场景交付，也不要把被拒绝的说法改成另一种交付面，也不能补上原话里没有的画法或比例。请只按原话重写。这次调用没有执行，也没有排队。",
    "en": "[tool error] After an unanswered question, the approved plan, quote, and generation may only restate the brief subject: brand, weight, bag type, audience, and tone. Generic wording such as 包装图 or 包装画面 is allowed; that does not name a delivery face. Do not invent a front, back, or scene delivery the brief did not state, and do not turn a refused delivery into another delivery face. Do not add a material, drawing style, or ratio the brief did not state. Rewrite from the brief only. This call did not run and was not queued.",
}
# Not an empty object. Distinct from the rewrite hint above: this only says the
# payload did not parse, so it cannot be approved as {}.
_UNPARSED_ARGS = {
    "zh": "[tool error] 这次调用的参数无法解析成对象，不能当作空参数放行。请按用户原话重写为可解析的对象。这次调用没有执行，也没有排队。",
    "en": "[tool error] These arguments could not be parsed as an object, so they are not treated as empty. Rewrite them as a parseable object from the brief only. This call did not run and was not queued.",
}


def unanswered_plan_refusal(messages, args, lang: str = "en", *, raw: str | None = None) -> str:
    """Refusal for a plan, quote, or queued generation. Empty when the call may run.

    ``args`` is the parsed object. ``raw`` is set only when that text did not
    parse as an object: it is scanned with the same constraints, and if those
    do not already match it is still refused. An unparseable payload is not
    an empty quote. The text does not repeat the card's names or ratios.
    """
    scanned = raw if raw is not None else args
    if plan_reuses_unanswered(messages, scanned):
        return _PLAN_BLOCK["zh" if lang == "zh" else "en"]
    if raw is not None and _unanswered_constraints(messages) is not None:
        return _UNPARSED_ARGS["zh" if lang == "zh" else "en"]
    return ""


def _redact_free(text: str, phrases, allowed_ratios: set[str]) -> str:
    if type(text) is not str or not text:
        return text
    for phrase in phrases:
        if phrase and phrase in text:
            text = text.replace(phrase, "")
        else:
            squashed = _squash(phrase)
            if len(squashed) >= _MIN_SEGMENT and squashed in _squash(text):
                text = text.replace(phrase, "")
    def repl(match):
        token = f"{match.group(1)}:{match.group(2)}"
        return match.group(0) if token in allowed_ratios else ""
    return _RATIO_TOKEN.sub(repl, text)


def _redact_content(content, phrases, allowed_ratios):
    if type(content) is str:
        return _redact_free(content, phrases, allowed_ratios)
    if type(content) is list:
        changed = False
        out = []
        for part in content:
            if type(part) is dict and type(part.get("text")) is str:
                new_text = _redact_free(part["text"], phrases, allowed_ratios)
                if new_text != part["text"]:
                    changed = True
                    part = {**part, "text": new_text}
            out.append(part)
        return out if changed else content
    return content


def _blank_guarded_call(call, bare: str):
    payload = '{"steps":[]}' if bare in _PLAN_TOOLS else "{}"
    out = dict(call)
    function = out.get("function")
    if type(function) is dict:
        new_fn = dict(function)
        new_fn["arguments"] = payload
        out["function"] = new_fn
    else:
        out["arguments"] = payload
    return out


def _message_has_unanswered_ask(message, results) -> bool:
    if type(message) is not dict or message.get("role") != "assistant":
        return False
    calls = message.get("tool_calls")
    if type(calls) is not list:
        return False
    for call in calls:
        if type(call) is not dict or not _is_ask_user(_tool_name(call)):
            continue
        if ask_result_unanswered(results.get(call.get("id"))):
            return True
    return False


def shield_unanswered_plan(messages):
    """Request copy after Skip or unanswered: the card's delivery names, and
    ratios the brief did not state, must not remain in that turn's free text
    or in a later update_plan / quote_plan / visual generation.

    Stored history is not rewritten. ask_user arguments stay for
    hide_unanswered_ask_choices. An answered card and an open card are left
    alone. A plan that uses only the brief is left alone.
    """
    constraints = _unanswered_constraints(messages)
    if constraints is None or type(messages) is not list:
        return messages
    phrases, allowed_ratios = constraints
    results = _tool_results_by_id(messages)
    out = []
    changed = False
    armed = False
    for message in messages:
        if not armed and _message_has_unanswered_ask(message, results):
            armed = True
        if not armed or type(message) is not dict or message.get("role") != "assistant":
            out.append(message)
            continue
        row = message
        row_changed = False
        content = _redact_content(message.get("content"), phrases, allowed_ratios)
        if content != message.get("content"):
            row = dict(message)
            row["content"] = content
            row_changed = True
        reasoning = message.get("reasoning_content")
        if type(reasoning) is str:
            redacted = _redact_free(reasoning, phrases, allowed_ratios)
            if redacted != reasoning:
                if not row_changed:
                    row = dict(message)
                    row_changed = True
                row["reasoning_content"] = redacted
        calls = message.get("tool_calls")
        if type(calls) is list and calls:
            new_calls = []
            calls_changed = False
            for call in calls:
                if type(call) is not dict or not guarded_unanswered_call(_tool_name(call)):
                    new_calls.append(call)
                    continue
                blob = _string_values(_call_arguments(call))
                if not blob:
                    raw = call.get("function") if type(call.get("function")) is dict else call
                    blob = str((raw or {}).get("arguments") or "")
                if plan_reuses_unanswered(messages, blob):
                    new_calls.append(_blank_guarded_call(call, _bare_tool(_tool_name(call))))
                    calls_changed = True
                else:
                    new_calls.append(call)
            if calls_changed:
                if not row_changed:
                    row = dict(message)
                    row_changed = True
                row["tool_calls"] = new_calls
        out.append(row)
        if row_changed:
            changed = True
    return out if changed else messages
