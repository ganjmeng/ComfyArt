"""Bind one explicitly reviewed HTML image slot to a saved local original."""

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
BRIDGE = "_verified_reviewed_html"
RECEIPT = "reviewed_html_receipt"
UNCERTAIN = "reviewed_html_uncertain"
REFUSAL = "reviewed_html_refused"
_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_MAX_IMAGE_PIXELS = 32 * 1024 * 1024
_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
_CSP = ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; '
        'style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">')
_ACTIVE_TAGS = {"script", "iframe", "frame", "frameset", "object", "embed", "base", "template",
                "noscript", "picture", "select", "textarea", "xmp", "plaintext", "svg", "math"}
_REASONS = {
    "binding": "Use the current approved reviewed_html binding and its one named image slot.",
    "choice": "The reviewed image choice is pending or no longer available. Ask for a new image review.",
    "source": "The reviewed original is missing, changed, or ambiguous. Ask for a new image review.",
    "slot": "Use one static img with data-comfyart-slot and the selected original src, without srcset.",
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
    "slot": "请使用一个静态 img，通过 data-comfyart-slot 指定槽位，并使用选中的原图地址。",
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


def pin_review(chat_id: str, spec: dict) -> None:
    question = next((q for q in spec.get("questions", []) if q.get("reviewed_html_slot")), None)
    if question is None:
        return
    _active_turn(chat_id)
    images = _project_review_images(chat_id)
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
    spec[PINS] = pins
    spec[PIN_CHAT] = chat_id


def _pinned_selection(chat_id: str, question: dict, pins: dict, option_id: str):
    option = next((o for o in question["options"] if o["id"] == option_id), None)
    pin = pins.get(option_id)
    if not option or not pin:
        raise Refused("choice")
    source = _review_view_identity(option.get("image_url"))
    image = _project_review_images(chat_id).get(source)
    if not image or image.shape_id != pin["image_shape_id"]:
        raise Refused("source")
    data, mime = _image_bytes(image.source_url)
    if sha256(data).hexdigest() != pin["sha256"]:
        raise Refused("source")
    return source, image, pin, data, mime


def preview_image(chat_id: str, spec: dict, option_id: str) -> tuple[bytes, str]:
    """Return the same bytes whose fingerprint was checked, with no second read."""
    pins = spec.get(PINS)
    if not pins or spec.get(PIN_CHAT) != chat_id:
        raise Refused("choice")
    question = next((q for q in spec.get("questions", []) if q.get("reviewed_html_slot")), None)
    if question is None:
        raise Refused("choice")
    _, _, _, data, mime = _pinned_selection(chat_id, question, pins, option_id)
    return data, mime


def verify_answer(chat_id: str, spec: dict, answers: dict | None) -> None:
    pins = spec.get(PINS)
    if not pins:
        return
    if spec.get(PIN_CHAT) != chat_id:
        raise Refused("choice")
    question = next(q for q in spec["questions"] if q.get("reviewed_html_slot"))
    picked = (answers or {}).get(question["id"], {}).get("selected") or []
    if picked:
        if len(picked) != 1:
            raise Refused("choice")
        _pinned_selection(chat_id, question, pins, picked[0])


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
    def __init__(self, markup: str, slot: str, source):
        super().__init__(convert_charrefs=True)
        self.markup = markup
        self.slot = slot
        self.source = source
        self.lines = [0, *(m.end() for m in re.finditer("\n", markup))]
        self.head_end = None
        self.in_head = False
        self.in_title = False
        self.in_body = False
        self.image = None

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
        if "data-comfyart-slot" not in values:
            return
        if (tag != "img" or not self.in_body or self.image is not None or len(values) != len(attrs)
                or values["data-comfyart-slot"] != self.slot or "srcset" in values or "hidden" in values
                or _review_view_identity(values.get("src")) != self.source
                or any(not re.fullmatch(r"[A-Za-z_:][A-Za-z0-9_:.\-]*", key) for key in values)):
            raise Refused("slot")
        self.image = start, end, attrs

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

    def inject(self, data_uri: str) -> str:
        self.feed(self.markup)
        self.close()
        if self.head_end is None or self.image is None:
            raise Refused("slot")
        start, end, attrs = self.image
        html = "<img" + "".join(
            f' {key}="{escape(data_uri if key == "src" else (value or ""), quote=True)}"' for key, value in attrs
        ) + ">"
        return self.markup[:self.head_end] + _CSP + self.markup[self.head_end:start] + html + self.markup[end:]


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


async def place(chat_id: str, args: dict, timeout: float) -> dict | None:
    """Own the native dispatch for a pending reviewed placement; ordinary HTML falls through."""
    args.pop(BRIDGE, None)
    supplied = BINDING in args
    binding = args.pop(BINDING, None)
    state = ACTIVE_TURNS.get(chat_id)
    block, origin_message, used = _latest_review(chat_id, state) if chat_id else (None, None, None)
    if not block:
        return Refused("binding").result() if supplied else None
    if block.get(PIN_CHAT) != chat_id:
        return Refused("choice").result()
    if used and used[1] == RECEIPT and (state is None or used[0] != state.message_id):
        return Refused("used").result() if supplied else None
    question = next(q for q in block["questions"] if q.get("reviewed_html_slot"))
    # Older flat answers were not checked against the pinned bytes. They must
    # not be counted as approval or mistaken for an explicit skip.
    if (block.get("status") == "answered" and block.get("answers") is None
            and (block.get("selected") or block.get("other_text"))):
        return Refused("choice").result()
    answer = (block.get("answers") or {}).get(question["id"], {})
    selected = answer.get("selected")
    if block.get("status") not in ("pending", "answered") or (block.get("status") == "answered" and not selected):
        return Refused("choice").result() if supplied or (state and state.message_id == origin_message) else None
    try:
        state = _active_turn(chat_id)
        if used or state.reviewed_html_inflight:
            raise Refused("uncertain" if used and used[1] == UNCERTAIN else "used")
        required = {"ask_id": block["ask_id"], "question_id": question["id"], "slot": question["reviewed_html_slot"]}
        if block.get("status") != "answered" or not isinstance(selected, list) or len(selected) != 1:
            raise Refused("choice")
        if binding != required:
            raise Refused("binding")
        _check_geometry(args)
        markup = args.get("html")
        if not isinstance(markup, str):
            raise Refused("markup")
        source, image, pin, data, mime = _pinned_selection(chat_id, question, block[PINS], selected[0])
        data_uri = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
        sanitized = _Markup(markup, required["slot"], source).inject(data_uri)
        chat = chat_store.get_chat(chat_id)
        if not chat or not chat["user"] or not chat["project"]:
            raise Refused("scope")
        proof = {**pin, "source_url": image.source_url}
        params = {**args, "html": sanitized, BRIDGE: proof}
        state.reviewed_html_inflight = True
        try:
            result = await submit_command("place_html", params, chat["project"], timeout,
                                          chat=chat_id, owner=chat["user"])
        except OwnedBrowserTabUnavailable:
            raise Refused("scope") from None
        except asyncio.CancelledError:
            _record(chat_id, state, UNCERTAIN, required)
            raise
        except ValueError:
            _record(chat_id, state, UNCERTAIN, required)
            raise Refused("uncertain") from None
        finally:
            state.reviewed_html_inflight = False
        output_id = result.get("id")
        if (result.get("reviewed_html_verified") is not True or not isinstance(output_id, str)
                or not output_id.startswith("shape:")):
            _record(chat_id, state, UNCERTAIN, required)
            raise Refused("uncertain")
        receipt = {**required, **pin, "option_id": selected[0], "html_shape_id": output_id}
        _record(chat_id, state, RECEIPT, receipt)
        return {"id": output_id, "reviewed_html_status": "verified", BINDING: receipt}
    except Refused as error:
        return error.result()
