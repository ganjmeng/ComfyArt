"""Bind reviewed HTML image slots to their saved local originals."""

import asyncio
import base64
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
from io import BytesIO
from math import isfinite
from pathlib import Path
import re

import folder_paths
from PIL import Image

from . import bot_asks, chat_store, paid_guard
from ._common import view_path
from .bot_turns import ACTIVE_TURNS, _project_review_images, _review_view_identity
from .mcp_commands import OwnedBrowserTabUnavailable, submit_command
from .mcp_tools._context import MCP_EXTERNAL

PINS = "_reviewed_html_pins"
PIN_CHAT = "_reviewed_html_chat"
BINDING = "reviewed_html"
BINDINGS = "reviewed_html_slots"
BRIDGE = "_verified_reviewed_html"
RECEIPT = "reviewed_html_receipt"
UNCERTAIN = "reviewed_html_uncertain"
REFUSAL = "reviewed_html_refused"
_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_MAX_REVIEWED_ASSET_BYTES = 2 * _MAX_IMAGE_BYTES
_MAX_IMAGE_PIXELS = 32 * 1024 * 1024
_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
_CSP = ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; '
        'style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">')
_UTF8_META = '<meta charset="utf-8">'
_ENCODING_SCAN_BYTES = 1024
_ACTIVE_TAGS = {"script", "iframe", "frame", "frameset", "object", "embed", "base", "template",
                "noscript", "picture", "select", "textarea", "xmp", "plaintext", "svg", "math"}
_REASONS = {
    "binding": "Use the current approved HTML review bindings and their named image slots.",
    "choice": "The reviewed image choice is pending or no longer available. Ask for a new image review.",
    "source": "The reviewed original is missing, changed, or ambiguous. Ask for a new image review.",
    "slot": "Use one static img per reviewed slot with data-comfyart-slot and its selected original src, without srcset.",
    "payload": "The selected HTML review images together exceed 16 MiB. Choose smaller originals.",
    "markup": "The reviewed preview needs static HTML with a head and body and no executable or embedded documents.",
    "geometry": "Use finite canvas coordinates and positive finite width and height.",
    "scope": "Use the active native ComfyArt review chat and an open browser tab for its owner project.",
    "used": "This approved reviewed slot was already placed or is being placed.",
    "uncertain": "The reviewed placement may have completed. Inspect the canvas before starting a new review.",
}
_REASONS_ZH = {
    "binding": "请使用当前已确认的网页图片绑定，并填写指定的图片槽位。",
    "choice": "网页图片选择仍在等待或已失效，请重新发起图片审查。",
    "source": "已审查的原图缺失、已变化或无法唯一定位，请重新审查图片。",
    "slot": "请为每个审查槽位使用一个静态 img，通过 data-comfyart-slot 指定槽位，并使用对应的选中原图地址。",
    "payload": "所选网页审查图片总计超过 16 MiB，请选择较小的原图。",
    "markup": "网页预览需要带 head 和 body 的静态 HTML，且不能包含可执行内容或嵌入文档。",
    "geometry": "请使用有限的画布坐标，以及大于零的有限宽高。",
    "scope": "请在当前原生审查会话和该用户项目的浏览器标签页中继续。",
    "used": "该网页图片槽位已在放置或已经放置。",
    "uncertain": "网页可能已放置，请先查看画布，再发起新的图片审查。",
}


class Refused(ValueError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(_REASONS[reason])

    def result(self) -> dict:
        message = _REASONS_ZH[self.reason] if bot_asks.card_lang() == "zh" else str(self)
        return {"status": "error", "reviewed_html_status": "unverified", "kind": REFUSAL,
                "reason": self.reason, "error": message}


def _active_turn(chat_id: str):
    state = ACTIVE_TURNS.get(chat_id)
    scope = paid_guard.MCP_TURN.get()
    guard = scope[1] if scope and scope[0] == chat_id else None
    if (MCP_EXTERNAL.get() or not state or not guard or guard.message_id != state.message_id
            or not paid_guard.mcp_turn_is_current() or guard.stopped or state.handle.stop_requested):
        raise Refused("scope")
    return state


def _image_bytes(source_url: str) -> tuple[bytes, str]:
    """The URL must already have been matched to a persisted, owned image asset."""
    key = _review_view_identity(source_url)
    if not key:
        raise Refused("source")
    try:
        root = Path(folder_paths.get_directory_by_type(key[2])).resolve()
        path = Path(view_path(source_url)).resolve()
        if not path.is_relative_to(root):
            raise Refused("source")
        with path.open("rb") as stream:
            data = stream.read(_MAX_IMAGE_BYTES + 1)
        if len(data) > _MAX_IMAGE_BYTES:
            raise Refused("source")
        with Image.open(BytesIO(data)) as image:
            mime = _MIME.get(image.format)
            if not mime or image.width * image.height > _MAX_IMAGE_PIXELS:
                raise Refused("source")
            image.verify()
        return data, mime
    except Refused:
        raise
    except (OSError, SyntaxError, TypeError, ValueError, Image.DecompressionBombError):
        raise Refused("source") from None


def _questions(spec: dict) -> list[dict]:
    return [question for question in spec.get("questions", []) if question.get("reviewed_html_slot")]


def _pin_question(question: dict, images: dict) -> dict:
    options = question["options"]
    sources = [_review_view_identity(option.get("image_url")) for option in options]
    if None in sources or len(set(sources)) != len(sources):
        raise Refused("source")
    pins = {}
    for option, source in zip(options, sources):
        image = images.get(source)
        if not image:
            raise Refused("source")
        data, _mime = _image_bytes(image.source_url)
        pins[option["id"]] = {"image_shape_id": image.shape_id, "sha256": sha256(data).hexdigest()}
    return pins


def pin_review(chat_id: str, spec: dict) -> None:
    questions = _questions(spec)
    if not questions:
        return
    _active_turn(chat_id)
    images = _project_review_images(chat_id)
    if len(questions) == 1:
        spec[PINS] = _pin_question(questions[0], images)
    else:
        spec[PINS] = {question["id"]: _pin_question(question, images) for question in questions}
    spec[PIN_CHAT] = chat_id


def _question_pins(spec: dict, question: dict, *, multi: bool) -> dict:
    pins = spec.get(PINS) or {}
    return pins.get(question["id"], {}) if multi else pins


def _pinned_selection(images: dict, question: dict, pins: dict, option_id: str):
    if not isinstance(option_id, str):
        raise Refused("choice")
    option = next((o for o in question["options"] if o["id"] == option_id), None)
    pin = pins.get(option_id)
    if not option or not pin:
        raise Refused("choice")
    source = _review_view_identity(option.get("image_url"))
    image = images.get(source)
    if not image or image.shape_id != pin["image_shape_id"]:
        raise Refused("source")
    data, mime = _image_bytes(image.source_url)
    if sha256(data).hexdigest() != pin["sha256"]:
        raise Refused("source")
    return source, image, pin, data, mime


def preview_image(chat_id: str, spec: dict, option_id: str,
                  question_id: str | None = None) -> tuple[bytes, str]:
    """Return the same bytes whose fingerprint was checked, with no second read."""
    if not spec.get(PINS) or spec.get(PIN_CHAT) != chat_id:
        raise Refused("choice")
    questions = _questions(spec)
    multi = len(questions) > 1
    if question_id is None and len(questions) == 1:
        question = questions[0]
    else:
        question = next((q for q in questions if q["id"] == question_id), None)
    if question is None:
        raise Refused("choice")
    pins = _question_pins(spec, question, multi=multi)
    _, _, _, data, mime = _pinned_selection(_project_review_images(chat_id), question, pins, option_id)
    return data, mime


def _picked(answers: dict | None, question: dict) -> list[str]:
    return (answers or {}).get(question["id"], {}).get("selected") or []


def verify_answer(chat_id: str, spec: dict, answers: dict | None) -> None:
    if not spec.get(PINS):
        return
    if spec.get(PIN_CHAT) != chat_id:
        raise Refused("choice")
    questions = _questions(spec)
    multi = len(questions) > 1
    picked = [(question, _picked(answers, question)) for question in questions]
    if not any(selected for _, selected in picked):
        return
    images = _project_review_images(chat_id)
    selected_bytes = 0
    for question, selected in picked:
        if not selected:
            continue
        if not isinstance(selected, list) or len(selected) != 1:
            raise Refused("choice")
        pins = _question_pins(spec, question, multi=multi)
        _, _, _, data, _ = _pinned_selection(images, question, pins, selected[0])
        selected_bytes += len(data)
        if selected_bytes > _MAX_REVIEWED_ASSET_BYTES:
            raise Refused("payload")


def _binding(ask_id: str, question: dict) -> dict:
    return {"ask_id": ask_id, "question_id": question["id"], "slot": question["reviewed_html_slot"]}


def result_fields(spec: dict, outcome: dict) -> dict:
    if not spec.get(PINS) or outcome["status"] != "answered":
        return {}
    questions = _questions(spec)
    if not questions:
        return {}
    multi = len(questions) > 1
    bindings = []
    for question in questions:
        selected = _picked(outcome.get("answers"), question)
        if not isinstance(selected, list) or len(selected) != 1:
            return {}
        if not isinstance(selected[0], str) or selected[0] not in _question_pins(spec, question, multi=multi):
            return {}
        bindings.append(_binding(outcome["ask_id"], question))
    return {BINDINGS: bindings} if multi else {BINDING: bindings[0]}



def history_selections(block: dict) -> dict[str, tuple[str, str]]:
    """Recover the slot and pinned shape for each selection in a complete saved review."""
    ask_id = block.get("ask_id")
    questions = block.get("questions")
    if (block.get("kind") != bot_asks.QUESTION_KIND or not block.get(PINS)
            or not isinstance(ask_id, str) or not ask_id or not isinstance(block.get("answers"), dict)
            or not isinstance(questions, list) or not all(isinstance(q, dict) for q in questions)):
        return {}
    fields = result_fields(block, block)
    selected = fields.get(BINDINGS) or ([fields[BINDING]] if BINDING in fields else [])
    if not selected:
        return {}
    by_question = {item["question_id"]: item["slot"] for item in selected}
    snapshots = {}
    for question in _questions(block):
        question_id = question["id"]
        pin = _question_pins(block, question, multi=len(selected) > 1)[_picked(block["answers"], question)[0]]
        shape_id = pin.get("image_shape_id")
        if not isinstance(shape_id, str) or not shape_id:
            return {}
        snapshots[question_id] = by_question[question_id], shape_id
    return snapshots


def _latest_review(chat_id: str, state):
    latest = None
    origin_message = None
    receipts = {}
    for row in chat_store.list_messages(chat_id):
        if row["role"] != "assistant":
            continue
        blocks = state.blocks if state is not None and row["id"] == state.message_id else row["blocks"]
        for block in blocks:
            if (block.get("type") == "ask" and block.get("kind") == bot_asks.QUESTION_KIND
                    and block.get(PINS)):
                latest = block
                origin_message = row["id"]
            elif block.get("type") in (RECEIPT, UNCERTAIN):
                receipts[block.get("ask_id")] = (row["id"], block["type"])
    return latest, origin_message, receipts.get(latest.get("ask_id")) if latest else None


class _Markup(HTMLParser):
    def __init__(self, markup: str, sources: dict):
        super().__init__(convert_charrefs=True)
        self.markup = markup
        self.sources = sources
        self.lines = [0, *(m.end() for m in re.finditer("\n", markup))]
        self.head_end = None
        self.first_charset = None
        self.in_head = False
        self.in_title = False
        self.in_body = False
        self.images = {}

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if (self.in_title or tag in _ACTIVE_TAGS or any(key.startswith("on") for key in values)
                or (tag == "meta" and "http-equiv" in values)):
            raise Refused("markup")
        row, column = self.getpos()
        start = self.lines[row - 1] + column
        end = start + len(self.get_starttag_text())
        if tag == "head":
            if self.head_end is not None:
                raise Refused("markup")
            self.head_end = end
            self.in_head = True
        elif self.head_end is None and tag != "html":
            raise Refused("markup")
        if tag == "body":
            if self.in_head:
                raise Refused("markup")
            self.in_body = True
        if tag == "title":
            self.in_title = True
        if tag == "meta" and self.in_head and "charset" in values and self.first_charset is None:
            charset = (values["charset"] or "").strip(" \t\n\f\r").lower()
            unambiguous = sum(key == "charset" for key, _ in attrs) == 1 and "&" not in self.get_starttag_text()
            self.first_charset = end, charset == "utf-8" and unambiguous
        if "data-comfyart-slot" not in values:
            return
        slot = values["data-comfyart-slot"]
        if (tag != "img" or not self.in_body or slot not in self.sources or slot in self.images
                or len(values) != len(attrs) or "srcset" in values or "hidden" in values
                or _review_view_identity(values.get("src")) != self.sources[slot]
                or any(not re.fullmatch(r"[A-Za-z_:][A-Za-z0-9_:.\-]*", key) for key in values)):
            raise Refused("slot")
        self.images[slot] = start, end, attrs

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False
        if tag == "title":
            self.in_title = False
        if tag == "body":
            self.in_body = False

    def handle_data(self, data):
        if self.head_end is None and data.strip():
            raise Refused("markup")

    def inject(self, data_uris: dict[str, str]) -> str:
        self.feed(self.markup)
        self.close()
        if self.head_end is None or self.images.keys() != self.sources.keys():
            raise Refused("slot")
        head = self.markup[:self.head_end]
        parts = [head, _CSP]
        charset_end, utf8 = self.first_charset or (0, False)
        if not utf8 or len(self.markup[:charset_end].encode("utf-8")) + len(_CSP) > _ENCODING_SCAN_BYTES:
            # Standalone downloads lack the preview iframe's UTF-8 MIME parameter.
            if len(head.encode("utf-8")) + len(_UTF8_META) <= _ENCODING_SCAN_BYTES:
                parts.insert(1, _UTF8_META)
            else:
                parts.insert(0, "\ufeff")
        cursor = self.head_end
        for slot, (start, end, attrs) in self.images.items():
            parts.extend((self.markup[cursor:start], "<img"))
            parts.extend(
                f' {key}="{escape(data_uris[slot] if key == "src" else (value or ""), quote=True)}"'
                for key, value in attrs
            )
            parts.append(">")
            cursor = end
        parts.append(self.markup[cursor:])
        return "".join(parts)


def _check_geometry(args: dict) -> None:
    for field in ("x", "y", "width", "height"):
        if field not in args:
            continue
        value = args[field]
        try:
            valid = type(value) in (int, float) and isfinite(value)
        except OverflowError:
            valid = False
        if not valid or (field in ("width", "height") and value <= 0):
            raise Refused("geometry")


def _record(chat_id: str, state, kind: str, details: dict) -> None:
    state.blocks.append({"type": kind, **details})
    chat_store.update_message(chat_id, state.message_id, blocks=state.blocks)


def _match_bindings(bindings, required: list[dict]) -> bool:
    if not isinstance(bindings, list) or len(bindings) != len(required):
        return False
    remaining = {item["question_id"]: item for item in required}
    for item in bindings:
        question_id = item.get("question_id") if isinstance(item, dict) else None
        if not isinstance(question_id, str) or item != remaining.pop(question_id, None):
            return False
    return True


async def place(chat_id: str, args: dict, timeout: float) -> dict | None:
    """Own the native dispatch for a pending reviewed placement; ordinary HTML falls through."""
    args.pop(BRIDGE, None)
    single_supplied, multi_supplied = BINDING in args, BINDINGS in args
    supplied = single_supplied or multi_supplied
    binding = args.pop(BINDING, None)
    bindings = args.pop(BINDINGS, None)
    if single_supplied and multi_supplied:
        return Refused("binding").result()
    state = ACTIVE_TURNS.get(chat_id)
    block, origin_message, used = _latest_review(chat_id, state) if chat_id else (None, None, None)
    if not block:
        return Refused("binding").result() if supplied else None
    if block.get(PIN_CHAT) != chat_id:
        return Refused("choice").result()
    if used and used[1] == RECEIPT and (state is None or used[0] != state.message_id):
        return Refused("used").result() if supplied else None
    questions = _questions(block)
    if not questions:
        return Refused("choice").result()
    multi = len(questions) > 1
    # Older flat answers were not checked against the pinned bytes. They must
    # not be counted as approval or mistaken for an explicit skip.
    if (block.get("status") == "answered" and block.get("answers") is None
            and (block.get("selected") or block.get("other_text"))):
        return Refused("choice").result()
    chosen = [_picked(block.get("answers"), question) for question in questions]
    if block.get("status") not in ("pending", "answered") or (block.get("status") == "answered" and not any(chosen)):
        return Refused("choice").result() if supplied or (state and state.message_id == origin_message) else None
    try:
        state = _active_turn(chat_id)
        if used or state.reviewed_html_inflight:
            raise Refused("uncertain" if used and used[1] == UNCERTAIN else "used")
        if block.get("status") != "answered" or any(not isinstance(pick, list) or len(pick) != 1 for pick in chosen):
            raise Refused("choice")
        required = [_binding(block["ask_id"], question) for question in questions]
        if not (_match_bindings(bindings, required) if multi else binding == required[0]):
            raise Refused("binding")
        _check_geometry(args)
        markup = args.get("html")
        if not isinstance(markup, str):
            raise Refused("markup")
        images = _project_review_images(chat_id)
        receipts, sources, data_uris, proofs = {}, {}, {}, []
        selected_bytes = 0
        for question, selected, item in zip(questions, chosen, required, strict=True):
            pins = _question_pins(block, question, multi=multi)
            source, image, pin, data, mime = _pinned_selection(images, question, pins, selected[0])
            selected_bytes += len(data)
            if selected_bytes > _MAX_REVIEWED_ASSET_BYTES:
                raise Refused("payload")
            slot = item["slot"]
            sources[slot] = source
            data_uris[slot] = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
            proofs.append({**pin, "source_url": image.source_url})
            receipts[slot] = {**item, **pin, "option_id": selected[0]}
        sanitized = _Markup(markup, sources).inject(data_uris)
        chat = chat_store.get_chat(chat_id)
        if not chat or not chat["user"] or not chat["project"]:
            raise Refused("scope")
        params = {**args, "html": sanitized, BRIDGE: proofs if multi else proofs[0]}
        attempt = ({"ask_id": block["ask_id"], "slots": {item["slot"]: item for item in required}}
                   if multi else required[0])
        state.reviewed_html_inflight = True
        try:
            result = await submit_command("place_html", params, chat["project"], timeout,
                                          chat=chat_id, owner=chat["user"])
        except OwnedBrowserTabUnavailable:
            raise Refused("scope") from None
        except asyncio.CancelledError:
            _record(chat_id, state, UNCERTAIN, attempt)
            raise
        except ValueError:
            _record(chat_id, state, UNCERTAIN, attempt)
            raise Refused("uncertain") from None
        finally:
            state.reviewed_html_inflight = False
        output_id = result.get("id")
        if (result.get("reviewed_html_verified") is not True or not isinstance(output_id, str)
                or not output_id.startswith("shape:")):
            _record(chat_id, state, UNCERTAIN, attempt)
            raise Refused("uncertain")
        for item in receipts.values():
            item["html_shape_id"] = output_id
        receipt = ({"ask_id": block["ask_id"], "html_shape_id": output_id, "slots": receipts}
                   if multi else receipts[required[0]["slot"]])
        _record(chat_id, state, RECEIPT, receipt)
        return {"id": output_id, "reviewed_html_status": "verified", BINDING: receipt}
    except Refused as error:
        return error.result()
