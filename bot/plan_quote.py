"""#235: price a multi-step paid plan and decide whether to ask before it starts.

Pure helpers. The built-in agent calls these with an injected price table, so
tests never reach WaveSpeed. External agents do not use this module (#238).
"""
from __future__ import annotations

import inspect
import json
import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Optional

from .guide import PAID_TOOLS

_log = logging.getLogger(__name__)


def _gif():
    # Lazy: importing api at module load cycles through bot (api/__init__ -> bot -> plan_quote).
    from ..api import gif_image
    return gif_image


def _svg():
    from ..api import svg_image
    return svg_image

PriceAnswer = Optional[float] | tuple[Optional[float], str] | tuple[Optional[float], str, str]
Pricer = Callable[[str, dict], Awaitable[PriceAnswer]]
# #968: a pricer may answer a bare float (legacy exact price), `(price, source)` or
# `(price, source, reason)`; see `price_source` for the normalization.
ModelsFor = Callable[[str], Awaitable[list[tuple[str, Optional[float]]]]]
# #910: (tool, arguments) -> (routed model id, price inputs) or None. The built-in agent passes
# api.mcp_tools.canvas.quote_route, so an Auto step is named and priced as the model it will run on.
# #959: the third argument is the step's 0-based place in the quoted plan, so a per-image skill
# previews image 1..n instead of pricing every step as image 1.
Router = Callable[..., Optional[tuple[str, dict]]]

QUOTE_TOOL = "quote_plan"


class QuoteRouteRefused(ValueError):
    """A linked quote was refused before pricing, with public copy."""

    def __init__(self, message: str, *, terminal: bool = False):
        super().__init__(message)
        self.terminal = terminal


_QUOTE_ROUTE_REFUSALS = {
    "animation_reference_capability": {
        "zh": "当前没有可用的动画模型能同时保留指定帧、额外参考素材和所选设置。本次未提交，也未扣费。",
        "en": "No available animation model can preserve the requested frames, the extra references and the selected settings. Nothing was submitted or charged.",
    },
    "unknown": {
        "zh": "这组报价有一个步骤无法执行。本次未提交，也未扣费。",
        "en": "A requested step in this quote cannot run. Nothing was submitted or charged.",
    },
}

# #968: the three-state price contract (api/wavespeed.py::quote_detail). `quote` is exact, `estimate`
# must be labelled 「约」 and `unpriced` shows no number and always asks.
SOURCE_QUOTE = "quote"
SOURCE_ESTIMATE = "estimate"
SOURCE_UNPRICED = "unpriced"
_SOURCES = (SOURCE_QUOTE, SOURCE_ESTIMATE, SOURCE_UNPRICED)

CANCEL_TEXT = {
    "zh": "已取消，没有扣费。",
    "en": "Cancelled. Nothing was charged.",
}
TOTAL_LABEL = {"zh": "总价", "en": "Total"}
ABOUT = {"zh": "约", "en": "about"}
# #968: the published table is the undiscounted list price. The charge is normally the price API's
# discounted price, so a fallback on it is an upper bound, not the quote. Name it on the row and
# explain once on the card, so users do not read it as a confident price.
LIST_PRICE_NOTE = {"zh": "上限", "en": "cap"}
LIST_PRICE_EXPLAIN = {
    "zh": "实时价格暂不可用，按未打折标价估算，实际扣费可能更低。",
    "en": "The live price is unavailable; this is an undiscounted list-price estimate and the actual charge may be lower.",
}
START_LABEL = {"zh": "开始", "en": "Start"}
CANCEL_LABEL = {"zh": "取消", "en": "Cancel"}
AUTO_LABEL = {"zh": "自动", "en": "Auto"}
# #968: no price at all is not 0 — say 「未定价」 and never put a number in the total or prompt.
UNPRICED_LABEL = {"zh": "未定价", "en": "Unpriced"}
PARTIAL_UNPRICED = {"zh": "部分未定价", "en": "Partly unpriced"}
_PROMPT = {
    # #397: credits only in the UI (1 credit = $0.01 via ui_credits); no $ sign.
    "zh": "这个任务共 {n} 步，预计约 {total} 积分，超过了你设置的 {threshold} 积分确认线。确定开始吗？",
    "en": "This task has {n} steps and will cost about {total} credits, above your {threshold} credits confirm limit. Start?",
}
# #418: a single generation at/over the confirm line gets the same card, worded for one step.
_PROMPT_ONE = {
    "zh": "这次生成预计约 {total} 积分，达到了你设置的 {threshold} 积分确认线。确定开始吗？",
    "en": "This generation will cost about {total} credits, at or above your {threshold} credits confirm limit. Start?",
}
# A skill whose output row declares always_confirm shows the card under the line too.
# Below the line the card must not claim the confirm limit was reached.
_PROMPT_ALWAYS = {
    "zh": "这次生成 {total} 积分。这个技能每次付费生成都需要你确认，确定开始吗？",
    "en": "This generation is {total} credits. Every paid generation in this skill needs your confirmation. Start now?",
}
# Shown when a confirm card passed its declared lifetime before Start.
EXPIRED_TEXT = {
    "zh": "报价已过期，请重新取价",
    "en": "This quote has expired. Request a new price.",
}
REQUOTED_TEXT = {
    "zh": "报价已过期，已按最新价格重新报价，请在新卡片上确认。",
    "en": "That quote expired. Here is a fresh price; confirm on the new card.",
}
ALREADY_SENT_TEXT = {
    "zh": "这些步骤已经提交，无需重新报价。",
    "en": "Those steps were already submitted; nothing is left to quote.",
}
# A card that expires while someone is waiting is re-issued at most this many times in one turn.
MAX_REQUOTES = 2
# #968: an unpriced step forces a confirm card without claiming any amount (never "约 0 积分").
_PROMPT_UNPRICED = {
    "zh": "这个任务共 {n} 步，价格暂未确定，需要你确认后按实际价格执行。确定开始吗？",
    "en": "This task has {n} steps with no price available. Confirm to run at the actual price. Start?",
}
_PROMPT_PARTIAL_UNPRICED = {
    "zh": "这个任务共 {n} 步，其中部分步骤暂未定价，需要你确认后按实际价格执行。确定开始吗？",
    "en": "This task has {n} steps and some have no price available. Confirm to run at the actual price. Start?",
}
_PROMPT_UNPRICED_ONE = {
    "zh": "这次生成的价格暂未确定，需要你确认后按实际价格执行。确定开始吗？",
    "en": "This generation has no price available. Confirm to run at the actual price. Start?",
}
_PRICE_KEYS = ("duration", "resolution", "aspect_ratio", "ratio", "size", "quality", "output_format", "frame_count", "frame_duration_ms")
_DROP_ARG = ("fallback", "fallback_model", "model")
_GENERIC = {"text-to-image", "image-to-image", "edit", "image-edit", "text-to-video", "image-to-video"}
_VIDEO_REF_KEYS = ("first_frame", "reference_images", "reference_videos", "motion_video", "speech_audio")

_features: Optional[dict] = None


def usd(n: float) -> str:
    """Same money text as src/usd.ts: at most 4 decimals, trailing zeros trimmed, at least 2 kept.
    Backend / logs only after #397 — the plan-quote UI uses credits_label."""
    v = float(n) if isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) else 0.0
    text = f"{v:.4f}".rstrip("0")
    if "." not in text:
        text += "."
    whole, frac = text.split(".", 1)
    return f"{whole}.{frac.ljust(2, '0')}"


def threshold_text(n: float) -> str:
    """Legacy two-decimal USD (0.5 -> 0.50). Prefer credits_label for UI after #397."""
    v = float(n) if isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) else 0.0
    return f"{v:.2f}"


def credits_text(n: int, lang: str, *, approx: bool = False) -> str:
    """#968: render an already-rounded credit count (the total is rounded once from the USD sum and
    the rows are apportioned from it, so no row re-rounds on its own)."""
    n = int(n)
    lang = _lang(lang)
    if lang == "zh":
        body = f"积分 {n}" if n == 0 else f"{n} 积分"
        return f"约 {body}" if approx else body
    body = f"{n} credits"
    return f"about {body}" if approx else body


def credits_label(amount_usd: float, lang: str, *, approx: bool = False) -> str:
    """#397: line / total price as UI credits. Spend 0 → 「积分 0」 / "0 credits"; no $."""
    from .run_budget import ui_credits
    return credits_text(ui_credits(amount_usd), lang, approx=approx)


def credit_alloc(amounts: list[Optional[float]], total_credits: int) -> list[int]:
    """#968: split one rounded total across the priced rows (largest remainder).

    `total_credits` is `ui_credits(exact USD sum)` — the credits the account is charged — so the rows
    must add up to it. Ceiling each row separately drifts above the charge (4 x $0.115 = 46 credits,
    but ceil-per-row is 12+12+12+12 = 48). Rows with no price (None) get 0 and keep no amount.
    """
    micro = [None if a is None else int(round(max(0.0, float(a)) * 1_000_000)) for a in amounts]
    credits = [0 if m is None else m // 10_000 for m in micro]
    remainders = [0 if m is None else m % 10_000 for m in micro]
    need = int(total_credits) - sum(credits)
    if need > 0:
        order = sorted((i for i, m in enumerate(micro) if m is not None),
                       key=lambda i: (-remainders[i], i))
        for i in order[:need]:
            credits[i] += 1
    elif need < 0:
        # Defensive only: ui_credits(sum of the same amounts) cannot be below the floors.
        order = sorted((i for i, m in enumerate(micro) if m is not None and credits[i] > 0),
                       key=lambda i: (remainders[i], credits[i], i))
        for i in order[:abs(need)]:
            credits[i] -= 1
    return credits


def _pricer_quote_identity(answer: object) -> tuple[str, str]:
    """Optional ``(currency, quote_id)`` carried after ``(amount, source, reason)``."""
    if not isinstance(answer, tuple):
        return "", ""
    quote_id = str(answer[3] or "") if len(answer) >= 4 else ""
    currency = str(answer[4] or "") if len(answer) >= 5 else ""
    return currency, quote_id


def price_source(answer: object) -> tuple[Optional[float], str, str]:
    """#968: normalize a pricer answer into `(amount, source, reason)`.

    A bare number is a legacy exact price. A tuple carries the three-state source and an optional
    reason. A source outside the contract (a token-billed provider's `unknown`, Replicate's
    `quote: "unknown"`) is never treated as exact: a known amount becomes an estimate and no amount
    is unpriced. An explicit unpriced answer never gets a stand-in number.
    """
    if isinstance(answer, (int, float)) and not isinstance(answer, bool):
        return float(answer), SOURCE_QUOTE, ""
    if not isinstance(answer, tuple) or len(answer) < 2:
        return None, SOURCE_UNPRICED, ""
    raw, source = answer[0], str(answer[1] or "")
    reason = str(answer[2] or "") if len(answer) > 2 else ""
    amount = (float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool)
              and math.isfinite(float(raw)) else None)
    if source not in _SOURCES:
        source = SOURCE_ESTIMATE if amount is not None else SOURCE_UNPRICED
    if source == SOURCE_UNPRICED or amount is None:
        return None, SOURCE_UNPRICED, reason
    return amount, source, reason


def _tool_features() -> dict:
    global _features
    if _features is None:
        path = Path(__file__).resolve().parent.parent / "api" / "wavespeed_models.json"
        with open(path, encoding="utf-8") as f:
            _features = json.load(f).get("tool_features") or {}
    return _features


def feature_of_step(tool: str, args: dict) -> str:
    """The feature whose price table prices this step. Generators follow the page, not the raw map."""
    if tool == "generate_image" and _gif().requests_gif(args):
        _gif().refuse_still_gif(args)  # #825: a still stops the quote; pure text GIF stays text-to-image
        return "text_to_image"
    if tool == "generate_image" and _svg().requests_svg(args):
        return "text_to_image"  # #826: SVG is t2i. Edit is refused before this is priced.
    if tool == "generate_image" and (args.get("refs") or args.get("base")):
        return "image_edit"
    if tool == "generate_video":
        if any(args.get(k) for k in _VIDEO_REF_KEYS):
            return "image_to_video"
        return "text_to_video"
    return _tool_features().get(tool, "")


def units_of(tool: str, args: dict) -> int:
    """generate_image count is N runs (the page clamps it to 1..4). Everything else is one run."""
    if tool != "generate_image":
        return 1
    if _svg().requests_svg(args):
        return 1  # #826: one SVG. A count other than 1 is refused, not billed as a batch.
    try:
        n = int(args.get("count") or 1)
    except (TypeError, ValueError):
        n = 1
    return min(4, max(1, n))


def price_inputs(args: dict) -> dict:
    """Fields that change a unit price. Count is applied outside, so num_images is not one of them."""
    out = {}
    for k in _PRICE_KEYS:
        v = args.get(k)
        if isinstance(v, (int, float, str)) and not isinstance(v, bool):
            out[k] = v
    return out


PLANNED_ANCHOR = "<planned-anchor>"  # #963: semantic slot for the packaging anchor a quote cannot name yet
_QUOTE_SOURCE_PREFIX = "<quote-source:generate_image:"


def is_quote_source_token(value: object) -> bool:
    return isinstance(value, str) and value.startswith(_QUOTE_SOURCE_PREFIX)


def _source_args(args: dict, source_step: int) -> dict:
    # The placeholder exists only in identities. Pricing and submission use their own arguments.
    return {**args, "id": f"{_QUOTE_SOURCE_PREFIX}{source_step}>"}


def _planned_args(tool: str, args: dict, anchor: Optional[str] = None,
                  plan_position: Optional[int] = None) -> dict:
    """#963: compare a quoted step with its submit even when a ref is a future image.

    product-to-packaging images 2-4 take [product photo, anchor]. A quote made
    before image 1 exists can only name a placeholder for the anchor; the submit
    names the placed shape. This function compares that second slot semantically,
    but only for this skill and only with exactly two refs.

    `anchor=None` is the quote side (the anchor cannot exist yet): the slot is
    replaced with the plan sentinel when the step is an extension (`plan_position > 0`;
    image 1 is the anchor and stays strict, including a multi-product-ref anchor).
    A string `anchor` is the submit side: the slot is replaced **only when it is that
    placed anchor id**, so a wrong anchor, a wrong URL or a swapped order still fails
    the comparison. Ref count/order, the product photo and every other field stay strict.
    """
    if tool != "generate_image":
        return args
    from ..api.product_packaging import SKILL as packaging_skill
    if str(args.get("skill") or "") != packaging_skill:
        return args
    refs = args.get("refs")
    if not (isinstance(refs, list) and len(refs) == 2):
        return args
    if anchor is None:
        if plan_position is not None and plan_position <= 0:
            return args  # image 1 is the anchor: its refs are the product photo(s), compared strictly
    elif not anchor or str(refs[1]) != anchor:
        return args
    return {**args, "refs": [refs[0], PLANNED_ANCHOR]}


def canon_key(tool: str, args: dict, model: str = "", *, plan: bool = False,
              anchor: Optional[str] = None, plan_position: Optional[int] = None) -> tuple:
    """Identity of one authorized paid call: tool + selected model + arguments, without fallback fields.

    `plan=True` is the plan-gate comparison (#963): a packaging anchor slot that
    cannot exist yet is compared as a slot, the same on both sides. Dedupe
    (`paid_key`) keeps the strict default so two different anchors stay distinct.
    """
    clean = {}
    if isinstance(args, dict):
        for k, v in args.items():
            if k in _DROP_ARG:
                continue
            clean[k] = v
    if plan:
        clean = _planned_args(str(tool), clean, anchor, plan_position)
    picked = str(model or (args.get("model") if isinstance(args, dict) else "") or "")
    blob = json.dumps(clean, sort_keys=True, ensure_ascii=False, default=str)
    return (str(tool), picked, blob)


def dependent_call_key(tool: str, args: dict, source_step: int, placed_shape_id: str) -> tuple | None:
    """Build an approved-row key using a trusted, successfully placed predecessor receipt."""
    if (tool != "animate_image" or type(source_step) is not int or source_step < 1
            or not isinstance(args, dict)
            or not isinstance(placed_shape_id, str) or not placed_shape_id.startswith("shape:")
            or not placed_shape_id[6:] or args.get("id") != placed_shape_id):
        return None
    return canon_key(tool, _source_args(args, source_step), plan=True)


def model_label(model_id: str) -> str:
    if not model_id:
        return ""
    try:
        from ..api.wavespeed import display_of, short_label
        shown = display_of(model_id)
        if shown and shown.get("name"):
            return str(shown["name"])
        return short_label(model_id)
    except Exception:
        parts = [p for p in str(model_id).split("/") if p]
        while len(parts) > 1 and parts[-1] in _GENERIC:
            parts.pop()
        return " ".join(parts) or str(model_id)


def _lang(lang: str) -> str:
    return "zh" if lang == "zh" else "en"


@dataclass
class Line:
    text: str
    price: str
    amount: float
    approx: bool
    unpriced: bool
    key: tuple
    # #909: paid units this line authorizes (generate_image count, 1 otherwise).
    units: int = 1
    # #968: the three-state price source (`quote` | `estimate` | `unpriced`) survives from
    # api.wavespeed.quote_detail, so an estimate can never render as an exact price. `reason` names
    # the fallback (e.g. `list_price` = undiscounted published table, an upper bound), `credits` is the
    # rounded amount this line shows.
    source: str = SOURCE_QUOTE
    reason: str = ""
    credits: int = 0
    raw_key: tuple | None = None
    routed_model: str = ""
    source_step: int | None = None  # A one-based predecessor row in the same quote.


@dataclass
class Quote:
    lines: list[Line]
    total: float
    n: int
    ask: bool
    lang: str
    prompt: str
    total_label: str
    total_text: str
    keys: list[tuple]
    cancel_text: str
    # #909: sum of the lines' paid units; the paid-guard cap follows this when
    # the user did not name a whole-group count.
    units: int = 0
    # #968: the total the card shows is the sum of the per-line rounded credits, so line and total
    # can never disagree. `total` above stays the exact USD sum used by the confirm threshold.
    total_credits: int = 0
    # Validated multi-angle preview plan, stored with the pending quote. Prompt prose is not this.
    composition_plan: Optional[dict] = None
    currency: str = "USD"
    quote_id: str = ""
    # Seconds a confirm card stays valid, from the skill output row. 0 = no deadline.
    confirm_ttl_s: float = 0.0

    @property
    def image_units(self) -> int:
        return sum(line.units for line in self.lines if line.key[0] == "generate_image")

    def ask_spec(self) -> dict:
        lang = _lang(self.lang)
        spec = {
            "prompt": self.prompt,
            "options": [
                {"id": "start", "label": START_LABEL[lang]},
                {"id": "cancel", "label": CANCEL_LABEL[lang]},
            ],
            "min_selections": 1,
            "max_selections": 1,
            "allow_other": False,
            "kind": "plan_quote",
            "lines": [{"text": ln.text, "price": ln.price, "source": ln.source} for ln in self.lines],
            "total_label": self.total_label,
            "total": self.total_text,
            "price_state": self.price_state,
        }
        if self.composition_plan:
            spec["composition_plan"] = self.composition_plan
        if self.confirm_ttl_s > 0:
            import time as _time
            created = _time.time()
            spec["created_at"] = created
            spec["expires_at"] = created + float(self.confirm_ttl_s)
        return spec

    @property
    def price_state(self) -> str:
        if any(ln.unpriced for ln in self.lines):
            return "unpriced"
        if any(ln.source == SOURCE_ESTIMATE for ln in self.lines):
            return "estimate"
        return "quote"

    def started_result(self) -> str:
        """No prices: the card already showed them, and an under-threshold start shows none."""
        return json.dumps({"ok": True, "start": True}, ensure_ascii=False)


def _is_single_still(args: dict) -> bool:
    return (all(type(args[key]) is int and args[key] == 1 for key in ("count", "n") if key in args)
            and not _gif().requests_gif(args) and not _svg().requests_svg(args))


def validate_source_steps(raw: object) -> None:
    """Validate quoted dependencies before argument preparation can change the source count."""
    if not isinstance(raw, list):
        return
    for step in raw:
        if (isinstance(step, dict) and step.get("tool") == "animate_image"
                and isinstance(step.get("arguments"), dict) and is_quote_source_token(step["arguments"].get("id"))):
            raise ValueError("Quote source tokens cannot be used as image IDs.")
    if not any(isinstance(step, dict) and "source_step" in step for step in raw):
        return
    # Numbers address actual quote rows, so a package cannot contain rows normalization would drop.
    if any(not isinstance(step, dict) or not isinstance(step.get("tool"), str) or step["tool"] not in PAID_TOOLS
           or step.get("fallback") is True or not isinstance(step.get("arguments"), dict) for step in raw):
        raise ValueError("A quote with source_step requires an ordered list of paid rows with arguments.")
    for number, step in enumerate(raw, 1):
        if "source_step" not in step:
            continue
        source = step["source_step"]
        if (step["tool"] != "animate_image" or "id" in step["arguments"]
                or type(source) is not int or not 1 <= source < number):
            raise ValueError(f"Quote row {number}: source_step requires animate_image with no id and an earlier row number.")
        predecessor = raw[source - 1]
        args = predecessor["arguments"]
        prompt = f"{args.get('prompt') or ''} {predecessor.get('text') or ''}"
        if (predecessor["tool"] != "generate_image" or "source_step" in predecessor
                or not _is_single_still({**args, "prompt": prompt})):
            raise ValueError(f"Quote row {number}: source_step must point to a single still generate_image row.")


def normalize_steps(raw: object) -> list[dict]:
    """Paid steps only. A fallback step is dropped; a fallback model is not priced."""
    if not isinstance(raw, list):
        return []
    validate_source_steps(raw)
    out = []
    for step in raw:
        if not isinstance(step, dict) or step.get("fallback") is True:
            continue
        tool = str(step.get("tool") or "")
        if tool not in PAID_TOOLS:
            continue
        args = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
        args = {k: v for k, v in args.items() if k not in ("fallback", "fallback_model")}
        model = str(step.get("model") or args.get("model") or "")
        blob = f"{args.get('prompt') or ''} {step.get('text') or ''}"
        merged = {**args, "prompt": blob}
        if tool == "generate_image" and _svg().requests_svg(merged):
            blocked = _svg().block_reason(merged)
            if blocked:
                out.append({
                    "text": str(step.get("text") or "").strip(),
                    "tool": tool,
                    "model": "",
                    "arguments": args,
                    "svg_blocked": blocked,
                })
                continue
            if not merged.get("prompt"):
                merged["prompt"] = str(step.get("text") or "")
            args = _svg().ensure_args(merged)
            model = _svg().pick_t2i(model)
            args["model"] = model
        elif tool == "generate_image" and _gif().requests_gif({**args, "prompt": blob}):
            base = dict(args)
            if not base.get("prompt"):
                base["prompt"] = str(step.get("text") or "")
            if not _gif().requests_gif(base):
                base["output_format"] = "gif"
            _gif().refuse_still_gif(base)  # before ensure/price: no quote for a still GIF
            args = _gif().ensure_args(base)
            model = _gif().pick_t2i(model)
            args["model"] = model
        out.append({
            "text": str(step.get("text") or "").strip(),
            "tool": tool,
            "model": model,
            "arguments": args,
            "_raw_key": step.get("_raw_key"),
        })
        if "source_step" in step:
            out[-1]["source_step"] = step["source_step"]
    return out


def _quote_choice(step: dict, router: Optional[Router]) -> Optional[dict]:
    """#953: model_choice for quote-card copy (skill / Auto / user-named). Display only."""
    args = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
    tool = str(step.get("tool") or "")
    if not tool:
        return None
    try:
        from ..api.mcp_tools.canvas import select_model
        return select_model(tool, dict(args))
    except Exception:
        return None


async def _max_model(feature: str, models_for: ModelsFor) -> tuple[str, Optional[float]]:
    rows = await models_for(feature) if feature else []
    best_id, best = "", None
    for mid, price in rows:
        if not isinstance(price, (int, float)) or isinstance(price, bool):
            continue
        if best is None or float(price) > best:
            best_id, best = str(mid), float(price)
    return best_id, best


def _route(router: Router, tool: str, args: dict, position: int):
    """Call a router with the step's plan position; older routers take (tool, args) only."""
    try:
        takes = "position" in inspect.signature(router).parameters
    except (TypeError, ValueError):
        takes = False
    return router(tool, args, position=position) if takes else router(tool, args)


def _plan_positions(steps: list[dict]) -> list[int]:
    """0-based place of each step among the earlier steps of the same tool + skill (#959).

    A per-image skill (product-to-packaging) puts all its images in one plan; the quote must
    walk that sequence (image 1, then 2..n) instead of previewing every step as image 1.
    This is computed per quote build and never executes anything, so repeating the quote
    starts again from the turn's real next place.
    """
    seen: dict[tuple[str, str], int] = {}
    out: list[int] = []
    for step in steps:
        args = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
        key = (str(step.get("tool") or ""), str(args.get("skill") or ""))
        at = seen.get(key, 0)
        out.append(at)
        seen[key] = at + 1
    return out


def _line_keys(step: dict, position: int) -> tuple[tuple, tuple | None]:
    tool, args = step["tool"], step["arguments"]
    source = step.get("source_step")
    if source is not None:
        args = _source_args(args, source)
        raw_key = canon_key(tool, args, plan=True)
    else:
        raw_key = step.get("_raw_key")
    return canon_key(tool, args, step["model"], plan=True, plan_position=position), raw_key


def _validate_source_keys(steps: list[dict], keys: list[tuple[tuple, tuple | None]]) -> set[int]:
    source_rows = {step["source_step"] for step in steps if "source_step" in step}
    if not source_rows:
        return source_rows
    for number, (step, (key, raw_key)) in enumerate(zip(steps, keys), 1):
        if number not in source_rows and "source_step" not in step:
            continue
        if any(other != number and (key in (other_key, other_raw)
                                   or (raw_key is not None and raw_key in (other_key, other_raw)))
               for other, (other_key, other_raw) in enumerate(keys, 1)):
            raise ValueError(f"Quote row {number}: the source or dependent row must have a distinct paid identity.")
    return source_rows


def _route_step(step: dict, router: Optional[Router], position: int) -> tuple[str, dict] | None:
    if router is None or step.get("svg_blocked"):
        return None
    return _route(router, step["tool"], step["arguments"], position)


def _preflight_linked_routes(steps: list[dict], positions: list[int], source_rows: set[int],
                             router: Optional[Router], lang: str) -> list[tuple[str, dict]]:
    """Resolve the whole package before any row sends a price request."""
    routes = []
    for row, (step, position) in enumerate(zip(steps, positions), 1):
        try:
            model, payload = _route_step(step, router, position) or ("", {})
            payload = dict(payload or {})
        except Exception:
            _log.exception("Linked quote route preflight failed at row %d", row)
            raise QuoteRouteRefused(_QUOTE_ROUTE_REFUSALS["unknown"][lang]) from None
        blocked = payload.pop("param_blocked", None)
        if blocked or step.get("svg_blocked"):
            # Successful routes may carry caller arguments. Only an empty-model refusal can supply a reason.
            reason = blocked.get("reason") if not model and isinstance(blocked, dict) else None
            copy = _QUOTE_ROUTE_REFUSALS.get(str(reason), _QUOTE_ROUTE_REFUSALS["unknown"])
            raise QuoteRouteRefused(copy[lang], terminal=reason == "animation_reference_capability")
        if not model or (row in source_rows and not _is_single_still({**step["arguments"], **payload})):
            raise QuoteRouteRefused(_QUOTE_ROUTE_REFUSALS["unknown"][lang])
        routes.append((model, payload))
    return routes


@dataclass
class _StepPrice:
    """#968: one priced step; `source`/`reason` are the price contract from the pricer."""
    amount: Optional[float]
    approx: bool
    show: str
    choice: Optional[dict]
    blocked: Optional[dict]
    units: int
    source: str = SOURCE_QUOTE
    reason: str = ""
    width: Optional[int] = None
    height: Optional[int] = None
    ratio: str = ""
    quoted_plan: Optional[dict] = None
    quoted_snapshot: Optional[dict] = None
    currency: str = ""
    quote_key: str = ""
    routed_model: str = ""


async def _price_step(step: dict, pricer: Pricer, models_for: ModelsFor,
                      routed: tuple[str, dict] | None) -> _StepPrice:
    """(line amount, approx, model id to show, optional model_choice for the quote copy,
    optional param-block, paid units, source, reason). Unknown prices use the dearest model of that type.
    #910: with a router, the step is shown and priced as the model it is routed to (Auto included), with its
    reference images counted, so the card's model and price are the ones that will run.
    #959: `position` is the step's place in the quoted plan (see _plan_positions).
    #968: the pricer's source is carried through; an `estimate` line is marked 约 and an explicit
    `unpriced` answer never borrows another model's number."""
    tool, args, model = step["tool"], step["arguments"], step["model"]
    inputs = price_inputs(args)
    units = units_of(tool, args)
    feature = feature_of_step(tool, args)
    choice = None
    quoted_plan = None
    quoted_snapshot = None
    stage_width = stage_height = None
    stage_ratio = ""
    routed_model = ""
    if routed and isinstance(routed, tuple) and (routed[1] or {}).get("param_blocked"):
        # #956 / #957: do not price a silent text-to-image fallback when required params are missing.
        return _StepPrice(None, True, "", None, routed[1]["param_blocked"], 0, SOURCE_UNPRICED, "param_blocked")
    if routed and routed[0]:
        model = routed_model = routed[0]
        payload = dict(routed[1] or {})
        # Display-only. Never send the plan object to the pricer.
        quoted_plan = payload.pop("_quoted_plan", None)
        quoted_snapshot = payload.pop("_quoted_snapshot", None)
        if isinstance(payload.get("width"), int) and isinstance(payload.get("height"), int):
            stage_width, stage_height = payload["width"], payload["height"]
        stage_ratio = str(payload.get("ratio") or "")
        # #953: the routed choice carries the quote-card source (skill / Auto / user-named).
        maybe = payload.pop("_model_choice", None)
        if isinstance(maybe, dict):
            choice = maybe
        inputs = {**inputs, **{k: v for k, v in payload.items() if k in _PRICE_KEYS or k in ("images", "width", "height")}}
        if tool == "animate_image":
            inputs.update({k: v for k, v in payload.items() if k in (
                "feature", "animation_constraints", "params", "image", "last_image",
                "reference_images", "reference_videos", "reference_audios")})
        # #956 / #957: units follow the validated args (e.g. packaging/portrait lock count to 1).
        if "count" in payload or "n" in payload:
            units = units_of(tool, {**args, **{k: payload[k] for k in ("count", "n") if k in payload}})
    approx = False
    show = model
    source, reason = SOURCE_QUOTE, ""
    amount: Optional[float] = None
    currency, quote_key = "", ""
    if model:
        answer = await pricer(model, inputs)
        currency, quote_key = _pricer_quote_identity(answer)
        amount, source, reason = price_source(answer)
        if amount is None and answer is None:
            # #235 legacy: a pricer with no answer at all prices the dearest model of that type, labelled 约.
            # #968: an explicit `(None, "unpriced")` answer is honored — no stand-in number for a known tier.
            approx = True
            _fb, fb_price = await _max_model(feature, models_for)
            amount = fb_price
            source = SOURCE_ESTIMATE if fb_price is not None else SOURCE_UNPRICED
            reason = "dearest_model"
    else:
        approx = True
        show, amount = await _max_model(feature, models_for)
        source = SOURCE_ESTIMATE if amount is not None else SOURCE_UNPRICED
        reason = "dearest_model"
    if amount is None:
        return _StepPrice(None, True, show, choice, None, units, SOURCE_UNPRICED, reason,
                          stage_width, stage_height, stage_ratio,
                          quoted_plan if isinstance(quoted_plan, dict) else None,
                          quoted_snapshot if isinstance(quoted_snapshot, dict) else None,
                          currency, quote_key, routed_model)
    return _StepPrice(round(float(amount) * units, 6),
                      approx or source == SOURCE_ESTIMATE, show, choice, None, units, source, reason,
                      stage_width, stage_height, stage_ratio,
                      quoted_plan if isinstance(quoted_plan, dict) else None,
                      quoted_snapshot if isinstance(quoted_snapshot, dict) else None,
                      currency, quote_key, routed_model)


def _forces_quote_card(prepared: list[dict], active_skill: Optional[str] = None) -> bool:
    """This skill must always show the existing plan_quote card before any paid generate."""
    from ..api.multi_angle import SKILL, applies
    from .skill_output import resolve
    for step in prepared:
        tool = step.get("tool")
        if tool not in PAID_TOOLS:
            continue
        args = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
        if tool == "generate_image":
            named = resolve(args.get("skill") or active_skill) or str(args.get("skill") or active_skill or "")
            if named == SKILL or applies(args):
                return True
        if _skill_row_flag(args, "always_confirm", active_skill=active_skill):
            return True
    return False


def _skill_row_flag(args: dict, key: str, *, active_skill: Optional[str] = None) -> object:
    """A declarative field of the call's skill output row (bot/skill_output.OUTPUTS)."""
    from .skill_output import output_of
    skill_name = (args.get("skill") if isinstance(args, dict) else None) or active_skill
    row = output_of(skill_name) if skill_name else None
    return (row or {}).get(key)


def _always_confirm(prepared: list[dict], active_skill: Optional[str] = None) -> bool:
    return any(step.get("tool") in PAID_TOOLS
               and _skill_row_flag(step.get("arguments") or {}, "always_confirm", active_skill=active_skill)
               for step in prepared)


def _confirm_ttl(prepared: list[dict], active_skill: Optional[str] = None) -> float:
    """Shortest declared confirm lifetime among the quoted skills. 0 = none declared."""
    ttls = []
    for step in prepared:
        raw = _skill_row_flag(step.get("arguments") or {}, "confirm_ttl_s", active_skill=active_skill)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw > 0:
            ttls.append(float(raw))
    return min(ttls) if ttls else 0.0


def _pixel(value: object) -> Optional[int]:
    """Positive integer pixel edge from a pending call arg. Bool is not a size."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, float) and value.is_integer() and value > 0:
        return int(value)
    if isinstance(value, str) and value.isdigit() and int(value) > 0:
        return int(value)
    return None


def _needs_ask(total: float, threshold: float, unknown_price: bool) -> bool:
    """#904: a known 0-credit plan does not ask; an unknown price always does.

    `threshold == 0` keeps its settings contract "0 = always confirm" (it asks even for a known 0,
    until product approves a copy change). A priced 0 is a fact; a missing price (#968
    source=unpriced) is not 0 and must never be approved silently.
    """
    if unknown_price or threshold == 0:
        return True
    total = round(float(total), 4)
    if total <= 0:
        return False
    return total >= round(float(threshold), 4)


async def build_quote(steps: object, lang: str, *, threshold: float,
                      pricer: Pricer, models_for: ModelsFor, router: Optional[Router] = None,
                      active_skill: Optional[str] = None, force_confirm: bool = False) -> Optional[Quote]:
    """A quote for 2+ steps. #418: a single step gets a quote only when it needs asking
    (unknown price, threshold 0, or spend >= threshold); otherwise None (no card, run as before).
    #904: a known 0-credit plan never asks, and a blocked step makes no paid call."""
    lang = _lang(lang)
    from .run_budget import ui_credits
    prepared = normalize_steps(steps)
    if not prepared:
        return None
    lines: list[Line] = []
    quoted_plan = None
    quoted_snapshot = None
    priced_currency = ""
    priced_keys: list[str] = []
    positions = _plan_positions(prepared)
    line_keys = [_line_keys(step, position) for step, position in zip(prepared, positions)]
    source_rows = _validate_source_keys(prepared, line_keys)
    linked_routes = _preflight_linked_routes(prepared, positions, source_rows, router, lang) if source_rows else None
    for row, (step, position, (key, raw_key)) in enumerate(zip(prepared, positions, line_keys)):
        if step.get("svg_blocked"):
            lines.append(Line(
                text=step["svg_blocked"]["message"], price="", amount=0.0, approx=True,
                unpriced=True, key=canon_key(step["tool"], step["arguments"], step["model"], plan=True, plan_position=position),
                units=0, source=SOURCE_UNPRICED, reason="svg_blocked",
            ))
            continue
        routed = linked_routes[row] if linked_routes is not None else _route_step(step, router, position)
        priced = await _price_step(step, pricer, models_for, routed)
        show, routed_choice, blocked, units = priced.show, priced.choice, priced.blocked, priced.units
        if blocked:
            # #956 / #957: required params are missing; name the real refusal and price nothing.
            lines.append(Line(
                text=str(blocked.get("error") or blocked.get("user_message") or ""),
                price="", amount=0.0, approx=True, unpriced=True,
                key=canon_key(step["tool"], step["arguments"], "", plan=True, plan_position=position),
                units=0, source=SOURCE_UNPRICED, reason="param_blocked",
            ))
            continue
        amount, approx, source, reason = priced.amount, priced.approx, priced.source, priced.reason
        if priced.currency:
            priced_currency = priced.currency
        if priced.quote_key:
            priced_keys.append(priced.quote_key)
        unpriced = amount is None
        name = step["text"] or step["tool"]
        if step["tool"] == "generate_image":
            from ..api.multi_angle import quote_step_label
            preview_name = quote_step_label(step.get("arguments") or {}, lang)
            if preview_name:
                name = preview_name
                # quote_step_label is non-empty only for stage=preview. The size
                # is the pending call: the routed payload, else the tool args.
                width, height, ratio = _pixel(priced.width), _pixel(priced.height), str(priced.ratio or "")
                if not (width and height and ratio):
                    raw = step.get("arguments") or {}
                    width, height = _pixel(raw.get("width")), _pixel(raw.get("height"))
                    ratio = str(raw.get("ratio") or "")
                if width and height and ratio:
                    from ..api.multi_angle import preview_size_line
                    name = preview_size_line(lang, width, height, ratio)
            if isinstance(priced.quoted_plan, dict) and quoted_plan is None:
                quoted_plan = priced.quoted_plan
                if isinstance(priced.quoted_snapshot, dict):
                    quoted_snapshot = priced.quoted_snapshot
        # #968: the row label is a single-line ellipsis (.ca-lib__name), so a long tag at the END gets
        # cut. Keep the list-price tag one short word and put it BEFORE the (often long) model copy.
        parts = [name]
        if source == SOURCE_ESTIMATE and reason == "list_price":
            parts.append(LIST_PRICE_NOTE[lang])
        if not source_rows:
            label = model_label(show) if show else AUTO_LABEL[lang]
            choice = routed_choice or _quote_choice(step, router)
            routed_id = str((choice or {}).get("edit_model") or (choice or {}).get("model") or "")
            if choice and (not show or routed_id == str(show)):
                from ..api.auto_models import quote_model_copy
                label = quote_model_copy(choice, show or "", lang) or label
            if label:
                parts.append(label)
        text = " · ".join(parts)
        if step["tool"] == "generate_image" and _gif().requests_gif(step["arguments"]):
            text = f"{text} · {_gif().gif_quote_label(step['arguments'].get('frame_count'), step['arguments'].get('frame_duration_ms'))}"
        if step["tool"] == "generate_image" and _svg().requests_svg(step["arguments"]):
            text = f"{text} · SVG · n=1"
        amount_n = 0.0 if unpriced else float(amount or 0)
        lines.append(Line(
            text=text, price="", amount=amount_n, approx=approx or unpriced,
            unpriced=unpriced, key=key, units=units, source=source, reason=reason, credits=0, raw_key=raw_key,
            routed_model=priced.routed_model, source_step=step.get("source_step"),
        ))
    if source_rows and any(line.source != SOURCE_QUOTE or line.units == 0 or not line.routed_model for line in lines):
        raise ValueError("A quote with source_step requires a price for every row.")
    total = round(sum(ln.amount for ln in lines), 4)
    # #904: only a billable line with an unknown price (#968 source=unpriced) forces the card.
    # A blocked/refused step has units 0 (it makes no paid call), so it must not force one.
    unknown_price = any(ln.unpriced and ln.units > 0 for ln in lines)
    ask = _needs_ask(total, threshold, unknown_price)
    if (force_confirm or source_rows or _forces_quote_card(prepared, active_skill=active_skill)) and any(ln.units > 0 for ln in lines):
        ask = True
    always = force_confirm or bool(source_rows) or _always_confirm(prepared, active_skill=active_skill)
    if len(lines) == 1 and not ask and not lines[0].unpriced:
        # #904: a known 0-credit (or under-line) single call runs as before. A single refusal
        # line keeps the quote object it had before #904 (the line names the reason, #956).
        return None
    # #968: the total is rounded ONCE from the exact USD sum — the credits the account is charged
    # (`ui_credits` ceil). Rows are apportioned from that total (largest remainder), never ceil-per-row
    # and never added up: #959's healthy path is 0.1035 + 0.117x3 = 0.4545 -> 46 credits, while
    # 11 + 12x3 would show 47. Any estimate makes the total 「约」; only all-quote may be exact.
    any_unpriced = any(ln.unpriced for ln in lines)
    all_unpriced = all(ln.unpriced for ln in lines)
    total_credits = 0 if all_unpriced else ui_credits(total)
    for ln, credits in zip(lines, credit_alloc(
            [None if ln.unpriced else ln.amount for ln in lines], total_credits)):
        ln.credits = credits
        ln.price = UNPRICED_LABEL[lang] if ln.unpriced else credits_text(credits, lang, approx=ln.approx)
    any_estimate = any(ln.source == SOURCE_ESTIMATE for ln in lines)
    if any_unpriced:
        total_text = (UNPRICED_LABEL if all_unpriced else PARTIAL_UNPRICED)[lang]
    else:
        total_text = credits_text(total_credits, lang, approx=any_estimate)
    if any_unpriced:
        template = (_PROMPT_UNPRICED_ONE if len(lines) == 1 else
                    (_PROMPT_UNPRICED if all_unpriced else _PROMPT_PARTIAL_UNPRICED))
        prompt = template[lang].format(n=len(lines))
    else:
        prompt = (_PROMPT_ONE if len(lines) == 1 else _PROMPT)[lang].format(
            n=len(lines), total=total_credits, threshold=ui_credits(threshold))
        # Under the line, an always_confirm skill does not claim the limit was reached.
        if always and total < float(threshold) and lines and not any_estimate:
            prompt = _PROMPT_ALWAYS[lang].format(total=total_credits)
    if any(ln.reason == "list_price" for ln in lines):
        question = "确定开始吗？" if lang == "zh" else "Start?"
        gap = "" if lang == "zh" else " "  # en: "…lower. Start?", never "…lower.Start?"
        prompt = prompt.replace(question, f"{LIST_PRICE_EXPLAIN[lang]}{gap}{question}")
    if quoted_plan is not None:
        from ..api.multi_angle import remember_quoted_plan
        remember_quoted_plan(quoted_plan, setup_snapshot=quoted_snapshot)
    return Quote(
        lines=lines, total=total, n=len(lines), ask=ask, lang=lang,
        prompt=prompt,
        total_label=TOTAL_LABEL[lang], total_text=total_text,
        keys=[ln.key for ln in lines], cancel_text=CANCEL_TEXT[lang],
        units=sum(ln.units for ln in lines), total_credits=total_credits,
        composition_plan=quoted_plan,
        currency=priced_currency or "USD",
        quote_id=(priced_keys[0] if priced_keys and all(key == priced_keys[0] for key in priced_keys)
                  else "|".join(priced_keys) if priced_keys else ""),
        confirm_ttl_s=_confirm_ttl(prepared, active_skill=active_skill),
    )
