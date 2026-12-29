import asyncio
import logging
import re
import time
import uuid
from typing import Optional

from ..bot import bot_asks as _kit
from ..bot.run_budget import LOCAL_OWNER_ID, LOCAL_PROJECT_ID, LOCAL_WORKSPACE_ID
from .ask_store import get_store, stamp_ownership

# Kit base layer (bot/bot_asks.py) owns the shared constants and the single
# PENDING store; this module extends it (persistence, multi-question specs).
ASK_TIMEOUT_S = _kit.ASK_TIMEOUT_S
DELIVERY_NOTE = _kit.DELIVERY_NOTE
RUN_APPROVAL_WAIT_S = _kit.RUN_APPROVAL_WAIT_S
RUN_APPROVAL_KIND = _kit.RUN_APPROVAL_KIND
QUESTION_KIND = "question"

_MAX_OPTIONS = 12
# After ask_user resolves: default is continue the original task immediately
# (generate when appropriate). Do NOT emit a separate pre-generate
# confirmation sentence. Restate the choice in the post-image completion
# intro. Wait/no-generate prose only if the user explicitly asked to wait.
# Do not say "continue with sensible defaults".
_SKIP_NOTE = (
    "user skipped this question; do NOT write a separate pre-generate "
    "confirmation (no Got it / 知道了 skip line before images). Immediately "
    "continue the user's original task. "
    f"{DELIVERY_NOTE}"
    "A paid generate_image still requires the existing "
    "quote/approval card to be confirmed first; do not skip that cost "
    "confirmation. Only if their own instructions asked you to wait or "
    "not generate yet, use the pinned wait sentences and do not generate "
    "this turn — do not re-ask immediately"
)
_ANSWER_NOTE = (
    "user answered; do NOT write a separate pre-generate confirmation "
    "(no Got it / 知道了 restating the choice before images). Immediately "
    "continue the user's original task. "
    f"{DELIVERY_NOTE}"
    "A paid generate_image "
    "still requires the existing quote/approval card to be confirmed "
    "first; do not skip that cost confirmation. After images are delivered, "
    "restate their selection in the completion intro and invite "
    "adjustments. Only if their own instructions asked you to wait or not "
    "generate yet, use the pinned wait sentences and do not generate this "
    "turn"
)

# #1067: skills with staged zero-cost confirmations (OUTPUTS row ``staged_ask``, e.g.
# mobile-app-visual-design: Turn 1 spec card -> Turn 2 IA + 5-state card -> quote_plan).
# The generic notes above say "Immediately continue ... generation is expected", which made the
# model skip the Turn 2 card and call quote_plan in the same turn. These notes keep the skill's
# numbered steps in charge: the next zero-cost ask_user comes first, quote_plan only after it.
_STAGED_TAIL = (
    "This skill confirms in zero-cost stages: follow the active skill's numbered steps in order. "
    "If the next skill step is another zero-cost confirmation (for example the content skeleton / "
    "information architecture + 5-state confirmation), write that summary briefly and call ask_user "
    "for it now (nothing preselected, allow_other true, no （推荐）/(Recommended) markers); do NOT call "
    "quote_plan, generate_image or any other paid tool in this turn until the user has answered that "
    "card. Only after the skill's last zero-cost confirmation is answered, continue to its quote_plan "
    "step if required. A paid generate_image still requires the quote/approval card to be confirmed first. Do not "
    "write a separate Got it / 知道了 line restating the choice. After images are delivered, restate "
    "their selection in the completion intro and invite adjustments. Only if their own instructions "
    "asked you to wait or not generate yet, use the pinned wait sentences and do not generate this turn"
)
_STAGED_ANSWER_NOTE = "user answered. " + _STAGED_TAIL
_STAGED_SKIP_NOTE = ("user skipped this question; keep the skill's defaults for it and do not re-ask "
                     "the same question. " + _STAGED_TAIL)


log = logging.getLogger("comfyart.bot_asks")


class PendingAsk(_kit.PendingAsk):
    # Does not call the kit __init__: ours adds ownership and a lazy future.
    def __init__(
        self,
        chat_id: str,
        message_id: str,
        spec: dict,
        *,
        ask_id: Optional[str] = None,
        abandoned: bool = False,
        owner_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        project_id: Optional[str] = None,
        created_at: Optional[float] = None,
    ) -> None:
        self.id = ask_id or uuid.uuid4().hex
        self.chat_id = chat_id
        self.message_id = message_id
        self.spec = spec
        self.abandoned = abandoned
        self.owner_id = owner_id or LOCAL_OWNER_ID
        self.workspace_id = workspace_id or LOCAL_WORKSPACE_ID
        self.project_id = project_id or LOCAL_PROJECT_ID
        self.created_at = created_at if created_at is not None else time.time()
        self._future: Optional[asyncio.Future] = None

    @property
    def future(self) -> asyncio.Future:
        # Lazy: reload-at-import must not require a running event loop.
        if self._future is None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = asyncio.get_event_loop()
            self._future = loop.create_future()
        return self._future

    def future_done(self) -> bool:
        return self._future is not None and self._future.done()

    def to_record(self) -> dict:
        return stamp_ownership({
            "id": self.id,
            "chat_id": self.chat_id,
            "message_id": self.message_id,
            "spec": self.spec,
            "owner_id": self.owner_id,
            "workspace_id": self.workspace_id,
            "project_id": self.project_id,
            "created_at": self.created_at,
        })

    @classmethod
    def from_record(cls, rec: dict, *, abandoned: bool = True) -> "PendingAsk":
        stamped = stamp_ownership(rec)
        return cls(
            chat_id=str(stamped["chat_id"]),
            message_id=str(stamped.get("message_id") or ""),
            spec=dict(stamped.get("spec") or {}),
            ask_id=str(stamped["id"]),
            abandoned=abandoned,
            owner_id=stamped.get("owner_id"),
            workspace_id=stamped.get("workspace_id"),
            project_id=stamped.get("project_id"),
            created_at=stamped.get("created_at"),
        )


PENDING: dict[str, PendingAsk] = _kit.PENDING


def card_lang() -> str:
    """Ask-card language: same rule as the other cards (`ask_card_lang`).

    Typed user text follows the user's language; an empty prompt follows the UI language;
    unknown UI language defaults to zh.
    """
    from ..bot.local_llm import ask_card_lang
    from . import paid_guard
    chat = paid_guard.resolve_guard_chat_id()
    guard = paid_guard.TURNS.get(chat)
    ui = guard.lang if guard and guard.lang in ("zh", "en") else ""
    goal = (guard.goal_text if guard else "") or ""
    return ask_card_lang(goal, ui)

ANSWERED_RUN_APPROVALS: dict[tuple[str, str], dict] = _kit.ANSWERED_RUN_APPROVALS


def _store_put(ask: PendingAsk) -> None:
    try:
        get_store().put(ask.to_record())
    except OSError as e:
        log.warning("ask store put failed for %s: %s", ask.id, e)


def _store_delete(ask_id: str) -> None:
    try:
        get_store().delete(ask_id)
    except OSError as e:
        log.warning("ask store delete failed for %s: %s", ask_id, e)


def _thumbnail_placements(urls: list, shapes: object, observed: dict[str, str]) -> dict[str, str]:
    """Later canvas evidence can disprove a single placement or resolve an unordered batch."""
    if (not urls or not isinstance(shapes, list) or len(shapes) != len(urls)
            or not all(isinstance(url, str) and url for url in urls)
            or not all(valid_option_shape(sid) for sid in shapes)):
        return {}
    if len(urls) == 1 and shapes[0] not in observed:
        return {urls[0]: shapes[0]}
    by_url = {observed[sid]: sid for sid in shapes if sid in observed}
    if len(by_url) != len(urls) or by_url.keys() != set(urls):
        return {}
    return by_url


class ThumbnailEvidence:
    """Walk from newest to oldest. Never infer a new binding from a later observation."""

    def __init__(self):
        self.observed: dict[str, str] = {}
        self.deleted: set[str] = set()

    def matches(self, sid: str, url: object) -> bool:
        return sid not in self.deleted and (sid not in self.observed or bool(url) and self.observed[sid] == url)

    def read(self, block: dict, *, include_jobs: bool = False) -> dict | None:
        from ..bot.local_llm import _json_obj, _tool_base

        if not isinstance(block, dict) or block.get("type") != "tool_result":
            return None
        name = _tool_base(str(block.get("name") or ""))
        # A legacy delete receipt can carry an empty status alongside explicit
        # deleted IDs. Never use an empty status to establish a new binding.
        status = block.get("status")
        if status not in (None, "success", "done", "ok") and not (name == "delete_shapes" and status == ""):
            return None
        if name not in ("wait_generation", "delete_shapes", "get_canvas"):
            return None
        if name == "wait_generation" and not include_jobs:
            return None
        data = _json_obj(str(block.get("text") or "")) or {}
        if data.get("error") or data.get("cancelled") or data.get("success") is False:
            return None
        if (name == "get_canvas" and data.get("status") in (None, "ok", "done", "success")
                and isinstance(data.get("shapes"), list)):
            for layer in data["shapes"]:
                if not isinstance(layer, dict) or not valid_option_shape(layer.get("id")):
                    continue
                sid = layer["id"]
                url = layer.get("url") if layer.get("type") == "image" else None
                # Conflicting observations are not proof of identity.
                if not isinstance(url, str) or self.observed.setdefault(sid, url) != url:
                    self.observed[sid] = ""
            return None
        if (name == "delete_shapes" and data.get("status") in (None, "", "ok", "done", "success")
                and isinstance(data.get("deleted"), list)):
            self.deleted.update(s for s in data["deleted"] if isinstance(s, str))
        return data if name == "wait_generation" else None


def pin_option_shapes(spec: dict, blocks: list[dict], *, prior: dict[str, str] | None = None) -> None:
    """Bind ordinary thumbnails to unambiguous placements before persisting the card."""
    questions = [q for q in spec.get("questions", []) if not q.get("collect_option_reasons")]
    wanted = {o["image_url"] for q in questions for o in q["options"] if o.get("image_url")}
    if not wanted:
        return

    candidates: dict[str, set[str]] = {}
    evidence = ThumbnailEvidence()
    sources: dict[str, set[str]] = {}
    # Only observations made after delivery can resolve its shape ids.
    for block in reversed(blocks):
        data = evidence.read(block, include_jobs=True)
        if not data or not isinstance(data.get("results"), list):
            continue
        for row in data["results"]:
            if (not isinstance(row, dict) or row.get("status") != "done"
                    or row.get("placed") is False or row.get("generation_succeeded") is False
                    or row.get("error") or row.get("cancelled")):
                continue
            urls, shapes = row.get("urls"), row.get("shapes")
            if not isinstance(urls, list):
                continue
            # The editor finds shapes by source. Batch arrays have no positional contract.
            count = row.get("delivered")
            if count is not None and (type(count) is not int or count != len(urls)):
                continue
            placements = _thumbnail_placements(urls, shapes, evidence.observed)
            for url in urls:
                if isinstance(url, str):
                    shape = placements.get(url)
                    if isinstance(shape, str):
                        sources.setdefault(shape, set()).add(url)
                    if url in wanted:
                        candidates.setdefault(url, set()).add(shape if isinstance(shape, str) else "")

    # A later card can offer a previously unchosen image. A past pin alone
    # cannot establish that its layer is still the one on the canvas.
    if prior:
        missing = wanted.difference(candidates)
        for sid, url in evidence.observed.items():
            if url in missing and url in prior:
                candidates.setdefault(url, set()).add(sid if prior[url] == sid else "")
                sources.setdefault(sid, set()).add(url)

    for question in questions:
        urls = [o.get("image_url") for o in question["options"]]
        for option, url in zip(question["options"], urls):
            shapes = candidates.get(url, set())
            if len(shapes) == 1 and urls.count(url) == 1:
                shape = next(iter(shapes))
                if shape not in evidence.deleted and sources.get(shape) == {url} and valid_option_shape(shape):
                    option["shape_id"] = shape


def valid_option_shape(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"shape:(?!job_)[\w-]+", value))


def option_shapes(options: list[dict]) -> dict[str, str]:
    return {o["id"]: o["shape_id"] for o in options if isinstance(o, dict)
            and isinstance(o.get("id"), str) and valid_option_shape(o.get("shape_id"))}


def selected_option_images(spec: dict, outcome: dict) -> list[dict]:
    """Only the selected options, scoped to their question. No thumbnail URLs."""
    if outcome.get("status") != "answered" or outcome.get("skipped"):
        return []
    questions, answers = spec.get("questions") or [], outcome.get("answers")
    images = []
    for q in questions:
        row = answers.get(q["id"]) if isinstance(answers, dict) else None
        if answers is None and len(questions) == 1:
            row = outcome
        if not isinstance(row, dict) or not isinstance(row.get("selected"), list):
            continue
        shapes = option_shapes(q["options"])
        for key in row["selected"]:
            if isinstance(key, str) and key in shapes:
                images.append({"question_id": q["id"], "option_id": key, "shape_id": shapes[key]})
    return images


def _parse_option(raw: dict, i: int, seen_ids: set[str]) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(f"options[{i}] must be an object")
    oid = str(raw.get("id") or "").strip()
    label = str(raw.get("label") or "").strip()
    if not oid or not label:
        raise ValueError(f"options[{i}] needs id and label")
    if oid in seen_ids:
        raise ValueError(f"duplicate option id {oid!r}")
    seen_ids.add(oid)
    option = {"id": oid, "label": label}
    if raw.get("description"):
        option["description"] = str(raw["description"])
    image_url = str(raw.get("image_url") or "").strip()
    if image_url:
        option["image_url"] = image_url
    if raw.get("recommended"):
        option["recommended"] = True
    return option


_FREE_TEXT_INVITE = re.compile(
    r"输入框|自己写|自定义输入|自行填写|手动输入|自由输入|填写文案"
    r"|type your own|enter your own|custom input|write your own",
    re.I,
)


def _invites_free_text(prompt: str, options: list[dict]) -> bool:
    if _FREE_TEXT_INVITE.search(prompt or ""):
        return True
    return any(
        _FREE_TEXT_INVITE.search(f"{o.get('label', '')} {o.get('description', '')}")
        for o in options
    )


def _parse_question(raw: dict, index: int) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(f"questions[{index}] must be an object")
    qid = str(raw.get("id") or "").strip()
    prompt = str(raw.get("prompt") or "").strip()
    if not qid or not prompt:
        raise ValueError(f"questions[{index}] needs id and prompt")
    raw_options = raw.get("options") or []
    if not isinstance(raw_options, list):
        raise ValueError(f"questions[{index}].options must be a list")
    allow_other = bool(raw.get("allow_other"))
    # Text-only: no options + allow_other. Choice: 2..12 options.
    if not raw_options:
        if wants_multi(raw.get("multi_select"), prompt):
            raise ValueError(
                f"questions[{index}] is multi-select and requires 2..{_MAX_OPTIONS} selectable options. "
                f"Add questions[{index}].options even with allow_other=true. Keep the other questions and their options"
            )
        if not allow_other:
            raise ValueError(
                f"questions[{index}] needs options (2..{_MAX_OPTIONS}) "
                "or allow_other for free text"
            )
        options: list[dict] = []
        seen: set[str] = set()
    else:
        if not (2 <= len(raw_options) <= _MAX_OPTIONS):
            raise ValueError(
                f"questions[{index}].options must be a list of "
                f"2..{_MAX_OPTIONS} items"
            )
        seen = set()
        options = [_parse_option(o, i, seen) for i, o in enumerate(raw_options)]
        if not allow_other and _invites_free_text(prompt, options):
            allow_other = True
    min_selections = int(raw.get("min_selections") or (0 if not options else 1))
    max_selections = int(raw.get("max_selections") or (0 if not options else 1))
    if options and max_selections <= 1 and wants_multi(raw.get("multi_select"), prompt):
        max_selections = len(options)
    if options:
        if not (0 <= min_selections <= max_selections <= len(options)):
            raise ValueError(f"questions[{index}] min/max_selections out of range")
    else:
        min_selections = 0
        max_selections = 0
    defaults: list[str] = []
    raw_defaults = raw.get("defaults")
    if raw_defaults is not None:
        if not isinstance(raw_defaults, list):
            raise ValueError(f"questions[{index}].defaults must be a list")
        defaults = [str(d) for d in raw_defaults]
        unknown = [d for d in defaults if d not in seen]
        if unknown:
            raise ValueError(f"questions[{index}] unknown default ids: {unknown}")
        if len(defaults) > max_selections:
            raise ValueError(f"questions[{index}] defaults exceed max_selections")
    elif any(o.get("recommended") for o in options) and raw.get("preselect") is not False:
        defaults = [o["id"] for o in options if o.get("recommended")][:max_selections]
    page = int(raw["page"]) if raw.get("page") is not None else 1
    if page < 1:
        raise ValueError(f"questions[{index}].page must be >= 1")
    q: dict = {
        "id": qid,
        "prompt": prompt,
        "options": options,
        "min_selections": min_selections,
        "max_selections": max_selections,
        "allow_other": allow_other,
        "page": page,
    }
    if defaults:
        q["defaults"] = defaults
    if raw.get("placeholder"):
        q["placeholder"] = str(raw["placeholder"])
    if raw.get("collect_option_reasons") is True:
        if not options:
            raise ValueError(f"questions[{index}] needs choices to collect option reasons")
        q["collect_option_reasons"] = True
    if raw.get("reviewed_artboards") is True:
        if len(options) < 2 or max_selections != 1:
            raise ValueError("an artboard review needs at least two exports and one selectable option")
        q["reviewed_artboards"] = True
        q["allow_other"] = False
        q.pop("placeholder", None)
        q["collect_option_reasons"] = True
        q["preselect"] = False
        q.pop("defaults", None)
    if raw.get("preselect") is False:
        # The recommended badge stays; nothing is selected until the user picks.
        q["preselect"] = False
    return q



# #911 studio-model direction card: enforce only the card SKELETON in code.
# Options stay whatever the model generated from the garment; do not write
# option labels or append （推荐） here (that stays in the skill template).
# Matched by the locked title or id so a legacy prompt+options call (which
# would otherwise get id "_") is rewritten the same way.
STUDIO_DIRECTION_PROMPT = "选一个棚拍方向继续生成："
STUDIO_DIRECTION_ID = "studio_direction"
STUDIO_DIRECTION_PLACEHOLDER = "以上都不符合，我自己描述方向…"


def _is_studio_direction_question(raw: dict) -> bool:
    if not isinstance(raw, dict):
        return False
    qid = str(raw.get("id") or "").strip()
    prompt = str(raw.get("prompt") or "").strip()
    return qid == STUDIO_DIRECTION_ID or prompt == STUDIO_DIRECTION_PROMPT


def _skeleton_studio_direction_question(raw: dict) -> dict:
    """Force id, title, free-text row. Leave options / recommended / defaults alone."""
    q = dict(raw)
    q["id"] = STUDIO_DIRECTION_ID
    q["prompt"] = STUDIO_DIRECTION_PROMPT
    q["allow_other"] = True
    q["placeholder"] = STUDIO_DIRECTION_PLACEHOLDER
    q["page"] = 1
    return q


def normalize_studio_direction_card(args: dict) -> dict:
    """Force direction-card skeleton: id, title, other-row placeholder, Skip/Submit footer."""
    args = dict(args or {})
    questions = args.get("questions")
    touched = False
    if isinstance(questions, list) and questions:
        new_questions = []
        for q in questions:
            if _is_studio_direction_question(q) if isinstance(q, dict) else False:
                new_questions.append(_skeleton_studio_direction_question(q))
                touched = True
            else:
                new_questions.append(q)
        if touched:
            args["questions"] = new_questions
            args["allow_skip"] = True
            args["page_count"] = 1
            args["allow_other"] = True
            first = new_questions[0]
            if isinstance(first, dict) and first.get("id") == STUDIO_DIRECTION_ID:
                args["prompt"] = STUDIO_DIRECTION_PROMPT
                if "options" in first:
                    args["options"] = first.get("options")
        return args
    if (
        str(args.get("prompt") or "").strip() == STUDIO_DIRECTION_PROMPT
        or str(args.get("id") or "").strip() == STUDIO_DIRECTION_ID
    ):
        question = _skeleton_studio_direction_question({
            "id": STUDIO_DIRECTION_ID,
            "prompt": args.get("prompt") or STUDIO_DIRECTION_PROMPT,
            "options": args.get("options") or [],
            "allow_other": True,
            "placeholder": STUDIO_DIRECTION_PLACEHOLDER,
            "page": args.get("page") or 1,
            **({"min_selections": args["min_selections"]} if "min_selections" in args else {}),
            **({"max_selections": args["max_selections"]} if "max_selections" in args else {}),
        })
        args["questions"] = [question]
        args["prompt"] = STUDIO_DIRECTION_PROMPT
        args["options"] = question.get("options")
        args["allow_other"] = True
        args["page_count"] = 1
        args["allow_skip"] = True
    return args



# #911 clothing-swap: enforce only the card SKELETON in code.
# Question title and option labels stay live (from the person outfit / garment);
# do not copy a fixture-specific wording such as 宝蓝T恤. Matched by the locked
# id or a how-to-replace-upper-body prompt so a legacy prompt+options call is
# rewritten the same way.
CLOTHING_SWAP_QUESTION_ID = "upper_body_swap"
CLOTHING_SWAP_PROMPT_FALLBACK = "这件衣服要怎么替换模特的上身？"
CLOTHING_SWAP_PROMPT_FALLBACK_EN = "How should I replace the upper-body garment?"
_CLOTHING_SWAP_DROP_IDS = frozenset({
    "gender", "ethnicity", "angle", "angles", "shot", "shot_size", "shot-size",
})


def _is_clothing_swap_question(raw: dict) -> bool:
    if not isinstance(raw, dict):
        return False
    qid = str(raw.get("id") or "").strip()
    prompt = str(raw.get("prompt") or "").strip()
    if qid == CLOTHING_SWAP_QUESTION_ID:
        return True
    # Structural how-to-replace-the-top question (live title may name the garment).
    # Do not match studio-model "由哪种性别的模特上身？" (has 上身, no 怎么替换).
    if "怎么替换" in prompt and ("上身" in prompt or "上衣" in prompt):
        return True
    low = prompt.lower()
    if "how" in low and "replace" in low and any(
        w in low for w in ("upper", "upper-body", "upper body", "top", "t-shirt", "tee")
    ):
        return True
    return False


def _is_clothing_swap_forbidden_extra(raw: object) -> bool:
    """Gender / ethnicity / angle questions must not ride along with the swap card."""
    if not isinstance(raw, dict):
        return False
    qid = str(raw.get("id") or "").strip().casefold()
    if qid in _CLOTHING_SWAP_DROP_IDS:
        return True
    prompt = str(raw.get("prompt") or "")
    low = prompt.lower()
    if any(n in prompt for n in ("性别", "族裔", "角度")):
        return True
    if any(n in low for n in ("gender", "ethnicity", "ethnic", "angle", "shot size", "shot-size")):
        return True
    return False


def _clothing_swap_card_lang(q: dict) -> str:
    """Language of a live clothing-swap question: CJK in title/options -> zh, else en."""
    parts = [str(q.get("prompt") or "")]
    for o in q.get("options") or []:
        if isinstance(o, dict):
            parts.append(str(o.get("label") or ""))
            parts.append(str(o.get("description") or ""))
        else:
            parts.append(str(o))
    blob = "".join(parts)
    if any("\u3400" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" for ch in blob):
        return "zh"
    return "en"


def _skeleton_clothing_swap_question(raw: dict) -> dict:
    """Force id, allow_other, nothing preselected. Leave live prompt + option labels.

    Do not set placeholder: the UI shared i18n other-row is used instead.
    """
    q = dict(raw)
    q["id"] = CLOTHING_SWAP_QUESTION_ID
    if not str(q.get("prompt") or "").strip():
        # Peek at option labels so an English card does not get a Chinese title.
        peek = {"prompt": "", "options": q.get("options") or []}
        q["prompt"] = (CLOTHING_SWAP_PROMPT_FALLBACK
                       if _clothing_swap_card_lang(peek) == "zh"
                       else CLOTHING_SWAP_PROMPT_FALLBACK_EN)
    q["allow_other"] = True
    # Do not force a skill-specific placeholder. ChatMessage.tsx falls back to
    # the shared UI i18n other-row: t('chatMessage.other').
    q.pop("placeholder", None)
    q["page"] = 1
    q.pop("defaults", None)
    opts = q.get("options")
    if isinstance(opts, list):
        cleaned = []
        for o in opts:
            if isinstance(o, dict):
                item = dict(o)
                item.pop("recommended", None)
                cleaned.append(item)
            else:
                cleaned.append(o)
        q["options"] = cleaned
    return q


def normalize_clothing_swap_card(args: dict) -> dict:
    """Force a single how-to-swap-the-top card: id, other-row, no preselect, no extras."""
    args = dict(args or {})
    questions = args.get("questions")
    if isinstance(questions, list) and questions:
        if not any(_is_clothing_swap_question(q) for q in questions if isinstance(q, dict)):
            return args
        kept = []
        for q in questions:
            if not isinstance(q, dict):
                continue
            if _is_clothing_swap_forbidden_extra(q):
                continue
            if _is_clothing_swap_question(q):
                kept.append(_skeleton_clothing_swap_question(q))
            # Drop anything else on this card so it stays ONE question.
        if not kept:
            return args
        first = kept[0]
        args["questions"] = [first]
        args["allow_skip"] = True
        args["page_count"] = 1
        args["allow_other"] = True
        args["prompt"] = first.get("prompt")
        if "options" in first:
            args["options"] = first.get("options")
        args.pop("defaults", None)
        return args
    if _is_clothing_swap_question(args) or str(args.get("id") or "").strip() == CLOTHING_SWAP_QUESTION_ID:
        question = _skeleton_clothing_swap_question({
            "id": args.get("id") or CLOTHING_SWAP_QUESTION_ID,
            "prompt": args.get("prompt") or "",
            "options": args.get("options") or [],
            "allow_other": True,
            "page": args.get("page") or 1,
            **({"min_selections": args["min_selections"]} if "min_selections" in args else {}),
            **({"max_selections": args["max_selections"]} if "max_selections" in args else {}),
        })
        args["questions"] = [question]
        args["prompt"] = question.get("prompt")
        args["options"] = question.get("options")
        args["allow_other"] = True
        args["page_count"] = 1
        args["allow_skip"] = True
        args.pop("defaults", None)
    return args


# youtube-channel-banner (reference run review-assets d7672d03): two cards.
# Card 1 (pager 1 of 3, one question per page): delivery, banner text, brand assets.
# Card 2 (pager 1 of 2, one question per page): direction, how the final text is set.
# #934: descriptions render under labels; direction options share the board image_url.
# Code enforces the card SKELETON: ids, titles, fixed option labels, free-text rows
# and their placeholders, nothing preselected. Live options (the banner-text tiers
# from the user's words, the three directions from the board) stay as generated.
YT_SKILL = "youtube-channel-banner"
# Card 1 fixed text per ask-card language (#962). zh is verbatim from the reference card
# (review-assets d7672d03); en is the same card translated for the en UI. Both sides use
# the same question ids and the
# same A/B/C option ids with the same meaning, so an en pick maps to the same step as zh.
# `yt_banner_text` options stay live: the three tiers are built from the user's own words.
YT_CARD_1_BY_LANG: dict[str, list[dict]] = {
    "zh": [
        {
            "id": "yt_delivery",
            "prompt": "这次横幅想怎么交付？（影响后续步骤与文字精度）",
            "options": [
                {"id": "A", "label": "先出三方向选择板，再做终稿",
                 "description": "推荐：一张板上放 3 个结构不同的方向，你选定后我做 2560×1440 终稿"},
                {"id": "B", "label": "直接出一张终稿，文字用精确排版渲染",
                 "description": "跳过选择板，文字层按像素安全区精确合成，较慢但不易出错字"},
                {"id": "C", "label": "直接出一张终稿，文字由图像模型生成",
                 "description": "最快，但英文/中文字形有出错风险，可能需要返修"},
            ],
            "placeholder": "其它想法（比如一次出多个方向终稿）...",
        },
        {
            "id": "yt_banner_text",
            "prompt": "横幅上实际要出现哪些文字？",
            "options": None,  # live: three tiers from the user's words, full text down to channel name only
            "placeholder": "自己指定文案（含大小写、符号、换行）...",
        },
        {
            "id": "yt_brand_assets",
            "prompt": "有需要放进去的品牌资产吗？（Logo／头像／真人）",
            "options": [
                {"id": "A", "label": "没有，纯图形＋文字构成识别",
                 "description": "我用频道主题自绘图形化视觉元素"},
                {"id": "B", "label": "有 Logo／头像，我上传给你",
                 "description": "请发图，我会锁定外观不做改动"},
                {"id": "C", "label": "需要预留真人出镜位置",
                 "description": "目前无照片时按占位处理，不凭空捏造面容身份"},
            ],
            "placeholder": "其它（比如指定参考图／配色）...",
        },
    ],
    "en": [
        {
            "id": "yt_delivery",
            "prompt": "How should this banner be delivered? (It changes the next steps and how precise the text can be)",
            "options": [
                {"id": "A", "label": "Three-direction board first, then the final",
                 "description": "Recommended: put 3 structurally different directions on one board; after you pick, I'll make the 2560×1440 final"},
                {"id": "B", "label": "One final now, with text set by the exact-layout renderer",
                 "description": "Skip the board; type is composited exactly in the pixel-safe area — slower, but less likely to garble characters"},
                {"id": "C", "label": "One final now, with text drawn by the image model",
                 "description": "Fastest, but English/Chinese letterforms may come out wrong and may need a fix"},
            ],
            "placeholder": "Other ideas (e.g. several direction finals at once)...",
        },
        {
            "id": "yt_banner_text",
            "prompt": "What text should actually appear on the banner?",
            "options": None,  # live: three tiers from the user's words
            "placeholder": "Your own copy (including case, symbols and line breaks)...",
        },
        {
            "id": "yt_brand_assets",
            "prompt": "Any brand assets to include? (Logo / avatar / real person)",
            "options": [
                {"id": "A", "label": "None, graphics + type only",
                 "description": "I'll draw graphic visual elements from the channel's theme"},
                {"id": "B", "label": "I have a logo / avatar to upload",
                 "description": "Please send the image; I'll lock the look and won't change it"},
                {"id": "C", "label": "Reserve a spot for a real person",
                 "description": "If there's no photo yet, I'll treat it as a placeholder and won't invent a face or identity"},
            ],
            "placeholder": "Other (e.g. a reference image / colors)...",
        },
    ],
}
# Backward-compatible aliases (zh) used by banner_compose for answer lookup.
YT_DELIVERY = next(q for q in YT_CARD_1_BY_LANG["zh"] if q["id"] == "yt_delivery")
YT_BANNER_TEXT = next(q for q in YT_CARD_1_BY_LANG["zh"] if q["id"] == "yt_banner_text")
YT_BRAND_ASSETS = next(q for q in YT_CARD_1_BY_LANG["zh"] if q["id"] == "yt_brand_assets")
# Card 2 fixed text per ask-card language (#966), same single-source rule as card 1: zh is
# verbatim from the reference card (review-assets d7672d03); en is the translation for the en
# UI. Same question ids and same A/B option ids in the same order, so an en pick maps to the
# same step as zh. `yt_direction` options stay live: the three direction labels/descriptions
# are agent-authored from the board (and the user's copy), never translated by the server.
YT_CARD_2_BY_LANG: dict[str, list[dict]] = {
    "zh": [
        {
            "id": "yt_direction",
            "prompt": "选哪个方向做 2560×1440 终稿？",
            "options": None,  # live: directions A/B/C from the board, one-line description each
            "placeholder": "想调整（说哪里改）或让我直接定...",
        },
        {
            "id": "yt_text_mode",
            "prompt": "终稿的文字怎么上？（中文＋三行信息，精度差异较大）",
            "options": [
                {"id": "A", "label": "精确排版（推荐）",
                 "description": "先生成无字底图，再按像素安全区把三行文字确定性合上去，不会错字，但多一步"},
                {"id": "B", "label": "图像模型直出",
                 "description": "一次生成，快；中文有出错字风险，可能需要返修"},
            ],
            "placeholder": "其它要求...",
        },
    ],
    "en": [
        {
            "id": "yt_direction",
            "prompt": "Which direction should become the 2560×1440 final?",
            "options": None,  # live: the agent writes the labels/descriptions in the card language
            "placeholder": "Want changes (say what to adjust), or let me decide...",
        },
        {
            "id": "yt_text_mode",
            "prompt": "How should the final's text be set? (Chinese + three lines of info; accuracy varies a lot)",
            "options": [
                {"id": "A", "label": "Exact layout (Recommended)",
                 "description": "Generate a text-free base first, then composite the three lines deterministically in the pixel-safe area — no typo risk, but one extra step"},
                {"id": "B", "label": "Image model renders the text",
                 "description": "One-shot generation, fast; Chinese characters may come out wrong and may need a fix"},
            ],
            "placeholder": "Any other requirements...",
        },
    ],
}
# Backward-compatible aliases (zh) used by banner_compose for answer lookup.
YT_DIRECTION = next(q for q in YT_CARD_2_BY_LANG["zh"] if q["id"] == "yt_direction")
YT_TEXT_MODE = next(q for q in YT_CARD_2_BY_LANG["zh"] if q["id"] == "yt_text_mode")
# Every locked card-1 / card-2 question in every language, for matching answered/legacy blocks.
YT_CARD_1 = tuple(q for card in YT_CARD_1_BY_LANG.values() for q in card)
YT_CARD_2 = tuple(q for card in YT_CARD_2_BY_LANG.values() for q in card)
YT_TEXT_MODES = tuple(q for q in YT_CARD_2 if q["id"] == "yt_text_mode")
# The recommended marker is fixed copy too: zh（推荐） / en (Recommended). Strip both when a
# live direction carries one, then re-add only the card language's marker to one description.
YT_RECOMMENDED_BY_LANG = {"zh": "（推荐）", "en": "(Recommended)"}
YT_RECOMMENDED = YT_RECOMMENDED_BY_LANG["zh"]
_YT_RECOMMENDED_MARKS = ("（推荐）", "(推荐)", "(Recommended)", "(recommended)")
_YT_LIVE_MAX = 3


def yt_card_lang(lang: str | None = None) -> str:
    """Ask-card language for both youtube cards: explicit, else `card_lang()` (#962/#966)."""
    if lang in YT_CARD_1_BY_LANG:
        return lang
    got = card_lang()
    return got if got in YT_CARD_1_BY_LANG else "zh"


# #962 kept the card-1-only name; same single helper, no second language rule.
yt_card1_lang = yt_card_lang


def _yt_prompt_head(prompt: object) -> str:
    """Fixed title without the parenthetical qualifier and trailing punctuation."""
    text = str(prompt or "").strip()
    for mark in ("（", " ("):
        text = text.split(mark)[0]
    return text.rstrip("？? ").strip()


def _yt_match(raw: object, locked: dict) -> bool:
    if not isinstance(raw, dict):
        return False
    qid = str(raw.get("id") or "").strip()
    prompt = str(raw.get("prompt") or "").strip()
    base = _yt_prompt_head(locked["prompt"])
    return qid == locked["id"] or (bool(prompt) and bool(base) and prompt.startswith(base))


def _yt_strip_recommended(text: str) -> str:
    out = str(text or "")
    for mark in _YT_RECOMMENDED_MARKS:
        out = out.replace(mark, "")
    return out.strip()


def _yt_live_options(raw_opts: object, *, one_recommended: bool, lang: str) -> list:
    opts = []
    for o in raw_opts if isinstance(raw_opts, list) else []:
        if not isinstance(o, dict):
            continue
        item = {k: v for k, v in o.items() if k != "recommended"}
        opts.append(item)
    opts = opts[:_YT_LIVE_MAX]
    if one_recommended:
        # Reference card: （推荐） goes at the start of one direction's description, never in
        # the label. The marker is fixed copy, so it follows the card language; the rest of the
        # live label/description is kept verbatim.
        mark = YT_RECOMMENDED_BY_LANG["zh" if lang == "zh" else "en"]
        seen = False
        for item in opts:
            label = str(item.get("label") or "")
            desc = str(item.get("description") or "")
            marked = any(m in label or m in desc for m in _YT_RECOMMENDED_MARKS)
            item["label"] = _yt_strip_recommended(label)
            desc = _yt_strip_recommended(desc)
            if marked and not seen:
                item["description"] = mark + (" " if lang != "zh" and desc else "") + desc
                seen = True
            elif "description" in item:
                item["description"] = desc
    return opts


# #949: the model often copies a trailing typographic quote + comma off the
# skill JSON (`…”,` / `...",`) into both card-1 and card-2 placeholders.
_PLACEHOLDER_TRAILING_JUNK = re.compile(r"[\u201d\u201c\"\047]+,?\s*$")


def clean_ask_placeholder(text: str) -> str:
    """Strip trailing `”,` / `",` junk from an ask-card placeholder."""
    out = str(text or "").rstrip()
    while True:
        nxt = _PLACEHOLDER_TRAILING_JUNK.sub("", out).rstrip()
        if nxt == out:
            return out
        out = nxt



_VIEW_URL_RE = re.compile(r"/api/view\?\S+")


def _yt_chat_blocks(chat_id: str | None = None) -> list[dict]:
    """Persisted messages, then the live turn (freshest), for board-image lookup."""
    if not chat_id:
        try:
            from .mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID
            for raw in (BOT_CHAT_ID.get(), GUARD_CHAT_ID.get()):
                chat = str(raw or "").strip()
                if chat and not chat.startswith("noturn:"):
                    chat_id = chat
                    break
        except Exception:
            chat_id = None
    if not chat_id:
        return []
    blocks: list[dict] = []
    try:
        from . import chat_store
        for msg in chat_store.list_messages(chat_id) or []:
            for block in msg.get("blocks") or []:
                if isinstance(block, dict):
                    blocks.append(block)
    except Exception:
        pass
    try:
        from .bot_turns import ACTIVE_TURNS
        state = ACTIVE_TURNS.get(chat_id)
        if state is not None:
            for block in getattr(state, "blocks", None) or []:
                if isinstance(block, dict):
                    blocks.append(block)
    except Exception:
        pass
    return blocks


def latest_youtube_board_image_url(chat_id: str | None = None) -> str:
    """The selection-board image just generated in this run (/api/view URL), or "".

    Looks for generate_image with banner_stage=board, then the matching
    wait_generation (or generate_image) tool_result. Never invents or crops
    a new image: the URL is the board already delivered to the canvas.
    """
    found = ""
    pending = False
    for block in _yt_chat_blocks(chat_id):
        kind = str(block.get("type") or "")
        name = str(block.get("name") or "")
        if kind == "tool_use" and "generate_image" in name:
            inp = block.get("input") if isinstance(block.get("input"), dict) else {}
            stage = str(inp.get("banner_stage") or "").strip().lower()
            pending = stage == "board"
        if not pending or kind != "tool_result":
            continue
        text = str(block.get("text") or "")
        urls = _VIEW_URL_RE.findall(text)
        if urls:
            found = urls[-1].rstrip(".,;)]}")
            pending = False
    return found


def _yt_apply_board_thumbnails(questions: list[dict], board_url: str | None = None) -> None:
    """Force every card-2 direction option to share the same board image_url.

    The three directions are distinguished by the description (选择板顶部/中部/底部),
    not by unique crops. If the run has no board URL yet, reuse the first
    image_url the agent already sent (still one shared image, never three).
    """
    direction = next((q for q in questions if q.get("id") == YT_DIRECTION["id"]), None)
    if direction is None:
        return
    options = [o for o in (direction.get("options") or []) if isinstance(o, dict)]
    if not options:
        return
    url = (board_url if board_url is not None else latest_youtube_board_image_url()).strip()
    if not url:
        provided = [str(o.get("image_url") or "").strip() for o in options]
        url = next((u for u in provided if u), "")
    if not url:
        return
    for item in options:
        item["image_url"] = url


def _yt_question(raw: dict, locked: dict, lang: str, page: int = 1) -> dict:
    q = {
        "id": locked["id"],
        "prompt": locked["prompt"],
        "allow_other": True,
        "placeholder": clean_ask_placeholder(locked["placeholder"]),
        "page": page,
    }
    if locked["options"] is not None:
        q["options"] = [dict(o) for o in locked["options"]]
    else:
        q["options"] = _yt_live_options(
            raw.get("options"), one_recommended=locked["id"] == YT_DIRECTION["id"], lang=lang
        )
    for k in ("min_selections", "max_selections"):
        if k in raw:
            q[k] = raw[k]
    return q


def normalize_youtube_banner_card(args: dict, lang: str | None = None) -> dict:
    """Force the youtube-channel-banner card skeletons in the ask-card language (review-assets d7672d03)."""
    lang = yt_card_lang(lang)
    args = dict(args or {})
    questions = args.get("questions")
    if not isinstance(questions, list) or not questions:
        legacy = {"id": args.get("id"), "prompt": args.get("prompt"), "options": args.get("options")}
        if any(_yt_match(legacy, lk) for lk in (*YT_CARD_1, *YT_CARD_2)):
            questions = [legacy]
        else:
            return args
    for card, pages in ((YT_CARD_1_BY_LANG[lang], 3), (YT_CARD_2_BY_LANG[lang], 2)):
        if not any(_yt_match(q, lk) for q in questions for lk in card):
            continue
        kept = []
        # #949 / HOLD #998: always emit every question of this card in this
        # one ask, even when the model only sent Q1. Card 1 is a scrolling
        # card: every question is page 1; page_count 3 is header chrome only
        # (1 of 3). Next submits; chevrons do not page.
        # #934: card 2 is also completed in this ask (yt_text_mode is no
        # longer left missing) but paginated one question per page (1 of 2,
        # Next advances, submit on the last) — still one ask, not two.
        is_card1 = card is YT_CARD_1_BY_LANG[lang]
        for index, lk in enumerate(card, start=1):
            page = 1 if is_card1 else index
            raw = next((q for q in questions if _yt_match(q, lk)), None)
            if raw is not None:
                kept.append(_yt_question(raw, lk, lang, page=page))
            else:
                kept.append(_yt_question({}, lk, lang, page=page))
        if not kept:
            continue
        if card is YT_CARD_2_BY_LANG[lang]:
            _yt_apply_board_thumbnails(kept)
            for q in kept:
                if q["id"] == YT_TEXT_MODE["id"]:
                    for item in q.get("options") or []:
                        item.pop("image_url", None)
        args["questions"] = kept
        args["page_count"] = pages
        args["allow_skip"] = True
        args["allow_other"] = True
        args["prompt"] = kept[0]["prompt"]
        args["options"] = kept[0]["options"]
        args.pop("defaults", None)
        args.pop("id", None)
        return args
    return args


_ASK_USER_RECOVERY = {
    "zh": (
        "ask_user 没有执行：没有渲染卡片，也没有记录任何回答。"
        "必须传非空 questions[] 或 prompt + options（2..12 项）；每题都要有 id 和 prompt，"
        "仅纯文本题可用 options=[] 和 allow_other=true，多选题必须在本题内列出选项，不要传空 prompt。最小示例："
        '{"questions":[{"id":"q1","prompt":"问题？","options":[{"id":"A","label":"A"},{"id":"B","label":"B"}],'
        '"allow_other":true}],"allow_skip":true,"page_count":1}。'
        "如果技能原文要求卡 1／卡 2，请按技能里的 questions[]（id、prompt、options、placeholder）原样传入。"
        "修正参数后立即在同一个回合重新调用 ask_user；不要用文字代替问询，也不要跳过。"
    ),
    "en": (
        "ask_user did not run: no card was shown and no answer was recorded. "
        "Pass a non-empty questions[] or prompt + options (2..12); every question needs id and prompt, "
        "only open text can use options=[] with allow_other=true. Multi-select needs its own options. Never send an empty prompt. Minimal example: "
        '{"questions":[{"id":"q1","prompt":"Your question?","options":[{"id":"A","label":"A"},{"id":"B","label":"B"}],'
        '"allow_other":true}],"allow_skip":true,"page_count":1}. '
        "When a skill asks for card 1 / card 2, pass that skill's questions[] (id, prompt, options, placeholder) verbatim. "
        "Fix the arguments and call ask_user again in the same turn; do not replace the question with prose and do not skip it."
    ),
}
_ASK_USER_RECOVERY_TAGS = ("ask_user 没有执行", "ask_user did not run")


def ask_user_recovery_text() -> str:
    """#960: the actionable suffix for a rejected ask_user spec, in the ask-card language."""
    return _ASK_USER_RECOVERY["zh" if card_lang() == "zh" else "en"]


def validate_spec(args: dict) -> dict:
    """Accept legacy single-question OR questions[] multi form.

    #960: a rejected spec never renders a card and never records an answer; the
    ValueError says what to send instead (and in which language) so the agent can
    fix the call and retry in the same turn.
    """
    try:
        return _validate_spec(args)
    except ValueError as e:
        message = str(e)
        if any(tag in message for tag in _ASK_USER_RECOVERY_TAGS):
            raise
        raise ValueError(f"{message}. {ask_user_recovery_text()}") from None


def _validate_spec(args: dict) -> dict:
    from .multi_angle import normalize_card as normalize_multi_angle_card
    args = normalize_multi_angle_card(args)
    from .portrait_studio import normalize_card as normalize_portrait_studio_card
    args = normalize_portrait_studio_card(args)  # portrait-studio (reference run 7fc60c86)
    from .product_packaging import normalize_card as normalize_product_packaging_card
    args = normalize_product_packaging_card(args)  # product-to-packaging (reference run e304e2fa)
    args = normalize_clothing_swap_card(args)
    args = normalize_studio_direction_card(args)
    args = normalize_youtube_banner_card(args)
    allow_skip = bool(args["allow_skip"]) if "allow_skip" in args else True
    raw_questions = args.get("questions")
    if raw_questions is not None:
        if not isinstance(raw_questions, list) or not raw_questions:
            raise ValueError("questions must be a non-empty list")
        questions = [_parse_question(q, i) for i, q in enumerate(raw_questions)]
        ids = [q["id"] for q in questions]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate question ids")
        page_count = int(args["page_count"]) if args.get("page_count") is not None else max(
            (q["page"] for q in questions), default=1
        )
        if page_count < 1:
            raise ValueError("page_count must be >= 1")
        if any(q["page"] > page_count for q in questions):
            raise ValueError("question page cannot exceed page_count")
        # Top-level prompt mirrors first question for notify / legacy readers.
        spec = {
            "prompt": questions[0]["prompt"],
            "options": questions[0]["options"],
            "min_selections": questions[0]["min_selections"],
            "max_selections": questions[0]["max_selections"],
            "allow_other": questions[0]["allow_other"],
            "allow_skip": allow_skip,
            "kind": QUESTION_KIND,
            "questions": questions,
            "page_count": page_count,
        }
        if questions[0].get("defaults"):
            spec["defaults"] = questions[0]["defaults"]
        return spec

    # Legacy single-question shape.
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("prompt is required (or pass questions[])")
    raw_options = args.get("options")
    if not isinstance(raw_options, list) or not (2 <= len(raw_options) <= _MAX_OPTIONS):
        raise ValueError(f"options must be a list of 2..{_MAX_OPTIONS} items")
    seen_ids: set[str] = set()
    options = [_parse_option(raw, i, seen_ids) for i, raw in enumerate(raw_options)]
    min_selections = int(args.get("min_selections") or 1)
    max_selections = int(args.get("max_selections") or 1)
    if max_selections <= 1 and wants_multi(args.get("multi_select"), prompt):
        max_selections = len(options)
    if not (0 <= min_selections <= max_selections <= len(options)):
        raise ValueError("min/max_selections out of range")
    allow_other = bool(args.get("allow_other"))
    defaults: list[str] = []
    raw_defaults = args.get("defaults")
    if raw_defaults is not None:
        if not isinstance(raw_defaults, list):
            raise ValueError("defaults must be a list of option ids")
        defaults = [str(d) for d in raw_defaults]
        unknown = [d for d in defaults if d not in seen_ids]
        if unknown:
            raise ValueError(f"unknown default ids: {unknown}")
        if len(defaults) > max_selections:
            raise ValueError(f"defaults exceed max_selections ({max_selections})")
    elif any(o.get("recommended") for o in options) and args.get("preselect") is not False:
        defaults = [o["id"] for o in options if o.get("recommended")][:max_selections]
    question = {
        "id": "_",
        "prompt": prompt,
        "options": options,
        "min_selections": min_selections,
        "max_selections": max_selections,
        "allow_other": allow_other,
        "page": 1,
    }
    if defaults:
        question["defaults"] = defaults
    page_count = int(args["page_count"]) if args.get("page_count") is not None else 1
    if page_count < 1:
        raise ValueError("page_count must be >= 1")
    page = int(args["page"]) if args.get("page") is not None else 1
    if page < 1:
        raise ValueError("page must be >= 1")
    if page > page_count:
        raise ValueError("page cannot exceed page_count")
    question["page"] = page
    spec = {
        "prompt": prompt,
        "options": options,
        "min_selections": min_selections,
        "max_selections": max_selections,
        "allow_other": allow_other,
        "allow_skip": allow_skip,
        "kind": QUESTION_KIND,
        "questions": [question],
        "page_count": page_count,
    }
    if defaults:
        spec["defaults"] = defaults
    if args.get("page") is not None:
        spec["page"] = page
    return spec


def is_run_approval(spec: dict) -> bool:
    return (spec or {}).get("kind") == RUN_APPROVAL_KIND


def create_ask(chat_id: str, message_id: str, spec: dict) -> PendingAsk:
    if is_run_approval(spec):
        for stale in [a for a in PENDING.values()
                      if a.chat_id == chat_id and is_run_approval(a.spec)]:
            resolve_ask(stale.id, "cancelled")
    ask = PendingAsk(chat_id, message_id, spec)
    PENDING[ask.id] = ask
    _store_put(ask)
    return ask


def take_run_approval_answer(chat_id: str, prompt: str) -> Optional[dict]:
    return ANSWERED_RUN_APPROVALS.pop((chat_id, prompt), None)


def abandon_ask(ask_id: str) -> None:
    ask = PENDING.get(ask_id)
    if ask is not None:
        ask.abandoned = True
    # AC4: abandoned asks must not resurrect after restart — delete store row,
    # keep PENDING so an in-process answer (e.g. late run_approval) still works.
    _store_delete(ask_id)


_MULTI_MARK = re.compile(r"可多选|可以多选|[（(]多选[)）]|多选题|select all that apply|choose all that apply|"
                         r"select (?:one or )?(?:more|several|multiple)|pick (?:one or )?(?:more|several|multiple)|"
                         r"\(multi(?:ple)?[- ]?(?:select|choice)\)", re.I)


def wants_multi(flag: object, prompt: str) -> bool:
    """A question is multi-select when the card says so: `multi_select: true`, or its own prompt
    tells the user they may pick several (可多选 / select all that apply). The card then allows
    every option instead of silently keeping one, so the label and the control agree."""
    if flag is True:
        return True
    if flag is False:
        return False
    return bool(_MULTI_MARK.search(str(prompt or "")))


def confirm_expired(spec: object, now: Optional[float] = None) -> bool:
    """A confirm card with a declared expires_at is expired at or after that time."""
    if not isinstance(spec, dict):
        return False
    exp = spec.get("expires_at")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return False
    clock = time.time() if now is None else float(now)
    return clock >= float(exp)


def mark_expired_blocks(messages: list, now: Optional[float] = None) -> list:
    """Show a still-pending confirm block past its deadline as expired (read path only)."""
    for message in messages or []:
        for block in (message.get("blocks") or []) if isinstance(message, dict) else []:
            if (isinstance(block, dict) and block.get("type") == "ask"
                    and block.get("status") == "pending" and confirm_expired(block, now)):
                block["status"] = "expired"
    return messages


def resolve_confirm_answer(ask: PendingAsk, selected: Optional[list[str]],
                           other_text: Optional[str] = None,
                           answers: Optional[dict] = None, *,
                           now: Optional[float] = None) -> str:
    """'answered', 'expired' or 'lost'. A Start at or after expires_at is expired, not approval."""
    selected = list(selected or [])
    if "start" in selected and confirm_expired(ask.spec, now):
        if resolve_ask(ask.id, "expired") is None:
            return "lost"
        return "expired"
    if resolve_ask(ask.id, "answered", selected, other_text, answers) is None:
        return "lost"
    return "answered"


def resolve_ask(ask_id: str, status: str,
                selected: Optional[list[str]] = None,
                other_text: Optional[str] = None,
                answers: Optional[dict] = None) -> Optional[PendingAsk]:
    ask = PENDING.pop(ask_id, None)
    if ask is None:
        return None
    _store_delete(ask_id)
    outcome: dict = {"status": status}
    if selected is not None:
        outcome["selected"] = selected
    if other_text:
        outcome["other_text"] = other_text
    if answers is not None:
        outcome["answers"] = answers
    nobody_waiting = ask.future_done() or ask.abandoned
    if nobody_waiting and status == "answered" and is_run_approval(ask.spec):
        ANSWERED_RUN_APPROVALS[(ask.chat_id, str(ask.spec.get("prompt") or ""))] = outcome
    # Complete an existing waiter; do not create a Future just to mark done
    # (sync callers / abandoned reloads have no event loop).
    if ask._future is not None and not ask._future.done():
        ask._future.set_result(outcome)
    elif ask._future is None and not ask.abandoned:
        try:
            ask.future.set_result(outcome)
        except RuntimeError:
            pass
    return ask


def cancel_chat_asks(chat_id: str) -> list[PendingAsk]:
    stale = [a for a in PENDING.values()
             if a.chat_id == chat_id and not is_run_approval(a.spec)]
    return [ask for a in stale
            if (ask := resolve_ask(a.id, "cancelled")) is not None]


def _validate_one_answer(q: dict, selected: list[str], other_text: str,
                         *, allow_skip_empty: bool) -> None:
    valid_ids = {o["id"] for o in q["options"]}
    unknown = [s for s in selected if s not in valid_ids]
    if unknown:
        raise ValueError(f"unknown option ids: {unknown}")
    if len(selected) > q["max_selections"]:
        raise ValueError(f"at most {q['max_selections']} selections")
    if other_text and not other_text.strip() and not selected:
        raise ValueError("answer text cannot be blank")
    if other_text and not q["allow_other"]:
        raise ValueError("free-text answer is not allowed for this ask")
    if allow_skip_empty and not selected and not other_text:
        return
    if len(selected) < q["min_selections"] and not (
            other_text and q["allow_other"]):
        raise ValueError(f"at least {q['min_selections']} selections")
    if not q["options"] and q["allow_other"] and not other_text and not allow_skip_empty:
        raise ValueError("text answer required")


def normalize_option_reasons(question: dict, raw: object) -> dict[str, str]:
    """Keep short user notes attached to the option IDs in this question."""
    if not question.get("collect_option_reasons"):
        raise ValueError("option reasons were not requested for this question")
    if not isinstance(raw, dict):
        raise ValueError("option_reasons must be an object")
    valid_ids = {option["id"] for option in question["options"]}
    reasons = {}
    for option_id, value in raw.items():
        if option_id not in valid_ids:
            raise ValueError(f"unknown option id in option_reasons: {option_id!r}")
        if not isinstance(value, str) or len(value) > 500:
            raise ValueError("each option reason must be text of at most 500 characters")
        if value.strip():
            reasons[option_id] = value.strip()
    return reasons


def validate_answer(spec: dict, selected: list[str],
                    other_text: str,
                    answers: Optional[dict] = None) -> None:
    questions = spec.get("questions")
    skipping = (
        bool(spec.get("allow_skip"))
        and not selected
        and not other_text
        and not answers
    )
    if skipping:
        return
    if answers is not None:
        if not isinstance(answers, dict):
            raise ValueError("answers must be an object")
        if not questions:
            raise ValueError("answers require questions[] in the spec")
        by_id = {q["id"]: q for q in questions}
        # Whole-ask skip: empty map, or every answer empty, when allow_skip.
        if bool(spec.get("allow_skip")) and not selected and not other_text:
            if not answers:
                return
            all_empty = True
            for qid, ans in answers.items():
                if qid not in by_id:
                    raise ValueError(f"unknown question id {qid!r}")
                if not isinstance(ans, dict):
                    raise ValueError(f"answers[{qid}] must be an object")
                if (ans.get("selected") or []) or ans.get("other_text") or ans.get("option_reasons"):
                    all_empty = False
                    break
            if all_empty and set(answers) <= set(by_id):
                return
        missing = [q["id"] for q in questions if q["id"] not in answers]
        if missing:
            raise ValueError(f"missing answers for: {missing}")
        for qid, ans in answers.items():
            if qid not in by_id:
                raise ValueError(f"unknown question id {qid!r}")
            if not isinstance(ans, dict):
                raise ValueError(f"answers[{qid}] must be an object")
            sel = [str(s) for s in (ans.get("selected") or [])]
            oth = str(ans.get("other_text") or "")
            if ans.get("option_reasons") and not (sel or oth.strip()):
                raise ValueError("answer the question before submitting option reasons")
            _validate_one_answer(by_id[qid], sel, oth, allow_skip_empty=False)
        return
    # Multi-question cards mirror the first question for display only.
    # A flat answer would resolve the entire card and lose the other questions.
    if questions and len(questions) > 1:
        raise ValueError("submit answers by question for a multi-question card")
    # Legacy single selected/other_text against top-level fields (validate_spec
    # mirrors questions[0] there; callers may override e.g. allow_other=False).
    q = {
        "options": list(spec.get("options") or ((questions or [{}])[0].get("options") or [])),
        "min_selections": int(spec["min_selections"]),
        "max_selections": int(spec["max_selections"]),
        "allow_other": bool(spec["allow_other"]),
    }
    _validate_one_answer(
        q, selected, other_text,
        allow_skip_empty=bool(spec.get("allow_skip")),
    )


def _staged(skill: str | None) -> bool:
    if not skill:
        return False
    from ..bot.skill_output import staged_ask
    return staged_ask(skill)


def skip_note(skill: str | None = None) -> str:
    return _STAGED_SKIP_NOTE if _staged(skill) else _SKIP_NOTE


def answer_note(skill: str | None = None) -> str:
    return _STAGED_ANSWER_NOTE if _staged(skill) else _ANSWER_NOTE


def list_pending_for_chat(chat_id: str) -> list[PendingAsk]:
    return [a for a in PENDING.values() if a.chat_id == chat_id]


def pending_ask_to_block(ask: PendingAsk) -> dict:
    """Serialize a live/restored ask as a chat `ask` block for the frontend."""
    return {
        "type": "ask",
        "ask_id": ask.id,
        "message_id": ask.message_id,
        "status": "pending",
        **ask.spec,
    }


def reload_pending_from_store() -> int:
    """Rehydrate PENDING from disk. Restored rows are abandoned (no live agent waiter).

    Clears the in-memory table first so a second call (tests / mid-run) does not
    duplicate. Returns how many asks were loaded.
    """
    from . import chat_store

    PENDING.clear()
    n = 0
    for rec in get_store().list_all():
        try:
            ask = PendingAsk.from_record(rec, abandoned=True)
        except (KeyError, TypeError, ValueError) as e:
            log.warning("skip corrupt ask record: %s", e)
            continue
        # A restart between committing a restored answer and removing
        # its pending record must not let a second answer overwrite it.
        if ask.spec.get("kind") == QUESTION_KIND and ask.message_id:
            message = chat_store.get_message(ask.chat_id, ask.message_id)
            if message and message["role"] == "assistant" and any(
                isinstance(b, dict) and b.get("type") == "ask" and b.get("ask_id") == ask.id
                and b.get("status") == "answered" for b in message["blocks"]
            ):
                _store_delete(ask.id)
                continue
        PENDING[ask.id] = ask
        n += 1
    return n

