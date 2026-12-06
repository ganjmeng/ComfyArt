"""Paid-generation guard shared by every agent provider (#142).

Every provider (Local LLM, Claude Code, Codex, Qwen Code, DeepSeek...) reaches
the paid tools through the same MCP endpoint (``/comfyart/mcp?bot_chat=...``),
whose handlers relay the run to WaveSpeed. ``api/mcp.py`` asks this module
before a paid tool runs, so the rules hold for all of them:

* a user's explicit overall quantity caps paid generation units across the turn.
  Otherwise each checklist item uses the named count, the quoted allowance
  or the default four units (#909). Declined and uncharged runs do not count.
  Past the cap nothing is submitted, the turn is stopped and ends with
  the localized stop notice (same red notice and language plumbing as #137);
* after the user declines a cost confirm on a plan item, further paid calls for
  that same item are refused without opening another dialog (#127); the tool
  result tells the agent to reply as normal chat text (not the #137 red stop);
* in a product task where the user supplied an image, generate_image /
  generate_video calls that don't pass it are refused before submitting.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..bot.guide import PAID_TOOLS
from ..bot.run_budget import generation_ids, void_ids
from ..bot.external_context import clip_image_blocks
from ..bot.local_llm import (
    _MAX_STEPS_ENV,
    _SKILL_HINT_RE,
    _reply_lang,
    _step_label,
    _step_limit_summary,
    max_steps_from,
)

_log = logging.getLogger(__name__)

DEFAULT_CAP = 4
CAP_TEXT = {
    "zh": "已生成 {n} 张仍未完成，已停止，未继续扣费，请告诉我怎么调整",
    "en": "Generated {n} images and still not done, so I stopped; no further "
          "charges. Tell me how to adjust.",
}
# #127: user cancelled the cost confirm — normal reply, not the #137 red stop.
DECLINED_TEXT = {
    "zh": "已取消该生成，未扣费。请用正常回复告诉用户，并询问如何调整；"
          "本轮不要再提交这一项。",
    "en": "Cancelled this generation; nothing was charged. Tell the user in a "
          "normal reply and ask how to adjust; do not resubmit this plan item "
          "in this turn.",
}
REF_BLOCK_TEXT = (
    "blocked before submitting (nothing was charged): the user supplied the "
    "product image {ids}. Every {tool} call must pass it - put the shape id in "
    "{field}. Describing it in the prompt does not send the image.")
_ZH_NUM = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
           "七": 7, "八": 8, "九": 9, "十": 10}
_EN_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
           "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_COUNT_RE = re.compile(
    r"(\d+|\b(?:" + "|".join(_EN_NUM) + r")\b|[一两二三四五六七八九十])"
    r"\s*(?:张|幅|款|个版本|images?\b|pictures?\b|photos?\b|versions?\b"
    r"|variations?\b)", re.I)
# #909: a count attached (within its clause) to one concrete item of the set
# describes that item, not the whole group's total.
_ITEM_AFTER_RE = re.compile(
    r"(?:主图|副图|场景图|模特图|上身图|细节图|白底图|首图|轮播图|详情图|"
    r"正面图|侧面图|背面图|平铺图|场景|模特|上身|细节|"
    r"\bhero\s+(?:image|shot|photo|visual)\b|"
    r"\bmain\s+(?:image|shot|photo|visual)\b|"
    r"\bprimary\s+(?:image|shot|photo)\b|"
    r"\bcover\s+(?:image|shot|photo)\b|"
    r"\bscene\s+(?:image|shot|photo)\b|"
    r"\blifestyle\s+(?:image|shot|photo)\b|"
    r"\bmodel\s+(?:image|shot|photo)\b|"
    r"\bdetail\s+(?:image|shot|photo)\b)", re.I)
# "主图一张" / "场景图两张": the item comes before its count.
_ITEM_BEFORE_RE = re.compile(
    r"(?:主图|副图|场景图|模特图|上身图|细节图|白底图|首图|轮播图|详情图|"
    r"正面图|侧面图|背面图|平铺图|场景|模特|上身|细节)"
    r"\s*(?:要|做|出|来|是|有)?\s*$", re.I)
# English item counts carry adjectives between the number and the measure
# ("one clean hero image"), so _COUNT_RE alone does not see them. Allow 0-2
# adjectives before an item noun; do not let "one of …" or another number
# become a modifier (that would turn a part list into a total).
_EN_NUM_PAT = r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b"
_EN_MOD_WORD = r"[A-Za-z][A-Za-z-]*"
_EN_FUNCTION = (r"(?!(?:of|and|or|plus|with|without|to|for|the|a|an|"
                r"one|two|three|four|five|six|seven|eight|nine|ten|\d+)\b)")
_EN_ITEM_WORD = r"(?:main|hero|primary|cover|scene|lifestyle|model|detail|product)"
_EN_SHOT_WORD = r"(?:images?|pictures?|photos?|shots?|visuals?)"
_EN_ITEM_ADJ_RE = re.compile(
    r"(" + _EN_NUM_PAT + r")(?!\s+of\b)"
    r"(?:\s+" + _EN_FUNCTION + _EN_MOD_WORD + r"){0,2}\s+"
    + _EN_ITEM_WORD + r"\s+" + _EN_SHOT_WORD + r"\b", re.I)
_EN_ADJ_COUNT_RE = re.compile(
    r"(" + _EN_NUM_PAT + r")(?!\s+of\b)"
    r"(?:\s+" + _EN_FUNCTION + r"(?!" + _EN_ITEM_WORD + r"\b)"
    + _EN_MOD_WORD + r"){1,2}\s+" + _EN_SHOT_WORD + r"\b", re.I)
_EN_SCENE_COUNT_RE = re.compile(
    r"(" + _EN_NUM_PAT + r")\s+(?:scenes?)\b(?!\s+(?:shots?|images?|pictures?|photos?))",
    re.I)
# "one of two images" / "one of the 3 images": the number names a subset, not
# a request for that many. Do not turn it into a cap.
_PART_OF_BEFORE_RE = re.compile(
    r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
    r"(?:out\s+)?of\s+(?:the\s+|these\s+|those\s+|my\s+)?$", re.I)
# "两张图" / "3 images": a generic count names the set itself, not one item.
_GENERIC_AFTER_RE = re.compile(r"^\s*(?:图|图片|照片|画面|海报|插画|作品|设计)", re.I)
_EN_MEASURE_RE = re.compile(
    r"(?:images?|pictures?|photos?|versions?|variations?)\s*$", re.I)
# "一张主图，几张场景图": a vague part still makes the message an enumeration.
_VAGUE = r"(?:几|若干|数|一些)"
_ITEM_ZH = (r"主图|副图|场景图|模特图|上身图|细节图|白底图|首图|轮播图|详情图|"
            r"正面图|侧面图|背面图|平铺图|场景|模特|上身|细节")
_VAGUE_ITEM_RE = re.compile(
    _VAGUE + r"\s*(?:张|幅|款)\s*(?:" + _ITEM_ZH + r")|"
    r"(?:" + _ITEM_ZH + r")\s*" + _VAGUE + r"\s*(?:张|幅|款)", re.I)
_EN_VAGUE_ITEM_RE = re.compile(
    r"\b(?:a few|several|some|a couple of)\s+"
    r"(?:main|hero|primary|cover|scene|lifestyle|model|detail|product)\s+"
    r"(?:images?|shots?|photos?|visuals?)\b", re.I)
# #909: "…，再加几张…" describes parts of a group; without an explicit total it
# must not turn the first part into a whole-turn cap.
_COMPOSITION_RE = re.compile(
    r"(?:再做|再要|再补|再加|再加上|再出|再生成|再画|再拍|另做|另外|还有|"
    r"以及|分别|外加|另加|\+|\bplus\b|\bas well as\b|\balong with\b|"
    r"\band also\b|\bseparately\b|\bin addition\b|\band a few\b|"
    r"\band several\b|\band some\b)", re.I)
# A number right after one of these is the entire group's total even when the
# message also lists its parts ("一共 4 张：一张主图，再加两张场景图").
_TOTAL_BEFORE_RE = re.compile(
    r"(?:(?:一共|总共|共计|合计|总计|整组|整套|整轮|全套|一组|一套|加起来|共有|共)"
    r"\s*(?:(?:只|仅)\s*)?(?:要|做|出|生成|画|拍|给我|来|是|有)?|"
    r"\b(?:a\s+total\s+of|total\s+of|in\s+total|a\s+set\s+of|a\s+series\s+of|"
    r"set\s+of|series\s+of|altogether|overall|total)\b)\s*$", re.I)
_TOTAL_AFTER_RE = re.compile(
    r"^\s*(?:in\s+total|total\b|altogether\b|一共|总共|合计|共)", re.I)
_ONLY_BEFORE_RE = re.compile(
    r"(?:只|仅|就)\s*(?:要|做|出|生成|画|拍|制作|设计)\s*$|"
    r"\b(?:only|just)\s+(?:(?:make|create|design|produce|give)\s+)?$", re.I)
_ONLY_REQUEST_PREFIX_RE = re.compile(
    r"\s*(?:(?:请\s*)?(?:帮我\s*)?(?:(?:做|制作|生成|设计)\s*)?|"
    r"(?:please\s+)?(?:(?:make|create|design|produce)\s+)?)", re.I)
_ONLY_AFTER_RE = re.compile(
    r"^[^，。！？；,;.!?\n]{0,16}(?:就(?:够|行|好)(?:了)?|即可|"
    r"[，,。.]?\s*(?:不要|不用|无需|别做)(?:其他|其它|别的))|"
    r"^\s*(?:and nothing else|,?\s*no other (?:images?|pictures?|photos?))\b", re.I)
# "做 3 张" / "就要 1 张": a making/asking verb turns a bare count into the
# whole-group total, so it wins over a later item list.
_VERB_BEFORE_RE = re.compile(
    r"(?:帮我|给我|就要|只做|只要|只出|只画|需要|想要|想做|做|要|来|出|画|"
    r"生成|拍|设计|制作|输出|make|generate|create|produce|draw|paint|render|"
    r"give|need|want)\s*$", re.I)
_ORDINAL_BEFORE_RE = re.compile(r"(?:第|the)\s*$", re.I)
_CLAUSE_END_RE = re.compile(
    r"[，。；、：！？,;:.!?\n]|再加|另外|还有|以及|分别|\bplus\b", re.I)
# An explicitly requested set can have a counted addition. Require a fresh
# request at the start of its clause, rather than a prior/hypothetical set.
_REQUESTED_SET_RE = re.compile(
    r"^\s*(?:"
    r"(?:请\s*)?(?:帮我\s*)?(?:为[^，。；、：！？,;:.!?\n]{1,48}?)?"
    r"(?:做|制作|设计|生成|创建)\s*(?:一|整)(?:套|组|系列)\s*[^\s，。；、：！？,;:.!?]|"
    r"(?:please\s+)?(?:make|create|design|build|produce)\s+(?:me\s+)?"
    r"(?:an?|the)\s+(?:[a-z-]+\s+){0,4}(?:set|kit|pack|series|collection)\b)", re.I)
_ADDITION_BEFORE_RE = re.compile(
    r"(?:^|[，。；、：！？,;:.!?\n])\s*(?:"
    r"(?:再|另(?:外)?)(?:(?:给|为)[^，。；、：！？,;:.!?\n]{1,24}?)?"
    r"(?:做|制作|设计|生成|出)|"
    r"(?:(?:and\s+)?then|also)\s+(?:make|create|design|produce))\s*$", re.I)
_LIMIT_WORD_RE = re.compile(r"只|仅|就要|一共|总共|总计|合计|共计|\b(?:only|just|total|overall)\b", re.I)
_QUOTED_SCOPE_RE = re.compile(r'“[^”]*(?:”|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)|‘[^’]*(?:’|$)|"[^"]*(?:"|$)')
_NONREQUEST_RE = re.compile(r"不要|不用|别|不必|无需|不需要|已经|之前|曾经|如果|假如")
_SHAPE_ID_RE = re.compile(r"shape:[A-Za-z0-9_\-]+")
_PRODUCT_RE = re.compile(r"产品|商品|电商|\bproducts?\b", re.I)
REF_FIELDS = {
    "generate_image": ("refs", "base"),
    "generate_video": ("first_frame", "last_frame", "reference_images"),
}


def _count_value(raw: str) -> int:
    raw = (raw or "").strip()
    if raw.isdigit():
        return int(raw)
    return _ZH_NUM.get(raw) or _EN_NUM.get(raw.lower(), 0)


def _qualified_limits(text: str) -> tuple[int, int]:
    matches = []
    for pattern in (_COUNT_RE, _EN_ITEM_ADJ_RE, _EN_SCENE_COUNT_RE, _EN_ADJ_COUNT_RE):
        for match in pattern.finditer(text):
            before = text[max(0, match.start() - 32):match.start()]
            if not (_PART_OF_BEFORE_RE.search(before) or _ORDINAL_BEFORE_RE.search(before)):
                n = _count_value(match[1])
                if n:
                    matches.append((match, before, n))

    first = min((match.start() for match, _, _ in matches), default=-1)
    limits = []
    local = []
    for match, before, n in matches:
        after = text[match.end():match.end() + 48]
        if _TOTAL_BEFORE_RE.search(before) or _TOTAL_AFTER_RE.search(after):
            limits.append(n)
            continue
        only = _ONLY_BEFORE_RE.search(before)
        if not only and not _ONLY_AFTER_RE.search(after):
            continue
        prefix_end = match.start() - len(before) + only.start() if only else match.start()
        if prefix_end <= 32 and _ONLY_REQUEST_PREFIX_RE.fullmatch(text[:prefix_end]):
            limits.append(n)
        elif match.start() == first:
            local.append(n)
    return min(limits, default=0), min(local, default=0)


def _counted_addition(text: str, prior_set: re.Match | None, match: re.Match) -> bool:
    if prior_set is None or prior_set.end() > match.start():
        return False
    left = max(prior_set.end(), match.start() - 48)
    prefix = _ADDITION_BEFORE_RE.search(text, left, match.start())
    if prefix is None:
        return False
    suffix = _CLAUSE_END_RE.split(text[match.end():match.end() + 32], 1)[0]
    return not _LIMIT_WORD_RE.search(prefix[0] + suffix)


def _requested_count_scope(user_text: str) -> tuple[int, bool]:
    text = _SKILL_HINT_RE.sub("", user_text or "")
    # Quoted examples cannot establish a new whole-plan or additive scope.
    scope = _QUOTED_SCOPE_RE.sub(lambda match: " " * len(match[0]), text)
    explicit, local_limit = _qualified_limits(scope)
    if explicit:
        return explicit, True
    prior_set = _REQUESTED_SET_RE.match(scope)
    if prior_set is not None and _NONREQUEST_RE.search(prior_set[0]):
        prior_set = None
    totals: list[int] = []
    generics: list[int] = []
    plain: list[int] = []
    items: list[int] = []
    for m in _COUNT_RE.finditer(text):
        n = _count_value(m.group(1))
        if not n:
            continue
        before = text[max(0, m.start() - 16):m.start()]
        after = text[m.end():m.end() + 16]
        if _PART_OF_BEFORE_RE.search(before):
            continue  # "one of two images" names a subset, not a total
        if _TOTAL_BEFORE_RE.search(before) or _TOTAL_AFTER_RE.search(after):
            totals.append(n)
            continue
        if _ORDINAL_BEFORE_RE.search(before):
            continue  # 第二张图 / the 2 images name one of them, not a new total
        clause = _CLAUSE_END_RE.split(after, 1)[0]
        if not m[0].isascii() and clause.lstrip()[:1].isalpha() and _counted_addition(scope, prior_set, m):
            continue  # A named addition to an earlier set, not the set's total.
        if _ITEM_AFTER_RE.search(clause) or _ITEM_BEFORE_RE.search(before):
            items.append(n)
        elif _VERB_BEFORE_RE.search(before):
            totals.append(n)  # "做 3 张": an explicit whole-group total
        elif _GENERIC_AFTER_RE.search(clause) or _EN_MEASURE_RE.search(m.group(0)):
            generics.append(n)
        else:
            plain.append(n)
    for pattern, bucket in ((_EN_ITEM_ADJ_RE, items), (_EN_SCENE_COUNT_RE, items), (_EN_ADJ_COUNT_RE, generics)):
        for m in pattern.finditer(text):
            n = _count_value(m.group(1))
            if (n and not _PART_OF_BEFORE_RE.search(text[max(0, m.start() - 16):m.start()])
                    and not _counted_addition(scope, prior_set, m)):
                bucket.append(n)
    vague_item = bool(_VAGUE_ITEM_RE.search(text) or _EN_VAGUE_ITEM_RE.search(text))
    if totals:
        return max(totals), False
    if _COMPOSITION_RE.search(text):
        return local_limit, False  # Additions do not provide a shared total.
    if generics:
        total = max(generics)
        # "两张图，一张主图一张场景" states 2; parts that already exceed it do not.
        if items and sum(items) > total:
            return 0, False
        return total, False
    if plain:
        return max(plain), False
    if len(items) >= 2 or (items and vague_item):
        return 0, False  # several parallel items, no whole-group total
    return (items[0] if items else local_limit), False


def requested_count(user_text: str) -> int:
    """Count that limits generation, or zero when a larger plan was requested."""
    return _requested_count_scope(user_text)[0]


def hard_quantity_limit(user_text: str) -> int:
    """An explicit whole-plan limit in the user's own words, if present."""
    count, overall = _requested_count_scope(user_text)
    return count if overall else 0


def product_refs(provider_text: str) -> list[str]:
    """Image shape ids the user supplied for a product task.

    Attached images arrive as "[Attached image 1: shape id shape:x ...]"; users
    can also name an id in the text. Audio/video attachments don't count."""
    text = provider_text or ""
    skill = re.search(r"Use the ComfyArt skill '([^']+)'", text)
    body = _SKILL_HINT_RE.sub("", text)
    if not ((skill and skill.group(1) == "product") or _PRODUCT_RE.search(body)):
        return []
    ids: list[str] = []
    for line in body.splitlines():
        if re.match(r"\s*\[Attached (audio|video)", line):
            continue
        for sid in _SHAPE_ID_RE.findall(line):
            if sid not in ids:
                ids.append(sid)
    return ids


def passes_ref(name: str, args: dict, refs: list[str]) -> bool:
    fields = REF_FIELDS.get(name)
    if not fields or not refs:
        return True
    given: list[str] = []
    for f in fields:
        v = args.get(f)
        given += [str(x) for x in v] if isinstance(v, list) else [str(v or "")]
    return any(r in given for r in refs)


def gen_units(name: str, args: dict) -> int:
    if name == "generate_image":
        try:
            return max(1, int(args.get("count") or 1))
        except (TypeError, ValueError):
            return 1
    return 1


def units_per_holder(units: int, holders: list) -> int:
    return max(1, units // len(holders)) if holders else 0


def active_plan_item(args: dict) -> Optional[str]:
    steps = args.get("steps")
    if not isinstance(steps, list):
        return None
    for st in steps:
        if isinstance(st, dict) and st.get("status") == "active":
            return str(st.get("text") or "")
    return ""


def charged(payload: Any) -> bool:
    """A declined, cancelled or failed run charged nothing."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return True
    if isinstance(payload, dict) and isinstance(payload.get("charged"), bool):
        # An explicit charged flag wins: a failure that kept a charge still counts.
        return bool(payload["charged"])
    return not (isinstance(payload, dict) and (
        payload.get("cancelled") or payload.get("error")
        or payload.get("status") in ("declined", "cancelled", "failed")))


def user_declined(payload: Any) -> bool:
    """True when the user cancelled the cost confirm (not a failed run)."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return False
    return isinstance(payload, dict) and (
        bool(payload.get("cancelled"))
        or payload.get("status") in ("declined", "cancelled"))


@dataclass
class TurnGuard:
    lang: str
    cap: int
    refs: list[str]
    on_stop: Optional[Callable[[], None]] = None
    plan_item: str = ""
    used: dict[str, int] = field(default_factory=dict)
    done: list[str] = field(default_factory=list)
    stopped: str = ""
    declined_items: set[str] = field(default_factory=set)
    # #238: external CLIs only. The built-in agent counts steps in its own loop.
    external_steps: int = 0
    screenshots_sent: int = 0
    # User's own words for ask-card language (same rule as ask_card_lang).
    goal_text: str = ""
    # #909: the explicit group total from the user, 0 when they named none.
    # The plan quote may raise the cap only in that second case.
    user_count: int = 0
    limit_is_total: bool = False
    # Delivery ledger by generation id: (plan item, units) it counted, and ids already given back.
    submitted: dict[str, tuple[str, int]] = field(default_factory=dict)
    voided: set[str] = field(default_factory=set)
    # Assistant message identifying the provider's current MCP turn.
    message_id: str = ""

    def used_units(self) -> int:
        """A literal whole-plan limit follows submissions across checklist items."""
        return sum(self.used.values()) if self.limit_is_total else self.used.get(self.plan_item, 0)

    def summary(self) -> str:
        counts: dict[str, int] = {}
        for label in self.done:
            counts[label] = counts.get(label, 0) + 1
        items = [k + (f" ×{c}" if c > 1 else "") for k, c in counts.items()]
        if self.lang == "zh":
            return (CAP_TEXT["zh"].format(n=self.cap) + "。已完成："
                    + ("、".join(items) if items else "无") + "。")
        return (CAP_TEXT["en"].format(n=self.cap) + " Done so far: "
                + (", ".join(items) if items else "nothing") + ".")


TURNS: dict[str, TurnGuard] = {}
# Explicit bot-chat HTTP requests retain the turn that owned them on arrival.
MCP_TURN: ContextVar[tuple[str, TurnGuard | None] | None] = ContextVar("comfyart_mcp_turn", default=None)
_TURN_ENDED = {
    "zh": "当前对话轮次已结束，已拒绝提交，未扣费。",
    "en": "The agent turn has ended. Nothing was submitted or charged.",
}
_TURN_STOPPED = {
    "zh": "当前对话轮次已停止，已拒绝提交，未扣费。",
    "en": "The agent turn was stopped. Nothing was submitted or charged.",
}

NOTURN_PREFIX = "__noturn__:"


class PaidRefused(Exception):
    """Raised by the paid-tool handler wrap when before_call blocks the submit (#730)."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def mcp_turn_is_current() -> bool:
    scope = MCP_TURN.get()
    return scope is None or (scope[1] is not None and TURNS.get(scope[0]) is scope[1])


def mcp_turn_refusal(name: str) -> str | None:
    """Refuse a paid action whose explicit HTTP turn ended or stopped."""
    scope = MCP_TURN.get()
    if scope is None or name not in PAID_TOOLS:
        return None
    guard = scope[1]
    if guard and guard.stopped:
        return guard.stopped
    if not mcp_turn_is_current():
        return _TURN_ENDED[guard.lang if guard else "en"]
    if guard and guard.message_id:
        from .bot_turns import ACTIVE_TURNS

        state = ACTIVE_TURNS.get(scope[0])
        if state and state.message_id == guard.message_id and state.handle.stop_requested:
            return _TURN_STOPPED[guard.lang]
    return None


def noturn_key(session_or_client: str) -> str:
    tag = (session_or_client or "").strip() or "anonymous"
    return f"{NOTURN_PREFIX}{tag}"


def ensure_noturn(chat_id: str) -> TurnGuard:
    """Open a default-cap guard for a no-turn MCP client; no-op if one already exists."""
    existing = TURNS.get(chat_id)
    if existing is not None:
        return existing
    if not chat_id.startswith(NOTURN_PREFIX):
        raise ValueError(f"ensure_noturn expects a {NOTURN_PREFIX!r} key, got {chat_id!r}")
    return begin_turn(chat_id, text="", provider_text="", lang="en")


def resolve_guard_chat_id() -> str:
    """Chat id for the paid guard: explicit guard key, bot chat, or anonymous noturn."""
    from .mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID
    return GUARD_CHAT_ID.get() or BOT_CHAT_ID.get() or noturn_key("anonymous")



def begin_turn(chat_id: str, *, text: str, provider_text: str, lang: str = "",
               on_stop: Optional[Callable[[], None]] = None, message_id: str = "") -> TurnGuard:
    """Open the guard for one turn. ``text`` is what the user typed (the count
    comes from it); ``provider_text`` also carries attached-image lines."""
    count, limit_is_total = _requested_count_scope(text)
    guard = TurnGuard(
        lang=lang if lang in ("zh", "en") else _reply_lang(text),
        cap=count or DEFAULT_CAP,
        refs=product_refs(provider_text),
        on_stop=on_stop,
        goal_text=text,
        user_count=count,
        limit_is_total=limit_is_total,
        message_id=message_id)
    TURNS[chat_id] = guard
    return guard


def allow_planned_cap(chat_id: str, units: int) -> None:
    """#909: when the user stated no group total, the confirmed plan sets the cap.

    The quote card has already shown this many paid units and the user started it
    (or it was under the confirm line); a text-derived DEFAULT_CAP must not block
    a plan of 5+ images. An explicit user count is never raised: "做 3 张" still
    means exactly 3 (AC1).
    """
    guard = TURNS.get(chat_id)
    if guard is None or guard.user_count:
        return
    try:
        n = int(units)
    except (TypeError, ValueError):
        return
    if n > guard.cap:
        guard.cap = n


def end_turn(chat_id: str) -> str:
    """Close the turn; returns the stop notice if the cap stopped it."""
    guard = TURNS.pop(chat_id, None)
    return guard.stopped if guard else ""


def external_step_limit() -> int:
    """#238: same cap as the built-in agent (setting, or COMFYART_AGENT_MAX_STEPS)."""
    import os

    from .settings import get_setting

    env = os.environ.get(_MAX_STEPS_ENV)
    if env:
        return max_steps_from(env)
    return max_steps_from(get_setting("bot-max-steps"))


def _external_step_block(guard: TurnGuard) -> Optional[str]:
    """Refuse the call once this external turn has used its step budget. Nothing runs."""
    if guard.stopped:
        return guard.stopped
    limit = external_step_limit()
    if guard.external_steps >= limit:
        guard.stopped = _step_limit_summary(guard.done, limit, guard.lang)
        if guard.on_stop:
            guard.on_stop()
        return guard.stopped
    guard.external_steps += 1
    return None


def fallback_allowed(chat_id: str, name: str, args: dict) -> bool:
    """#236: a fallback submit has to stay inside this turn's cost rules.

    Read-only. A missing guard allows it (the MCP check still runs on the real
    call). Over the cap, a declined plan item, a stopped turn, or a missing
    product reference all refuse it, and nothing here stops the turn or submits.
    """
    guard = TURNS.get(chat_id)
    if guard is None or name not in PAID_TOOLS:
        return True
    if guard.stopped or guard.plan_item in guard.declined_items:
        return False
    if not passes_ref(name, args, guard.refs):
        return False
    used = guard.used_units()
    return used + gen_units(name, args) <= guard.cap


def before_call(chat_id: str, name: str, args: dict, *, external: bool = False) -> Optional[str]:
    """None to let the call run; otherwise the error text (nothing submitted)."""
    guard = TURNS.get(chat_id)
    if guard is None and chat_id.startswith(NOTURN_PREFIX):
        guard = ensure_noturn(chat_id)
    if guard is None:
        return None
    if external:
        # A stopped external turn refuses every later tool, paid or not.
        blocked = _external_step_block(guard)
        if blocked:
            return blocked
    if name not in PAID_TOOLS:
        return None
    if guard.stopped:
        return guard.stopped
    if guard.plan_item in guard.declined_items:
        return DECLINED_TEXT.get(guard.lang, DECLINED_TEXT["en"])
    if not passes_ref(name, args, guard.refs):
        return REF_BLOCK_TEXT.format(ids=", ".join(guard.refs), tool=name,
                                     field=REF_FIELDS[name][0])
    used = guard.used_units()
    if used + gen_units(name, args) > guard.cap:
        scope = "the entire turn" if guard.limit_is_total else f"plan item {guard.plan_item!r}"
        _log.warning("[ComfyArt/paid-guard] chat %s: %s on %s used %d of %d, stopping",
                     chat_id, name, scope, used, guard.cap)
        guard.stopped = guard.summary()
        if guard.on_stop:
            guard.on_stop()
        return guard.stopped
    return None


def _release_void(guard: TurnGuard, payload: Any) -> None:
    """A submitted image that failed with no charge kept gives its unit back, once.

    The cap then has room for exactly that image's retry and nothing else; a failure that kept
    a charge stays counted."""
    for gid in void_ids(payload):
        entry = guard.submitted.get(gid)
        if entry is None or gid in guard.voided:
            continue
        guard.voided.add(gid)
        item, units = entry
        guard.used[item] = max(0, guard.used.get(item, 0) - units)


def after_call(chat_id: str, name: str, args: dict, payload: Any,
               ok: bool) -> None:
    if not mcp_turn_is_current():
        return
    guard = TURNS.get(chat_id)
    if guard is None:
        return
    if ok:
        guard.done.append(_step_label(name, args, guard.lang))
    if not ok:
        return
    if name == "update_plan":
        item = active_plan_item(args)
        if item is not None:
            guard.plan_item = item
    elif name == "wait_generation":
        _release_void(guard, payload)
    elif name in PAID_TOOLS:
        if charged(payload):
            units = gen_units(name, args)
            guard.used[guard.plan_item] = guard.used.get(guard.plan_item, 0) + units
            ids = generation_ids(payload) if name == "generate_image" else []
            for gid in ids:
                guard.submitted.setdefault(gid, (guard.plan_item, units_per_holder(units, ids)))
        elif user_declined(payload):
            # At most one cost-confirm dialog per plan item this turn (#127).
            guard.declined_items.add(guard.plan_item)


def clip_external_screenshots(chat_id: str, blocks: list[dict]) -> list[dict]:
    """#238: at most 2 screenshot images returned to an external CLI during one bot turn.

    #730 no-turn buckets (``__noturn__:``) cap paid submits. They are not a bot turn, so
    this cap stays off and a direct MCP call still returns every image (#804).
    """
    if not chat_id or chat_id.startswith(NOTURN_PREFIX) or not mcp_turn_is_current():
        return blocks
    guard = TURNS.get(chat_id)
    if guard is None or not blocks:
        return blocks
    clipped, guard.screenshots_sent = clip_image_blocks(
        blocks, already_sent=guard.screenshots_sent)
    return clipped


def stop_later(provider: Any, handle: Any) -> Callable[[], None]:
    """on_stop for a live turn: flag it now, stop the provider once the
    refused call's response is on its way."""
    def _stop() -> None:
        handle.stop_requested = True
        loop = asyncio.get_running_loop()
        loop.call_later(0.2, lambda: asyncio.ensure_future(provider.stop(handle)))
    return _stop
