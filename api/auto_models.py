"""#133 Auto model choice: when the user names no model, pick one by task type from api/auto_models.json
(product table v1). Deterministic: same prompt -> same category -> same model. User-named models win.

#237: a row matches when any keyword hits, or every term of an ``also`` group hits. English keywords
are whole words ('icon' not in 'iconic'); Chinese keywords are substrings. A hit is ignored when a
negation sits just before it ('no headline', '不要任何文字'). ``exclude`` phrases are blanked first
('portrait orientation', 'job title', 'context menu'). Categories are still first-match, so one
task keeps one model.
"""
import json
import logging
import re
from fractions import Fraction
from pathlib import Path

log = logging.getLogger("comfyart")
TABLE = Path(__file__).with_name("auto_models.json")

AUTO_TOKENS = frozenset({"auto", "auto:video"})

# #953: only a model the user themselves named may use this reason.
USER_NAMED_REASON = {"zh": "你指定了这个模型", "en": "you named this model"}
AUTO_PICKED_REASON = {"zh": "自动选择", "en": "Auto picked it"}


def named_or_none(model: str | None) -> str | None:
    """Return a real user-named model id, or None when omitted / explicit Auto (#825).

    Front-end Auto tokens ``auto`` and ``auto:video`` (any case, trimmed) must not win as
    category ``user`` and skip the task table.
    """
    if model is None:
        return None
    s = str(model).strip()
    if not s or s.lower() in AUTO_TOKENS:
        return None
    return s


# Filler between a negation and the keyword: "no headline", "don't add a title", "不要太小的文字".
_NEG_EN = re.compile(r"(?:\bno|without|never|not|don'?t|do not)\b(?:\s+\w+){0,4}\s*$")
# 无 / 别 are single characters and also start unrelated words (无限), so they only count
# immediately before the keyword. The longer negations may take a few characters of filler.
_NEG_ZH = re.compile(r"(?:(?:不要|没有|别加|不加|勿)(?:[\u4e00-\u9fff]{0,4})|(?:无|别)(?:任何)?)$")


def load_table() -> dict:
    with open(TABLE, encoding="utf-8") as f:
        return json.load(f)["features"]


def skill_pin(skill: str | None) -> dict | None:
    """#708: a skill's explicitly registered model row (model, resolution, ratio, fallback), or None."""
    if not skill:
        return None
    with open(TABLE, encoding="utf-8") as f:
        row = (json.load(f).get("skills") or {}).get(str(skill))
    return dict(row) if isinstance(row, dict) else None


def skill_pin_reason(skill: str) -> dict[str, str]:
    """#825 tip category for a skill pin. Mirrors chatMessage.skillPinnedModel (zh/en)."""
    s = str(skill)
    return {"zh": f"{s} 技能固定模型", "en": f"{s} skill pinned model"}


def skill_fallback_choice(skill: str) -> dict:
    """#825: model_choice when a skill's pinned model failed and its registered fallback ran.

    ``model`` is the table fallback (what ran); ``fallback`` is the pinned primary (what failed).
    Reason is the same skill-pin wording as a successful pin — pill_tooltip adds 「 · 首选…」.
    """
    pin = skill_pin(skill)
    if not pin or not pin.get("model") or not pin.get("fallback"):
        raise ValueError(f"skill {skill!r} has no registered model/fallback in auto_models.json")
    fb = pin["fallback"]
    primary = pin["model"]
    return {
        "model": fb,
        "auto": True,
        "category": "skill_fallback",
        "skill": str(skill),
        "fallback": primary,
        "edit_model": fb,
        "resolution": pin.get("resolution"),
        "ratio": pin.get("ratio"),
        "reason": skill_pin_reason(skill),
    }


def tool_feature(tool: str) -> str | None:
    return next((f for f, spec in load_table().items() if spec["tool"] == tool or tool in (spec.get("masked") or {}).get("tools", [])), None)


def _norm(text: str, *, keep_line_breaks: bool = False) -> str:
    text = (text or "").lower().replace("–", "-").replace("—", "-").replace("−", "-")
    text = re.sub(r"(?<=[a-z0-9])[-_/](?=[a-z0-9])", " ", text)
    if keep_line_breaks:
        # Preserve the same offsets as the flattened form by collapsing each whitespace run.
        return re.sub(r"\s+", lambda run: "\n" if re.search(r"[\r\n]", run[0]) else " ", text)
    return re.sub(r"\s+", " ", text)


def _spans(keyword: str, text: str):
    k = _norm(keyword)
    if not k:
        return
    if k.isascii():
        for m in re.finditer(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", text):
            yield m.start(), m.end()
        return
    start = 0
    while True:
        i = text.find(k, start)
        if i < 0:
            return
        yield i, i + len(k)
        start = i + len(k)


def hit(keyword: str, text: str) -> bool:
    """English keywords match whole words ('icon' not in 'iconic'); Chinese ones match as substrings."""
    return next(_spans(keyword, _norm(text)), None) is not None


def _negated(text: str, start: int) -> bool:
    prefix = text[max(0, start - 18):start]
    return _NEG_EN.search(prefix) is not None or _NEG_ZH.search(prefix) is not None


def _positive(keyword: str, text: str) -> bool:
    return any(not _negated(text, start) for start, _end in _spans(keyword, text))


def _scrub(text: str, phrases: list[str]) -> str:
    chars = list(text)
    for phrase in sorted(phrases or [], key=len, reverse=True):
        for start, end in _spans(phrase, text):
            for i in range(start, end):
                chars[i] = " "
    return "".join(chars)


def _matches(cat: dict, text: str) -> bool:
    text = _scrub(text, cat.get("exclude") or [])
    if any(_positive(k, text) for k in cat.get("keywords") or []):
        return True
    return any(group and all(_positive(k, text) for k in group) for group in cat.get("also") or [])


_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_QUOTED_COPY_RE = re.compile(r'["“「『][^"”」』]{1,80}["”」』]')


def _matches_packaging_text(row: dict | None, raw_prompt: str, text: str) -> bool:
    """#1049: packaging / label renders carrying explicit printed text or CJK copy.

    Runs ahead of logo/anime_art in text_to_image so decorative illustration words
    ('hand-drawn', 'line art') or secondary marks ('wordmark', 'seal') on a pack
    do not hijack printed packaging copy into Midjourney or Recraft V3.
    """
    if not isinstance(row, dict) or not row.get("model"):
        return False
    if any(hit(ex, text) for ex in row.get("exclude") or []):
        return False
    pkg_kws = row.get("packaging_keywords") or []
    if not any(_positive(k, text) for k in pkg_kws):
        return False
    if any(_positive(k, text) for k in row.get("copy_keywords") or []):
        return True
    raw = raw_prompt or ""
    if _QUOTED_COPY_RE.search(raw) is not None:
        return True
    return any(k.isascii() and _positive(k, text) for k in pkg_kws) and len(_CJK_RE.findall(raw)) >= 2



_PRODUCT_PHOTO_SIGNALS = (
    "product photography", "studio product", "product photo", "product shot",
    "commercial photography", "photorealistic", "studio lighting",
    "产品摄影", "产品实拍", "棚拍产品", "商业产品", "产品锚点", "写实产品",
)
_EXPLICIT_LOGO_TASK_SIGNALS = (
    "logo design", "design a logo", "vector logo", "app icon", "flat vector",
    "monogram", "emblem design", "brand mark design",
    "设计logo", "logo设计", "图标设计", "矢量图", "矢量风格",
)


def _is_photorealistic_product_photo(text: str) -> bool:
    """General guard (#1058): a photorealistic product studio shot that merely mentions a brand
    logo/mark printed on the physical product is product photography, not a standalone logo/vector task."""
    if any(_positive(k, text) for k in _EXPLICIT_LOGO_TASK_SIGNALS):
        return False
    return any(_positive(k, text) for k in _PRODUCT_PHOTO_SIGNALS)


# #1067: app / web UI design boards and multi-screen interface mockups. Their component lists
# routinely mention "icon", "tab bar icons", "flat vector UI" or 图标, which used to send a UI
# direction board to the logo/vector row (Recraft V3) and come back as a lifestyle photo with
# garbled screen text. A UI task only goes to the logo row when it is itself a logo/app-icon brief.
_UI_DESIGN_SIGNALS = (
    "ui", "ux", "user interface", "app ui", "mobile app", "app screen", "app screens",
    "ui screen", "ui screens", "screen mockup", "phone mockup", "iphone mockup", "iphone mockups",
    "android mockup", "device mockup", "multi screen", "mockups", "wireframe", "wireframes",
    "direction board", "visual direction board", "design system", "ui kit", "component library",
    "dashboard ui", "web ui", "landing page", "app interface", "mobile interface", "interface design",
    "tab bar", "navigation bar", "onboarding screen", "home screen", "empty state", "loading state",
    "error state", "skeleton screen",
    "界面", "用户界面", "手机界面", "移动端界面", "应用界面", "页面设计", "多屏", "方向板",
    "视觉方向板", "线框", "原型图", "设计系统", "组件库", "五态", "空状态", "加载态", "骨架屏",
)
_UI_LOGO_TASK_SIGNALS = (
    "logo design", "design a logo", "design the logo", "app icon design", "design an app icon",
    "design the app icon", "icon set design", "design an icon set", "vector logo", "brand mark design",
    "设计logo", "logo设计", "设计一个logo", "图标设计", "设计图标", "应用图标设计", "设计应用图标",
    "设计一套图标", "标志设计", "设计标志",
)


def _is_ui_design_board(text: str) -> bool:
    """General guard (#1067): UI / app-screen / direction-board / design-system prompts are not
    logo or vector tasks just because their component list mentions icons or vector UI."""
    if any(_positive(k, text) for k in _UI_LOGO_TASK_SIGNALS):
        return False
    return any(_positive(k, text) for k in _UI_DESIGN_SIGNALS)


# #1148: the logo row is the deliverable itself (design a logo, a wordmark for a brand).
# A mark that is only printed, engraved, or embossed onto a host is part of that object,
# not a logo task. The relation is structural — application verb + host preposition, or
# "on <host>" — and the host is whatever noun is not a blank design ground. Product names
# are not listed.
_APPLY_EN = (
    "printed|engraved|embossed|debossed|etched|stamped|inscribed|carved|"
    "letterpressed|foil stamped|screen printed|hot stamped|branded"
)
_PREP_EN = "on|onto|upon|across|over|into"
_GROUNDS = frozenset({
    "background", "backdrop", "canvas", "field", "ground",
    "white", "black", "transparent", "blank", "paper",
    "left", "right", "center", "centre", "top", "bottom", "side",
    "color", "colour", "dark", "light", "colored", "coloured",
})
_DET = frozenset({
    "the", "a", "an", "its", "this", "that", "of", "and",
    "lower", "upper", "front", "back", "outer", "inner",
})
_BRIEF_BEFORE_EN = re.compile(rf"\b(?:design|create|make|draw)\b(?:\s+[a-z0-9]+){{0,3}}\s*$")
_BRIEF_AFTER_EN = re.compile(r"^\s*(?:,\s*)?(?:design|for)\b")
# One token in the gap between a mark and printed/engraved/embossed: a name of either
# case, or one quoted string. The quotes are the delimiters, not a brand list.
_QUOTE_TOKEN = (
    r'"[^"\n]{0,40}"'
    r"|'[^'\n]{0,40}'"
    r"|“[^”\n]{0,40}”"
    r"|‘[^’\n]{0,40}’"
    r"|「[^」\n]{0,40}」"
    r"|『[^』\n]{0,40}』"
)
_GAP_TOKEN = rf"(?:[A-Za-z0-9]+|(?:{_QUOTE_TOKEN}))"
_BRIEF_BEFORE_ZH = re.compile(r"(?:设计|绘制|创作|做一枚|做个|做一个)(?:[\u4e00-\u9fff]{0,4})$")
_BRIEF_AFTER_ZH = re.compile(r"^(?:设计|方案)")
# A brand token (KuroBrew) may sit between the application word and the mark.
_HOST_BEFORE_ZH = re.compile(
    r"(?:印有|刻有|烫有|压印|雕刻|镌刻|烫金|凹印|凸印|丝印|烙印|印着|刻着|烫着|压着|上的)"
    r"(?:[\u4e00-\u9fff a-z0-9]{0,16})$"
)
_HOST_AFTER_ZH = re.compile(r"^(?:印在|刻在|烫在|压在|贴在|绣在|烙在|印于|刻于)|^(?:在[\u4e00-\u9fff]{0,8}上)")
_CLAUSE_SPLIT = re.compile(r"[.!?;\n。！？；]")


def _clause_before(text: str, start: int) -> str:
    return _CLAUSE_SPLIT.split(text[max(0, start - 80):start])[-1]


def _clause_after(text: str, end: int) -> str:
    return _CLAUSE_SPLIT.split(text[end:end + 80])[0]


def _host_words(after: str) -> list[str] | None:
    """Nouns after the first on/onto/… in this clause, or None when there is no such preposition."""
    m = re.search(rf"\b(?:{_PREP_EN})\s+((?:[a-z0-9]+\s+){{0,5}}[a-z0-9]+)", after)
    if not m:
        return None
    # A following adjunct can describe the ground without becoming part of its name.
    noun_phrase = re.split(r"\b(?:with|without)\b", m.group(1), maxsplit=1)[0]
    ground_head = re.search(
        r"\b(?:background|backdrop|canvas|field|ground)(?=\s+(?:under|beneath|bordered\s+by)\b)",
        noun_phrase,
    )
    if ground_head:
        noun_phrase = noun_phrase[:ground_head.end()]
    words = [w for w in noun_phrase.split() if w not in _DET]
    return words or None


def _hosts_object(words: list[str] | None) -> bool:
    """True when the preposition lands on something other than a blank design ground."""
    return bool(words) and any(w not in _GROUNDS for w in words)


def _mark_is_on_object(before: str, after: str, clauses: str, end: int) -> bool:
    """True when this mark mention is applied onto a host, not asked for as the image itself."""
    if _HOST_BEFORE_ZH.search(before) or _HOST_AFTER_ZH.search(after):
        return True
    # The preposition has to sit next to the mark ("wordmark on the bottle", "sits on the glass").
    # A later "on the table" in the same sentence does not move an unrelated logo keyword.
    if _hosts_object(_host_words(after)) and re.search(
            rf"^\s*(?:,\s*)?(?:[a-z0-9]+\s+){{0,2}}\b(?:{_PREP_EN})\b", after):
        return True
    if re.search(rf"\b(?:{_APPLY_EN})\b(?:\s+[a-z0-9]+){{0,3}}\s*$", before) and _hosts_object(
            _host_words(before) or _host_words(after)):
        return True
    apply_prefix = rf"^\s*(?:{_GAP_TOKEN}\s+){{0,3}}\b(?:{_APPLY_EN})\b"
    host = rf"\s+(?P<host>{_PREP_EN})\b"
    applied = re.match(rf"{apply_prefix}(?:\s+{_GAP_TOKEN}){{0,3}}{host}", after)
    if applied is not None:
        return _hosts_object(_host_words(after[applied.start("host"):]))
    # A longer manner phrase must reach its host without crossing into another line.
    manner_token = rf"(?!(?:and|then|{_PREP_EN})\b){_GAP_TOKEN}"
    applied = re.match(rf"{apply_prefix}\s+in(?:\s+{manner_token}){{1,8}}{host}", _clause_after(clauses, end))
    if applied is None:
        return False
    # Read the host from its own offset so a long manner phrase cannot truncate the noun or adjunct.
    words = _host_words(_clause_after(clauses, end + applied.start("host")))
    # The final noun distinguishes a modified design ground from a compound such as "background tile".
    return bool(words) and words[-1] not in _GROUNDS


def _span_is_deliverable(text: str, clauses: str, start: int, end: int) -> bool:
    before, after = _clause_before(text, start), _clause_after(text, end)
    if (_BRIEF_BEFORE_EN.search(before) or _BRIEF_AFTER_EN.search(after)
            or _BRIEF_BEFORE_ZH.search(before) or _BRIEF_AFTER_ZH.search(after)):
        return True
    return not _mark_is_on_object(before, after, clauses, end)


def _logo_marks_are_the_deliverable(cat: dict, text: str, clauses: str) -> bool:
    """True when some logo-row keyword is the thing being made, not a mark on a host.

    No keyword span (the row matched another way) keeps today's logo route.
    """
    spans = [(s, e) for k in (cat.get("keywords") or []) for s, e in _spans(k, text) if not _negated(text, s)]
    if not spans:
        return True
    return any(_span_is_deliverable(text, clauses, s, e) for s, e in spans)


def _logo_row_blocked(cat: dict, text: str, prompt: str) -> bool:
    """#1058 / #1067 / #1148: not a logo task when the mark is only on a photo, a UI, or a host object."""
    if _is_photorealistic_product_photo(text) or _is_ui_design_board(text):
        return True
    clauses = _norm(prompt, keep_line_breaks=True)
    return not _logo_marks_are_the_deliverable(cat, text, clauses)


# #1148: a size lock (Output lock width×height, or an explicit ratio) may not land on a
# model whose schema / supported sizes cannot hit that ratio within ±1%.
_RATIO_TOLERANCE = Fraction(1, 100)
_RATIO_FIELDS = ("aspect_ratio", "aspectRatio", "image_size", "imageSize", "size")


def _parse_ratio(value) -> Fraction | None:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return _parse_ratio_pair(value[0], value[1])
    if isinstance(value, dict) and value.get("width") and value.get("height"):
        return _parse_ratio_pair(value.get("width"), value.get("height"))
    text = str(value or "").strip().lower().replace("×", "x").replace("*", "x")
    if not text:
        return None
    sep = ":" if ":" in text else "x" if "x" in text else "/" if "/" in text else ""
    if not sep:
        return None
    a, b = text.split(sep, 1)
    return _parse_ratio_pair(a, b)


def _parse_ratio_pair(a, b) -> Fraction | None:
    try:
        fa, fb = Fraction(str(a).strip()), Fraction(str(b).strip())
    except (ValueError, ZeroDivisionError):
        return None
    if fa <= 0 or fb <= 0:
        return None
    return fa / fb


def _ratios_close(got: Fraction, target: Fraction) -> bool:
    if got <= 0 or target <= 0:
        return False
    return abs(got / target - 1) <= _RATIO_TOLERANCE


def _locked_ratio(size_lock: bool, width, height, ratio) -> tuple[Fraction | None, str]:
    """(target ratio, label) for a size-locked call. (None, '') when nothing is locked."""
    if not size_lock:
        return None, ""
    target = _parse_ratio_pair(width, height) if width and height else None
    label = ""
    if ratio:
        parsed = _parse_ratio(ratio)
        label = str(ratio).strip()
        if target is None:
            target = parsed
    if target is None:
        return None, ""
    if not label and width and height:
        label = f"{int(width)}×{int(height)}"
    elif width and height and "×" not in label and "x" not in label.lower():
        label = f"{label} ({int(width)}×{int(height)})"
    return target, label


def _request_properties(record: dict) -> dict:
    if not isinstance(record, dict):
        return {}
    if isinstance(record.get("properties"), dict) and "api_schema" not in record:
        return record["properties"]
    try:
        from .wavespeed import _schema
        return (_schema(record) or {}).get("properties") or {}
    except Exception:
        return {}


def _collect_ratios(values) -> list[Fraction]:
    out = []
    for value in values or []:
        parsed = _parse_ratio(value)
        if parsed is not None:
            out.append(parsed)
    return out


def _ratio_capability(model: str, feature: str, catalog: dict, schemas) -> str | list[Fraction] | None:
    """'any' (free pixel size), a list of constrained ratios, or None when this model has no size data.

    Constrained ratios come from the request schema (aspect / size enums) and from supported-size
    lists on the schema record or the catalog row. A free ``size`` field counts only when nothing
    enumerates a ratio — an aspect enum still snaps.
    """
    records: list[dict] = []
    if isinstance(schemas, dict):
        rec = schemas.get(model)
        if isinstance(rec, dict):
            records.append(rec)
    models = (((catalog or {}).get("features") or {}).get(feature) or {}).get("models") or []
    entry = next((m for m in models if isinstance(m, dict) and m.get("id") == model), None)
    if isinstance(entry, dict):
        records.append(entry)
    ratios: list[Fraction] = []
    free = False
    seen = False
    for rec in records:
        props = _request_properties(rec)
        for key in _RATIO_FIELDS:
            spec = props.get(key)
            if not isinstance(spec, dict):
                continue
            enum = spec.get("enum")
            if enum:
                seen = True
                ratios.extend(_collect_ratios(enum))
            elif key == "size":
                free = True
                seen = True
        if isinstance(props.get("width"), dict) and isinstance(props.get("height"), dict):
            if not (props["width"].get("enum") or props["height"].get("enum")):
                free = True
                seen = True
        for key in ("aspect_ratios", "supported_sizes", "sizes", "supported_ratios"):
            values = rec.get(key)
            if isinstance(values, list) and values:
                seen = True
                ratios.extend(_collect_ratios(values))
        nested = rec.get("schema") if isinstance(rec.get("schema"), dict) else None
        if nested and nested is not rec:
            extra = _ratio_capability_schema(nested)
            if extra is not None:
                seen = True
                if extra == "any":
                    free = True
                else:
                    ratios.extend(extra)
    if ratios:
        return ratios
    if free:
        return "any"
    return None if not seen else []


def _ratio_capability_schema(schema: dict) -> str | list[Fraction] | None:
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else schema
    if not isinstance(props, dict):
        return None
    ratios: list[Fraction] = []
    free = False
    seen = False
    for key in _RATIO_FIELDS:
        spec = props.get(key)
        if not isinstance(spec, dict):
            continue
        if spec.get("enum"):
            seen = True
            ratios.extend(_collect_ratios(spec["enum"]))
        elif key == "size":
            free = True
            seen = True
    if ratios:
        return ratios
    if free:
        return "any"
    return [] if seen else None


def _known_ratio_miss(model: str, target: Fraction, feature: str, catalog: dict, schemas) -> bool:
    """True only when this model's schema or supported sizes cannot hit ``target`` within ±1%."""
    cap = _ratio_capability(model, feature, catalog, schemas)
    if cap is None or cap == "any":
        return False
    return not any(_ratios_close(got, target) for got in cap)


def _known_ratio_hit(model: str, target: Fraction, feature: str, catalog: dict, schemas) -> bool:
    cap = _ratio_capability(model, feature, catalog, schemas)
    if cap == "any":
        return True
    if not isinstance(cap, list) or not cap:
        return False
    return any(_ratios_close(got, target) for got in cap)


def _size_skip_reason(reason: dict, skipped: list[str], label: str, using_miss: bool) -> dict[str, str]:
    names = ", ".join(dict.fromkeys(skipped))
    zh = str((reason or {}).get("zh") or "")
    en = str((reason or {}).get("en") or "")
    if using_miss:
        return {
            "zh": f"{zh}（锁定 {label}，{names} 无法在 ±1% 内达到该比例）",
            "en": f"{en} (size lock {label}; {names} cannot hit that ratio within ±1%)",
        }
    return {
        "zh": f"{zh}（锁定 {label}，{names} 无法在 ±1% 内达到该比例，已改用能达到的模型）",
        "en": f"{en} (size lock {label}; skipped {names}, which cannot hit that ratio within ±1%)",
    }


class UnregisteredModel(ValueError):
    """#712: the table names a model the catalog does not register, and no fallback is registered for it."""


def registered(row: dict, ids: set, where: str) -> tuple[str, str | None]:
    """(model to run, failed model or None). The row's model when the catalog has it; else the first model in the
    row's explicit ``fallback`` list (str or list) that the catalog has, logged. Nothing silent: no registered
    fallback -> UnregisteredModel."""
    model = row["model"]
    if model in ids:
        return model, None
    backups = row.get("fallback") or []
    for alt in [backups] if isinstance(backups, str) else list(backups):
        if alt in ids:
            log.warning("auto model %s for %s not in catalog; using its registered fallback %s", model, where, alt)
            return alt, model
    raise UnregisteredModel(f"auto model {model!r} for {where} is not registered in the model catalog and has no "
                            f"registered fallback in auto_models.json; register it or add a \"fallback\" entry")



def _tip_reason(row: dict) -> dict[str, str]:
    """Short pill category (tip) when the row defines one; else the long zh/en agent copy."""
    tip = row.get("tip") if isinstance(row.get("tip"), dict) else None
    if tip and (tip.get("zh") or tip.get("en")):
        return {"zh": str(tip.get("zh") or tip.get("en") or ""), "en": str(tip.get("en") or tip.get("zh") or "")}
    return {"zh": str(row.get("zh") or ""), "en": str(row.get("en") or "")}


def runtime_fallback_of(choice: dict | None) -> str | None:
    """#872: registered runtime fallback id for this Auto choice's table row, or None."""
    if not isinstance(choice, dict) or not choice.get("auto"):
        return None
    feature = None
    # Infer feature from category / model path is fragile — caller passes row via table_row_fallback
    return None


def table_row_for_choice(feature: str, choice: dict) -> dict | None:
    """The auto_models.json row that produced this choice (category or masked), or None."""
    if not isinstance(choice, dict):
        return None
    spec = load_table().get(feature) or {}
    cat_id = choice.get("category")
    if cat_id == "masked":
        row = spec.get("masked")
        return dict(row) if isinstance(row, dict) else None
    for c in spec.get("categories") or []:
        if c.get("id") == cat_id:
            return dict(c)
    # A named row that is not a category (dense_typography) still owns its fallback.
    row = spec.get(str(cat_id or ""))
    if isinstance(row, dict) and row.get("model"):
        return dict(row)
    return None


def registered_runtime_fallback(feature: str, choice: dict, ids: set) -> str | None:
    """#872: explicit row ``fallback`` when the primary is in the catalog (runtime error path)."""
    row = table_row_for_choice(feature, choice)
    if not row:
        return None
    fb = row.get("fallback")
    if not fb:
        return None
    alts = [fb] if isinstance(fb, str) else list(fb)
    primary = choice.get("model") or row.get("model")
    for alt in alts:
        if alt and alt in ids and alt != primary:
            return alt
    return None


# Kinds that may switch to the row's registered Flare fallback (#872 tester).
FALLBACK_ELIGIBLE_KINDS = frozenset({"timeout", "failed", "modelOffline", "network"})
# Client / account / policy errors: surface as-is, never Flare.
FALLBACK_BLOCKED_KINDS = frozenset({
    "insufficientCredit", "moderation", "invalidKey", "rateLimit",
    "loraUnsupported", "loraUrl", "loraTooMany", "svgEdit", "svgRejected",
    "gifStillUnsupported", "unregisteredModel", "confirm",
})


def fallback_kind_eligible(kind: str | None, status: int | None = None) -> bool:
    """True when a primary failure may retry once on the row's registered fallback."""
    if kind in FALLBACK_BLOCKED_KINDS:
        return False
    # Bad-param / client 4xx (except kinds already listed) never Flare
    if status is not None and 400 <= int(status) < 500:
        return False
    if kind in FALLBACK_ELIGIBLE_KINDS:
        return True
    if status is not None and int(status) >= 500:
        return True
    if kind == "failed" or kind is None:
        return True
    return False


def table_runtime_fallback_choice(feature: str, primary: dict, failed: str, ids: set) -> dict | None:
    """#872: like skill_fallback_choice — preferred failed, registered fallback runs; reason keeps tip for pill."""
    if not primary or failed != primary.get("model"):
        return None
    fb = registered_runtime_fallback(feature, primary, ids)
    if not fb or fb == failed:
        return None
    row = table_row_for_choice(feature, primary) or {}
    log.warning("#872: auto row %s: %s failed; falling back to registered %s",
                primary.get("category"), failed, fb)
    out = {
        "model": fb,
        "auto": True,
        "category": primary.get("category"),
        "fallback": failed,
        "reason": _tip_reason(row) if row.get("tip") or row.get("zh") else dict(primary.get("reason") or {}),
    }
    if primary.get("category") == "masked" or "edit" in str(fb):
        # edit path callers may set edit_model
        pass
    return out


def dense_typography_row() -> dict | None:
    """The image_edit.dense_typography config row, or None when it is not configured."""
    row = (load_table().get("image_edit") or {}).get("dense_typography")
    return dict(row) if isinstance(row, dict) and row.get("model") else None


_DENSE_CLAUSE_BOUNDARY = re.compile(
    r"[.!?;。！？；\n]+|\b(?:but|however|instead|then)\b|但是|但(?=请|要|还|仍)|而是",
    re.IGNORECASE,
)
# Commas within an exclusion normally continue the list. A clear directive
# opens a new clause. Ambiguous verbs need a determiner ("design a sheet"
# vs. "design guidelines") or the corresponding Chinese classifier.
_DENSE_NEW_REQUEST = re.compile(
    r"(?:[,，、—–]\s*|\band\s+)(?=(?:and\s+)?(?:"
    r"(?:please|just|only|add|create|generate|include|keep|prefer|put|replace|write)\b"
    r"|(?:change|design|edit|make|present|render|turn|use)\s+(?:a|an|it|my|one|our|that|the|these|this|those|your)\b"
    r"|(?:i|we)\s+(?:want|need)\b"
    r"|(?:the|this|my|our|your)\s+(?:[a-z][a-z-]*\s+){1,4}(?:should|must)\b(?!\s+(?:not|never)\b)"
    r")|请|生成|做|制作|只(?:要|做|需)|需要|我们?(?:想要|希望|需要)"
    r"|(?:使用|加入|添加|设计|绘制)一?[个份套幅张枚版组页])",
    re.IGNORECASE,
)
_DENSE_EXCLUSION = re.compile(
    r"\b(?:no(?!\s+(?:more|less|fewer)\s+than\b)|without|avoid|"
    r"(?:do\s+not|don['’]t|never)\s+(?:add|create|generate|include|make|render|use))\s+"
    r"|不要|别加|不添加|不加|勿加|禁止|避免", re.IGNORECASE,
)
_DENSE_LIST_SEPARATOR = re.compile(r"[,，、]|\b(?:and|or|nor)\b|[和或及]", re.IGNORECASE)


def _typography_intent(text: str) -> str:
    """Ignore coordinated exclusions while retaining affirmative clauses for routing."""
    clauses = []
    for clause in _DENSE_CLAUSE_BOUNDARY.split(_DENSE_NEW_REQUEST.sub(". ", text)):
        exclusion = _DENSE_EXCLUSION.search(clause)
        if exclusion and _DENSE_LIST_SEPARATOR.search(clause, exclusion.end()):
            clause = clause[:exclusion.start()]
        clauses.append(clause)
    return ". ".join(clauses)


def dense_typography_choice(args: dict | None, user_text: str | None = None,
                            catalog_ids: set | None = None) -> dict | None:
    """Edit + reference images + dense typography → the configured edit model.

    The model id is read from auto_models.json. The skill id is not consulted:
    a skill argument is just another argument. No reference, or text that is
    not dense typography, returns None so the normal pin / Auto path runs.
    An exact pixel size the user asked for is handled earlier and does not reach here.
    """
    args = args or {}
    if not (args.get("refs") or args.get("base")):
        return None
    row = dense_typography_row()
    if not row:
        return None
    blob = "\n".join(str(part or "") for part in (args.get("prompt"), user_text))
    if not _matches(row, _norm(_typography_intent(blob))):
        return None
    if catalog_ids is None:
        from .wavespeed import load_config
        catalog_ids = {m["id"] for m in load_config()["features"]["image_edit"]["models"]}
    model, failed = registered(row, catalog_ids, "image_edit/dense_typography")
    out = {
        "model": model,
        "auto": True,
        "category": "dense_typography",
        "edit_model": model,
        "reason": _tip_reason(row),
    }
    if failed:
        out["fallback"] = failed
    return out


def choose(feature: str, prompt: str, named: str | None, catalog: dict, masked: bool = False, *,
           size_lock: bool = False, width=None, height=None, ratio=None, schemas=None) -> dict:
    """catalog: load_config() result. Returns {model, auto, category, reason: {zh, en}}.
    masked (#45): the edit has a selection or brushed mask -> the table's 'masked' row (user-named still wins).
    #825: ``auto`` / ``auto:video`` are not user picks — they consult the table like an omitted model.

    #1148: ``size_lock`` with a width×height or ratio skips a matched row whose schema or
    supported sizes cannot hit that ratio within ±1%, then the next row or the default.
    The reason names the skipped model. No size data keeps the unlocked pick."""
    cfg = catalog["features"][feature]
    named = named_or_none(named)
    if named:
        return {"model": named, "auto": False, "category": "user",
                "reason": dict(USER_NAMED_REASON)}
    spec = load_table()[feature]
    row = spec.get("masked") if masked else None
    ids = {m["id"] for m in cfg["models"]}
    if row:
        model, failed = registered(row, ids, f"{feature}/masked")
        out = {"model": model, "auto": True, "category": "masked", "reason": _tip_reason(row)}
        return {**out, "fallback": failed} if failed else out
    text = _norm(prompt or "")
    target, ratio_label = _locked_ratio(size_lock, width, height, ratio)
    skipped: list[str] = []

    def accept(model: str) -> bool:
        if target is None or not _known_ratio_miss(model, target, feature, catalog, schemas):
            return True
        skipped.append(model)
        return False

    def finish(out: dict) -> dict:
        if not skipped or target is None:
            return out
        reason = _size_skip_reason(out.get("reason") or {}, skipped, ratio_label, out.get("model") in skipped)
        return {**out, "reason": reason, "_size_skipped_models": tuple(skipped)}

    def resolve(row_or_cat: dict, where: str) -> tuple[str, str | None]:
        if row_or_cat["model"] in ids:
            return row_or_cat["model"], None
        return registered(row_or_cat, ids, where)

    pkg_row = spec.get("packaging_text")
    if _matches_packaging_text(pkg_row, prompt or "", text):
        cat_id = str(pkg_row.get("category") or "poster_text")
        model, failed = resolve(pkg_row, f"{feature}/packaging_text")
        if accept(model):
            if failed:
                return finish({"model": model, "auto": True, "category": cat_id, "fallback": failed,
                                "reason": {"zh": f"{pkg_row['zh']}，{failed} 未登记，按登记的备选改用 {model}",
                                           "en": f"{pkg_row['en']}; {failed} is not registered, so its registered fallback {model} was used"}})
            return finish({"model": model, "auto": True, "category": cat_id, "reason": _tip_reason(pkg_row)})
    for cat in spec["categories"]:
        if not _matches(cat, text):
            continue
        if feature == "text_to_image" and cat.get("id") == "logo" and _logo_row_blocked(cat, text, prompt):
            continue
        # #712: only an explicitly registered fallback may stand in; otherwise registered() raises
        model, failed = resolve(cat, f"{feature}/{cat['id']}")
        if not accept(model):
            continue
        if failed:
            return finish({"model": model, "auto": True, "category": cat["id"], "fallback": failed,
                           "reason": {"zh": f"{cat['zh']}，{failed} 未登记，按登记的备选改用 {model}",
                                      "en": f"{cat['en']}; {failed} is not registered, so its registered fallback {model} was used"}})
        return finish({"model": model, "auto": True, "category": cat["id"], "reason": _tip_reason(cat)})
    default_model = cfg["default"]
    if target is not None and _known_ratio_miss(default_model, target, feature, catalog, schemas):
        alt = next((m["id"] for m in cfg["models"]
                    if isinstance(m, dict) and m.get("id") and m["id"] != default_model
                    and _known_ratio_hit(m["id"], target, feature, catalog, schemas)), None)
        if alt:
            skipped.append(default_model)
            return finish({"model": alt, "auto": True, "category": "default",
                           "reason": dict(spec["default"]), "plain": True})
        skipped.append(default_model)
    return finish({"model": default_model, "auto": True, "category": "default",
                   "reason": dict(spec["default"]), "plain": True})


def note(choice: dict) -> str:
    """One line the agent repeats in its reply: 用了 X，因为 Y / used X because Y.

    X and any fallback or skipped model use short display names, never a
    raw WaveSpeed model id — user-visible closing copy must not leak owner/slug ids.
    """
    raw_m, r = choice["model"], choice["reason"]
    raw_failed = choice.get("fallback")
    m = short_name(raw_m) or raw_m
    failed = (short_name(raw_failed) or raw_failed) if raw_failed else raw_failed
    zh, en = r["zh"], r["en"]
    model_ids = (raw_m, raw_failed, *choice.get("_size_skipped_models", ()))
    for mid in sorted({model for model in model_ids if model}, key=len, reverse=True):
        label = short_name(mid) or mid
        zh = zh.replace(mid, label)
        en = en.replace(mid, label)
    # #872 tip-style rows (poster_text / masked / skill_fallback): name both models.
    # #236 category "fallback" already embeds the failure in reason — keep the old sentence.
    if raw_failed and choice.get("auto") and choice.get("category") not in (None, "fallback", "default", "user"):
        return (f"用了 {m}，因为首选 {failed} 失败改用；{zh}。"
                f"/ Used {m} because preferred {failed} failed so the registered fallback ran; {en}.")
    if choice.get("plain"):
        return f"用了 {m}，{zh}。/ Used {m}, {en}."
    return f"用了 {m}，因为{zh}。/ Used {m} because {en}."


# Short labels for the generation-card Auto pill (#825). Prefer catalog label when the UI has it;
# these fallbacks keep tooltips readable without loading the WaveSpeed catalog.
_SHORT = {
    "openai/gpt-image-2.6-sunburst/text-to-image": "GPT Image 2.6 Sunburst",
    "openai/gpt-image-2.6-sunburst/edit": "GPT Image 2.6 Sunburst",
    "openai/gpt-image-2.6-flare/text-to-image": "GPT Image 2.6 Flare",
    "openai/gpt-image-2.6-flare/edit": "GPT Image 2.6 Flare",
    "openai/gpt-image-2.5-sunburst/edit": "GPT Image 2.5 Sunburst",
    "openai/gpt-image-2.5-flare/text-to-image": "GPT Image 2.5 Flare",
    "openai/gpt-image-2.5-flare/edit": "GPT Image 2.5 Flare",
    "google/nano-banana-2.1/text-to-image": "Nano Banana 2.1",
    "google/nano-banana-2.1/edit": "Nano Banana 2.1",
    "google/nano-banana-pro/edit": "Nano Banana Pro",
    "bytedance/seedream-v5.0-pro": "Seedream 5.0 Pro",
    "bytedance/seedream-v5.0-pro/edit": "Seedream 5.0 Pro",
    "recraft-ai/recraft-v3": "Recraft V3",
}


_ACRONYMS = frozenset({"gpt", "ai", "ui", "io", "api", "cpu", "gpu", "vae"})


def _humanize_id_segment(seg: str) -> str:
    """Hyphen/underscore → spaces; capitalize words but keep known acronyms (GPT not Gpt)."""
    words = seg.replace("-", " ").replace("_", " ").split()
    out: list[str] = []
    for w in words:
        low = w.lower()
        if low in _ACRONYMS:
            out.append(low.upper())
        elif w:
            out.append(w[0].upper() + w[1:])
        else:
            out.append(w)
    return " ".join(out)


def short_name(model: str | None) -> str:
    """Human short name for a WaveSpeed model id (pill text)."""
    if not model:
        return ""
    if model in _SHORT:
        return _SHORT[model]
    # owner/name[/variant] → slug segment, humanized without mangling GPT→Gpt
    parts = [p for p in str(model).split("/") if p]
    if len(parts) >= 2:
        return _humanize_id_segment(parts[-2])
    return str(model)


def user_named_this_model(model: str | None, user_text: str | None) -> bool:
    """True when the user's own words name this model (full id or short label).

    #953: a model id the agent filled into generate_image is not a user pick
    just because it is present in the tool arguments.
    """
    mid = named_or_none(model)
    blob = str(user_text or "").strip()
    if not mid or not blob:
        return False
    low = blob.lower()
    if mid.lower() in low:
        return True
    name = short_name(mid)
    if name and len(name) >= 4 and name.lower() in low:
        return True
    # Unique path segments such as qwen-image-2.0 or gpt-image-2.6-sunburst.
    # Generic feature/endpoint slugs (text-to-image, image-to-video, …) are not a model name.
    generic = {
        "text-to-image", "image-to-image", "text-to-video", "image-to-video",
        "reference-to-video", "image-to-3d", "text-to-speech", "text-to-audio",
        "voice-clone", "edit-lora", "text-to-image-lora",
    }
    for seg in reversed([p for p in mid.split("/") if p]):
        token = seg.lower().replace("_", "-")
        if token in generic:
            continue
        if len(token) >= 8 and token in low:
            return True
    return False


def is_user_named_reason(reason: object) -> bool:
    """True when reason is the user-named copy (plain or the skill-size variant)."""
    if not reason:
        return False
    if isinstance(reason, dict):
        zh, en = str(reason.get("zh") or ""), str(reason.get("en") or "")
    else:
        zh = en = str(reason)
    return "你指定了这个模型" in zh or "you named this model" in en.lower()


def relabel_agent_filled_choice(choice: dict | None, args: dict | None, user_text: str | None) -> dict | None:
    """#953 display-only: keep the selected model, but do not write「你指定了这个模型」
    unless the user themselves named it. Skill pin / skill_size / Auto copy is used
    instead. Selection (the model id) is unchanged.
    """
    if not isinstance(choice, dict) or choice.get("block") or choice.get("svg_error"):
        return choice
    args = args or {}
    named = named_or_none(args.get("model"))
    if not named:
        return choice
    if user_named_this_model(named, user_text):
        return choice
    skill = str(args.get("skill") or choice.get("skill") or "")
    # No user words: a studio / API / unit caller passed this model. Keep it
    # (a named model still wins over a skill pin). Do not guess agent-fill.
    if not str(user_text or "").strip():
        return choice
    # The user spoke but did not name this model: the agent filled it in,
    # even when there is no skill / auto_model (not a studio pick).
    if choice.get("auto") and not is_user_named_reason(choice.get("reason")):
        return choice
    out = {**choice, "auto": True, "model": choice.get("model") or named}
    if skill and skill_pin(skill):
        out["category"] = "skill" if out.get("category") not in ("skill", "skill_fallback", "skill_size") else out["category"]
        out["skill"] = skill
        if out.get("category") != "skill_size" or is_user_named_reason(out.get("reason")):
            if out.get("category") != "skill_size":
                out["reason"] = skill_pin_reason(skill)
    elif skill:
        out["category"] = "skill_size" if out.get("category") in ("user", "skill_size", None) else out.get("category") or "skill_size"
        out["skill"] = skill
        if is_user_named_reason(out.get("reason")):
            # Prefer the skill-size wording already computed; otherwise the pin-style skill copy.
            w = (out.get("requested_size") or {}).get("width")
            h = (out.get("requested_size") or {}).get("height")
            model = str(out.get("model") or named)
            if w and h:
                out["reason"] = {
                    "zh": f"{skill} 需要 {w}×{h}，{model} 的 size 字段能按这个宽高提交",
                    "en": f"{skill} needs {w}×{h}, and {model} accepts that exact size",
                }
            else:
                out["reason"] = skill_pin_reason(skill)
    else:
        if out.get("category") == "user":
            out["category"] = "default"
        if is_user_named_reason(out.get("reason")):
            out["reason"] = dict(AUTO_PICKED_REASON)
    return out


def quote_model_copy(choice: dict | None, model_id: str, lang: str) -> str:
    """Quote-card model wording: Auto · name + skill/auto reason, or just the name when the user named it."""
    if isinstance(choice, dict):
        label = pill_label(choice) or short_name(choice.get("model") or model_id) or model_id
        if choice.get("auto") and not is_user_named_reason(choice.get("reason")):
            reason = reason_text(choice, lang)
            if reason and reason not in label:
                return f"{label}（{reason}）"
        return label
    return short_name(model_id) or model_id


def reason_text(choice: dict, lang: str = "zh") -> str:
    """Locale string from the routing table reason (no separate frontend copy)."""
    r = choice.get("reason") or {}
    if not isinstance(r, dict):
        return str(r or "")
    key = "en" if str(lang).lower().startswith("en") else "zh"
    return str(r.get(key) or r.get("zh") or r.get("en") or "")


def pill_label(choice: dict, *, catalog_label: str | None = None) -> str | None:
    """Visible pill text. Auto → 'Auto · <name>'; manual → model name only; None when no model yet.

    Before the actual model is known, callers should pass choice={'auto': True} with no model → 'Auto'.
    Legacy cards with neither model nor auto → None (render nothing).
    """
    if not isinstance(choice, dict):
        return None
    model = choice.get("model")
    auto = bool(choice.get("auto"))
    name = (catalog_label or "").strip() or short_name(model)
    if auto and not model:
        return "Auto"
    if not model and not auto:
        return None
    if auto:
        # fallback used: still Auto prefix; tooltip explains 首选 X 失败
        return f"Auto · {name}" if name else "Auto"
    return name or None


# Mirrors src/locales chatMessage.autoPickedPrefix (i18n owns the string; keep in sync).
_AUTO_PICKED_PREFIX = {"zh": "自动选择：", "en": "Auto-picked: "}


def pill_tooltip(choice: dict, lang: str = "zh") -> str | None:
    """Hover/tap reason. Manual picks: None (UI shows no reason popup).

    Auto (table): i18n prefix + table category.
    Skill pin / skill fallback: NO auto-picked prefix — skill wording only.
    Fallback (any): ``{category} · 首选 X 失败，改用 Y`` (preferred = choice['fallback']).
    """
    if not isinstance(choice, dict) or not choice.get("auto"):
        return None
    en = str(lang).lower().startswith("en")
    key = "en" if en else "zh"
    skillish = bool(choice.get("skill")) or choice.get("category") in ("skill", "skill_fallback")
    prefix = "" if skillish else _AUTO_PICKED_PREFIX[key]
    category = reason_text(choice, key)
    failed = choice.get("fallback")
    model = choice.get("model")
    if failed and model:
        if en:
            body = f"{category} · Preferred {short_name(failed)} failed, used {short_name(model)}"
        else:
            body = f"{category} · 首选 {short_name(failed)} 失败，改用 {short_name(model)}"
        return f"{prefix}{body}".strip()
    if not category:
        return None
    return f"{prefix}{category}"
