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


def _norm(text: str) -> str:
    text = (text or "").lower().replace("–", "-").replace("—", "-").replace("−", "-")
    text = re.sub(r"(?<=[a-z0-9])[-_/](?=[a-z0-9])", " ", text)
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
    if not _matches(row, _norm(blob)):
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


def choose(feature: str, prompt: str, named: str | None, catalog: dict, masked: bool = False) -> dict:
    """catalog: load_config() result. Returns {model, auto, category, reason: {zh, en}}.
    masked (#45): the edit has a selection or brushed mask -> the table's 'masked' row (user-named still wins).
    #825: ``auto`` / ``auto:video`` are not user picks — they consult the table like an omitted model."""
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
    pkg_row = spec.get("packaging_text")
    if _matches_packaging_text(pkg_row, prompt or "", text):
        cat_id = str(pkg_row.get("category") or "poster_text")
        if pkg_row["model"] not in ids:
            model, failed = registered(pkg_row, ids, f"{feature}/packaging_text")
            return {"model": model, "auto": True, "category": cat_id, "fallback": failed,
                    "reason": {"zh": f"{pkg_row['zh']}，{failed} 未登记，按登记的备选改用 {model}",
                               "en": f"{pkg_row['en']}; {failed} is not registered, so its registered fallback {model} was used"}}
        return {"model": pkg_row["model"], "auto": True, "category": cat_id, "reason": _tip_reason(pkg_row)}
    cat = next(
        (
            c for c in spec["categories"]
            if _matches(c, text)
            and not (feature == "text_to_image" and c.get("id") == "logo"
                     and (_is_photorealistic_product_photo(text) or _is_ui_design_board(text)))
        ),
        None,
    )
    if cat and cat["model"] not in ids:
        # #712: only an explicitly registered fallback may stand in; otherwise registered() raises
        model, failed = registered(cat, ids, f"{feature}/{cat['id']}")
        return {"model": model, "auto": True, "category": cat["id"], "fallback": failed,
                "reason": {"zh": f"{cat['zh']}，{failed} 未登记，按登记的备选改用 {model}",
                           "en": f"{cat['en']}; {failed} is not registered, so its registered fallback {model} was used"}}
    if cat:
        return {"model": cat["model"], "auto": True, "category": cat["id"], "reason": _tip_reason(cat)}
    return {"model": cfg["default"], "auto": True, "category": "default", "reason": dict(spec["default"]), "plain": True}


def note(choice: dict) -> str:
    """One line the agent repeats in its reply: 用了 X，因为 Y / used X because Y.

    X (and any fallback named in the line) is the short display name, never a
    raw WaveSpeed model id — user-visible closing copy must not leak owner/slug ids.
    """
    raw_m, r = choice["model"], choice["reason"]
    raw_failed = choice.get("fallback")
    m = short_name(raw_m) or raw_m
    failed = (short_name(raw_failed) or raw_failed) if raw_failed else raw_failed
    zh, en = r["zh"], r["en"]
    for mid in (raw_m, raw_failed):
        if mid:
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
