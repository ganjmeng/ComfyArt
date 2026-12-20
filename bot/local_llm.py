import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import re
import time
from collections import deque
from itertools import groupby, islice
from pathlib import Path
from typing import Callable, NamedTuple, Optional

import aiohttp

from ._cli_common import (
    PROBE_CACHE_S,
    TOOL_RESULT_CAP,
    merge_usage,
)
from . import lms
from .assistant_history import _tool_leaf, assistant_history_message, hide_unanswered_ask_choices
from . import robustness as _rb
from .agent_host import AgentHost
from .guide import AGENT_GUIDE, NATIVE_ARTBOARD_GUIDE, CORE_MCP_TOOLS, PAID_TOOLS, resolve_host  # noqa: F401
from .plan_quote import CANCEL_TEXT, MAX_REQUOTES, QUOTE_TOOL, canon_key
from .skill_output import TEMPLATE_BLOCK_END, TEMPLATE_BLOCK_START, has_native_lock
from .llm_call_guard import chat_timeout_s as _chat_timeout_s
from .ratio_display import ratio_refusal_display
from .providers import (
    AgentProvider,
    BotEvent,
    EmitFn,
    ProviderCaps,
    ProviderStatus,
    TurnHandle,
    TurnRequest,
    TurnResult,
)

_log = logging.getLogger(__name__)
_NET_ERRORS = (aiohttp.ClientError, asyncio.TimeoutError, OSError, RuntimeError, ValueError)

_API_KEY_ENV = "COMFYART_LOCAL_LLM_API_KEY"
_CHAT_FUNCTION_ROOT_UNSUPPORTED = frozenset({"oneOf", "anyOf", "allOf", "enum", "const", "not"})
_MAX_ITERATIONS = 300  # #391: hard cap only; budget + progress end a run long before
_MAX_WAIT_SLICES = 12
_LLM_TIMEOUT_S = _chat_timeout_s()
# #234: input is counted in tokens against the model's context window. #493: the window is
# the endpoint's declared one, else the known-model table, else _FALLBACK_CONTEXT_WINDOW.
# 70% of that window is the input budget; the rest is left for the reply and tool calls.
# Past the budget, the latest 6 turns stay verbatim and older turns become one summary
# capped by summary_token_cap(window).
_FALLBACK_CONTEXT_WINDOW = 270_000
# #493: windows of known models, used only when the endpoint's /models does not declare
# one. Matched by lowercase PREFIX of the model id's last path segment (endpoints prefix ids
# with a provider: "deepseek/deepseek-v4.1-flash-1017", "openrouter/deepseek/deepseek-v4-pro");
# first hit wins. Data only: add a row only for a model whose window is verified from its vendor docs.
# Source: https://api-docs.deepseek.com/ and the DeepSeek V4 release notes:
#   deepseek-flash = DeepSeek-V4.1-Flash-1017 (the model behind deepseek-flash; the old name
#   deepseek-v4-flash aliases to it), deepseek-v4-pro; 1M context, max output 384K.
#   "deepseek-v4" covers deepseek-v4-* and deepseek-v4.1-*.
#   deepseek-chat / deepseek-reasoner were retired 2026-07-24 and are deliberately absent.
_KNOWN_MODEL_WINDOWS: tuple[tuple[str, int], ...] = (
    ("deepseek-flash", 1_000_000),
    ("deepseek-v4", 1_000_000),
)


def known_model_window(model: str) -> int:
    """#493: window from the known-model table, 0 if the model is not listed. Only the part
    after the last '/' is matched, so provider prefixes do not hide a known model."""
    mid = (model or "").strip().rsplit("/", 1)[-1].lower()
    if not mid:
        return 0
    for prefix, window in _KNOWN_MODEL_WINDOWS:
        if mid.startswith(prefix):
            return window
    return 0


def resolve_context_window(model: str, declared: int = 0) -> int:
    """#493: one rule for every caller. Endpoint-declared window wins, then the
    known-model table, then _FALLBACK_CONTEXT_WINDOW (270k)."""
    if isinstance(declared, int) and declared > 0:
        return declared
    return known_model_window(model) or _FALLBACK_CONTEXT_WINDOW


# #493 overflow guard: a context-exceeded answer is re-fitted and resent exactly once.
# #493 (product AC): when the error states no window, shrink by half but never below 32k.
OVERFLOW_SHRINK = 0.5
OVERFLOW_FLOOR = 32_000
_OVERFLOW_RE = re.compile(
    r"context[_ ]length[_ ]exceeded|maximum context|context (?:length|window|size)|"
    r"prompt is too long|too many (?:input )?tokens|input (?:is )?too long|exceeds? the (?:model'?s? )?"
    r"(?:context|max)", re.I)
_OVERFLOW_WINDOW_RE = re.compile(
    r"(?:maximum context length|context (?:length|window|size)|max(?:imum)? (?:input|prompt) tokens?|"
    r"limit)\D{0,30}?(\d[\d,_]{2,})", re.I)


def is_context_overflow(exc: BaseException) -> bool:
    """#493: the model refused the request because the prompt is over its window."""
    if not isinstance(exc, LlmHttpError) or exc.status not in (400, 413, 422):
        return False
    return bool(_OVERFLOW_RE.search(exc.body or ""))


def parse_overflow_window(text: str) -> int:
    """#493: the real window stated in a context-exceeded error, 0 if none is given."""
    m = _OVERFLOW_WINDOW_RE.search(text or "")
    if not m:
        return 0
    try:
        return int(re.sub(r"[,_]", "", m.group(1)))
    except ValueError:
        return 0


def summary_token_cap(window: object = None) -> int:
    """#493: the rolling-summary cap, 5% of the model window clamped to [1000, 16000].
    A missing/invalid window uses the 270k fallback (13500)."""
    size = window if isinstance(window, int) and window > 0 else _FALLBACK_CONTEXT_WINDOW
    return max(_SUMMARY_CAP_MIN, min(_SUMMARY_CAP_MAX, round(size * _SUMMARY_CAP_RATIO)))


_INPUT_BUDGET_PERCENT = 70
_VERBATIM_TURNS = 6
_SUMMARY_CAP_RATIO = 0.05   # #493: summary cap = 5% of the window ...
_SUMMARY_CAP_MIN = 1_000    # ... never below 1000 tokens ...
_SUMMARY_CAP_MAX = 16_000   # ... and never above 16000.
_SUMMARY_HEADER = "Earlier conversation summary:"
_REPEAT_STOP = 3
_CACHED_SKILL_STOP = 3  # cumulative cached skill re-reads per turn (A/B/A/B...)
_MAX_STEPS_ENV = "COMFYART_AGENT_MAX_STEPS"
_MAX_STEPS_RANGE = (1, 500)
# #232: an LLM request that timed out, got 429 or a 5xx is retried twice; tool calls (paid) never are.
_LLM_RETRIES = 2
_RETRY_BACKOFF_S = (2.0, 4.0)       # timeout / 5xx: wait before retry 1, 2
_RATE_LIMIT_WAIT_S = (5.0, 10.0)    # 429 without Retry-After: countdown before retry 1, 2
_RATE_LIMIT_WAIT_CAP_S = 60.0
_STEP_LIMIT_TEXT = {
    "zh": "已达到 {n} 步上限，已停止，未继续扣费。",
    "en": "Reached the {n}-step limit and stopped; no further charges.",
}
_LLM_FAIL_TEXT = {
    # Timeout is not retried: the supplier can keep generating (and billing) after the
    # client gives up, so a second POST of the same long request is a second bill.
    "timeout": {"zh": "模型响应超时，本步已用完 {n} 次请求上限，没有继续发送，请稍后再试。",
                "en": "The model timed out. This step used its {n}-request cap and was not sent again. "
                      "Please try again later."},
    "429": {"zh": "模型请求过于频繁（HTTP 429），已重试 {r} 次仍失败，已停止，请稍后再试。",
            "en": "Too many requests to the model (HTTP 429); still failing after {r} retries, "
                  "so the task stopped. Please try again later."},
    "5xx": {"zh": "模型服务出错（HTTP {status}），已重试 {r} 次仍失败，已停止，请稍后再试。",
            "en": "The model service failed (HTTP {status}); still failing after {r} retries, "
                  "so the task stopped. Please try again later."},
}
# The paid guard's cancel / refusal texts (api/paid_guard.py) and a declined confirm: the step shows
# 已取消 / Cancelled, never success (#232, regression case 13). Same patterns as src/ui/stepState.ts.
_CANCEL_RE = re.compile(
    r'"cancelled"\s*:\s*true|"status"\s*:\s*"declined"|已取消该生成，未扣费|'
    r"Cancelled this generation; nothing was charged|已取消：未确认费用|Cancelled: cost not confirmed|"
    r"已取消，没有扣费。|Cancelled\. Nothing was charged\.")
# #393: shared over-quote card schema (also imported by src/ui/ChatMessage.tsx). One definition.
OVER_QUOTE = json.loads((Path(__file__).with_name("over_quote.json")).read_text(encoding="utf-8"))


def over_quote_spec(lang: str, price: float) -> dict:
    from .run_budget import ui_credits
    c = OVER_QUOTE["copy"]["zh" if lang == "zh" else "en"]
    credits = ui_credits(price)
    return {"kind": OVER_QUOTE["kind"], "prompt": c["body"].format(credits=credits), "credits": credits,
            "options": [{"id": OVER_QUOTE["decline"], "label": c["decline"]},
                        {"id": OVER_QUOTE["confirm"], "label": c["confirm"]}],
            "min_selections": 1, "max_selections": 1, "allow_other": False}


# #236: image tools covered by the #133 table. Video is outside that table.
_FALLBACK_TOOLS = frozenset({"generate_image", "edit_image", "edit_region"})
_GUARD_RE = re.compile(
    r"未继续扣费|no further charges|不要再提交|do not resubmit|blocked before submitting",
    re.I)
_MODEL_FAIL_RE = re.compile(
    r"wavespeed|generation submit failed|unknown model|task failed|调用失败|生成失败",
    re.I)
_REPEAT_STOP_TEXT = {
    "zh": "任务卡在重复步骤，已停止，未继续扣费。",
    "en": "The task got stuck repeating a step and was stopped; no further "
          "charges.",
}
# Same wording as the chat panel's TOOL_LABELS (src/bot.ts + locales).
_STEP_LABELS: dict[str, tuple[str, str]] = {
    'ToolSearch': ('查找工具', 'Find tools'),
    'tool_search': ('查找工具', 'Find tools'),
    'server_info': ('查看状态', 'Check status'),
    'get_canvas': ('查看画布', 'View canvas'),
    'view_canvas': ('观察画面', 'Look at canvas'),
    'view_video': ('查看视频', 'Watch video'),
    'list_models': ('查看模型', 'View models'),
    'brand_kits': ('查看品牌套件', 'View brand kit'),
    'generate_image': ('生成图像', 'Generate image'),
    'generate_video': ('生成视频', 'Generate video'),
    'edit_video': ('编辑视频', 'Edit video'),
    'edit_image': ('编辑图片', 'Edit image'),
    'animate_image': ('动态图片', 'Animate Image'),
    'upscale_image': ('放大', 'Upscale'),
    'remove_background': ('去背景', 'Remove Background'),
    'expand_image': ('扩图', 'Expand image'),
    'split_layers': ('图层拆分', 'Split Layers'),
    'change_angle': ('多角度', 'Multi-Angle'),
    'replace_text': ('编辑文字', 'Edit Text'),
    'edit_region': ('局部重绘', 'Inpaint'),
    'erase_region': ('橡皮工具', 'Eraser'),
    'move_object': ('移动对象', 'Move Object'),
    'style_transfer': ('风格迁移', 'Style Transfer'),
    'vectorize_image': ('矢量化', 'Vectorize'),
    'extend_video': ('视频延长', 'Extend Video'),
    'upscale_video': ('视频放大', 'Upscale Video'),
    'remove_video_background': ('去背景', 'Remove Background'),
    'generate_music': ('配乐', 'Music'),
    'generate_sound_effect': ('音效', 'Sound effect'),
    'text_to_speech': ('配音', 'Voiceover'),
    'edit_elements': ('编辑元素', 'Edit Elements'),
    'create_mockup': ('样机', 'Mockup'),
    'place_design': ('设计稿', 'Design'),
    'compose_banner_text': ('排版横幅文字', 'Set banner text'),
    'image_to_3d': ('转 3D', 'Image to 3D'),
    'wait_generation': ('等待生成结果', 'Wait for results'),
    'place_html': ('放置网页', 'Place web page'),
    'portrait_studio_plan': ('形象照方案', 'Portrait plan'),
    'portrait_studio_done': ('形象照小结', 'Portrait summary'),
    'portrait_studio_redo': ('重做一张', 'Redo one image'),
    'portrait_studio_followup': ('换背景或横版', 'Background or landscape'),
    'create_slides': ('制作 PPT', 'Create PPT'),
    'add_text': ('添加文字', 'Add text'),
    'add_shape': ('添加形状', 'Add shape'),
    'add_gradient_shape': ('添加形状', 'Add shape'),
    'create_frame': ('创建画板', 'Create artboard'),
    'place_image': ('添加图片', 'Add image'),
    'export_artboard': ('导出画板', 'Export artboard'),
    'update_shapes': ('调整元素', 'Adjust elements'),
    'style_text': ('调整文字', 'Style text'),
    'delete_shapes': ('删除元素', 'Delete elements'),
    'focus': ('定位元素', 'Locate elements'),
    'memory': ('记忆', 'Memory'),
    'skill': ('技能', 'Skill'),
    'custom_workflow': ('自定义工作流', 'Custom workflows'),
    'ask_user': ('向你提问', 'Ask you'),
    'update_plan': ('计划', 'Plan'),
    'quote_plan': ('确认费用', 'Confirm cost'),
}
_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
# #978 HOLD: strip both app-added blocks (skill-start hint and the selected-template block) before reading
# the user's own words (reply language, requested count, product refs). Keep markers in sync with bot/skill_output.
_SKILL_HINT_RE = re.compile(
    r"Use the ComfyArt skill [\s\S]*?then follow those instructions\."
    r"|" + re.escape(TEMPLATE_BLOCK_START) + r"[\s\S]*?" + re.escape(TEMPLATE_BLOCK_END))


def _reply_lang(user_text: str) -> str:
    """Reply in the user's language (same rule as AGENT_GUIDE)."""
    text = _SKILL_HINT_RE.sub("", user_text or "")
    return "zh" if _CJK_RE.search(text) else "en"


def ask_card_lang(goal_text: str = "", ui_lang: str = "") -> str:
    """Ask-card language: empty typed text follows the UI language; typed text follows the user.

    Use goal_text (the user's own words), not provider_text: an empty skill turn
    injects an English model-only line that must not count as the user's language.
    """
    text = (goal_text or "").strip()
    if text:
        return "zh" if _CJK_RE.search(text) else "en"
    return ui_lang if ui_lang in ("zh", "en") else "zh"


_ASK_CARD_LANG_RULE = (
    "Ask-card language: when the user typed no text, write every ask_user "
    "question, option label, option description, free-text placeholder, and "
    "skip/submit wording in the UI language; when the user typed text, write "
    "them in the user's language. No other language rule for ask cards."
)


def _ask_card_lang_directive(lang: str) -> str:
    name = "Chinese (zh)" if lang == "zh" else "English (en)"
    return (
        f"Ask-card language for this turn is {name}. Write every ask_user "
        "question, option label, description, free-text placeholder, and "
        "skip/submit wording in that language."
    )


# #949: English skill-read openers the model copies off the English skill-start hint.
# When the conversation is Chinese, the first visible sentence must be Chinese.
_ZH_SKILL_FIRST = "我先看一下技能说明。"
_EN_SKILL_FIRST_RE = re.compile(
    r"(?is)^\s*(?:"
    r"(?:i(?:['\u2019]ll| will)|let me) read(?: the)? skill(?: file)?(?: first)?"
    r"|read(?:ing)(?: the)? skill(?: file)? first"
    r"|read the skill first"
    r")\s*[.!]?"
)
_EN_SKILL_FIRST_NORMS = (
    "i'll read the skill first",
    "i will read the skill first",
    "let me read the skill first",
    "i'll read the skill",
    "i will read the skill",
    "reading the skill first",
    "read the skill first",
)


def _norm_skill_first(text: str) -> str:
    t = (text or "").strip().lower().replace("\u2019", "'")
    return re.sub(r"\s+", " ", t).rstrip(".!")


def is_english_skill_first_prefix(text: str) -> bool:
    """True while streamed first-text may still become a known English boot line."""
    n = _norm_skill_first(text)
    if not n:
        return True
    return any(p.startswith(n) for p in _EN_SKILL_FIRST_NORMS)


def localize_first_sentence(text: str, lang: str) -> str:
    """Rewrite a leading English 'I'll read the skill first.' when the turn is Chinese."""
    if lang != "zh" or not text:
        return text
    m = _EN_SKILL_FIRST_RE.match(text)
    if not m:
        return text
    rest = text[m.end():].lstrip()
    if not rest:
        return _ZH_SKILL_FIRST
    return _ZH_SKILL_FIRST + rest


_REPLY_LANG_FIRST_RULE = (
    "Reply language: your first visible sentence must be in the same language "
    "as the user. If the user wrote Chinese, do not open with English such as "
    "\"I'll read the skill first.\""
)


def _reply_lang_first_directive(lang: str) -> str:
    if lang == "zh":
        return (
            "Reply language for this turn is Chinese (zh). Your first visible "
            "sentence must also be Chinese. Do not open with English such as "
            "\"I'll read the skill first.\""
        )
    return (
        "Reply language for this turn is English (en). Your first visible "
        "sentence must also be English."
    )


def _call_key(name: str, args: dict) -> str:
    return name + "\x00" + json.dumps(args, sort_keys=True, ensure_ascii=False)


def _skill_read_key(name: str, args: dict) -> str:
    """Cache the request sent to the skill reader, including its selectors and page."""
    if name != "skill" or str(args.get("action") or "").lower() != "read":
        return ""
    if not (args.get("id") or args.get("name")):
        return ""
    return _call_key(name, args)


_CACHED_SKILL_NOTE = {
    "zh": ("[cached] 这次技能读取（同一 id/name、path、offset）本回合已经读过，内容没有变化，下面重复给出。"
           "不要再读同一段：直接用这份内容继续任务；需要后面的内容就改 offset，或换 path。\n"),
    "en": ("[cached] This exact skill read (same id/name, path and offset) already ran earlier in this turn "
           "and the content is unchanged; it is repeated below. Do not read this page again: use it and "
           "continue the task, or read a different offset/path.\n"),
}

# #1051: tools that do not modify canvas shapes. wait_generation is intentionally excluded
# because a completed generation lands new image/video shapes on the canvas.
_NON_CANVAS_WRITE_TOOLS = frozenset({
    "get_canvas", "view_canvas", "view_video", "list_models", "brand_kits", "server_info",
    "ToolSearch", "tool_search", "read_skill", "list_skills", "memory_read", "read_memory",
    "web_search", "web_fetch", "search", "get_shape", "list_shapes",
    "update_plan", "ask_user", "confirm_plan", "memory", "skill", "focus",
})


def _restore_view_shape_ids(args: dict, text: str) -> dict:
    """Recover only an omitted shape: prefix explicitly present in this turn."""
    ids = args.get("ids")
    if not isinstance(ids, list) or not ids or "skill_image" in args:
        return args
    mentioned = {m[1]: m[0] for m in re.finditer(
        r"(?<![A-Za-z0-9_:./-])shape:([A-Za-z0-9_-]+)(?=$|[\s,;!?，。；！？、)\]}\x22\x27`]|\.(?=\s|$))", text,
    )}
    return {**args, "ids": [mentioned.get(i, i) if isinstance(i, str) else i for i in ids]}


def _view_canvas_key(name: str, args: dict) -> str:
    """Track whole-view zoom and exact regions for pixel crops."""
    if _tool_base(name) != "view_canvas":
        return ""
    ids = args.get("ids") if isinstance(args, dict) else None
    # A prior pixel preview has no color receipts for new sampling coordinates.
    if isinstance(args, dict) and "sample_points" in args:
        return ""
    # Installed files can change independently of the page, including under the same id and path.
    if isinstance(args, dict) and ("skill_image" in args or "skill_images" in args):
        return ""
    if isinstance(args, dict) and ("thumbnail_width" in args or "thumbnail_max_width" in args):
        return "pair:" + json.dumps(args, sort_keys=True, separators=(",", ":"))
    if (isinstance(args, dict) and ("tile_crops" in args or "tile_width" in args)
            and args.get("contact_sheet") is not True):
        return ""
    if isinstance(args, dict) and "html_viewport" in args:
        # A one-pixel difference can switch a CSS breakpoint at the same output size.
        return "html:" + json.dumps(args, sort_keys=True, separators=(",", ":"))
    if isinstance(args, dict) and args.get("contact_sheet"):
        limit = args.get("max_px", 1024)
        if type(limit) is not int or set(args) - {"ids", "max_px", "contact_sheet", "tile_crops", "tile_width"}:
            return ""
        key = [ids, min(limit, 2048)]
        if "tile_crops" in args:
            key.append(args["tile_crops"])
        if "tile_width" in args:
            key.append({"tile_width": args["tile_width"]})
        return "sheet:" + json.dumps(key, sort_keys=True, separators=(",", ":"))
    if isinstance(args, dict) and "crop" in args:
        if isinstance(args["crop"], dict) and "preview_width" in args["crop"] and "max_px" in args:
            return ""  # A conflicting explicit default must reach validation.
        return "crop:" + json.dumps(
            [ids, args["crop"], args.get("max_px", 1024)], sort_keys=True, separators=(",", ":"),
        )
    # Whole-page and grouped exports use the same long-side limit as a single shape.
    # The renderer looks up each ID verbatim. A bad ID must reach validation
    # instead of aliasing a valid group or the full-page preview.
    if ids is not None and (not isinstance(ids, list) or any(
            not isinstance(i, str) or not i or i != i.strip() for i in ids)):
        return ""
    targets = sorted(set(ids or []))
    limit = args.get("max_px", 1024) if isinstance(args, dict) else 1024
    if type(limit) is float and limit.is_integer():
        limit = int(limit)
    if type(limit) is not int:
        return ""
    size = max(1, min(2048, limit or 1024))
    return f"view:{size}:" + json.dumps(targets, separators=(",", ":"))


def _crop_readback(args: dict, reply: dict, image: str, *, review: bool):
    """Validate source geometry at any preview size. Fingerprint only full-resolution pixels."""
    from PIL import Image

    crop = args.get("crop")
    target = reply.get("id")
    if not isinstance(crop, dict) or not image.startswith("data:image/png;base64,"):
        return None
    if "skill_image" in args:
        ref = args["skill_image"]
        if (not isinstance(ref, dict) or reply.get("skill_image") != ref or target is not None
                or "ids" in args or not all(isinstance(ref.get(k), str) and ref[k] for k in ("id", "path"))):
            return None
        target = (ref["id"], ref["path"])
    elif (not isinstance(target, str) or not (target.startswith("shape:") or (review and _review_source(target)))
          or args.get("ids") != [target]):
        return None
    rect = {k: crop.get(k) for k in ("x", "y", "width", "height")}
    x, y, w, h = rect.values()
    sw, sh = reply.get("source_width"), reply.get("source_height")
    limit = args.get("max_px", 1024)
    if (not all(type(n) is int and 0 <= n < 2**53 for n in (x, y, w, h, sw, sh, limit))
            or min(w, h, limit) < 1 or x + w > sw or y + h > sh or reply.get("crop") != rect):
        return None
    if "preview_width" in crop:
        from ..api.mcp_tools.canvas import crop_preview_size
        try:
            limit = max(crop_preview_size(crop, crop["preview_width"]))
        except ValueError:
            return None
    # Match previewPixels in the browser, including Math.round on half pixels.
    scale = min(1, min(limit, 2048) / max(w, h))
    size = tuple(max(1, int(n * scale + 0.5)) for n in (w, h))
    if (reply.get("width"), reply.get("height")) != size:
        return None
    try:
        with Image.open(io.BytesIO(base64.b64decode(image.split(",", 1)[1], validate=True)), formats=["PNG"]) as png:
            if png.size != size:
                return None
            png.load()
            key = (target, sw, sh, x, y, w, h)
            if size != (w, h):
                return key, None, None
            from ..api.bot_media import similar_marks

            rgba = png.convert("RGBA")
            return key, hashlib.sha256(rgba.tobytes()).digest(), similar_marks(rgba, x, y) if review else None
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def _retained_views(previews) -> set[str]:
    """Count visible image slots per view. A sheet can cover several distinct keys."""
    from collections import Counter
    counts = Counter(k for keys, _ in previews for k in keys)
    return {key for key, count in counts.items() if not key.startswith("pair:") or count >= 2}


def _already_viewed(key: str, viewed: Optional[set], *, exact_scale: bool = False) -> bool:
    """Allow half and full size checks without resending pixels for small zoom changes."""
    if not key or not viewed:
        return False
    if key in viewed:
        return True
    if exact_scale or not key.startswith("view:"):
        return False
    _, size, target = key.split(":", 2)
    for previous in viewed:
        if previous.startswith("view:"):
            _, prior, other = previous.split(":", 2)
            if target == other and int(size) < 2 * int(prior) and int(prior) < 2 * int(size):
                return True
    return False


def _review_batches(images: list[str], *, overlap: bool = True) -> list[dict]:
    """Keep adjacent delivered images together, including across sheet boundaries."""
    if not images:
        return []
    # With a shared tile we distribute transitions (five per sheet).
    # A tight receipt can still use the original six independent slots.
    shared = int(overlap and len(images) > 6)
    units = len(images) - shared
    capacity = 6 - shared
    count = (units + capacity - 1) // capacity
    size, extra = divmod(units, count)
    steps = []
    start = 0
    for i in range(count):
        end = start + shared + size + (i >= count - extra)
        args: dict = {"ids": images[start:end]}
        if end - start > 1:
            args["contact_sheet"] = True
        if shared and end - start > 4:
            # Three columns instead of two. Keep the same 512px tile budget.
            args["max_px"] = 1536
        steps.append({"name": "view_canvas", "arguments": args})
        start = end - shared
    return steps


# Only retain the canvas handles sent in this turn. A role describes a request,
# not proof that the provider used a particular image or preserved its contents.
_ReviewInputs = dict[str, tuple[list[str], list[str]] | None]


def _canvas_handle(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"shape:[A-Za-z0-9_-]{1,128}", value))


def _remember_review_inputs(index: _ReviewInputs, args: dict, raw: str) -> None:
    data = _json_obj(raw) or {}
    jobs = data.get("ids")
    if not isinstance(jobs, list) or len(jobs) != 1 or not _canvas_handle(jobs[0]):
        return
    job = jobs[0]
    # Never reassign a recycled job ID, even when the second call had no refs.
    duplicate = job in index
    index[job] = None
    if (duplicate or data.get("review_inputs_unverified") or data.get("error") or data.get("cancelled")
            or data.get("submitted") is False
            or data.get("started") is False or data.get("generation_succeeded") is False
            or data.get("status") not in (None, "submitted", "running", "done")):
        return
    refs = args.get("refs", [])
    modes = args.get("ref_modes", [])
    if not isinstance(refs, list) or not isinstance(modes, list) or len(refs) > 5:
        return
    if modes and (len(modes) != len(refs) or any(m not in ("content", "style", "composition") for m in modes)):
        return
    ids = ([args["base"]] if args.get("base") else []) + refs
    if (not 1 <= len(ids) <= 5 or not all(map(_canvas_handle, ids))
            or job in ids or len(set(ids)) != len(ids)):
        return
    roles = (["base"] if args.get("base") else []) + (modes or ["reference"] * len(refs))
    index[job] = ids, roles


def _review_comparison(data: dict, index: _ReviewInputs, outputs: list[str], lang: str) -> str | None:
    """One shared reference set, one distinct placed image per submitted job."""
    rows = data["results"]
    if len(rows) != len(outputs) or not 1 <= len(outputs) <= 5:
        return None
    # outputs are deduplicated in receipt order. Reject ambiguous joins rather
    # than guessing a source from submission order or the first visible shape.
    jobs = set()
    shared = None
    for row, output in zip(rows, outputs):
        if not isinstance(row, dict):
            return None
        job = row.get("id")
        if (not _canvas_handle(job) or job in jobs or row.get("job_id", job) != job
                or type(row.get("delivered")) is not int or row["delivered"] != 1
                or row.get("generation_succeeded") is not True or row.get("cancelled") or row.get("error")
                or row.get("shapes") != [output] or row.get("shape_id", output) != output
                or not _canvas_handle(output)):
            return None
        inputs = index.get(job)
        if not inputs or (shared and shared != inputs):
            return None
        jobs.add(job)
        shared = inputs
    ids, roles = shared
    tiles = ids + outputs
    if len(tiles) > 6 or len(set(tiles)) != len(tiles) or not jobs.isdisjoint(tiles):
        return None
    args = {"ids": tiles, "contact_sheet": True}
    if len(tiles) > 4:
        args["max_px"] = 1536  # Three columns, same per-tile budget as review_next.
    hint = (
        " 需对照时可改用 review_compare，按 review_roles 核对当前画布。用途来自请求，非保真证明。"
        "延展前逐张对照原件与设计稿，分清必须保留的细节和允许的变化。核对可见连接、间距和方向，"
        "不要把反复出现的偏差当作保真。美感另评。看不到参考时仅查成品，保真待验。"
        if lang == "zh" else
        " If comparison is needed, use review_compare instead. review_roles are requested uses, not proof. "
        "Before extending, compare each output to its sources. Separate required features from allowed changes. "
        "Check visible connections, gaps and orientation. Repeated drift is not fidelity. Judge aesthetics separately. "
        "If references are unavailable, inspect only the output and leave fidelity unverified."
    )
    compared = dict(data, review_hint=data["review_hint"] + hint, review_roles=roles + ["output"] * len(outputs),
                    review_compare={"name": "view_canvas", "arguments": args})
    # The source sheet and the standalone output are alternative reads. Upgrade only
    # the latter, keeping the original comparison intact if both hints do not fit.
    if len(outputs) == 1 and (paired := _paired_review(compared, rows[0], outputs[0], lang)):
        return paired
    packed = json.dumps(compared, ensure_ascii=False, separators=(",", ":"))
    return packed if len(packed) <= TOOL_RESULT_CAP else None


def _paired_review(data: dict, row: dict, output: str, lang: str) -> str | None:
    """Suggest two views only for a single confirmed raster with room for both scales."""
    if (row.get("shapes") != [output] or not _canvas_handle(output)
            or row.get("generation_succeeded") is not True or row.get("cancelled") or row.get("error")
            or type(row.get("delivered")) is not int or row["delivered"] != 1):
        return None
    # The caller has validated delivered_size. max_px limits the long side, even in portrait.
    size = row["delivered_size"]
    width, height = size["width"], size["height"]
    edge = max(width, height)
    limit = 1280
    rendered_width = width * min(limit, edge) // edge
    if edge < 1024 or rendered_width < 640:
        return None
    args = dict(ids=[output], thumbnail_max_width=min(384, rendered_width // 2), max_px=limit)
    hint = (
        " 单看成品时，单独调用一次 review_next，用户指定尺寸优先。按实际返回尺寸审图。先看缩略图能辨出什么，"
        "再查整图。物理效果先按形态和周围反应判断像什么，再对照简报与来源。如有其他合理解读，指出可见依据及尺寸。分开说明小图看不清的细节。"
        if lang == "zh" else
        " For the output alone, use review_next in its own round. Prefer user-specified sizes. Check actual sizes. "
        "Identify what reads in the thumbnail if present, then check the overview. For physical effects, "
        "identify what the form and its surroundings suggest before checking the brief and origin. "
        "If another reading is plausible, name the cue and size. Flag details visible only at larger size."
    )
    paired = dict(data, review_next={"name": "view_canvas", "arguments": args},
                  review_hint=data["review_hint"] + hint)
    packed = json.dumps(paired, ensure_ascii=False, separators=(",", ":"))
    return packed if len(packed) <= TOOL_RESULT_CAP else None


def _append_wait_refs_hint(raw: str, lang: str = "en", *, review: bool = False,
                           review_inputs: Optional[_ReviewInputs] = None) -> str:
    """#1051: when wait_generation places new shapes on canvas, attach a general refs_hint in JSON."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    if not isinstance(data, dict) or data.get("status") != "done" or data.get("refs_hint"):
        return raw
    results = data.get("results")
    if not isinstance(results, list):
        return raw
    placed: list[str] = []
    images: list[str] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        if (item.get("status") != "done" or item.get("placed") is False
                or item.get("generation_succeeded") is False):
            continue
        # A job ID can look like a shape ID even when its output has left the canvas.
        shapes = item.get("shapes")
        if not isinstance(shapes, list):
            continue
        # waitResults only supplies delivered_size for confirmed raster image assets.
        size = item.get("delivered_size")
        previewable = (review and item.get("placed") is True and isinstance(size, dict)
                       and all(type(size.get(k)) is int and size[k] > 0 for k in ("width", "height")))
        for sid in shapes:
            if not isinstance(sid, str) or not re.fullmatch(r"shape:\S+", sid):
                continue
            if sid not in placed:
                placed.append(sid)
            if previewable and sid not in images:
                images.append(sid)
    if not placed:
        return raw
    # A batch has no implicit hero. Point to the full receipt instead of
    # repeating an arbitrary prefix of IDs for large sets.
    ids_str = ", ".join(placed) if len(placed) <= 6 else ("见完整 results" if lang == "zh" else "see full results")
    data["review_hint"] = (
        "这里只确认交付，未返回成品像素。未看到成品或审核关闭时，只报件数和放置状态，不描述画面，"
        "不把提示词当作实测结果。预览失败请明确说未能核实，不要重做。"
        if lang == "zh" else
        "Delivery receipt only, no output pixels. Without a preview or with review off, report only count "
        "and placement. Do not describe the prompt as observed. If preview fails, say it is unverified. "
        "Do not regenerate for review."
    )
    data["refs_hint"] = (
        f"画布元素 {ids_str}。如果下一步 quote_plan / generate_image 是该设计的后续视角、背面、细节图或生活场景延展，"
        "按用户指定的用途在 arguments.refs 中仅传入已核实的图片 ID，保留所需原始参考。"
        "顺序不代表选中，已有审图冲突只影响依赖该细节的步骤。"
        if lang == "zh" else
        f"Placed shape id(s): {ids_str}. If your next quote_plan / generate_image is a follow-up view, "
        "back panel, detail shot, or scene extension, match only verified image IDs to the requested roles in "
        "arguments.refs and retain required original references. Order does not imply selection. "
        "A review conflict affects only steps relying on that detail."
    )
    if images:
        first, *remaining = _review_batches(images)
        data["review_next"] = first
        if remaining:
            data["review_more"] = remaining
        receipt_hint = data["review_hint"]
        data["review_hint"] += (
            " 如允许，按 review_next、review_more（如有）的顺序只读核对尚未看过的成品，说明未核实项。"
            if lang == "zh" else
            " If allowed, check unseen outputs against the brief in order using review_next "
            "then review_more if present. Flag unverified items."
        )
        # Establish the normal delivery receipt first. Long prompts may already
        # have been omitted, but never drop extra fields to fit a comparison.
        suggested = json.dumps(data, ensure_ascii=False)
        if len(suggested) > TOOL_RESULT_CAP:
            suggested = _compact_wait_result(suggested)
            if suggested and review_inputs:
                data = json.loads(suggested)
        if suggested:
            if review_inputs and (comparison := _review_comparison(data, review_inputs, images, lang)):
                return comparison
            if len(results) == 1 and len(images) == 1:
                return _paired_review(data, results[0], images[0], lang) or suggested
            return suggested
        if len(images) > 1:
            # The action and the actual job bindings matter more than the long examples.
            brief = dict(data, refs_hint=(
                "按用途保留原参考，顺序不代表选中。" if lang == "zh" else
                "Keep required refs by role. Order does not imply selection."
            ), review_hint=(
                "无成品像素。获准后按顺序审图，说明未核实项，不为审图重做。" if lang == "zh" else
                "No pixels. If allowed, review in order. Flag unseen items. No retries for review."
            ))
            if packed := _compact_wait_result(json.dumps(brief, ensure_ascii=False)):
                return packed
            if remaining:
                # Retain every sheet when size notices leave little space.
                brief["refs_hint"] = "顺序不代表选中。" if lang == "zh" else "Order ≠ selection."
                brief["review_hint"] = "仅审图，勿重做。" if lang == "zh" else "No retries for review."
                if packed := _compact_wait_result(json.dumps(brief, ensure_ascii=False)):
                    return packed
                # Preserve full coverage and the size notices before overlap.
                first, *remaining = _review_batches(images, overlap=False)
                separate = dict(brief, review_next=first, review_more=remaining)
                if packed := _compact_wait_result(json.dumps(separate, ensure_ascii=False)):
                    return packed
                # Before dropping the review plan, express redundant IDs once.
                if folded := _fold_wait_ids(brief):
                    if packed := _compact_wait_result(json.dumps(folded, ensure_ascii=False)):
                        return packed
                    del folded["review_next"], folded["review_more"]
                    folded["review_hint"] = (
                        "如允许，按序用 view_canvas 每批看至多六张，相邻批共用一张。勿重做。" if lang == "zh" else
                        "If allowed, use view_canvas in order, up to six per batch. Overlap by one. No retries."
                    )
                    if packed := _compact_wait_result(json.dumps(folded, ensure_ascii=False)):
                        return packed
        data.pop("review_more", None)
        del data["review_next"]
        data["review_hint"] = receipt_hint
    annotated = json.dumps(data, ensure_ascii=False)
    if len(annotated) <= TOOL_RESULT_CAP:
        return annotated
    # Even the basic reference hint is optional. Let the normal result cap handle
    # the original batch if adding guidance would break an otherwise valid reply.
    return _compact_wait_result(annotated) or raw


_VIEW_CANVAS_UNCHANGED_NOTE = {
    "zh": "[unchanged] 相同预览请求已跳过。没有重新读取像素。请勿重复请求，看不清的细节标为未核实。",
    "en": ("[unchanged] Duplicate preview skipped. No pixels were read again. "
           "Do not repeat this request. Leave unclear details unverified."),
}
_VIEW_CANVAS_SIMILAR_NOTE = {
    "zh": "[unchanged] 已有相近尺寸的预览，本次未重新取图。只按已有画面和实际尺寸判断，勿微调 max_px 重试。",
    "en": ("[unchanged] A similar preview is available. This request returned no new pixels. "
           "Use only the pixels and dimensions already shown. Do not retry by tweaking max_px."),
}
_VIEW_CANVAS_DETAIL_HINT = {
    "zh": (" 如仍允许审图且关键细节不清，可只读查看一次局部。用 crop 看一处，或用 contact_sheet=true "
           "和按 ids 排列的 tile_crops 比较多处。"),
    "en": (" If further review is permitted and a key detail is unclear, inspect it once with a read-only crop. "
           "For comparison use contact_sheet=true with tile_crops in ids order."),
}


def _canvas_page(text: str, offset: int) -> str | None:
    """Fit whole layer records in the planner budget without skipping the remaining browser batch."""
    try:
        scene = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(scene, dict) or "page" not in scene or not isinstance(scene.get("shapes"), list):
        return None
    if isinstance(offset, float) and offset.is_integer():
        offset = int(offset)
    if type(offset) is not int or offset < 0:
        return None

    def encode(data):
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    # On oversized replies prioritize complete shape records over cross-record hints.
    # Pagination can remove one side of a pair.
    scene.pop("text_box_overlaps", None)
    shapes = scene.pop("shapes")
    # Large selections or page lists must not crowd out the first layer.
    first_page = {**scene, "shapes": shapes[:1]}
    if len(shapes) > 1:
        first_page.update(truncated=True, next_offset=offset + 1)
    if len(encode(first_page)) > TOOL_RESULT_CAP:
        scene = {key: scene[key] for key in ("page", "truncated", "next_offset") if key in scene}
        scene["metadata_omitted"] = True
    batch = []
    for i, shape in enumerate(shapes):
        page = {**scene, "shapes": batch + [shape]}
        if i + 1 < len(shapes):
            page.update(truncated=True, next_offset=offset + i + 1)
        if len(encode(page)) > TOOL_RESULT_CAP:
            if batch:
                break
            if not isinstance(shape, dict):
                return None
            shape = {key: shape[key] for key in ("id", "type", "kind", "frame", "x", "y", "width", "height") if key in shape}
            shape["details_omitted"] = True
        batch.append(shape)
    if len(batch) < len(shapes):
        scene.update(truncated=True, next_offset=offset + len(batch))
    out = encode({**scene, "shapes": batch})
    return out if len(out) <= TOOL_RESULT_CAP else None


def _fold_wait_ids(data: dict) -> Optional[dict]:
    """Replace exact #1072 aliases with one mapping, keeping every canonical binding."""
    rows = data["results"]
    if len(rows) < 2 or "id_aliases" in data:
        return None
    for row in rows:
        if not (isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"]
                and row.get("job_id") == row["id"]
                and isinstance(row.get("shape_id"), str) and row["shape_id"].startswith("shape:")
                and row.get("shapes") == [row["shape_id"]]):
            return None
    return {**data, "id_aliases": {"job_id": "id", "shape_id": "shapes[0]"},
            "results": [{k: v for k, v in row.items() if k not in ("job_id", "shape_id")} for row in rows]}


def _compact_wait_result(text: str, *, fold_ids: bool = False) -> Optional[str]:
    """Keep the whole batch parseable for model, placement and goal checks."""
    data = _json_obj(text)
    if not data or not isinstance(data.get("results"), list):
        return None
    packed = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(packed) <= TOOL_RESULT_CAP:
        return packed
    # The original prompts are already in the tool calls. Keep labels, job/shape
    # bindings, failures, review hints and delivered sizes for every result.
    for item in data["results"]:
        if isinstance(item, dict) and isinstance(item.get("prompt"), str):
            del item["prompt"]
            item["prompt_omitted"] = True
    packed = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(packed) <= TOOL_RESULT_CAP:
        return packed
    # When every row omitted its prompt, say it once for the entire batch.
    rows = data["results"]
    if len(rows) > 1 and all(isinstance(row, dict) and row.get("prompt_omitted") is True for row in rows):
        data["prompts_omitted"] = True
        for row in rows:
            del row["prompt_omitted"]
    # Size notices already include the measured dimensions. Only discard the
    # stock success explanation from waitResults, never the notice or a custom note.
    for item in data["results"]:
        if (isinstance(item, dict) and item.get("status") == "done" and item.get("size_info")
                and item.get("placed") is True and item.get("generation_succeeded") is True
                and item.get("note") == (
                    f"{item.get('delivered')} image(s) generated and placed on the canvas: report this as a success "
                    "with the image delivered. size_info is a neutral note you may pass on as is.")):
            del item["note"]
    packed = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(packed) <= TOOL_RESULT_CAP:
        return packed
    folded = _fold_wait_ids(data) if fold_ids else None
    if not folded:
        return None
    packed = json.dumps(folded, ensure_ascii=False, separators=(",", ":"))
    return packed if len(packed) <= TOOL_RESULT_CAP else None


def cap_tool_result(text: str, name: str, args: dict, lang: str) -> str:
    """#960: keep the head, but say the tail is missing and how to fetch it.

    A head-only cut used to end with a bare `…[truncated N chars]`, so the model could
    mistake it for the full text (e.g. a skill's card spec in the dropped tail).
    """
    if len(text) <= TOOL_RESULT_CAP:
        return text
    if _tool_base(name) == "wait_generation":
        packed = _compact_wait_result(text, fold_ids=True)
        if packed is not None:
            return packed
    if _tool_base(name) == "get_canvas":
        page = _canvas_page(text, (args or {}).get("offset", 0))
        if page is not None:
            return page
    dropped = len(text) - TOOL_RESULT_CAP
    zh = lang == "zh"
    base = _tool_base(name)
    if base == "skill" and str((args or {}).get("action") or "").lower() == "read":
        selectors = " ".join(f"{key}={json.dumps(args[key], ensure_ascii=False)}"
                             for key in ("id", "name", "path") if args.get(key))
        hint = (f"…[truncated {dropped} chars: 这不是完整结果，尾部没有返回，不能当作全文。"
                f"用 skill action=\"read\" {selectors}，加 offset=<已读到的字符数> 和 limit=2500 分段继续读。]"
                if zh else
                f"…[truncated {dropped} chars: this is NOT the complete result; the tail was dropped, so do not "
                f"treat it as the full text. Continue in pages with skill action=\"read\" {selectors}, "
                f"offset=<chars already read> and limit=2500.]")
    else:
        hint = (f"…[truncated {dropped} chars: 这不是完整结果，尾部没有返回；不要把它当成全文。"
                "请缩小查询范围（分页、ids 或更具体的参数）后重试。"
                if zh else
                f"…[truncated {dropped} chars: this is NOT the complete result; the tail was dropped, so do not "
                "treat it as the full text. Make the call narrower (page, ids or more specific arguments) and retry.")
    return text[:TOOL_RESULT_CAP] + f"\n{hint}"


def _step_label(name: str, args: dict, lang: str) -> str:
    zh = lang == "zh"
    base = re.sub(r"^mcp__\w+__", "", name or "")
    if base == "generate_image":
        try:
            from ..api.multi_angle import quote_step_label
            preview = quote_step_label(args or {}, lang)
            if preview:
                return preview
        except ImportError:
            pass
    if base == "skill":
        ref = str(args.get("name") or args.get("id") or "").strip()
        if str(args.get("action") or "").lower() == "read" and ref:
            return f"读取技能：{ref}" if zh else f"Read skill: {ref}"
    pair = _STEP_LABELS.get(base)
    if pair:
        return pair[0] if zh else pair[1]
    return "其他步骤" if zh else "Other step"


class LlmHttpError(RuntimeError):
    """A non-2xx answer; keeps the status and Retry-After for the retry policy (#232)."""

    def __init__(self, status: int, text: str, retry_after: Optional[float] = None) -> None:
        super().__init__(f"HTTP {status}: {text[:300]}")
        self.status = status
        self.body = text or ""  # #493: full text, the overflow guard reads the window from it
        self.retry_after = retry_after


def _retry_after(value: Optional[str]) -> Optional[float]:
    try:
        return max(0.0, float(str(value).strip())) if value else None
    except ValueError:
        return None


def _tool_base(name: str) -> str:
    return re.sub(r"^mcp__\w+__", "", name or "")


_KNOWN_TOOLS = frozenset((*CORE_MCP_TOOLS, QUOTE_TOOL))
_NATIVE_EXCLUDED = PAID_TOOLS | {QUOTE_TOOL, "list_models", "wait_generation"}


def _native_turn(turn: TurnRequest) -> bool:
    return getattr(turn, "native_follow_up", False) or has_native_lock(
        getattr(turn, "user_text", ""), getattr(turn, "goal_text", ""))


def _known_tool(name: str) -> bool:
    return _tool_base(name) in _KNOWN_TOOLS


def _json_obj(text: str) -> Optional[dict]:
    body = text or ""
    for prefix in ("[tool error] ", "[error] "):
        if body.startswith(prefix):
            body = body[len(prefix):]
            break
    try:
        data = json.loads(body)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _payload_failed(data: dict) -> bool:
    """A model run failed. A declined confirm or an explicit same-model refusal is not one."""
    status = str(data.get("status") or "")
    if status in ("declined", "cancelled") or data.get("cancelled") or data.get("same_model_retry") is False:
        return False
    if status in ("failed", "error"):
        return True
    err = data.get("error")
    if not err or status in ("done", "running"):
        return False
    blob = str(err)
    return bool(data.get("model") or data.get("model_choice") or _MODEL_FAIL_RE.search(blob))


def _result_error_kind(text: str) -> Optional[str]:
    """#872: WaveSpeed/UI error kind from a tool result payload, if present."""
    data = _payload_of(text or "") or _json_obj(text or "")
    if not isinstance(data, dict):
        return None
    err = data.get("error")
    if isinstance(err, dict) and err.get("kind"):
        return str(err.get("kind"))
    if data.get("ws_kind"):
        return str(data.get("ws_kind"))
    # history-style execution_error
    status = data.get("status") if isinstance(data.get("status"), dict) else {}
    msgs = status.get("messages") if isinstance(status, dict) else None
    if isinstance(msgs, list) and msgs and isinstance(msgs[0], (list, tuple)) and len(msgs[0]) > 1:
        info = msgs[0][1]
        if isinstance(info, dict) and info.get("ws_kind"):
            return str(info.get("ws_kind"))
    return None



def _fallback_blocked_payload(text: str) -> bool:
    """True when the tool result says the primary was left unresolved at JOB_TIMEOUT."""
    if re.search(r'"fallback_blocked"\s*:\s*true', text or "", re.I):
        return True
    data = _payload_of(text) or _json_obj(text)
    if not isinstance(data, dict):
        return False
    if data.get("fallback_blocked") is True:
        return True
    err = data.get("error")
    if isinstance(err, dict) and err.get("fallback_blocked") is True:
        return True
    # history-style execution_error from poll/_fail
    for key, entry in list(data.items()):
        if not (isinstance(key, str) and key.startswith("ws:") and isinstance(entry, dict)):
            continue
        status = entry.get("status") if isinstance(entry.get("status"), dict) else {}
        for msg in status.get("messages") or []:
            if isinstance(msg, (list, tuple)) and len(msg) > 1 and isinstance(msg[1], dict):
                if msg[1].get("fallback_blocked") is True:
                    return True
    return False


def model_call_failed(name: str, args: dict, text: str) -> Optional[str]:
    """The model id that failed, '' when the payload omits it, or None when this is not a model failure.

    '' means the caller should use the id from the call that started the job. A cost-confirm
    decline and a paid-guard refusal are not model failures, so they never switch models.
    #706: a generate_image that never submitted (quote only, model refusal) is not a failed
    model run — do not silently switch models and submit again.
    """
    base = _tool_base(name)
    if _fallback_blocked_payload(text or ""):
        return None  # #872: total JOB_TIMEOUT cap, original still unresolved — no Flare
    if base == "generate_image" and _submit_charge(text) == "possibly_billed":
        return None  # #1144: the original submit may still complete or incur a charge.
    if "没有提交" in (text or "") or "did not submit" in (text or "").lower():
        return None
    if base not in _FALLBACK_TOOLS and base != "wait_generation":
        return None
    if _CANCEL_RE.search(text or "") or _GUARD_RE.search(text or ""):
        return None
    data = _json_obj(text or "")
    if base == "wait_generation":
        if not isinstance(data, dict):
            return None
        bad = [r for r in data.get("results") or []
               if isinstance(r, dict) and r.get("status") == "error" and not r.get("cancelled")]
        if not bad:
            return None
        return str(bad[0].get("model") or "")
    failed = isinstance(data, dict) and _payload_failed(data)
    if not failed and ((text or "").startswith("[tool error]") or (text or "").startswith("[error]")):
        failed = _MODEL_FAIL_RE.search(text or "") is not None
    if not failed:
        return None
    if isinstance(data, dict):
        mc = data.get("model_choice") if isinstance(data.get("model_choice"), dict) else {}
        found = mc.get("model") or data.get("model") or ""
        if found:
            return str(found)
    return str((args or {}).get("model") or (args or {}).get("edit_model") or "")


_QUOTE_KEYS = ("price", "quote", "quoted", "confirm_usd")
_REFUSE_RE = re.compile(
    r"moderation|content policy|content_policy|safety system|refused by the model|model refused|"
    r"拒绝|审核未通过|敏感内容|违规",
    re.I,
)
_NOT_SUBMIT_RE = re.compile(
    r"not submitted|did not submit|nothing ran|nothing was submitted|"
    r"blocked before submitting|没有提交|未提交|没有生成|未发出",
    re.I,
)
_TASK_FAILED_RE = re.compile(r"task failed|任务没能完成|WaveSpeed task", re.I)


def _payload_of(text: str) -> Optional[dict]:
    """JSON object in a tool result, including one wrapped as `[tool error] ...`."""
    body = text or ""
    for prefix in ("[tool error] ", "[error] "):
        if body.startswith(prefix):
            body = body[len(prefix):]
            break
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _generation_submitted(data: dict) -> bool:
    if data.get("submitted") is True:
        return True
    ids = data.get("ids")
    if isinstance(ids, list) and any(str(i).strip() for i in ids if i is not None):
        return True
    if data.get("id") and not data.get("error") and data.get("submitted") is not False and data.get("started") is not False:
        status = str(data.get("status") or "")
        if status not in ("failed", "error", "declined", "cancelled", "quoted"):
            return True
    return False


def _why_not_submitted(data: Optional[dict], raw: str, lang: str, *, quote: bool, empty: bool) -> str:
    if empty:
        return "工具没有返回任何结果" if lang == "zh" else "the tool returned nothing"
    if quote:
        return "只返回了报价，没有进入提交" if lang == "zh" else "only a price quote came back; nothing was submitted"
    bits = []
    if isinstance(data, dict):
        for key in ("user_message", "error", "note", "message"):
            val = data.get(key)
            if isinstance(val, dict):
                val = val.get("zh") or val.get("en") or ""
            if isinstance(val, str) and val.strip():
                bits.append(val.strip())
                break
    text = bits[0] if bits else (raw or "").strip()
    text = re.sub(r"^\[(?:tool error|error)\]\s*", "", text)
    text = re.sub(r"^(?:ValueError|TypeError|KeyError):\s*", "", text).strip()
    if len(text) > 240:
        text = text[:240] + "…"
    if text:
        return text
    return "没有说明原因" if lang == "zh" else "no reason was given"


def explain_unsubmitted(name: str, text: str, lang: str) -> Optional[tuple[str, str]]:
    """#706: generate_image that did not submit. (agent text, user notice), or None when it did.

    Quote-only, a model/content refusal, an empty result, and an explicit "not submitted" are
    told to the agent and the user. A user cancel already has its own copy. A WaveSpeed task
    that failed after submit stays on the #421 path (model fallback may ask).
    """
    if _tool_base(name) != "generate_image":
        return None
    # #994: exact owned ratio errors expose no packet, relay instruction or
    # exception prefix. The tool's error state still records the refusal.
    ratio_copy = ratio_refusal_display(text or "", lang)
    if ratio_copy is not None:
        return ratio_copy, ""
    raw = text or ""
    if _CANCEL_RE.search(raw):
        return None
    data = _payload_of(raw)
    if isinstance(data, dict) and _generation_submitted(data):
        return None
    if _submit_charge(raw) == "possibly_billed":
        why = _why_not_submitted(data, raw, lang, quote=False, empty=False)
        unresolved = isinstance(data, dict) and data.get("status") == "unknown"
        if lang == "zh":
            notice = (f"未能确认图像生成结果，扣费情况未知。请先查看画布与任务记录。详情：{why}" if unresolved
                      else f"生成图像失败。是否已扣费未知，可能已扣费。原因：{why}")
            instruction = "请告诉用户，要重试必须重新确认。"
        else:
            notice = (f"Image generation and billing are unconfirmed. Check the canvas and task history first. Details: {why}"
                      if unresolved else f"Image generation failed. Billing is unknown and it may have been charged. Reason: {why}")
            instruction = "Tell the user that a retry requires their confirmation."
        return f"[tool error] {notice} {instruction}", notice
    blob = raw
    if isinstance(data, dict) and data.get("error"):
        blob = f"{raw}\n{data.get('error')}"
    if _TASK_FAILED_RE.search(blob) and not _REFUSE_RE.search(blob):
        return None
    quote = isinstance(data, dict) and not data.get("error") and any(k in data for k in _QUOTE_KEYS)
    refused = _REFUSE_RE.search(blob) is not None
    explicit = _NOT_SUBMIT_RE.search(raw) is not None or (
        isinstance(data, dict) and (data.get("submitted") is False or data.get("started") is False))
    empty = not raw.strip()
    if not (quote or refused or explicit or empty):
        return None
    lk = "zh" if lang == "zh" else "en"
    why = _why_not_submitted(data, raw, lk, quote=quote, empty=empty)
    if lk == "zh":
        agent = ("[tool error] 生成图像没有提交，未扣费。原因：" + why
                 + "。请把这个原因原文告诉用户，不要用相同参数再次调用 generate_image。")
        user = f"生成图像没有提交，未扣费。原因：{why}"
    else:
        agent = ("[tool error] generate_image did not submit and nothing was charged. Reason: " + why
                 + ". Tell the user this reason and do not call generate_image again with the same arguments.")
        user = f"The image was not submitted and nothing was charged. Reason: {why}"
    return agent, user


def identical_stop_detail(name: str, args: dict, lang: str) -> str:
    """#706: the sentence the user sees when the 4th identical call is blocked. No done-list; stop_text adds it."""
    label = _step_label(name, args or {}, lang)
    if lang == "zh":
        return (f"同一工具「{label}」用相同参数连续超过 3 次，第 4 次已拦截，任务停止，"
                "未继续执行，也未继续扣费。")
    return (f"The same tool ({label}) was called with the same arguments more than 3 times in a row. "
            "The 4th call was blocked and the task stopped; nothing further ran or was charged.")


def _remember_generation(gens: dict, name: str, args: dict, text: str) -> None:
    base = _tool_base(name)
    if base not in _FALLBACK_TOOLS or (text or "").startswith(("[tool error]", "[error]")):
        return
    data = _json_obj(text)
    if not isinstance(data, dict) or data.get("error") or data.get("cancelled"):
        return
    if str(data.get("status") or "") in ("failed", "error", "declined", "cancelled"):
        return
    mc = data.get("model_choice") if isinstance(data.get("model_choice"), dict) else {}
    model = str(mc.get("model") or data.get("model") or "")
    call = {k: v for k, v in (args or {}).items() if k != "fallback_for"}
    for gid in data.get("ids") or []:
        if gid:
            gens[str(gid)] = {"name": base, "args": call, "model": model}


def _cost_block_note(failed: str, target: str, lang: str) -> str:
    zh = f"未改用备用模型 {target}：再提交会超出本轮费用规则，没有用 {failed} 再次提交。"
    en = (f"Did not switch to {target}: another submit would exceed this turn's cost rules, "
          f"so {failed} was not submitted again.")
    return f"{zh} / {en}" if lang == "zh" else f"{en} / {zh}"


def _no_switch_note(failed: str, target: str, lang: str) -> str:
    zh = f"没有同意换模型，所以没有改用 {target}，也没有用 {failed} 再次提交。"
    en = f"The switch was not accepted, so {target} was not used and {failed} was not submitted again."
    return f"{zh} / {en}" if lang == "zh" else f"{en} / {zh}"


def _retry_kind(exc: BaseException) -> str:
    """'timeout' | '429' | '5xx' for a retryable LLM failure, '' otherwise."""
    if isinstance(exc, asyncio.TimeoutError):
        return "timeout"
    if isinstance(exc, LlmHttpError):
        if exc.status == 429:
            return "429"
        if 500 <= exc.status < 600:
            return "5xx"
    return ""


def _done_items(done: list[str], zh: bool) -> str:
    counts: dict[str, int] = {}
    for label in done:
        counts[label] = counts.get(label, 0) + 1
    items = [n + (f" ×{c}" if c > 1 else "") for n, c in counts.items()]
    if zh:
        return "已完成：" + ("、".join(items) if items else "无")
    return "Done so far: " + (", ".join(items) if items else "nothing") + "."


def _with_done(head: str, done: list[str], lang: str) -> str:
    """One line for the red error notice: what happened + the steps already done (no line breaks)."""
    zh = lang == "zh"
    return head + ("" if zh else " ") + _done_items(done, zh)


def _step_limit_summary(done: list[str], limit: int, lang: str = "zh") -> str:
    return _with_done(_STEP_LIMIT_TEXT["zh" if lang == "zh" else "en"].format(n=limit), done, lang)


def _llm_fail_summary(kind: str, exc: BaseException, done: list[str], lang: str = "zh") -> str:
    from .llm_call_guard import max_attempts
    status = getattr(exc, "status", "")
    head = _LLM_FAIL_TEXT[kind]["zh" if lang == "zh" else "en"].format(
        r=_LLM_RETRIES, n=max_attempts(), status=status)
    return _with_done(head, done, lang)


def max_steps_from(value: object, default: int = _MAX_ITERATIONS) -> int:
    try:
        n = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    lo, hi = _MAX_STEPS_RANGE
    return min(hi, max(lo, n)) if n > 0 else default


def _stop_summary(done: list[str], lang: str = "zh") -> str:
    """One line: shown in the chat panel's error notice (no line breaks)."""
    zh = lang == "zh"
    counts: dict[str, int] = {}
    for label in done:
        counts[label] = counts.get(label, 0) + 1
    items = [n + (f" ×{c}" if c > 1 else "") for n, c in counts.items()]
    if zh:
        return (_REPEAT_STOP_TEXT["zh"] + "已完成："
                + ("、".join(items) if items else "无") + "。")
    return (_REPEAT_STOP_TEXT["en"] + " Done so far: "
            + (", ".join(items) if items else "nothing") + ".")


_THINK_RE = re.compile(r"(?:<think>|^)([\s\S]*?)</think>|<think>([\s\S]*)$")

# #235: built-in agent only. External CLIs keep AGENT_GUIDE unchanged (#238).
_PLAN_QUOTE_RULE = (
    "Multi-step paid task: when the task needs two or more paid generations, "
    "call update_plan, then quote_plan, before any paid tool. quote_plan steps "
    "are {text, tool, model, arguments} for every paid step, using only the "
    "selected model (do not include a fallback model). quote_plan estimates the "
    "total and does not generate or charge. If it asks the user, wait. If they "
    "decline, stop and do not retry. If it says to start, call each paid tool "
    "with the same arguments. When a step is a follow-up view, back panel, detail shot, "
    "or scene extension of an image already placed on the canvas, include that placed shape id "
    "in steps[].arguments.refs so quote_plan prices the image-edit model and the subsequent "
    "generate_image uses the same refs. A staged task is quoted one segment at a time: "
    "quote only the paid steps you will run now (for example a moodboard), and "
    "quote the next segment after the user answers the card that depends on it. "
    "A single paid generation does not use quote_plan. "
    "Do not tell the user a per-step or running cost; the confirm card is the "
    "only cost display, and only when the total reaches the threshold."
)
_SYSTEM_PROMPT = AGENT_GUIDE + "\n\n" + _PLAN_QUOTE_RULE + "\n\n" + _ASK_CARD_LANG_RULE + "\n\n" + _REPLY_LANG_FIRST_RULE


def system_prompt_for_turn(goal_text: str = "", ui_lang: str = "", *, native_artboard: bool = False) -> str:
    lang = ask_card_lang(goal_text, ui_lang)
    guide = (NATIVE_ARTBOARD_GUIDE + "\n\n" + _ASK_CARD_LANG_RULE + "\n\n" + _REPLY_LANG_FIRST_RULE
             if native_artboard else _SYSTEM_PROMPT)
    return (guide + "\n\n"
            + _ask_card_lang_directive(lang) + "\n\n"
            + _reply_lang_first_directive(lang))


def _call_arguments(fn: dict) -> dict:
    raw = fn.get("arguments") or "{}"
    try:
        args = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    return args if isinstance(args, dict) else {}


def _batch_asks_user(tool_calls: list) -> bool:
    # An imported instruction can name an unavailable question tool. Its batch
    # still predates any answer, even though it cannot produce an ask_user receipt.
    return any(_tool_leaf((tc.get("function") or {}).get("name")) in ("ask_user", "ask_human")
               for tc in tool_calls)


_SKILL_READ_ACTIONS = ("list", "read", "resources")


def _defer_until_answer(name: str, args: dict) -> bool:
    """Allow questions, reads and progress updates. Even free edits can commit a stale choice."""
    base = _tool_base(name)
    if base in PAID_TOOLS or base == QUOTE_TOOL:
        return True
    if base == "skill":
        return args.get("action") not in _SKILL_READ_ACTIONS
    if base == "memory":
        return args.get("action") != "list"
    if base == "custom_workflow":
        return args.get("action") not in ("rules", "list", "check")
    # Preserve the normal error for unknown tools. A wait can itself place new shapes.
    return _known_tool(name) and base not in _NON_CANVAS_WRITE_TOOLS


_READ_BEFORE_PLAN = {
    "zh": "本次调用未执行。请先读完当前技能正文。若 has_more 为 true，请按 next_offset 续读，读完后重新规划。",
    "en": "This call did not run. Finish reading the selected skill first. If has_more is true, "
          "continue at next_offset. Replan after the last page.",
}


def _reading_selected_skill(tool_calls, run, skill_cache) -> bool:
    """A sibling call was planned before the model saw this page, even if listed last."""
    selected = str(getattr(run, "current_skill", "") or "").strip().casefold()
    if not selected:
        return False

    def main_read(args):
        key = str(args.get("id") or "").strip() or str(args.get("name") or "").strip()
        return args.get("action") == "read" and not args.get("path") and (not key or key.casefold() == selected)

    # The cache contains successful raw receipts for this turn only. Saving
    # invalidates it. Use the same contiguous UTF-16 page checks as progress.
    from .run_budget import ProgressTracker, StepObservation
    pages = []
    for key, result in skill_cache.items():
        args = _json_obj(key.partition("\x00")[2])
        if not args or args.get("path") or type(args.get("offset", 0)) is not int:
            continue
        # Only the selected definition may start a cursor. Later pages may
        # switch between name and ID. The tracker binds them by resolved ID.
        offset = args.get("offset", 0)
        if offset or main_read(args) or str((_json_obj(result) or {}).get("id")).casefold() == selected:
            pages.append((offset, key, result))
    tracker = ProgressTracker()
    # Tools can return out of order. Cached rereads won't replay progress.
    for _, key, result in sorted(pages):
        tracker.advance_skill_read(StepObservation("skill", key, result))
    if tracker.skill_read_cursors:
        return any(tracker.skill_read_cursors.values())
    for tc in tool_calls:
        fn = tc.get("function") or {}
        if fn.get("name") in ("skill", "mcp__comfyart__skill") and main_read(_call_arguments(fn)):
            return True
    return False


def _defer_for_skill(name: str, args: dict) -> bool:
    # Keep skill maintenance, independent reads and already submitted jobs available.
    return _tool_base(name) not in ("skill", "memory", "custom_workflow", "wait_generation") and (
        _defer_until_answer(name, args) or _tool_base(name) == "confirm_plan")


def _batch_content(content: str, tool_calls: list, run, skill_cache) -> str:
    """Don't display or persist a claim about an operation we won't dispatch."""
    if content and tool_calls:
        asking = _batch_asks_user(tool_calls)
        reading = _reading_selected_skill(tool_calls, run, skill_cache)
        for call in tool_calls:
            fn = call.get("function") or {}
            name, args = str(fn.get("name") or ""), _call_arguments(fn)
            if (asking and _defer_until_answer(name, args)) or (reading and _defer_for_skill(name, args)):
                return ""
    return content


_ASK_BEFORE_PLAN = {
    "zh": "本次调用未执行。请先核对 ask_user 的实际答复再重新规划。跳过、未回答或调用失败不代表同意。",
    "en": "This call did not run. Replan using the actual ask_user response. A skipped, unanswered "
          "or failed question does not grant approval.",
}

_UNKNOWN_ASK = {
    "zh": "未执行 ask_human。若仍需提问，请按 ask_user 的参数格式重新提问，等待用户实际答复。",
    "en": "ask_human did not run. If the question is still needed, call ask_user using its schema "
          "and wait for the user's answer.",
}

_PLAN_REFUSE = {
    "zh": "[tool error] 这个付费调用不在已确认的报价里。请先用 quote_plan 报价这一段要运行的付费步骤（分阶段任务每段单独报价即可），用户确认后再调用付费工具。这次调用没有执行。",
    "en": "[tool error] This paid call is not in the approved quote. Call quote_plan with the paid steps of the segment you are about to run (a staged task quotes one segment at a time) and wait for the user before any paid tool. This call did not run.",
}

# #1144: fixed tool results after a failed generate_image. Not added to any image prompt.
# A retry needs a new user confirmation. The charge sentence is the only difference.
_SUBMIT_FAIL_NOT_CHARGED = {
    "zh": "生成失败了。这次没有再次提交，也没有扣费。请把失败告诉用户。要重试必须由用户重新确认，不要自行再次调用 generate_image。",
    "en": "Generation failed. This generate_image was not submitted again and nothing was charged. "
          "Tell the user. A retry needs the user to confirm again; do not call generate_image on your own.",
}
_SUBMIT_FAIL_UNKNOWN = {
    "zh": "生成失败了。这次没有再次提交。是否已扣费未知，可能已扣费。请把这一点告诉用户。要重试必须由用户重新确认，不要自行再次调用 generate_image。",
    "en": "Generation failed. This generate_image was not submitted again. Billing is unknown and it may "
          "have been charged. Tell the user. A retry needs the user to confirm again; do not call generate_image on your own.",
}
_QUOTE_COUNT_USED = {
    "zh": "已达到本次确认的张数，这次 generate_image 没有提交，也没有扣费。要再生成必须由用户重新确认，不要自行调用 generate_image。",
    "en": "The confirmed image count is already used. This generate_image was not submitted and nothing was charged. "
          "Another one needs the user to confirm again; do not call generate_image on your own.",
}
_FRAME_KEYS = ("skill", "prompt", "preset", "ratio", "width", "height", "model", "base", "refs")
_TIMEOUT_MARKS = ("ConnectionTimeoutError", "ServerTimeoutError", "TimeoutError", "asyncio.TimeoutError")
_UNQUOTED_ATTEMPTS = "unquoted"


def _frame_fingerprint(args: dict | None) -> str:
    """Identity of one generate_image frame. The prompt text is not rewritten."""
    picked = {}
    for key in _FRAME_KEYS:
        if key not in (args or {}):
            continue
        value = args.get(key)
        if value is None or value == "":
            continue
        picked[key] = value
    return json.dumps(picked, ensure_ascii=False, sort_keys=True, default=str)


def _quote_from_blocks(blocks) -> tuple[str, int | None]:
    """Decode quote_plan approval from a checkpoint saved before explicit approval state."""
    uses: dict[str, dict] = {}
    found: tuple[str, int | None] = ("", None)
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        name = _tool_base(str(block.get("name") or ""))
        if block.get("type") == "tool_use" and name == "quote_plan":
            uses[str(block.get("id") or "")] = block.get("input") if isinstance(block.get("input"), dict) else {}
            continue
        if block.get("type") != "tool_result" or name != "quote_plan":
            continue
        if block.get("status") in ("error", "cancelled"):
            continue
        data = _json_obj(str(block.get("text") or ""))
        if not isinstance(data, dict) or data.get("cancelled") or data.get("start") is False \
                or not (data.get("start") or data.get("ok")):
            continue
        plan = uses.get(str(block.get("id") or "")) or (list(uses.values())[-1] if uses else {})
        n = 0
        for step in plan.get("steps") or []:
            if not isinstance(step, dict):
                continue
            if _SHAPE_TYPE.get(_tool_base(str(step.get("tool") or ""))) != "image":
                continue
            step_args = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
            try:
                n += max(1, int(step_args.get("count") or 1))
            except (TypeError, ValueError):
                n += 1
        if n:
            found = (str(block.get("id") or ""), n)
    return found


def confirmed_quote_budget(run) -> tuple[str, int | None]:
    """Return the approved ask id and the image units priced in that quote."""
    return getattr(run, "confirmed_image_quote", None) or ("", None)


def _charge_book(run, key: str) -> dict:
    book = getattr(run, "quote_submit_charge", None)
    if not isinstance(book, dict):
        book = {}
        if run is not None:
            run.quote_submit_charge = book
    row = book.get(key)
    if not isinstance(row, dict):
        row = {"frames": {}, "last": ""}
        book[key] = row
    if not isinstance(row.get("frames"), dict):
        row["frames"] = {}
    return row


def _confirmed_submit_failure(run) -> dict | None:
    if run is None:
        return None
    key, _ = confirmed_quote_budget(run)
    row = run.quote_submit_charge.get(key or _UNQUOTED_ATTEMPTS) or {}
    if row.get("last"):
        return row
    if "pending" in (row.get("frames") or {}).values():
        return {**row, "last": "pending"}
    if run.confirmed_image_rows == []:
        return {"last": "approval_missing", "single_image": bool(run.single_image_gens)}
    return None


def _fail_sentence(charge: str, lang: str) -> str:
    lk = "zh" if str(lang or "").lower().startswith("zh") else "en"
    if charge in ("possibly_billed", "pending"):
        return _SUBMIT_FAIL_UNKNOWN[lk]
    if charge == "approval_missing":
        return _PLAN_REFUSE[lk]
    return _SUBMIT_FAIL_NOT_CHARGED[lk]


def _approved_image_row(run, args: dict, model_args: dict | None, chat_id: str, units: int) -> dict | None:
    if not run.confirmed_image_rows:
        return None
    key, raw_key = _quote_call_keys("generate_image", args, model_args, chat_id)
    for row in run.confirmed_image_rows:
        if (tuple(row.get("key") or ()) == key
                or (raw_key is not None and tuple(row.get("raw_key") or ()) == raw_key)):
            remaining = row.get("remaining")
            if type(remaining) is int and remaining >= units:
                return row
    return None


def _image_attempt_key(run, args: dict, model_args: dict | None, chat_id: str) -> str:
    approved = _approved_image_row(run, args, model_args, chat_id, 0)
    if approved is None:
        return _frame_fingerprint(args)
    return _quoted_frame_key(approved["key"])


def _quoted_frame_key(key) -> str:
    tool, model, arguments = key
    fields = json.loads(arguments)
    fields.pop("count", None)  # A change in quantity does not make a failed frame a new frame.
    return "quoted:" + json.dumps(canon_key(tool, fields, model), ensure_ascii=False)


def _implicit_frame_keys(args: dict, model_args: dict | None, chat_id: str) -> set[str]:
    return {_quoted_frame_key(key) for key in _quote_call_keys("generate_image", args, model_args, chat_id) if key}


def _has_implicit_frame_history(run) -> bool:
    # Prior checkpoints kept exhausted counts but discarded the successful frame identities.
    # Their remaining approved rows still work, but an implicit next stage needs known history.
    return all("implicit_frames" in run.quote_submit_charge.get(key, {})
               for key, sent in run.count_table_sent.items() if sent)


def _implicit_repeat_block(run, args: dict, model_args: dict | None, chat_id: str, lang: str) -> str | None:
    if run is None:
        return None
    approved = _approved_image_row(run, args, model_args, chat_id, 0)
    if approved is not None and approved.get("implicit") is not True:
        return None  # An explicit Start (or an existing legacy row) still authorizes its own frames.
    current, _ = confirmed_quote_budget(run)
    lk = "zh" if str(lang or "").lower().startswith("zh") else "en"
    if not current and not _has_implicit_frame_history(run):
        return _PLAN_REFUSE[lk]
    keys = _implicit_frame_keys(args, model_args, chat_id)
    for scope, row in reversed(run.quote_submit_charge.items()):
        used = row.get("implicit_frames")
        if scope == current or not isinstance(used, dict):
            continue
        for key in keys & used.keys():
            charge = (row.get("frames") or {}).get(used[key])
            return _fail_sentence(charge, lang) if charge else _QUOTE_COUNT_USED[lk]
    return None


def quote_resubmit_block(run, args: dict, lang: str, *, model_args: dict | None = None,
                         chat_id: str = "", frame_args: dict | None = None) -> str | None:
    """Canned result when this generate_image must not be sent. None = send it.

    A confirmed quote authorizes only its count. A failed frame is not sent
    again until a new confirmation (a new quote id). No skill-id branch.
    """
    if run is None:
        return None
    key, count = confirmed_quote_budget(run)
    row = run.quote_submit_charge.get(key or _UNQUOTED_ATTEMPTS) or {}
    frames = row.get("frames") or {}
    quoted_args = args if frame_args is None else frame_args
    frame_charge = frames.get(_image_attempt_key(run, quoted_args, model_args, chat_id))
    # Keep older checkpoints fail-closed when they only saved the broad frame identity.
    frame_charge = frame_charge or frames.get(_frame_fingerprint(quoted_args))
    if frame_charge:
        return _fail_sentence(frame_charge, lang)
    if not count:
        return None
    from .plan_quote import units_of
    units = units_of("generate_image", args)
    lk = "zh" if str(lang or "").lower().startswith("zh") else "en"
    if run.count_table_sent.get(key, 0) + units > count:
        last = row.get("last")
        if last:
            return _fail_sentence(last, lang)
        return _QUOTE_COUNT_USED[lk]
    if run.confirmed_image_rows is not None and _approved_image_row(run, args, model_args, chat_id, units) is None:
        return _PLAN_REFUSE[lk]
    return None


def reserve_image_attempt(run, args: dict, frame_args: dict, model_args: dict | None, chat_id: str,
                          lang: str) -> str | None:
    """Reserve the approved units and mark this frame pending before paid_gate saves the attempt."""
    refusal = quote_resubmit_block(run, args, lang, model_args=model_args, chat_id=chat_id, frame_args=frame_args)
    if refusal:
        return refusal
    key, count = confirmed_quote_budget(run)
    from .plan_quote import units_of
    from .skill_output import is_single
    line = None
    if count:
        units = units_of("generate_image", args)
        if run.confirmed_image_rows is not None:
            line = _approved_image_row(run, args, model_args, chat_id, units)
            if line.get("implicit") is True:
                refusal = _implicit_repeat_block(run, frame_args, model_args, chat_id, lang)
                if refusal:
                    return refusal
            line["remaining"] -= units
        run.count_table_sent[key] = run.count_table_sent.get(key, 0) + units
    row = _charge_book(run, key or _UNQUOTED_ATTEMPTS)
    attempt = _image_attempt_key(run, frame_args, model_args, chat_id)
    row["frames"][attempt] = "pending"
    if line is not None and "implicit" in line:
        used = row.setdefault("implicit_frames", {} if line["implicit"] else None)
        if isinstance(used, dict):
            used.update(dict.fromkeys(_implicit_frame_keys(frame_args, model_args, chat_id), attempt))
    if is_single(args.get("skill"), args.get("preset")):
        run.single_image_gens += 1
        row["single_image"] = True
    return None


def _submit_charge(text: str) -> str | None:
    """'possibly_billed' or 'not_charged' for a failed submit, else None.

    An interruption after sending the request leaves acceptance and billing unknown.
    """
    raw = text or ""
    data = _payload_of(raw) or {}
    if isinstance(data, dict) and _generation_submitted(data) and not data.get("error"):
        return None
    blob = raw
    if isinstance(data, dict) and data.get("error"):
        err = data.get("error")
        blob = f"{raw}\n{err if isinstance(err, str) else json.dumps(err, ensure_ascii=False, default=str)}"
    low = blob.lower()
    possibly_billed = (
        data.get("possibly_billed") is True
        or "submit interrupted (" in low
        or "may have been charged" in low
        or "可能已扣费" in raw
        or "扣费情况未知" in raw
        or "generation and billing are unconfirmed" in low
        or any(mark in blob for mark in _TIMEOUT_MARKS)
        or "timed out" in low
    )
    if possibly_billed:
        return "possibly_billed"
    kind = ""
    status_code = 0
    if isinstance(data, dict):
        kind = str(data.get("kind") or data.get("ws_kind") or "")
        err = data.get("error")
        if isinstance(err, dict):
            kind = kind or str(err.get("kind") or "")
        try:
            status_code = int(data.get("status") or 0)
        except (TypeError, ValueError):
            status_code = 0
    no_task = kind == "noTaskId" or "notaskid" in low or "no task id" in low or "did not return a task id" in low
    http5 = (500 <= status_code <= 599) or bool(re.search(r"\b5\d\d\b", blob))
    return "not_charged" if no_task or http5 else None


def _book_submit_failure(text: str, charge: str, args: dict | None) -> None:
    """One ledger row for this failed submit. A row wavespeed already wrote is updated, not duplicated."""
    from ..api import gen_ledger
    data = _payload_of(text) or {}
    reason = ""
    kind = "noTaskId"
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, str) and err.strip():
            reason = err.strip()
        elif isinstance(err, dict):
            reason = str(err.get("message") or err.get("kind") or "").strip()
        if str(data.get("kind") or ""):
            kind = str(data.get("kind"))
    if not reason:
        reason = re.sub(r"^\[(?:tool error|error)\]\s*", "", text or "").strip()[:240]
    if charge == "possibly_billed" and kind not in ("noTaskId", "timeout"):
        kind = "timeout"
    if charge != "possibly_billed" and re.search(r"\b5\d\d\b", text or "") and kind == "noTaskId" \
            and "no task id" not in reason.lower() and "notaskid" not in reason.lower():
        kind = "http"
    possibly = charge == "possibly_billed"
    for row in reversed(gen_ledger.failures()[-8:]):
        prior = str(row.get("reason") or "")
        if prior and (prior == reason or prior in (text or "")):
            if possibly and not row.get("possibly_billed"):
                gen_ledger.mark_possibly_billed(prior)
            return
    model = str((args or {}).get("model") or "generate_image")
    gen_ledger.record_failure(
        None, "wavespeed", model, reason, kind=kind, cost_usd=None,
        feature=str((args or {}).get("skill") or ""), possibly_billed=possibly)


def note_submit_outcome(run, args: dict, text: str, *, model_args: dict | None = None,
                        chat_id: str = "") -> str | None:
    """Remember a noTaskId / timeout / 5xx so the next generate_image is not sent again."""
    if run is None:
        return None
    key, _ = confirmed_quote_budget(run)
    row = _charge_book(run, key or _UNQUOTED_ATTEMPTS)
    fingerprint = _image_attempt_key(run, args, model_args, chat_id)
    charge = _submit_charge(text)
    if charge is None:
        data = _payload_of(text) or {}
        if _generation_submitted(data) or data.get("cancelled"):
            row["frames"].pop(fingerprint, None)
        return None
    row["frames"][fingerprint] = charge
    row["last"] = charge
    from .skill_output import is_single
    row["single_image"] = is_single((args or {}).get("skill"), (args or {}).get("preset"))
    _book_submit_failure(text, charge, args)
    return charge
# Shown in the chat. The stored quote_error and TurnResult.error keep their [error] marker.
_QUOTE_FAIL_SHOWN = {
    "zh": "这次没能拿到报价，没有开始，也没有扣积分。请稍后重新取价。",
    "en": "Couldn't get a quote. Nothing started and nothing was charged. Please requote in a moment.",
}


def _shown_quote_failure(internal: str, lang: str) -> str:
    """User sentence for a quote or confirm failure. Internal text stays on quote_error."""
    text = str(internal or "")
    if text.startswith("[error]"):
        return _QUOTE_FAIL_SHOWN["zh" if lang == "zh" else "en"]
    return text


_QUOTE_PLAN_TOOL = {
    "type": "function",
    "function": {
        "name": QUOTE_TOOL,
        "description": (
            "Estimate the total of a multi-step paid task and, when it reaches "
            "the user's confirm limit, ask before any paid tool runs. Does not "
            "generate or charge. steps: one object per paid step with text (step "
            "name), tool, model (the selected model only; do not pass a fallback "
            "model), and arguments (the exact arguments you will pass to that "
            "tool). Call it after update_plan and before any paid tool when the "
            "task needs two or more paid generations. A single paid generation "
            "does not use this. If the result says start, call each paid tool "
            "with the same arguments. A staged task may quote one segment at a time "
            "(only the paid steps run before the next user choice). If the user "
            "declines, stop and do not retry."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "text": {"type": "string"},
                            "tool": {"type": "string"},
                            "model": {"type": "string"},
                            "arguments": {"type": "object"},
                        },
                        "required": ["text", "tool", "arguments"],
                    },
                },
            },
            "required": ["steps"],
        },
    },
}


_WINDOW_FIELDS = (
    "context_window", "context_length", "max_context_length",
    "max_model_len", "max_context_tokens", "n_ctx", "max_input_tokens",
)
# #390-2: LiteLLM puts the window under model_info, OpenRouter also under top_provider.
_WINDOW_NESTED = ("meta", "metadata", "details", "architecture", "model_info", "top_provider")
_DATA_URL_RE = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\r\n]+", re.I)
_REQ_RES = (
    re.compile(r"(?:数量|count|qty)\s*[:：]?\s*\d+\s*(?:张|幅|个|images?|pictures?|shots?)?", re.I),
    re.compile(r"\d+\s*(?:张|幅|个|images?|pictures?|shots?)", re.I),
    re.compile(r"(?:尺寸|大小|size|ratio|分辨率|resolution)\s*[:：]?\s*(?:\d+\s*[:：x×]\s*\d+|[^\s,，。;；]{1,24})", re.I),
    re.compile(r"\d+\s*[:：x×]\s*\d+"),
    re.compile(r"\d+\s*(?:px|像素|秒|seconds?|minutes?)", re.I),
    re.compile(r"(?:风格|style)\s*[:：]?\s*[^\n,，。;；]{1,40}", re.I),
    re.compile(r"[\u4e00-\u9fffA-Za-z0-9]{1,16}风格"),
    re.compile(r"(?:预算|budget|不超过|under|max)\s*[:：]?\s*\$?\d+(?:\.\d+)?", re.I),
    re.compile(r"\$\d+(?:\.\d+)?"),
)
_DECISION_RE = re.compile(
    r"(?:决定|改为|改成|就用|选定|decided|decision|we'll use|we will use|let's use|going with|switch to)"
    r"[^\n。.]{0,80}", re.I)
_FAIL_RE = re.compile(r"(?:失败|出错|报错|failed|failure|error)\s*[:：]?\s*[^\n]{0,120}", re.I)
_SHAPE_TYPE = {
    "generate_image": "image", "edit_image": "image", "upscale_image": "image",
    "portrait_studio_redo": "image",
    "portrait_studio_followup": "image",
    "remove_background": "image", "expand_image": "image", "animate_image": "image",
    "replace_text": "image", "edit_region": "image", "erase_region": "image",
    "move_object": "image", "style_transfer": "image", "vectorize_image": "image",
    "split_layers": "image", "change_angle": "image", "edit_elements": "image",
    "create_mockup": "image", "generate_video": "video", "edit_video": "video",
    "extend_video": "video", "upscale_video": "video", "remove_video_background": "video",
    "generate_music": "audio", "generate_sound_effect": "audio", "text_to_speech": "audio",
    "image_to_3d": "model3d", "add_text": "text", "add_shape": "shape", "add_gradient_shape": "shape",
    "create_frame": "frame", "place_image": "shape", "export_artboard": "frame", "place_html": "html", "create_slides": "slides",
}


def _positive_int(value: object) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, float):
        return int(value) if value > 0 else 0
    if isinstance(value, str):
        try:
            n = int(value.strip())
        except ValueError:
            return 0
        return n if n > 0 else 0
    return 0


def explicit_context_window(model_info: object) -> int:
    """The context window a model payload actually states, or 0 when it does not."""
    if not isinstance(model_info, dict):
        return 0
    for key in _WINDOW_FIELDS:
        n = _positive_int(model_info.get(key))
        if n:
            return n
    for nest in _WINDOW_NESTED:
        inner = model_info.get(nest)
        if isinstance(inner, dict):
            for key in _WINDOW_FIELDS:
                n = _positive_int(inner.get(key))
                if n:
                    return n
            # #390-2: GGUF-style keys carry the architecture as a prefix
            # ("llama.context_length", "qwen2.context_length").
            for key, value in inner.items():
                if isinstance(key, str) and key.endswith(".context_length"):
                    n = _positive_int(value)
                    if n:
                        return n
    return 0


def context_window_tokens(model_info: object) -> int:
    """#234: tokens in this model's window. Unknown (or a missing payload) is the 270k fallback."""
    found = explicit_context_window(model_info)
    return found if found else _FALLBACK_CONTEXT_WINDOW


def input_token_budget(window: object, max_input: object = 0) -> int:
    """70% of the model window, capped by the endpoint's declared max_input_tokens when it
    states one (#493). A missing/invalid window uses the 270k fallback."""
    size = window if isinstance(window, int) and window > 0 else _FALLBACK_CONTEXT_WINDOW
    budget = size * _INPUT_BUDGET_PERCENT // 100
    cap = _positive_int(max_input)
    return min(budget, cap) if cap else budget


def declared_max_input(model_info: object) -> int:
    """#493: max_input_tokens a /models entry states (top level or nested), 0 when absent."""
    if not isinstance(model_info, dict):
        return 0
    n = _positive_int(model_info.get("max_input_tokens"))
    if n:
        return n
    for nest in _WINDOW_NESTED:
        inner = model_info.get(nest)
        if isinstance(inner, dict):
            n = _positive_int(inner.get("max_input_tokens"))
            if n:
                return n
    return 0


def count_tokens(text: str) -> int:
    """Token count used against the model window. CJK, kana and hangul are 1 token;
    every other character is 1/4 token (rounded up). No network and no tokenizer download."""
    if not text:
        return 0
    cjk = other = 0
    for ch in text:
        o = ord(ch)
        if ((0x3400 <= o <= 0x9FFF) or (0xF900 <= o <= 0xFAFF)
                or (0x3040 <= o <= 0x30FF) or (0xAC00 <= o <= 0xD7AF)
                or (0xFF00 <= o <= 0xFFEF)):
            cjk += 1
        else:
            other += 1
    return cjk + (other + 3) // 4


def truncate_to_tokens(text: str, limit: int) -> str:
    if limit <= 0 or not text:
        return ""
    if count_tokens(text) <= limit:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if count_tokens(text[:mid]) <= limit:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip()


def _content_tokens(content: object) -> int:
    if isinstance(content, list):
        # Reserve the same image allowance on initial fit and overflow retry.
        # Counting serialized Base64 can evict a reference that fits beside its preview.
        from .run_budget import content_tokens
        return content_tokens(content)
    return count_tokens(str(content or ""))


def _strip_screenshots(text: str) -> str:
    """Raw screenshots never enter the summary (#234)."""
    return _DATA_URL_RE.sub("", text or "")


def _looks_raw(text: str) -> bool:
    s = (text or "").strip()
    return s.startswith("{") or s.startswith("[")


def _plain(text: str) -> str:
    text = _strip_screenshots(text).strip()
    if not text or _looks_raw(text):
        return ""
    return text


def _one_sentence(text: str, limit: int = 120) -> str:
    text = " ".join((text or "").split())
    if not text:
        return ""
    sentence = re.split(r"(?<=[。．.!?！？])\s*", text, maxsplit=1)[0]
    if len(sentence) > limit:
        sentence = sentence[:limit].rstrip()
    return sentence


def _uniq(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        key = item.strip()
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _requirements(text: str) -> list[str]:
    found = []
    for pattern in _REQ_RES:
        found.extend(m.group(0).strip() for m in pattern.finditer(text))
    return found


def _decisions(text: str) -> list[str]:
    return [m.group(0).strip() for m in _DECISION_RE.finditer(text)]


def _failures_in_text(text: str) -> list[dict]:
    out = []
    for m in _FAIL_RE.finditer(text):
        reason = _one_sentence(_strip_screenshots(m.group(0)), 160)
        if reason:
            out.append({"attempt": "turn", "reason": reason})
    return out


def _tool_base(name: str) -> str:
    return re.sub(r"^mcp__\w+__", "", name or "")


def _shape_ids(value: object) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if isinstance(value, dict) and value.get("id"):
        return [str(value["id"])]
    if isinstance(value, list):
        ids: list[str] = []
        for item in value:
            ids.extend(_shape_ids(item))
        return ids
    return []


def _json_obj(text: str) -> Optional[dict]:
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _failure_reason(text: str, data: Optional[dict]) -> str:
    if isinstance(data, dict):
        for key in ("error", "message", "reason", "note"):
            val = data.get(key)
            if isinstance(val, dict):
                val = val.get("en") or val.get("zh") or ""
            if isinstance(val, str) and val.strip() and not _looks_raw(val):
                return _one_sentence(_strip_screenshots(val), 160)
        if data.get("status") in ("error", "declined", "cancelled"):
            return _one_sentence(str(data.get("status")), 160)
    cleaned = re.sub(r"^\[(?:tool error|error)\]\s*", "", _strip_screenshots(text or "")).strip()
    if not cleaned or _looks_raw(cleaned):
        return "tool failed"
    return _one_sentence(cleaned, 160)


def _shape_line(shape: dict) -> str:
    prompt = _one_sentence(_strip_screenshots(str(shape.get("prompt") or "")), 120)
    return (f"id={shape.get('id')} type={shape.get('type') or ''} "
            f"model={shape.get('model') or ''} prompt={prompt}")


def turn_result_from_blocks(blocks: Optional[list[dict]]) -> Optional[dict]:
    """#234: one record per turn — each placed shape (id, type, model, one-sentence
    prompt) and each failed attempt. Raw tool JSON and screenshots are not kept."""
    pending: list[dict] = []
    shapes: list[dict] = []
    failures: list[dict] = []
    seen: set[str] = set()

    def add_shape(sid: str, kind: str, model: str, prompt: str) -> None:
        sid = str(sid or "").strip()
        if not sid or sid in seen:
            return
        seen.add(sid)
        shapes.append({
            "id": sid,
            "type": kind or "shape",
            "model": model or "",
            "prompt": _one_sentence(_strip_screenshots(prompt), 120),
        })

    def slot_for(job: str) -> Optional[dict]:
        if job:
            for slot in reversed(pending):
                if job in slot["ids"]:
                    return slot
        for slot in reversed(pending):
            if slot["tool"] in _SHAPE_TYPE:
                return slot
        return None

    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        name = _tool_base(str(block.get("name") or ""))
        if kind == "tool_use":
            args = block.get("input") if isinstance(block.get("input"), dict) else {}
            prompt = str(args.get("prompt") or args.get("text") or args.get("to") or "")
            model = str(args.get("model") or args.get("edit_model") or "")
            pending.append({"tool": name, "prompt": prompt, "model": model, "ids": []})
            continue
        if kind != "tool_result":
            continue
        text = str(block.get("text") or "")
        data = _json_obj(text)
        status = str(block.get("status") or "")
        failed = (status in ("error", "cancelled")
                  or text.startswith("[tool error]") or text.startswith("[error]")
                  or (isinstance(data, dict) and (
                      data.get("cancelled") or data.get("status") in ("error", "declined", "cancelled"))))
        if failed:
            failures.append({"attempt": name or "tool", "reason": _failure_reason(text, data)})
            continue
        if not isinstance(data, dict):
            continue
        model = str(data.get("model") or "")
        slot = next((s for s in reversed(pending) if s["tool"] == name), None)
        if slot is not None:
            if model and not slot["model"]:
                slot["model"] = model
            slot["ids"] = [str(i) for i in (data.get("ids") or []) if i]
        if name == "wait_generation":
            for res in data.get("results") or []:
                if not isinstance(res, dict):
                    continue
                if res.get("status") in ("error", "declined", "cancelled") or res.get("error") or res.get("cancelled"):
                    failures.append({
                        "attempt": name,
                        "reason": _failure_reason(str(res.get("error") or res.get("status") or ""), res),
                    })
                    continue
                job = str(res.get("id") or "")
                owner = slot_for(job)
                kind_name = _SHAPE_TYPE.get((owner or {}).get("tool") or "", "shape")
                model_name = (owner or {}).get("model") or ""
                prompt = (owner or {}).get("prompt") or ""
                for sid in _shape_ids(res.get("shapes")):
                    add_shape(sid, kind_name, model_name, prompt)
            continue
        if name in _SHAPE_TYPE:
            owner = slot or {}
            kind_name = "frame" if name == "create_slides" else _SHAPE_TYPE[name]
            model_name = owner.get("model") or model
            prompt = owner.get("prompt") or ""
            if data.get("id"):
                add_shape(str(data["id"]), kind_name, model_name, prompt)
            for sid in _shape_ids(data.get("frames")):
                add_shape(str(sid), "frame", model_name, prompt)
            for sid in _shape_ids(data.get("shapes")):
                add_shape(str(sid), kind_name, model_name, prompt)
    if not shapes and not failures:
        return None
    return {"shapes": shapes, "failures": failures}


def _result_suffix(result: Optional[dict]) -> str:
    if not isinstance(result, dict):
        return ""
    parts = [_shape_line(s) for s in result.get("shapes") or [] if isinstance(s, dict) and s.get("id")]
    for fail in result.get("failures") or []:
        if isinstance(fail, dict) and (fail.get("attempt") or fail.get("reason")):
            parts.append(f"failed {fail.get('attempt') or 'tool'}: {fail.get('reason') or ''}".rstrip())
    if not parts:
        return ""
    return "[turn result] " + "; ".join(parts)


def _group_turns(history: Optional[list[dict]]) -> list[list[dict]]:
    turns: list[list[dict]] = []
    current: list[dict] = []
    for msg in history or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        text = str(msg.get("text") or "").strip()
        result = msg.get("result") if isinstance(msg.get("result"), dict) else None
        refs = msg.get("refs") if isinstance(msg.get("refs"), list) else None
        if not text and not result and not refs:
            continue
        if role == "user" and current:
            turns.append(current)
            current = []
        current.append({"role": role, "text": text, "result": result, "refs": refs})
    if current:
        turns.append(current)
    return turns


def _ref_lines_for(msg: dict) -> str:
    """#422: ensure previous-turn image refs appear even if text omitted them."""
    refs = msg.get("refs") or []
    if not refs:
        return ""
    text = msg.get("text") or ""
    # blocks_text already embeds Attached-lines; don't duplicate
    if "[Attached " in text or "shape id " in text:
        return ""
    from ..api.bot_turns import format_ref_lines
    return "\n".join(format_ref_lines(refs))


def _render_turns(turns: list[list[dict]]) -> list[dict]:
    out: list[dict] = []
    for turn in turns:
        for msg in turn:
            suffix = _result_suffix(msg.get("result")) if msg["role"] == "assistant" else ""
            text = msg["text"]
            refs = _ref_lines_for(msg)
            if refs:
                text = f"{text}\n{refs}" if text else refs
            content = f"{text}\n{suffix}" if text and suffix else (text or suffix)
            if content:
                out.append({"role": msg["role"], "content": content})
    return out


def _summarize_turns(turns: list[list[dict]], *, failures_first: bool = False) -> str:
    """Goals, requirements, decisions, image refs, shapes and failures. Nothing else."""
    goals: list[str] = []
    reqs: list[str] = []
    decisions: list[str] = []
    shapes: list[dict] = []
    failures: list[dict] = []
    image_refs: list[dict] = []
    seen: set[str] = set()
    seen_refs: set[str] = set()
    for turn in turns:
        for msg in turn:
            result = msg.get("result") if isinstance(msg.get("result"), dict) else {}
            for shape in result.get("shapes") or []:
                if isinstance(shape, dict) and shape.get("id") and str(shape["id"]) not in seen:
                    seen.add(str(shape["id"]))
                    shapes.append(shape)
            for fail in result.get("failures") or []:
                if isinstance(fail, dict):
                    failures.append(fail)
            # #422: keep previous-turn image refs when compressing
            for r in msg.get("refs") or []:
                if not isinstance(r, dict):
                    continue
                key = str(r.get("id") or r.get("src") or "")
                if key and key not in seen_refs:
                    seen_refs.add(key)
                    image_refs.append(r)
            text = _plain(msg.get("text") or "")
            if not text:
                continue
            if msg["role"] == "user":
                goal = _one_sentence(text, 160)
                if goal:
                    goals.append(goal)
                reqs.extend(_requirements(text))
            else:
                failures.extend(_failures_in_text(text))
            decisions.extend(_decisions(text))
    lines = [_SUMMARY_HEADER]
    if goals:
        lines.append("Goals: " + "; ".join(_uniq(goals)))
    if reqs:
        lines.append("Requirements: " + "; ".join(_uniq(reqs)))
    if decisions:
        lines.append("Decisions: " + "; ".join(_uniq(decisions)))
    if image_refs:
        lines.append("Image refs:")
        for r in image_refs:
            kind = r.get("kind") or "image"
            sid = r.get("id") or ""
            src = r.get("src") or ""
            bit = f"- {kind}"
            if sid:
                bit += f" id={sid}"
            if src:
                bit += f" src={src}"
            lines.append(bit)
    # Failures stay ahead of the shape list so the summary_token_cap() limit drops extra
    # shapes before it drops a failed attempt.
    if failures:
        failure_lines = ["Failures:"]
        for fail in failures:
            attempt = str(fail.get("attempt") or "tool")
            reason = _one_sentence(_strip_screenshots(str(fail.get("reason") or "")), 160)
            if attempt or reason:
                failure_lines.append(f"- {attempt}: {reason}")
        if failures_first:
            lines[1:1] = failure_lines
        else:
            lines.extend(failure_lines)
    if shapes:
        lines.append("Shapes:")
        lines.extend("- " + _shape_line(s) for s in shapes)
    if len(lines) == 1:
        lines.append("Earlier turns were compressed.")
    return "\n".join(lines)


def refit_messages(messages: list[dict], window: int, max_input: int = 0) -> list[dict]:
    """#493: drop the oldest non-system messages until the rest fit min(70% of `window`,
    `max_input`) (P1). The last user message and the latest steps are kept; a tool result never
    starts the kept tail."""
    budget = input_token_budget(window, max_input)
    system = [m for m in messages if m.get("role") == "system"]
    rest = [m for m in messages if m.get("role") != "system"]
    while len(rest) > 1 and _message_tokens(system + rest) > budget:
        rest = rest[1:]
        while len(rest) > 1 and rest[0].get("role") == "tool":
            rest = rest[1:]
    return system + rest


def _message_tokens(messages: list[dict]) -> int:
    return sum(_content_tokens(m.get("content")) for m in messages)


def _owner_kw(turn) -> dict:
    """#390 ownership keys for stored data (local defaults in the single-user build)."""
    from .run_budget import LOCAL_OWNER_ID, LOCAL_PROJECT_ID, LOCAL_WORKSPACE_ID
    return {"owner_id": str(getattr(turn, "owner_id", "") or LOCAL_OWNER_ID),
            "workspace_id": str(getattr(turn, "workspace_id", "") or LOCAL_WORKSPACE_ID),
            "project_id": str(getattr(turn, "project_id", "") or LOCAL_PROJECT_ID)}


def _separate_reference_notes(head: list[list[dict]]) -> list[tuple[dict, dict]]:
    """#1442: detach user annotations from both summarizers, on grouped copies only."""
    from ..api.bot_turns import format_ref_lines

    records = []
    for turn in head:
        msg = turn[0]
        refs = msg.get("refs") or []
        if msg["role"] != "user" or not any(isinstance(r, dict) and r.get("notes") for r in refs):
            continue
        # blocks_text appends these lines. Remove only the canonical suffix,
        # never a user-written mention of an attachment in the brief.
        suffix = "\n".join(format_ref_lines(refs))
        msg["text"] = _strip_screenshots(_THINK_RE.sub("", msg["text"].removesuffix(suffix))).strip()
        msg["refs"] = [{**r, "notes": ""} for r in refs if isinstance(r, dict)]
        images = []
        for index, ref in enumerate(refs, 1):
            if not isinstance(ref, dict) or ref.get("kind", "image") != "image" or not ref.get("id"):
                continue
            note = ref.get("notes")
            images.append({"index": index, "id": str(ref["id"]),
                           "notes": _strip_screenshots(_THINK_RE.sub("", note)).strip() if isinstance(note, str) else ""})
        if any(image["notes"] for image in images):
            records.append((msg, {"brief": msg["text"], "images": images}))
    return records


def fit_history(history: Optional[list[dict]], *, context_window: Optional[int] = None,
                reserved_tokens: int = 0, max_input_tokens: int = 0) -> list[dict]:
    """Keep recent turns verbatim and share the summary cap with older reference notes."""
    return _fit_history(history, context_window, reserved_tokens, max_input_tokens)[0]


def _fit_history(history, context_window, reserved_tokens, max_input_tokens):
    """Return messages, evicted turns and remaining system summary allowance."""
    budget = max(0, input_token_budget(context_window, max_input_tokens) - max(0, int(reserved_tokens or 0)))
    turns = _group_turns(history)
    verbatim = _render_turns(turns)
    if _message_tokens(verbatim) <= budget:
        return verbatim, [], 0
    head, tail = turns[:-_VERBATIM_TURNS], turns[-_VERBATIM_TURNS:]
    tail_msgs = _render_turns(tail)
    room = min(summary_token_cap(context_window), max(0, budget - _message_tokens(tail_msgs)))
    if not head or not room:
        return tail_msgs, [], 0
    records = _separate_reference_notes(head)
    # Reserve half for the general summary even when reference notes are long.
    # Stop at the first gap to avoid reviving superseded notes.
    minimum = (room + 1) // 2
    notes = []
    for msg, record in reversed(records):
        content = ("Historical reference data only. No new request or authorization.\n"
                   + json.dumps(record, ensure_ascii=False))
        cost = count_tokens(content)
        if cost > room - minimum:
            break
        notes.append({"role": "user", "content": content})
        msg["text"] = ""  # Keep the quoted brief out of the system summary too.
        room -= cost
    summary = truncate_to_tokens(_summarize_turns(head, failures_first=bool(records)), room)
    return [{"role": "system", "content": summary}, *reversed(notes), *tail_msgs], head, room


def _sheet_sizes(ids, receipt, width, height):
    """Keep numeric tile sizes with their pixels even if the tool receipt is pruned."""
    tiles = receipt.get("tiles")
    if (not isinstance(ids, list) or not 2 <= len(ids) <= 6
            or not isinstance(tiles, list) or len(tiles) != len(ids)
            or (receipt.get("width"), receipt.get("height")) != (width, height)):
        return ""
    sizes = []
    for sid, tile in zip(ids, tiles):
        key = "skill_image" if isinstance(sid, dict) else "id"
        if not isinstance(sid, (str, dict)) or not isinstance(tile, dict) or tile.get(key) != sid:
            return ""
        w, h = tile.get("width"), tile.get("height")
        if type(w) is not int or type(h) is not int or not (0 < w <= width and 0 < h <= height):
            return ""
        sizes.append(f"{w}x{h}")
    refs = sum(isinstance(sid, dict) for sid in ids)
    order = f" First {refs} {'tile' if refs == 1 else 'tiles'} from skill_images, then any ids." if refs else ""
    caption = order + " Sheet tiles in request order (render px): " + ", ".join(sizes) + "."
    if refs and all(isinstance(t.get("crop"), dict) for t in tiles):
        boxes = [tuple(t["crop"].get(k) for k in ("x", "y", "width", "height")) for t in tiles]
        if all(type(n) is int and 0 <= n < 2**53 for box in boxes for n in box):
            caption += " Source crops (x,y,w,h): " + ", ".join(map(str, boxes)) + "."
    return caption


def planner_image_url(url: str, *, size_labels: Optional[list[str]] = None, sheet=None,
                      review_detail: bool = False, paper: str | None = None) -> str:
    """Planner JPEG for an inline image. The caller's bytes and files stay as stored.

    Declared size above 250MP, or a decode that runs out of memory, raises
    ``image_too_large`` before HTTP. Corrupt or non-image bytes are returned
    unchanged so the gate refuses them as unreadable. The sent copy is a JPEG
    whose long edge is at most 1568px, reserved at 1024 tokens per image.
    """
    import base64
    import binascii

    from ..api.bot_media import PlannerPixelOverflow, planner_jpeg

    if type(url) is not str or not url.startswith("data:") or "," not in url:
        return url
    _header, payload = url.split(",", 1)
    try:
        raw = base64.b64decode(payload, validate=True)
        planned = planner_jpeg(raw, review_detail=review_detail, paper=paper)
    except PlannerPixelOverflow:
        from .llm_usd_gate import LlmBudgetBlocked
        raise LlmBudgetBlocked("image_too_large", "declared pixel count exceeds the planner decode limit")
    except MemoryError:
        from .llm_usd_gate import LlmBudgetBlocked
        raise LlmBudgetBlocked("image_too_large", "image decode ran out of memory")
    except (binascii.Error, ValueError, OSError, SyntaxError):
        return url
    if size_labels is not None:
        w, h = planned["source_size"]
        label = f" Render: {w}x{h} px. Planner JPEG: {planned['width']}x{planned['height']} px."
        if sheet:
            label += _sheet_sizes(*sheet, w, h)
        size_labels.append(label)
    return f"data:{planned['media_type']};base64,{planned['data']}"


def _planner_image_part(attachment: dict) -> dict:
    """Inline planner copy. The attachment dict and its original bytes stay as stored."""
    media = attachment.get("media_type") or "image/jpeg"
    url = planner_image_url(f"data:{media};base64,{attachment['data']}")
    return {"type": "image_url", "image_url": {"url": url}}


def _user_content(text: str, attachments: Optional[list[dict]]):
    images = [_planner_image_part(a) for a in attachments or [] if a.get("data")]
    if not images:
        return text
    return [{"type": "text", "text": text}, *images]


KEEP_SCREENSHOTS = 2  # #233: only the latest N tool screenshots go to the LLM each round
_TOOL_IMAGES_PREFIX = "Images returned by "
_VIEW_CALL_ID = re.compile(r"[A-Za-z0-9_.:-]{1,128}")


def _view_call_label(call_id: str, position: int) -> str:
    """After grouping and pruning, not every tool reply has a matching image."""
    if isinstance(call_id, str) and _VIEW_CALL_ID.fullmatch(call_id):
        return f"tool_call_id={call_id}"
    return f"Tool call #{position} in this batch."


def _crop_label(key: tuple) -> str | None:
    target, _, _, x, y, w, h = key
    if isinstance(target, tuple):
        # The adjacent tool id identifies the file. Never interpolate bundle text into the caption.
        return f"skill_image ({x},{y}) {w}x{h}"
    return f"{target} ({x},{y}) {w}x{h}" if _review_source(target) else None


def _review_sheet(items: list[dict]) -> dict | None:
    """Bind each crop to its shape and source origin, even for two reads of one shape."""
    from ..api.bot_media import planner_crop_sheet

    labels, pixels = [], []
    grids = {}
    for item in items:
        key, image = item["review_crop"]
        label = _crop_label(key)
        if not label or grids.setdefault(key[0], key[1:3]) != key[1:3]:
            return None
        labels.append(label)
        pixels.append(base64.b64decode(image.split(",", 1)[1]))
    try:
        sheet = planner_crop_sheet(*pixels, papers=[item.get("review_paper") for item in items])
    except (OSError, MemoryError):
        return None  # Individual previews remain available.
    if sheet is None:
        return None
    order, url, sizes = sheet
    # The same region may be requested at different scales. Label the pixels
    # reaching the model, including any planner-side reduction.
    for i, (width, height) in enumerate(sizes):
        if (width, height) != items[i]["review_crop"][0][-2:]:
            labels[i] += f" at {width}x{height}"
    calls = ", ".join(_view_call_label(item["id"], i) for i, item in enumerate(items, 1))
    caption = f"{_TOOL_IMAGES_PREFIX}view_canvas, {order} ({calls}) by source (x,y): " + ", ".join(labels)
    return {"role": "user", "content": [
        {"type": "text", "text": caption},
        {"type": "image_url", "image_url": {"url": url}},
    ]}


def _tool_image_parts(message: dict) -> list[dict] | None:
    content = message.get("content")
    if (message.get("role") == "user" and isinstance(content, list) and content and isinstance(content[0], dict)
            and str(content[0].get("text", "")).startswith(_TOOL_IMAGES_PREFIX)):
        return content
    return None


def _tool_images(messages, *, newest_first=False):
    for message in reversed(messages) if newest_first else messages:
        parts = _tool_image_parts(message) or ()
        for part in reversed(parts) if newest_first else parts:
            if part.get("type") == "image_url":
                yield part


def _visible_previews(messages, previous, keep):
    """Reconcile with the actual transcript after compression or extra tool images."""
    # Equal bytes need not represent the same view. Untracked images (e.g. fallback)
    # still occupy slots, but must never authorize deduplication of a canvas view.
    keys = {id(part): key for key, part in previous}
    previews = deque(maxlen=keep)
    if keys:
        for part in islice(_tool_images(messages, newest_first=True), keep):
            previews.appendleft((keys.get(id(part), ()), part))
    return previews


def _is_view_comparison(calls: list[dict], keep: int) -> bool:
    """Only count views. Interleaved context must leave the canvas and image slots alone."""
    views = 0
    for call in calls:
        name = _tool_base(call["name"])
        if name == "view_canvas":
            views += 1
        elif name == "skill" and call["args"].get("action") in ("read", "list", "resources"):
            # Skill reads return text or metadata. Viewing a bundled image takes its own view_canvas.
            continue
        elif not call.get("deferred") and name not in ("get_canvas", "update_plan", "ask_user"):
            return False
    return 1 < views <= keep


def _review_source(target: object) -> bool:
    return _canvas_handle(target) or (isinstance(target, str) and bool(re.fullmatch(r"loose:[0-9]+", target)))


def _review_args(args: dict) -> dict:
    """Sampling changes the receipt, not the layout or scale of the pixels."""
    if "sample_points" not in args:
        return args
    return {key: value for key, value in args.items() if key != "sample_points"}


def _native_detail_request(args: dict) -> bool:
    """Reserve a slot for a 1:1 crop, even on the same asset as the two-scale capture."""
    from ..api.bot_media import PLANNER_LONG_EDGE

    args = _review_args(args)
    ids, crop, limit = args.get("ids"), args.get("crop"), args.get("max_px", 1024)
    if not isinstance(crop, dict) or type(limit) is not int:
        return False
    if "skill_image" in args:
        if not _single_review_reference({k: v for k, v in args.items() if k != "crop"}):
            return False
    elif (args.keys() - {"ids", "crop", "max_px"} or not isinstance(ids, list) or len(ids) != 1
          or not _review_source(ids[0])):
        return False
    if crop.keys() - {"x", "y", "width", "height", "preview_width", "contrast_against"}:
        return False
    if not all(type(crop.get(k)) is int and 0 <= crop[k] < 2**53 for k in ("x", "y")):
        return False
    w, h = crop.get("width"), crop.get("height")
    if not all(type(n) is int and 0 < n <= PLANNER_LONG_EDGE for n in (w, h)):
        return False
    if "preview_width" in crop:
        return "max_px" not in args and type(crop["preview_width"]) is int and crop["preview_width"] == w
    return max(w, h) <= limit


def _pack_after_edits(calls: list[dict], keep: int) -> None:
    """Only inline edits run in request order. Paid work can be deferred past the reads."""
    inline = {"create_frame", "add_text", "add_shape", "add_gradient_shape", "place_image",
              "update_shapes", "delete_shapes", "get_canvas", "update_plan"}
    for i, call in enumerate(calls):
        name = _tool_base(call["name"])
        if name == "view_canvas":
            # Pack fresh captures without enabling comparison cache pins across a write.
            if i and _is_view_comparison(calls[i:], keep):
                _pack_comparison_views(calls[i:])
            return
        if name not in inline or name in PAID_TOOLS:
            return


def _skill_sheet_sources(args: dict) -> list:
    """An uncached reference sheet still uses a single planner slot."""
    refs, ids = args.get("skill_images"), args.get("ids", [])
    if args.get("contact_sheet") is True and isinstance(refs, list) and refs and isinstance(ids, list):
        return refs + ids
    return []


def _pack_comparison_views(calls: list[dict]) -> None:
    """Reserve one slot per design. Never reuse a loose thumbnail as a complete sheet."""
    views = [c for c in calls if _tool_base(c["name"]) == "view_canvas"]
    if len(views) != 2:
        return
    keys = [_view_canvas_key(c["name"], _review_args(c["args"])) for c in views]
    targets = [_skill_sheet_sources(c["args"]) or c["args"].get("ids") for c in views]
    if not any(key.startswith("pair:") for key in keys):
        return
    details = [_native_detail_request(view["args"]) for view in views]
    if targets[0] == targets[1] and not any(details):
        return
    for view, ids, key, detail in zip(views, targets, keys, details):
        if key.startswith("pair:"):
            if not (isinstance(ids, list) and len(ids) == 1 and _canvas_handle(ids[0])):
                return
        # A contact sheet already occupies one slot, including all its tile labels.
        elif not (detail or _single_review_reference(view["args"]) or key.startswith("sheet:")
                  or _skill_sheet_sources(view["args"])):
            return
    # Only the two-size view changes representation. A bundled reference must
    # still be fetched on every read, even when its path hasn't changed.
    for view, key in zip(views, keys):
        if key.startswith("pair:"):
            view["packed_key"] = "packed:" + key


def _single_review_reference(args: dict) -> bool:
    """One whole reference, without a crop, group or contact sheet."""
    args = _review_args(args)
    limit = args.get("max_px", 1024)
    if type(limit) is not int or limit < 1:
        return False
    if "skill_image" in args:
        ref = args["skill_image"]
        return (not args.keys() - {"skill_image", "max_px"} and isinstance(ref, dict)
                and ref.keys() == {"id", "path"}
                and all(isinstance(ref.get(k), str) and ref[k] for k in ("id", "path")))
    ids = args.get("ids")
    return (not args.keys() - {"ids", "max_px"} and isinstance(ids, list) and len(ids) == 1
            and _review_source(ids[0]))


def _preview_key(item: dict) -> str:
    if "sample_points" in item["args"]:
        return ""  # Even a packed comparison must refresh the sampling receipt.
    return item.get("packed_key") or _view_canvas_key(item["name"], item["args"])


def _comparison_preview(args: dict, receipt: dict, images: list[str]) -> tuple[str, str, bool] | None:
    """Use only verified PNGs. An overview alone never satisfies a later two-size read."""
    from PIL import Image

    from ..api.bot_media import PLANNER_LONG_EDGE, planner_crop_sheet

    target, = args["ids"]
    expected = ["thumbnail", "overview"] if len(images) == 2 else ["overview"]
    if (receipt.get("id", target) != target or len(images) != len(expected)
            or receipt.get("image_order") != expected):
        return None
    width, height = receipt.get("width"), receipt.get("height")
    limit = args.get("max_px", 1024)
    if (not all(type(n) is int for n in (width, height, limit))
            or min(width, height) < 1 or max(width, height) > limit or limit > PLANNER_LONG_EDGE):
        return None

    def checked_png(url, size):
        if not isinstance(url, str) or not url.startswith("data:image/png;base64,"):
            return None
        data = base64.b64decode(url.split(",", 1)[1], validate=True)
        with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
            return data if image.size == size else None

    try:
        overview = checked_png(images[-1], (width, height))
        if not overview:
            return None
        thumb = receipt.get("thumbnail")
        if len(images) == 2 and isinstance(thumb, dict):
            w, h = thumb.get("width"), thumb.get("height")
            requested = args.get("thumbnail_width", args.get("thumbnail_max_width"))
            if (type(requested) is int and type(w) is int and type(h) is int and 0 < w < width
                    and w == (requested if "thumbnail_width" in args else min(requested, width // 2))
                    and h == max(1, int(height * w / width + 0.5))):
                small = checked_png(images[0], (w, h))
                if small and (packed := planner_crop_sheet(small, overview)):
                    layout, url, _ = packed
                    return url, f" {target}, {layout}: thumbnail {w}x{h} px, overview {width}x{height} px.", True
        return (planner_image_url(images[-1]), f" {target}, overview only {width}x{height} px. "
                "Thumbnail unverified. Request this design separately.", False)
    except (ValueError, SyntaxError, OSError, MemoryError, Image.DecompressionBombError):
        return None


class _ReviewView(NamedTuple):
    parts: list[dict]
    key: str
    # Original two-scale rendering only. A standalone reference needs no copied pixels.
    pair: tuple[dict, dict, list[str], str] | None


def _prior_review_view(pending, messages, previews, viewed):
    """Only a complete, still-visible view immediately before this assistant step can be paired."""
    if not pending or len(messages) < 2:
        return None
    parts = pending.parts
    previous = _tool_image_parts(messages[-2])
    if not previous or len(parts) != len(previous) or any(a is not b for a, b in zip(parts, previous)):
        return None
    if pending.key and pending.key not in viewed:
        return None
    images = parts[1:]
    visible = list(previews)[-len(images):]
    if len(visible) != len(images) or any(p is not v for p, (_, v) in zip(images, visible)):
        return None
    return pending


async def _join_review_views(prior, item, chunk, messages, previews, viewed, sizes):
    """Fit adjacent two-scale reviews and references into two slots without mutating sent requests."""
    if "serial_view" not in item or not chunk or len(chunk) != 2:
        return None
    current = _ReviewView(chunk[1]["content"], _preview_key(item), item["serial_view"])
    if not prior or not (prior.pair or current.pair):
        return current
    if prior.pair and current.pair and prior.pair[0]["ids"] == current.pair[0]["ids"]:
        return current  # A second zoom of the same target is not a second design.

    # Stage both sheets from their original PNGs. A failed second pack must not
    # partially replace the first view or advertise a complete comparison.
    sheets = []
    for view in (prior, current):
        if not view.pair:
            continue
        args, receipt, images, caption = view.pair
        packed = await asyncio.to_thread(_comparison_preview, args, receipt, images)
        if not packed or not packed[2]:
            return current
        url, label, _ = packed
        part = {"type": "image_url", "image_url": {"url": url}}
        sheets.append((view, caption, label, part))

    for view, caption, label, part in sheets:
        replacement = {"role": "user", "content": [{"type": "text", "text": caption + label}, part]}
        packed_key = "packed:" + view.key if view.key else ""
        if view is prior:
            messages[-2] = replacement
            previews.clear()  # Both slots were the previous pair.
            previews.append(((packed_key,), part))
        else:
            chunk[1] = replacement
            item["packed_key"] = packed_key
        sizes[id(part)] = label
        viewed.discard(view.key)
        if packed_key:
            viewed.add(packed_key)
    if not prior.pair and prior.key:
        # Dispatch temporarily evicted this reference. Skill images stay uncached.
        viewed.add(prior.key)
    return None


def _is_scale_pair(calls: list[dict]) -> bool:
    """Compare two scales of the same view or the same ordered sheet."""
    keys = {_view_canvas_key(call["name"], call["args"]) for call in calls}
    keys.discard("")  # Interleaved context reads.
    if len(keys) == 2 and all(key.startswith("crop:") for key in keys):
        targets = []
        for call in calls:
            if _tool_base(call["name"]) != "view_canvas":
                continue
            args = call["args"]
            crop = args.get("crop")
            if not isinstance(crop, dict):
                return False
            targets.append((args.get("ids"), {k: v for k, v in crop.items() if k != "preview_width"}))
        return len(targets) == 2 and targets[0] == targets[1]
    if len(keys) == 2 and all(key.startswith("sheet:") for key in keys):
        # Pin exact keys only. Changes to tile order or regions are not zooms.
        targets = [(c["args"].get("ids"), c["args"].get("tile_crops"))
                   for c in calls if _tool_base(c["name"]) == "view_canvas"]
        return len(targets) == 2 and targets[0] == targets[1]
    return (len(keys) == 2 and all(key.startswith("view:") for key in keys)
            and len({key.split(":", 2)[2] for key in keys}) == 1)


def _cached_preview(key, viewed, previews):
    """Match the newest live pixels, preferring the exact size over a nearby zoom."""
    # A write followed by a fresh read can leave two versions of one key in history.
    for keys, image in reversed(previews):
        if len(keys) != 1 or keys[0].startswith("pair:"):
            continue
        prior, = keys
        if prior in viewed and (prior == key or (key not in viewed and _already_viewed(key, {prior}))):
            return image
    return None


def _cached_view_caption(source_key: str, call_id: str, position: int) -> str:
    """Link reused pixels to the current reply, even after the original turn is dropped."""
    label = f"{_TOOL_IMAGES_PREFIX}view_canvas (cached): {_view_call_label(call_id, position)}"
    # Only whole views permit nearby zoom hits. The limit is not the JPEG size.
    if source_key.startswith("view:"):
        limit = source_key.split(":", 2)[1]
        label += f" Source preview limit max_px={limit}."
    return label


def _prior_crops(pending, messages, previews, viewed, current):
    """Extend only the last visible 1:1 sheet. An edit, refit or intervening tool breaks the chain."""
    if not pending or not previews or len(messages) < 2:
        return []
    part, prior = pending
    keys, latest = previews[-1]
    previous = _tool_image_parts(messages[-2])  # Immediately before this assistant's tool call.
    if (latest is not part or not viewed.issuperset(keys)
            or not previous or len(previous) != 2 or previous[1] is not part):
        return []
    combined = prior + current
    # _review_sheet also checks that repeated targets use the same source grid.
    if (len(combined) > 3 or len({item["id"] for item in combined}) != len(combined)
            or len({item["review_crop"][0] for item in combined}) != len(combined)):
        return []
    return prior


def _retain_comparison_crop(parsed, chunks, messages, previews, keep, lang):
    """A fresh preview would evict its requested partner. Move the original preview as a unit."""
    if len(previews) != keep or keep < 2 or not any("cached_crop" in item for item in parsed):
        return
    # Interleaved context must neither edit the canvas nor consume an image slot.
    views = []
    for item, chunk in zip(parsed, chunks):
        if item.get("deferred"):
            continue
        name = _tool_base(item["name"])
        if name == "view_canvas":
            views.append((item, chunk))
        elif name not in _NON_CANVAS_WRITE_TOOLS or not chunk or len(chunk) != 1:
            return
    # A whole view or contact sheet can displace a packed crop just like another crop.
    # Skip pairs that already carry both images and calls with no new pixels.
    if len(views) != 2 or sum(1 for _, chunk in views for _ in _tool_images(chunk)) != 1:
        return
    cached = next(((item["cached_crop"], ch) for item, ch in views if "cached_crop" in item), None)
    if not cached:
        return
    key, replies = cached
    keys, part = previews[0]
    if key not in keys or any(key in newer for newer, _ in islice(previews, 1, None)):
        return
    # Reuse the exact caption and pixels, including the other members of a crop sheet.
    # The screenshot cap omits the old occurrence without changing earlier requests.
    for message in reversed(messages):
        parts = _tool_image_parts(message)
        if parts and len(parts) == 2 and parts[1] is part:
            position = f"{keys.index(key) + 1}/{len(keys)}"
            replies[0]["content"] = (
                f"[unchanged] 已复用下方第一张预览中的第 {position} 个局部。" if lang == "zh"
                else f"[unchanged] Reused crop {position} in the first preview below."
            )
            messages.append(message)
            previews.rotate(-1)
            return


def _group_tool_replies(messages: list[dict]) -> list[dict]:
    """On the wire, complete each tool-call batch before its image follow-ups."""
    ordered = []
    for replies, group in groupby(messages, lambda m: m.get("role") == "tool" or _tool_image_parts(m) is not None):
        if not replies:
            ordered.extend(group)
            continue
        followups = []
        for message in group:
            if message.get("role") == "tool":
                ordered.append(message)
            else:
                followups.append(message)
        ordered.extend(followups)
    return ordered


def _prune_screenshots(messages: list[dict], keep: int = KEEP_SCREENSHOTS) -> list[dict]:
    """Return a copy of `messages` where only the newest `keep` tool-returned images stay; each older
    one becomes a one-line text placeholder. The user's own attachments are never touched, and the
    stored history (`messages` itself) is left as is, so a later round can still prune correctly."""
    seen = 0
    out: list[dict] = [None] * len(messages)  # type: ignore[list-item]
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        c = _tool_image_parts(m)
        if c is None:
            out[i] = m
            continue
        parts = []
        for part in reversed(c):
            if part.get("type") == "image_url":
                seen += 1
                if seen > keep:
                    part = {"type": "text", "text": "[older screenshot omitted]"}
            parts.append(part)
        out[i] = {**m, "content": parts[::-1]}
    return out


def _raw_keys(steps) -> set:
    return {st["_raw_key"] for st in (steps or []) if isinstance(st, dict) and st.get("_raw_key")}


def _quote_call_keys(name: str, args: dict, model_args: dict | None, chat_id: str):
    # #963: only the placed packaging anchor matches the semantic slot shown on the quote.
    anchor = ""
    if chat_id and name == "generate_image":
        from ..api import product_packaging
        anchor = product_packaging.anchor_for(chat_id)
    key = canon_key(name, args, plan=True, anchor=anchor)
    raw_key = canon_key(name, model_args, plan=True, anchor=anchor) if model_args is not None else None
    return key, raw_key


class _PlanGate:
    """#235: after the user presses 开始, only the quoted calls may run.

    Under the threshold, and when the model never calls quote_plan, each job
    still confirms on its own (#127). Refusing those calls would block a plan
    item the user can still approve one at a time.
    """

    def __init__(self, chat_id: str = "", scope: dict | None = None) -> None:
        self.strict = scope is not None
        saved = scope or {}
        self.keys = {tuple(key) for key in saved.get("keys", [])}
        self.raw_keys = {tuple(key) for key in saved.get("raw_keys", [])}
        self.implicit_images = saved.get("implicit_images") is True
        self.chat_id = chat_id

    def snapshot(self) -> dict:
        return {"keys": sorted(self.keys), "raw_keys": sorted(self.raw_keys),
                "implicit_images": self.implicit_images}

    def allow(self, quote, strict: bool, raw_keys=(), *, implicit_images: bool = False) -> None:
        self.strict = strict
        self.implicit_images = implicit_images
        self.keys = set(quote.keys)
        # The same steps as the model wrote them. A quoted step and its tool call carry the model's
        # arguments; the skill then fills sizes and models on the call, so both forms identify it.
        self.raw_keys = set(raw_keys or ())

    def blocks(self, name: str, args: dict, model_args: Optional[dict] = None) -> bool:
        if not self.strict or name not in PAID_TOOLS:
            return False
        key, raw_key = _quote_call_keys(name, args, model_args, self.chat_id)
        return key not in self.keys and raw_key not in self.raw_keys


TEST_TIMEOUT_S = 10.0


async def fetch_local_llm_models(*, base_url: str, api_key: str = "",
                                 timeout: float = TEST_TIMEOUT_S) -> dict:
    """#877 v2: GET {base}/models via this server. No chat completion. Never echoes the key."""
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return {"ok": False, "code": "no_url", "models": []}
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{base}/models",
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                body = await resp.text()
                if resp.status in (401, 403):
                    return {"ok": False, "code": "auth_failed", "status": resp.status, "models": []}
                if resp.status >= 400:
                    return {"ok": False, "code": "unreachable", "status": resp.status, "models": []}
                try:
                    data = json.loads(body) if body else {}
                except ValueError:
                    data = {}
    except asyncio.TimeoutError:
        return {"ok": False, "code": "timeout", "models": []}
    except (aiohttp.ClientError, OSError) as e:
        return {"ok": False, "code": "unreachable", "detail": str(e)[:200], "models": []}

    rows = data.get("data") if isinstance(data, dict) else None
    models = [
        str(m.get("id") or "")
        for m in (rows or [])
        if isinstance(m, dict) and m.get("id")
    ]
    return {"ok": True, "code": "ok", "models": models, "total": len(models)}


async def test_local_llm(*, base_url: str, api_key: str = "", model: str = "",
                         timeout: float = TEST_TIMEOUT_S) -> dict:
    """#321: light probe — reachability, auth, optional model id. No chat completion."""
    result = await fetch_local_llm_models(base_url=base_url, api_key=api_key, timeout=timeout)
    if not result.get("ok"):
        out = {"ok": False, "code": result.get("code") or "unreachable"}
        if "status" in result:
            out["status"] = result["status"]
        if "detail" in result:
            out["detail"] = result["detail"]
        return out
    models = list(result.get("models") or [])
    want = (model or "").strip()
    if want and models and want not in models:
        return {
            "ok": False,
            "code": "model_missing",
            "model": want,
            "models": models[:20],
        }
    return {"ok": True, "code": "ok", "models": models[:20]}


def _confirmed_final_plan(paid: list, quote) -> tuple[list[str], dict]:
    """Deduped final panel ids on a real quote card, with each panel's line amount.

    An estimate or unpriced line authorizes nothing. Repeating a panel does not
    add a second slot. Preview-only quotes have no composition id.
    """
    if quote is None or any(
            ln.source != "quote" or ln.unpriced or int(ln.units or 0) <= 0 for ln in quote.lines):
        return [], {}
    ids: list[str] = []
    amounts: dict[str, float] = {}
    paired = len(paid) == len(quote.lines)
    for index, it in enumerate(paid):
        args = it.get("args") or {}
        if str(args.get("multi_angle_stage") or "") != "final":
            continue
        panel = str(args.get("composition_id") or "")
        if not panel or panel in ids:
            continue
        ids.append(panel)
        if paired:
            amounts[panel] = float(quote.lines[index].amount or 0)
    return ids, amounts


def _call_price_params(args: dict) -> dict:
    """#953: display-only fields must never reach the pricer.

    A routed quote carries ``_model_choice`` (quote-card / task-history copy) next to the real
    call parameters. Every display field is underscore-prefixed, so dropping those keys keeps
    the pricing inputs exactly what they were before the display payload existed.
    """
    return {k: v for k, v in (args or {}).items() if not str(k).startswith("_")}


def _resolve_active_skill(run, messages, chat_id: str = "") -> str:
    """Skill already on the run, else the first user turn (#705 / #1064), else the
    chat session's loaded skill (#1072 / #1067 context_from_chat).

    A follow-up turn may upload an image without re-attaching the skill chip;
    replayed history is display text, so current_skill_from_messages is empty.
    The chat still has the earlier chip — always_confirm must still apply.

    Imported locally: bot/agent_loop.py late-imports this module, so a top-level
    import here would be a cycle in some import orders.
    """
    skill = (getattr(run, "current_skill", None) if run is not None else None) or ""
    if skill:
        return str(skill)
    from .agent_loop import current_skill_from_chat, current_skill_from_messages
    if not chat_id:
        chat_id = (getattr(run, "chat_id", None) if run is not None else None) or ""
    return current_skill_from_messages(messages) or current_skill_from_chat(str(chat_id or "")) or ""


async def abort_upstream(session, reason: str, *, final: bool = True) -> None:
    """Drop the in-flight chat connection.

    The request's ``async with`` already closes that response. The shared
    session is closed only when this step will not send again, so a later
    retry inside the attempt cap can still open a new connection. Headers
    and bodies are not logged.
    """
    _log.warning("[ComfyArt/local-llm] closing upstream LLM connection (%s)", reason)
    if not final:
        return
    close = getattr(session, "close", None)
    if close is None:
        return
    try:
        result = close()
        if asyncio.iscoroutine(result):
            await result
    except Exception:
        _log.warning("[ComfyArt/local-llm] upstream close failed", exc_info=True)


async def _drain_task(task: "asyncio.Task") -> None:
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass


class LocalLlmProvider(AgentProvider):
    id = "local-llm"
    label = "Local LLM"
    # #754 (kit): LM Studio frees VRAM for ComfyUI while waiting; hosted endpoints override this.
    unloads_lms_during_waits = True

    def __init__(self, *, host: Optional[AgentHost] = None, base_url: Callable[[], str]) -> None:
        self._host = resolve_host(host)
        self._base_url_source = base_url
        self._probe_cache: Optional[tuple[float, str, ProviderStatus]] = None

    def capabilities(self) -> ProviderCaps:
        return ProviderCaps(stateful=False, tools="mcp", attachments=True)

    def _base_url(self) -> str:
        return self._base_url_source().strip().rstrip("/")

    def _api_headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        key = os.environ.get(self._host.local_llm_key_env or _API_KEY_ENV, "")
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    @staticmethod
    def _mcp_headers() -> dict:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }

    async def _request_json(self, session: aiohttp.ClientSession, method: str,
                            url: str, *, headers: dict,
                            json_body: Optional[dict] = None,
                            timeout: float = 120) -> dict:
        from .llm_input_envelope import FrozenJsonBody
        frozen = isinstance(json_body, FrozenJsonBody)
        if frozen:
            headers = {k: v for k, v in headers.items() if k.lower() != "content-type"}
            headers["Content-Type"] = "application/json"
        from .llm_scope_activation import no_auxiliary_redirects
        no_redirect = frozen or no_auxiliary_redirects()
        payload = {"data": json_body.encoded} if frozen else {"json": json_body}
        if no_redirect:
            payload["allow_redirects"] = False
        async with session.request(
            method, url, headers=headers, **payload,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            text = await resp.text()
            if resp.status >= 400 or (no_redirect and 300 <= resp.status < 400):
                raise LlmHttpError(resp.status, text,
                                   _retry_after(resp.headers.get("Retry-After")))
            return json.loads(text) if text else {}

    async def _request_auxiliary_json(self, purpose, session, method, url, *, headers,
                                      json_body=None, timeout=120):
        from .llm_scope_activation import auxiliary_request
        with auxiliary_request(purpose, method, url, json_body):
            return await self._request_json(session, method, url, headers=headers,
                                            json_body=json_body, timeout=timeout)

    async def probe(self) -> ProviderStatus:
        now = time.monotonic()
        base = self._base_url()
        if self._probe_cache and self._probe_cache[1] == base and now - self._probe_cache[0] < PROBE_CACHE_S:
            return self._probe_cache[2]
        if not base:
            status = ProviderStatus(
                available=False,
                detail="no endpoint configured — set the Local LLM endpoint "
                       "URL under Agent Settings",
            )
            self._probe_cache = (now, base, status)
            return status
        try:
            async with aiohttp.ClientSession() as session:
                data = await self._request_auxiliary_json(
                    "catalog", session, "GET", f"{base}/models",
                    headers=self._api_headers(), timeout=10,
                )
            models = [str(m.get("id") or "") for m in data.get("data") or []]
            models = [m for m in models if m]
            if not models:
                status = ProviderStatus(
                    available=False,
                    detail="the endpoint is up but reports no models — load "
                           "a model first",
                )
            else:
                status = ProviderStatus(
                    available=True, version=models[0], logged_in=True,
                )
        except _NET_ERRORS as e:
            status = ProviderStatus(available=False, detail=str(e))
        self._probe_cache = (now, base, status)
        return status

    async def list_models(self) -> list[str]:
        base = self._base_url()
        if not base:
            return []
        try:
            async with aiohttp.ClientSession() as session:
                data = await self._request_auxiliary_json(
                    "catalog", session, "GET", f"{base}/models",
                    headers=self._api_headers(), timeout=10,
                )
            models = [str(m.get("id") or "") for m in data.get("data") or []]
            return [m for m in models if m]
        except _NET_ERRORS:
            return []

    async def _mcp_list_tools(self, session: aiohttp.ClientSession,
                              endpoint: str) -> list[dict]:
        data = await self._request_auxiliary_json(
            "mcp_list", session, "POST", endpoint, headers=self._mcp_headers(),
            json_body={"jsonrpc": "2.0", "id": "tools", "method": "tools/list",
                       "params": {}}, timeout=30,
        )
        tools = (data.get("result") or {}).get("tools") or []
        return [t for t in tools if t.get("name") in self._host.core_tools]

    async def _mcp_call_tool(self, session: aiohttp.ClientSession,
                             endpoint: str, name: str,
                             arguments: dict) -> tuple[str, list[str]]:
        data = await self._request_auxiliary_json(
            "mcp_call", session, "POST", endpoint, headers=self._mcp_headers(),
            json_body={"jsonrpc": "2.0", "id": f"call-{name}",
                       "method": "tools/call",
                       "params": {"name": name, "arguments": arguments}},
            timeout=560 if name == "ask_user" else 200,
        )
        if not isinstance(data, dict):
            data = {}
        # #706: a JSON-RPC error (unknown / garbled tool name) used to become an empty tool
        # result, so the model retried it forever. Surface the message and, for a missing
        # tool, name the real one.
        err = data.get("error")
        if err:
            message = str(err.get("message") or err) if isinstance(err, dict) else str(err)
            if "unknown tool" in message.lower():
                from .run_budget import unknown_tool_message
                from .guide import CORE_MCP_TOOLS
                message = unknown_tool_message(name, arguments, known=CORE_MCP_TOOLS)
            return "[tool error] " + message, []
        result = data.get("result") or {}
        content = result.get("content")
        text = self._extract_text(content)
        images = [f"data:{b.get('mimeType') or 'image/png'};base64,{b['data']}"
                  for b in content or [] if isinstance(b, dict)
                  and b.get("type") == "image" and b.get("data")]
        if result.get("isError"):
            return "[tool error] " + text, []
        return text, images

    @staticmethod
    def _extract_text(content: object) -> str:
        if isinstance(content, str):
            return content
        parts = []
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(str(block.get("text") or ""))
        return "\n".join(parts)

    @staticmethod
    def _build_tools(tools: list[dict]) -> list[dict]:
        functions = []
        for tool in tools:
            schema = tool.get("inputSchema") or {"type": "object", "properties": {}}
            # Chat Completions rejects these keywords at the parameter root.
            # Keep nested constraints and the original MCP schema for validation.
            parameters = {key: value for key, value in schema.items()
                          if key not in _CHAT_FUNCTION_ROOT_UNSUPPORTED}
            description = str(tool.get("description") or "").strip()
            if tool["name"] == "view_canvas":
                description += (
                    f" Only the latest {KEEP_SCREENSHOTS} tool screenshots reach you each round."
                    " Inspect larger sets in batches and note findings before requesting more."
                )
            functions.append({
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": description,
                    "parameters": parameters,
                },
            })
        return functions

    @staticmethod
    def _history_messages(history: Optional[list[dict]], *,
                          context_window: Optional[int] = None,
                          reserved_tokens: int = 0, max_input_tokens: int = 0) -> list[dict]:
        """#234: keep history inside 70% of the model window. Unknown window = 270k fallback."""
        return fit_history(history, context_window=context_window,
                           reserved_tokens=reserved_tokens, max_input_tokens=max_input_tokens)

    async def _context_window(self, session: aiohttp.ClientSession, model: str) -> int:
        """Tokens in `model`'s window, from the endpoint's /models payload. If it does
        not say, the model is missing, or the request fails: #493 known-model table,
        then the 270k fallback. A window learnt from an overflow error (#493) is cached
        here too.

        #390-2: cached per (endpoint, model). The same model id on another endpoint
        (e.g. a local 8k quant vs. a hosted 128k one) is looked up again."""
        cache: dict = getattr(self, "_model_windows", None) or {}
        self._model_windows = cache
        if getattr(self, "_max_inputs", None) is None:
            self._max_inputs: dict = {}
        base = self._base_url()
        if not base:
            return resolve_context_window(model)
        key = (base, model)
        if model and key in cache:
            return cache[key]
        try:
            data = await self._request_auxiliary_json(
                "catalog", session, "GET", f"{base}/models", headers=self._api_headers(), timeout=10)
        except _NET_ERRORS:
            return resolve_context_window(model)
        if isinstance(data, dict):
            for entry in data.get("data") or []:
                if not isinstance(entry, dict) or not entry.get("id"):
                    continue
                # Every listed id is cached from this one fetch (declared window, else
                # table / fallback), so a model without a window does not refetch.
                cache[(base, str(entry["id"]))] = (explicit_context_window(entry)
                                                   or resolve_context_window(str(entry["id"])))
                max_input = declared_max_input(entry)
                if max_input:
                    self._max_inputs[(base, str(entry["id"]))] = max_input
        # Remember a miss too (as the table / fallback value), so a model that never
        # advertises a window does not refetch /models on every turn. A failed
        # request is not cached.
        if model and key not in cache:
            cache[key] = resolve_context_window(model)
        return cache.get(key) or resolve_context_window(model)

    def _declared_max_input(self, model: str) -> int:
        """#493: max_input_tokens the endpoint's /models declared for `model`, 0 when unknown."""
        return (getattr(self, "_max_inputs", None) or {}).get((self._base_url(), model), 0)

    def _input_budget(self, model: str, window: int) -> int:
        """#493: input budget for this endpoint + model = min(70% of window, declared max_input_tokens)."""
        return input_token_budget(window, self._declared_max_input(model))

    async def _wait_stage_done(self, session: aiohttp.ClientSession,
                               endpoint: str, args: dict, model: str,
                               handle: TurnHandle) -> str:
        args = dict(args)
        args.setdefault("timeout_s", 170)
        unloaded = bool(self.unloads_lms_during_waits) and bool(lms.lms_bin()) and await lms.unload_models()
        try:
            raw = ""
            # Each MCP wait_generation blocks up to 170s; cap the whole stage at 30 min so the
            # agent loop can surface "still generating" instead of blocking past the wait cap.
            from .run_budget import ProgressTracker
            limit = float(ProgressTracker.wait_max_s)
            started = self._run_clock()
            for _ in range(_MAX_WAIT_SLICES):
                if handle.stop_requested:
                    break
                if self._run_clock() - started >= limit:
                    break
                raw, _images = await self._mcp_call_tool(
                    session, endpoint, self._host.wait_tool or "wait_generation", args)
                try:
                    data = json.loads(raw)
                except ValueError:
                    break
                if not isinstance(data, dict) or data.get("status") != "running":
                    break
                # #754 (kit): resume after the last output already seen instead of re-reading it
                if data.get("after_output_id") is not None:
                    args["after_output_id"] = data["after_output_id"]
            return raw
        finally:
            if unloaded:
                await lms.load_model(model)

    def _max_steps(self) -> int:
        """#232: the step limit is configurable (env here; the built-in agent also reads its setting)."""
        return max_steps_from(os.environ.get(_MAX_STEPS_ENV), _MAX_ITERATIONS)

    def _run_policy(self):
        """#391: the single policy entry (system -> workspace -> user -> plan); env here."""
        from .run_budget import resolve_policy
        return resolve_policy()

    def _paid_run_context(self, turn: TurnRequest, *, window: int, lang: str, policy):
        """#400: legacy fixed-step loop still needs a RunContext so paid tools hit the same
        paid_gate as agent-loop (over-quote confirm / unattended skip / pending marker).
        store=None keeps legacy non-resumable (no run_ events); gating does not need the store."""
        import uuid
        from . import agent_loop
        from .run_budget import BudgetLimits, ProgressTracker, RunBudget
        limits = BudgetLimits.from_policy(policy, window=window, tier="single_gen")
        budget = RunBudget(limits, k=policy["projection_window"], soft_fraction=policy["soft_fraction"],
                           clock=self._run_clock)
        tracker = ProgressTracker(policy["stall_steps"], policy["readonly_max"],
                                  policy["tool_fail_max"], policy["repeat_max"])
        ctx = agent_loop.RunContext(
            run_id=f"legacy-{uuid.uuid4().hex[:12]}", store=None,
            lease_owner=turn.lease_owner or f"legacy-{uuid.uuid4().hex[:8]}",
            policy=policy, budget=budget, tracker=tracker,
            mode=turn.run_mode or "interactive",
            goal=turn.goal_text or turn.user_text, lang=lang,
            owner_id=turn.owner_id, workspace_id=turn.workspace_id,
            project_id=turn.project_id or "local", window=window)
        ctx.pricer = self._price_call
        return ctx

    _run_clock = staticmethod(time.monotonic)  # #391 wall-time source (tests swap it)

    def _run_store(self):
        from .run_store import get_run_store
        return get_run_store()

    async def _price_call(self, name: str, args: dict):
        """#391: price of one paid call (the quote it is capped by). None when unknown."""
        args = _call_price_params(args)  # #953: display-only keys stay out of routing/pricing
        model = str(args.get("model") or "")
        if not model:
            return None
        # #734: an unregistered model falls back to Auto in the tool, so price what will really run. A pricing
        # error here propagates and paid_gate fails closed (#732).
        from ..api.mcp_tools.canvas import _auto_choice, quote_route, unregistered_model
        if unregistered_model(name, args):
            clean = {k: v for k, v in args.items() if k not in ("model", "auto_model")}
            choice = _auto_choice(name, clean) or {}
            model = str(choice.get("edit_model") or choice.get("model") or "")
            if not model:
                return None
            args = clean
        if name == "generate_image":
            # #956 / #957: refuse to price a silent text-to-image fallback when
            # required skill params are missing. Valid args (and #910 refs/base
            # image_edit routing) are priced as the model that will actually run.
            routed = quote_route(name, args)
            if routed and (routed[1] or {}).get("param_blocked"):
                raise ValueError(routed[1]["param_blocked"]["error"])
            if routed and routed[0]:
                # #953: quote_route adds the display-only `_model_choice`; the pricer sees the call only.
                model, args = routed[0], _call_price_params(routed[1] or {})
        result = await self._price_one(model, args)
        # #968: _price_one answers (price, source, reason); this single-call budget cap only needs the amount.
        return result[0] if isinstance(result, tuple) else result

    def _blocked_model_post(self, handle: TurnHandle | None = None) -> str:
        return str(getattr(self, "_model_blocked", "") or getattr(handle, "model_blocked", "") or "")

    def _refuse_blocked_model_post(self, handle: TurnHandle | None = None) -> None:
        reason = self._blocked_model_post(handle)
        if reason:
            from .llm_usd_gate import LlmBudgetBlocked
            raise LlmBudgetBlocked("browser_tab_required", reason)

    def _note_llm_account(self, account: dict) -> dict:
        rows = getattr(self, "llm_call_accounts", None)
        if not isinstance(rows, list):
            rows = []
            self.llm_call_accounts = rows
        rows.append(account)
        return account

    async def _post_cancellable(self, session, url: str, body: dict, handle: TurnHandle) -> dict:
        """One POST. Turn cancel cancels the in-flight task so the client connection closes."""
        task = asyncio.create_task(self._request_json(
            session, "POST", url, headers=self._api_headers(),
            json_body=body, timeout=_LLM_TIMEOUT_S))
        try:
            while not task.done():
                if handle.stop_requested:
                    task.cancel()
                    await _drain_task(task)
                    raise asyncio.CancelledError()
                await asyncio.wait({task}, timeout=0.05)
            return task.result()
        except asyncio.CancelledError:
            if not task.done():
                task.cancel()
                await _drain_task(task)
            raise

    async def _llm_request(self, session: aiohttp.ClientSession, url: str,
                           body: dict, emit: EmitFn, handle: TurnHandle, attempts=None) -> dict:
        """POST one step's chat call.

        Timeouts, 429 and 5xx retry only while ``attempts`` still has room.
        ``finish_reason=length`` is never retried. The same budget is shared
        with overflow and reasoning resends. Tool calls never go through here.
        """
        from .llm_call_guard import (
            AttemptBudget, LlmCallAborted, LlmOutputTruncated, output_truncated,
            prepare_chat_body, record_response, record_unknown,
        )

        self._refuse_blocked_model_post(handle)
        body = prepare_chat_body(url, body, tier="chat")
        if isinstance(body.get("messages"), list):
            body = {**body, "messages": _group_tool_replies(body["messages"])}
        if attempts is None:
            attempts = AttemptBudget()
        retry_ordinal = 0
        while True:
            if handle.stop_requested:
                await abort_upstream(session, "turn_cancelled")
                raise LlmCallAborted(self._note_llm_account(record_unknown(url, body, "cancelled")))
            if not attempts.allow():
                await abort_upstream(session, "attempt_cap")
                raise LlmCallAborted(self._note_llm_account(record_unknown(url, body, "attempt_cap")))
            attempts.take()
            try:
                data = await self._post_cancellable(session, url, body, handle)
            except asyncio.TimeoutError as e:
                final = not attempts.allow() or handle.stop_requested
                await abort_upstream(session, "timeout", final=final)
                account = self._note_llm_account(record_unknown(url, body, "timeout"))
                if final:
                    _log.warning(
                        "[ComfyArt/local-llm] LLM timeout request %d/%d; closed the connection; "
                        "not sending this step again",
                        attempts.used, attempts.limit)
                    raise LlmCallAborted(account) from e
                retry_ordinal += 1
                await self._emit_retry(emit, "timeout", retry_ordinal, attempts, e)
                if not await self._wait_retry(handle, "timeout", retry_ordinal, attempts, e):
                    await abort_upstream(session, "turn_cancelled")
                    raise LlmCallAborted(self._note_llm_account(record_unknown(url, body, "cancelled")))
            except asyncio.CancelledError:
                if not handle.stop_requested:
                    raise
                await abort_upstream(session, "turn_cancelled")
                raise LlmCallAborted(self._note_llm_account(record_unknown(url, body, "cancelled")))
            except LlmHttpError as e:
                kind = _retry_kind(e)
                if not kind or not attempts.allow() or handle.stop_requested:
                    if handle.stop_requested:
                        await abort_upstream(session, "turn_cancelled")
                        self._note_llm_account(record_unknown(url, body, "cancelled"))
                    raise
                retry_ordinal += 1
                await self._emit_retry(emit, kind, retry_ordinal, attempts, e)
                if not await self._wait_retry(handle, kind, retry_ordinal, attempts, e):
                    await abort_upstream(session, "turn_cancelled")
                    raise LlmCallAborted(self._note_llm_account(record_unknown(url, body, "cancelled")))
            except aiohttp.ClientError:
                await abort_upstream(session, "disconnect")
                self._note_llm_account(record_unknown(url, body, "disconnect"))
                raise
            else:
                if output_truncated(data):
                    account = self._note_llm_account(record_unknown(url, body, "length"))
                    _log.warning(
                        "[ComfyArt/local-llm] finish_reason=length request %d/%d; not retrying",
                        attempts.used, attempts.limit)
                    raise LlmOutputTruncated(account)
                self._note_llm_account(record_response(url, body, data))
                return data

    async def _emit_retry(self, emit, kind: str, ordinal: int, attempts, exc: BaseException) -> None:
        _log.warning("[ComfyArt/local-llm] LLM %s, retry %d/%d (request %d/%d)",
                     kind, ordinal, attempts.limit, attempts.used, attempts.limit)
        await emit(BotEvent(t="retry", name=kind, input={
            "attempt": ordinal, "max": attempts.limit, "wait_s": 0,
            "until": int(time.time() * 1000),
            "http_status": getattr(exc, "status", 0)}))

    async def _wait_retry(self, handle, kind: str, ordinal: int, attempts, exc: BaseException) -> bool:
        """Sleep the backoff. Return False when the turn was cancelled during the wait."""
        if kind == "429":
            ra = getattr(exc, "retry_after", None)
            wait = min(_RATE_LIMIT_WAIT_CAP_S, ra if ra is not None else _RATE_LIMIT_WAIT_S[min(ordinal - 1, 1)])
        else:
            wait = _RETRY_BACKOFF_S[min(ordinal - 1, len(_RETRY_BACKOFF_S) - 1)]
        end = time.monotonic() + wait
        while not handle.stop_requested and time.monotonic() < end:
            await asyncio.sleep(min(0.25, max(0.0, end - time.monotonic())))
        return not handle.stop_requested

    def remember_window(self, model: str, window: int) -> None:
        """#493: store a window for (current endpoint, model), e.g. one learnt from an overflow."""
        if not model or not isinstance(window, int) or window <= 0:
            return
        cache: dict = getattr(self, "_model_windows", None) or {}
        self._model_windows = cache
        cache[(self._base_url(), model)] = window

    async def _llm_request_fit(self, session: aiohttp.ClientSession, url: str, body: dict,
                               emit: EmitFn, handle: TurnHandle, *, model: str, window: int,
                               refit, attempts=None) -> tuple[dict, int]:
        """#493 overflow guard around _llm_request. On a context-exceeded error: read the real
        window from the error (else max(OVERFLOW_FLOOR, window * OVERFLOW_SHRINK)), cache it for (endpoint, model),
        re-fit the messages with `refit(messages, new_window)` and resend exactly once. A second
        overflow (or any other error) is raised. Returns (data, window used).

        Loop guard / billing: the failed request returned no message, so it reaches neither the
        tool-call repeat detector nor charge_request; the caller sees one response for one step.
        The overflow resend spends the same attempt budget as the first POST."""
        from .llm_call_guard import AttemptBudget
        if attempts is None:
            attempts = AttemptBudget()
        try:
            return await self._llm_request(session, url, body, emit, handle, attempts), window
        except LlmHttpError as e:
            if not is_context_overflow(e) or handle.stop_requested or not attempts.allow():
                raise
            stated = parse_overflow_window(e.body)
            if not 0 < stated < window and window <= OVERFLOW_FLOOR:
                raise  # #493 P2: no number and already at/below the floor: nothing smaller to try
            new_window = stated if 0 < stated < window else min(
                window - 1, max(OVERFLOW_FLOOR, int(window * OVERFLOW_SHRINK)))  # P2: never >= original
            _log.warning("[ComfyArt/local-llm] context overflow for %s: window %d -> %d, resend once",
                         model, window, new_window)
            self.remember_window(model, new_window)
            # #493 B2: re-fit to min(70% of the new window, declared max_input_tokens).
            fit_window = new_window
            max_input = self._declared_max_input(model)
            if max_input:
                fit_window = min(new_window, max_input * 100 // _INPUT_BUDGET_PERCENT)
            resent = {**body, "messages": refit(list(body.get("messages") or []), fit_window)}
        return await self._llm_request(session, url, resent, emit, handle, attempts), new_window

    async def _summarize_llm(self, session, base: str, model: str, previous: str, new_turns: str) -> str:
        """One model call: previous summary + newly pushed-out turns -> updated summary. No retries."""
        from .llm_call_guard import prepare_chat_body, record_response, record_unknown

        self._refuse_blocked_model_post()
        url = f"{base}/chat/completions"
        body = prepare_chat_body(url, {"model": model, "temperature": 0.1, "messages": [
            {"role": "system", "content": _rb.SUMMARY_PROMPT},
            {"role": "user", "content": f"Previous summary:\n{previous or '(none)'}\n\n"
                                        f"Turns that just left the context:\n{new_turns}"}]}, tier="summary")
        try:
            data = await self._request_json(
                session, "POST", url, headers=self._api_headers(),
                json_body=body, timeout=_rb.DEFAULTS["summary_timeout_s"])
        except asyncio.TimeoutError:
            await abort_upstream(session, "summary_timeout")
            self._note_llm_account(record_unknown(url, body, "timeout"))
            _log.warning(
                "[ComfyArt/local-llm] summary timeout; closed the upstream connection; "
                "timeout retry cap is 0, not sending this request again")
            raise
        except asyncio.CancelledError:
            await abort_upstream(session, "summary_cancelled")
            self._note_llm_account(record_unknown(url, body, "cancelled"))
            raise
        self._note_llm_account(record_response(url, body, data))
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        return _THINK_RE.sub("", self._extract_text(msg.get("content") or "")).strip()

    async def _history_with_model_summary(self, session, base: str, model: str, turn, window: int,
                                          *, reserved: int) -> list[dict]:
        """#390-1: the rule fit decides what stays verbatim (last 6 turns at most, 70% of the window);
        the turns it pushed out get a rolling model summary (<= summary_token_cap(window), cut to the room left)."""
        max_input = self._declared_max_input(model)
        msgs, head, room = _fit_history(turn.history, window, reserved, max_input)
        if not head:
            return msgs
        head_texts = ["\n".join(f"{m['role']}: {m['content']}" for m in _render_turns([t])) for t in head]
        rule = str(msgs[0]["content"])

        async def llm(previous: str, new_turns: str) -> str:
            return await self._summarize_llm(session, base, model, previous, new_turns)
        text, source, _n = await _rb.model_summary(head_texts, rule, llm, model_id=model,
                                                     timeout_s=_rb.DEFAULTS["summary_timeout_s"],
                                                     **_owner_kw(turn))
        if source == "rule":
            return msgs
        text = truncate_to_tokens(f"{_SUMMARY_HEADER}\n{text}", room)
        return [{"role": "system", "content": text}, *msgs[1:]] if text else msgs[1:]

    def _threshold(self) -> float:
        from ..api.wavespeed import confirm_usd
        return float(confirm_usd())

    async def _price_one(self, model: str, inputs: dict):
        """#968: (price, source, reason) from the three-state quote; the source must reach the quote card so
        an `estimate` fallback is never rendered as an exact price."""
        from ..api.wavespeed import quote_detail
        return await quote_detail(model, inputs)

    async def _models_for(self, feature: str):
        from ..api.wavespeed import grouped_models
        grouped = await grouped_models()
        feat = grouped.get(feature) or {}
        rows = []
        for m in feat.get("models") or []:
            price = m.get("price")
            rows.append((str(m.get("id") or ""),
                         float(price) if isinstance(price, (int, float)) and not isinstance(price, bool) else None))
        return rows

    async def _quote_steps(self, steps, lang: str, *, active_skill: Optional[str] = None,
                           force_confirm: bool = False):
        from .plan_quote import build_quote
        return await build_quote(steps, lang, threshold=self._threshold(),
                                 pricer=self._price_one, models_for=self._models_for, router=self._quote_route,
                                 active_skill=active_skill, force_confirm=force_confirm)

    @staticmethod
    def _quote_route(tool: str, args: dict, position: int = 0):
        """#910: the routed model and price inputs of one step (canvas.quote_route); None when not routable.
        #959: `position` is the step's 0-based place in the quoted plan (per-image skills preview 1..n)."""
        from ..api.mcp_tools.canvas import quote_route
        return quote_route(tool, args, position=position)

    async def _confirm_plan(self, spec: dict, turn: TurnRequest, handle: TurnHandle, *,
                            run=None, messages: Optional[list] = None) -> str:
        """'start', 'cancel' (the user's Cancel / dismiss) or 'unattended' (no live turn to ask: nothing
        is charged and it is not a user stop). #418: an interactive card waits indefinitely, and the run
        is checkpointed as 'awaiting_confirm' while it does."""
        if handle.stop_requested:
            return "cancel"
        from ..api.bot_turns import ACTIVE_TURNS
        from ..api.mcp_tools.bot_tools import _await_ask
        state = ACTIVE_TURNS.get(turn.chat_id)
        if state is None:
            return "unattended"
        state.awaiting = "confirm"
        if run is not None:
            try:
                run.checkpoint(messages, status="awaiting_confirm", detail="plan_quote")
            except Exception:
                _log.warning("[ComfyArt/local-llm] awaiting_confirm checkpoint failed", exc_info=True)
        # A card whose skill row declares a confirm lifetime carries expires_at.
        # It waits until that deadline; every other confirm still waits forever.
        deadline = spec.get("expires_at")
        timed = isinstance(deadline, (int, float)) and not isinstance(deadline, bool)
        try:
            if timed:
                import time as _time
                outcome = await _await_ask(turn.chat_id, state, spec,
                                           timeout=max(0.0, float(deadline) - _time.time()))
            else:
                outcome = await _await_ask(turn.chat_id, state, spec, wait_forever=True)
        except Exception:
            _log.exception("[ComfyArt/local-llm] plan confirm failed")
            return "cancel"
        finally:
            state.awaiting = ""
        if outcome.get("status") == "expired":
            return "expired"
        selected = outcome.get("selected") or []
        if outcome.get("status") == "answered" and "start" in selected:
            # The ask id is this confirmation. Repeating it must not add the plan again.
            spec["confirmation_id"] = str(outcome.get("ask_id") or "")
            return "start"
        return "cancel"

    def _prepared_plan_steps(self, raw_steps, turn, run) -> list:
        """quote_plan steps as they will be submitted: an image step gets the same skill sizing and
        model pin as its tool call, so the card prices what runs. Each keeps the key of the model's
        own arguments (`_raw_key`) for the plan gate."""
        if not isinstance(raw_steps, list):
            return []
        out = []
        quoted_images: dict[str, int] = {}
        for position, st in enumerate(raw_steps):
            if not isinstance(st, dict):
                out.append(st)
                continue
            tool = str(st.get("tool") or "")
            raw_args = st.get("arguments") if isinstance(st.get("arguments"), dict) else {}
            new = dict(st)
            new["_raw_key"] = canon_key(tool, raw_args, "", plan=True, plan_position=position)
            if _tool_base(tool) == "generate_image":
                try:
                    from .plan_quote import units_of
                    from .skill_output import apply_generate, output_of, resolve
                    from .ref_orientation import ref_image_bytes
                    _ut = getattr(turn, "user_text", "") or ""
                    current_skill = getattr(run, "current_skill", "")
                    prepared = apply_generate(
                        dict(raw_args), current_skill,
                        user_text=_ut,
                        ref_image=ref_image_bytes(raw_args.get("refs"), _ut, getattr(turn, "attachments", None)),
                        current_preset=getattr(run, "current_preset", "") if run is not None else "",
                        confirmed_images=confirmed_quote_budget(run)[1])
                    sid = resolve(prepared.get("skill") or current_skill)
                    limit = (output_of(sid) or {}).get("images_max")
                    if sid and limit is not None:
                        used = quoted_images.get(sid, 0)
                        if used >= limit:
                            continue
                        units = min(units_of("generate_image", prepared), limit - used)
                        prepared["count"] = units
                        quoted_images[sid] = used + units
                except Exception:
                    _log.warning("[ComfyArt/local-llm] quote step prep failed; pricing as written", exc_info=True)
                    prepared = dict(raw_args)
                new["arguments"] = prepared
                if prepared.get("model"):
                    new["model"] = prepared["model"]
            out.append(new)
        return out

    def _implicit_step(self, item: dict, lang: str) -> dict:
        args = item["args"]
        return {
            "text": _step_label(item["name"], args, lang),
            "tool": item["name"],
            "model": str(args.get("model") or ""),
            "arguments": args,
        }

    async def _confirm_over_quote(self, turn, handle, lang: str, name: str, price: float, left: float) -> bool:
        """#391: a paid call over the run's remaining quote needs an explicit yes; never auto-continue.
        #393: a dedicated card (not QuestionCard) built from the shared bot/over_quote.json schema; the
        answer is selected [confirm] | [decline]. Anything else (dismiss, timeout, no live turn) declines."""
        if handle is not None and handle.stop_requested:
            return False
        from ..api.bot_turns import ACTIVE_TURNS
        from ..api.mcp_tools.bot_tools import _await_ask
        state = ACTIVE_TURNS.get(turn.chat_id) if turn is not None else None
        if state is None:
            return False
        try:
            outcome = await _await_ask(turn.chat_id, state, over_quote_spec(lang, price))
        except Exception:
            _log.exception("[ComfyArt/local-llm] over-quote confirm failed")
            return False
        return outcome.get("status") == "answered" and OVER_QUOTE["confirm"] in (outcome.get("selected") or [])

    async def _emit_mcp(self, item: dict, *, session, turn, emit, handle,
                        done: list, lang: str, skill_cache: dict, llm_model: str,
                        run=None, cache_hits: int = 0, batch_position: int = 1,
                        viewed_canvas: Optional[set] = None, crop_baselines: Optional[dict] = None,
                        review_inputs: Optional[_ReviewInputs] = None,
                        exact_scale: bool = False,
                        preview_sizes: Optional[dict[int, str]] = None) -> list[dict]:
        """Run one real MCP tool and return the chat messages for it. Emits the tool row."""
        name, args, tc_id = item["name"], item["args"], item["id"]
        skill_key = item["skill_key"]
        cached = item["cached"] = item["cached"] and skill_key in skill_cache
        view_key = _preview_key(item)
        layout_key = view_key or _view_canvas_key(name, _review_args(args))
        view_unchanged = _already_viewed(view_key, viewed_canvas, exact_scale=exact_scale)
        price = 0.0
        if run is not None and name in PAID_TOOLS:
            from . import agent_loop

            async def ask(n, a, p, left):
                return await self._confirm_over_quote(turn, handle, lang, n, p, left)

            def reserve():
                return reserve_image_attempt(
                    run, args, item.get("quote_args", args), item.get("model_args"), turn.chat_id, lang)

            action, text, price = await agent_loop.paid_gate(
                run, name, args, ask, call_id=tc_id or "",
                on_admitted=reserve if name == "generate_image" else None,
                should_stop=lambda: handle.stop_requested)
            if action != "call":
                # #706: a skip with no text (quote / refuse that never said why) must not look like success.
                shown = text or ""
                notice = ""
                if not shown.strip():
                    explained = explain_unsubmitted(name, "", lang)
                    if explained:
                        shown, notice = explained
                await emit(BotEvent(t="tool_use", name=name, input=args, id=tc_id))
                await emit(BotEvent(
                    t="tool_result", name=name, text=shown, id=tc_id,
                    is_error=bool(notice) or shown.startswith(("[error]", "[tool error]")),
                    detail="" if notice else ("cancelled" if action == "skip" else "")))
                if notice:
                    await emit(BotEvent(t="notify", text=notice))
                return [{"role": "tool", "tool_call_id": tc_id or name, "content": shown}]
        await emit(BotEvent(t="tool_use", name=name, input=args, id=tc_id))
        tool_failed = False
        images: list[str] = []
        from .agent_loop import lease_heartbeat
        if name == "skill" and args.get("action") == "save":
            # A save can change a name alias or update storage before its reply arrives.
            skill_cache.clear()
        # A browser edit can land even if its reply times out or reports an error.
        # Invalidate before dispatch, keeping crop baselines for the next readback.
        if viewed_canvas and _tool_base(name) not in _NON_CANVAS_WRITE_TOOLS:
            viewed_canvas.clear()
        try:
            async with lease_heartbeat(run if (run is not None and not cached and not view_unchanged) else None):
                if cached:
                    # #960: a silent replay looked like fresh content, so the model re-read the same
                    # page. Say it is cached and name the recovery path instead.
                    _log.info("[ComfyArt/agent] skill read from cache (%d this turn): %s",
                              cache_hits, skill_key.replace("\x00", " | "))
                    note = _CACHED_SKILL_NOTE["zh" if lang == "zh" else "en"]
                    result_text = note + skill_cache[skill_key]
                elif view_unchanged:
                    if view_key.startswith("crop:"):
                        item["cached_crop"] = view_key
                    # A near match skips rendering too, but does not verify the requested size.
                    _log.info("[ComfyArt/agent] view_canvas unchanged, skipping image attach: %s", view_key)
                    locale = "zh" if lang == "zh" else "en"
                    exact = viewed_canvas is not None and view_key in viewed_canvas
                    note = _VIEW_CANVAS_UNCHANGED_NOTE if exact else _VIEW_CANVAS_SIMILAR_NOTE
                    result_text = note[locale]
                    if ("crop" not in args and "tile_crops" not in args
                            and turn.user_text.startswith("[Review: ON]\n\n")):
                        result_text += _VIEW_CANVAS_DETAIL_HINT[locale]
                elif name == "wait_generation":
                    result_text = await self._wait_stage_done(
                        session, turn.mcp_endpoint, args, llm_model, handle)
                    result_text = _append_wait_refs_hint(
                        result_text, lang, review=turn.user_text.startswith("[Review: ON]\n\n"),
                        review_inputs=review_inputs,
                    )
                else:
                    result_text, images = await self._mcp_call_tool(
                        session, turn.mcp_endpoint, name, args)
        except _NET_ERRORS as e:
            result_text = f"[error] {type(e).__name__}: {e}"
            tool_failed = True
        submit_charge = (note_submit_outcome(run, item.get("quote_args", args), result_text,
                                             model_args=item.get("model_args"), chat_id=turn.chat_id)
                         if name == "generate_image" else None)
        # #706: quote-only / model refusal / empty generate_image — say why, do not look like a submit.
        user_notice = ""
        explained = explain_unsubmitted(name, result_text, lang)
        if explained:
            result_text, user_notice = explained
            tool_failed = True
        successful_tool = not tool_failed and not result_text.lstrip().startswith(("[tool error]", "[error]"))
        if (name == "generate_image" and successful_tool and review_inputs is not None
                and turn.user_text.startswith("[Review: ON]\n\n")):
            _remember_review_inputs(review_inputs, args, result_text)
        installed_crop = _tool_base(name) == "view_canvas" and "skill_image" in args and "crop" in args
        if (crop_baselines is not None and successful_tool and (layout_key.startswith("crop:") or installed_crop)
                and len(images) == 1 and (reply := _json_obj(result_text))):
            review = turn.user_text.startswith("[Review: ON]\n\n")
            sample = await asyncio.to_thread(_crop_readback, args, reply, images[0], review=review)
            if sample is not None:
                key, digest, marks = sample
                # The digest describes raw source pixels. Apply the requested paper only to planner copies.
                paper = args["crop"].get("contrast_against")
                if isinstance(paper, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", paper):
                    item["review_paper"] = paper
                if review:
                    item["review_crop"] = (key, images[0])
                    from ..api.bot_media import PLANNER_LONG_EDGE
                    item["native_crop"] = digest is not None and max(key[-2:]) <= PLANNER_LONG_EDGE
                    if marks:
                        reply["similar_marks"] = marks
                from ..api.mcp_tools.canvas import crop_measurements
                reply.update(crop_measurements(*key[1:]))
                # A canvas edit invalidates preview deduplication, but keep the first sample this turn.
                if digest is not None and not installed_crop:
                    if key not in crop_baselines:
                        crop_baselines[key] = digest
                        reply["crop_pixels"] = "baseline"
                    else:
                        reply["crop_pixels"] = "unchanged" if crop_baselines[key] == digest else "changed"
                result_text = json.dumps(reply, ensure_ascii=False)
        if skill_key and successful_tool:
            skill_cache.setdefault(skill_key, result_text)
        packed = None
        cacheable = True
        if item.get("packed_key") and successful_tool and images:
            receipt = _json_obj(result_text) or {}
            packed = await asyncio.to_thread(_comparison_preview, args, receipt, images)
            cacheable = packed is not None and packed[2]
            if not packed:
                images = []
                result_text += "\nPreview unavailable. Both sizes unverified. Request this design separately."
        if viewed_canvas is not None and successful_tool and view_key and images and cacheable:
            if not view_key.startswith("pair:") or len(images) == 2:
                viewed_canvas.add(view_key)
        if not cached:
            done.append(_step_label(name, args, lang))
        # Long receipts can lose the tile table when capped for chat history.
        sheet = None
        if successful_tool and len(images) == 1:
            if view_key.startswith("sheet:"):
                sheet = (args.get("ids"), _json_obj(result_text) or {})
            elif _tool_base(name) == "view_canvas" and (sources := _skill_sheet_sources(args)):
                # Installed images are deliberately uncached. Keep their order and
                # tile sizes attached to the pixels when the tool text is pruned.
                sheet = (sources, _json_obj(result_text) or {})
        result_text = cap_tool_result(result_text, name, args, lang)
        model_failed = bool(model_call_failed(name, args, result_text))
        rejected = result_text.lstrip().startswith(("[tool error]", "[error]"))
        if run is not None and name in PAID_TOOLS:
            from . import agent_loop
            agent_loop.paid_done(run, name, args, result_text, price,
                                 tool_failed or model_failed or rejected, call_id=tc_id or "",
                                 billing_unknown=submit_charge == "possibly_billed")
        # #421: model/payload failures (not only transport) must be is_error so the UI
        # shows a failed step instead of the success/done generation row.
        await emit(BotEvent(
            t="tool_result", name=name, text=result_text, id=tc_id,
            is_error=tool_failed or model_failed or rejected,
            detail="cancelled" if _CANCEL_RE.search(result_text) else ""))
        if user_notice:
            await emit(BotEvent(t="notify", text=user_notice))
        if packed and not cacheable:
            # Keep the original event, but describe only the pixels attached to the planner request.
            receipt.pop("thumbnail", None)
            receipt["image_order"] = ["overview"]
            result_text = cap_tool_result(json.dumps(receipt, ensure_ascii=False), name, args, lang)
        out = [{"role": "tool", "tool_call_id": tc_id or name, "content": result_text}]
        if images:
            caption = f"{_TOOL_IMAGES_PREFIX}{name}:"
            size_labels: list[str] = []
            detail = "review_crop" in item or (
                sheet is not None and "tile_crops" in args and turn.user_text.startswith("[Review: ON]\n\n"))
            if packed:
                url, label, _ = packed
                size_labels.append(label)
                parts = [{"type": "image_url", "image_url": {"url": url}}]
            else:
                parts = [{"type": "image_url", "image_url": {"url": planner_image_url(
                    u, size_labels=size_labels, sheet=sheet, review_detail=detail,
                    paper=item.get("review_paper"))}} for u in images]
            if _tool_base(name) == "view_canvas":
                caption += " " + _view_call_label(tc_id, batch_position)
                if item.get("serial_candidate") and successful_tool:
                    ids = args.get("ids")
                    if (layout_key.startswith("pair:") and len(parts) == 2
                            and isinstance(ids, list) and len(ids) == 1 and _canvas_handle(ids[0])):
                        item["serial_view"] = (args, _json_obj(result_text) or {}, images, caption)
                    elif len(parts) == 1 and (
                        sheet is not None
                        or (item.get("native_crop") and _native_detail_request(args))
                        or (_single_review_reference(args) and ("skill_image" in args or ids[0].startswith("loose:")))
                    ):
                        item["serial_view"] = None
                if layout_key.startswith("pair:") and len(parts) == 2:
                    caption += " First thumbnail, then overview. Treat omitted sizes as unverified."
                    if "thumbnail_max_width" in args:
                        caption += "".join(size_labels)
                # Keep the source origin with the size when reattaching cached pixels.
                if len(parts) == 1 and size_labels:
                    dimensions = size_labels[0]
                    if item.get("native_crop") and (label := _crop_label(item["review_crop"][0])):
                        dimensions = f", source (x,y) {label}" + dimensions
                    caption += dimensions
                    if preview_sizes is not None:
                        preview_sizes[id(parts[0])] = dimensions
            out.append({"role": "user", "content": [{"type": "text", "text": caption}, *parts]})
        return out

    async def _emit_result(self, item: dict, text: str, *, emit, done: list, lang: str,
                           is_error: bool = False, detail: str = "", completed: bool = False,
                           not_dispatched: bool = False) -> list[dict]:
        name, args, tc_id = item["name"], item["args"], item["id"]
        # #994: args retain the machine refusal packet; chat and the next LLM
        # reply receive only the current-language own explanation.
        if _tool_base(name) == "generate_image":
            ratio_copy = ratio_refusal_display(text, lang)
            if ratio_copy is not None:
                text = ratio_copy
        await emit(BotEvent(t="tool_use", name=name, input=args, id=tc_id, not_dispatched=not_dispatched))
        if completed and not item["cached"]:
            done.append(_step_label(name, args, lang))
        await emit(BotEvent(
            t="tool_result", name=name, text=text, id=tc_id, is_error=is_error, detail=detail,
            not_dispatched=not_dispatched))
        return [{"role": "tool", "tool_call_id": tc_id or name, "content": text}]

    async def _dispatch_tools(self, tool_calls, *, session, turn, emit, handle,
                              messages, done, lang, skill_cache, loop, gate, usage,
                              llm_model: str) -> Optional[TurnResult]:
        """One assistant message. A multi-step paid batch is priced before any paid tool_use."""
        parsed = []
        tripped = False
        accepted_single = 0  # #707: a second generate in the same step is still the extra call
        run_for_plan = loop.get("run")
        chat_id = getattr(turn, "chat_id", "") or ""
        native = _native_turn(turn)
        # Every argument in a batch predates the user's answer, regardless of call order.
        asking = _batch_asks_user(tool_calls)
        reading = _reading_selected_skill(tool_calls, run_for_plan, skill_cache)
        has_quote = not native and not asking and not reading and any(
            (call.get("function") or {}).get("name") == QUOTE_TOOL for call in tool_calls)
        failed_quote = _confirmed_submit_failure(run_for_plan) if has_quote else None
        for tool_call in tool_calls:
            if handle.stop_requested:
                return TurnResult(aborted=True, usage=usage)
            fn = tool_call.get("function") or {}
            name = str(fn.get("name") or "")
            tc_id = str(tool_call.get("id") or "")
            args = _call_arguments(fn)
            # The local MCP registry expects the bare name. Leave the model's call
            # and its ID intact, and never redirect another server's tool.
            if (name in ("mcp__comfyart__ask_user", "mcp__comfyart__get_canvas", "mcp__comfyart__view_canvas")
                    or (name == "mcp__comfyart__skill" and args.get("action") in _SKILL_READ_ACTIONS)):
                name = name.removeprefix("mcp__comfyart__")
            if (asking and _defer_until_answer(name, args)) or (reading and _defer_for_skill(name, args)):
                # Keep the protocol slot, but never bind, count, replay or emit an unsubmitted operation.
                parsed.append({"name": name, "id": tc_id, "args": {},
                               "deferred": _ASK_BEFORE_PLAN if asking else _READ_BEFORE_PLAN})
                continue
            model_args = dict(args)  # what the model sent, before the skill fills sizes and models
            if name == "view_canvas":
                # Bind before comparison and cache keys. Never repair mutation or generation targets.
                args = _restore_view_shape_ids(args, getattr(turn, "user_text", "") or "")
            run = run_for_plan
            current_skill = getattr(run, "current_skill", "") if run is not None else ""
            if run is not None:  # #705: empty skill read in a skill run -> the run's skill
                from .agent_loop import autofill_skill_read
                filled = autofill_skill_read(run, name, args)
                if filled is not args:
                    args = filled
            if not native and _tool_base(name) == "generate_image":
                # #707: declared skill pixels, then the shot prompt, before the #706 identity check
                # so multi-shot calls differ by angle and a repeated placeholder does not look identical.
                from .shot_plan import bind_generate
                from .skill_output import apply_generate
                from .ref_orientation import ref_image_bytes
                _ut = getattr(turn, "user_text", "") or ""
                # #905: user_text lets before-after honor a ratio the user named.
                # #905/#911: image 1 (first of refs: canvas shape or file, else the turn's
                # attachment) is passed through; apply_generate uses it for before-after
                # card orientation and for FOLLOW_REF_SIZES skills (clothing-swap).
                args = apply_generate(args, current_skill, user_text=_ut,
                                      ref_image=ref_image_bytes(args.get("refs"), _ut, getattr(turn, "attachments", None)),
                                      current_preset=getattr(run, "current_preset", "") if run is not None else "",
                                      confirmed_images=confirmed_quote_budget(run)[1])
                preview, early_refuse = bind_generate(run, args, consume=False)
                if not early_refuse:
                    args = preview
            if _tool_base(name) == "ask_user" and current_skill:
                from .skill_output import strip_ask_preselect
                args = strip_ask_preselect(args, current_skill)
            fn["arguments"] = json.dumps(args, ensure_ascii=False)
            key = _call_key(name, args)
            loop["repeat"] = loop["repeat"] + 1 if key == loop["last_key"] else 1
            loop["last_key"] = key
            skill_key = _skill_read_key(name, args)
            cached = bool(skill_key) and skill_key in skill_cache
            if cached:
                loop["cache_hits"] += 1
            guard = loop.get("identical")
            if guard is not None and guard.blocks(name, args):
                # #706: 4th identical call does not run. The stop is stuck:repeat (clear error)
                # instead of a second set of three after the one-time nudge.
                _log.warning("[ComfyArt/agent] identical-call guard: %s args=%s x%d, blocking",
                             name, json.dumps(args, ensure_ascii=False, default=str)[:400], guard.run)
                loop["identical_stop"] = (name, dict(args))
                tripped = True
                break
            if loop.get("budget_loop"):
                pass  # #391: stall / no-progress still belong to the ProgressTracker
            elif loop["repeat"] >= _REPEAT_STOP or loop["cache_hits"] >= _CACHED_SKILL_STOP:
                _log.warning("[ComfyArt/local-llm] loop guard: %s repeat=%d cached_skill_reads=%d, stopping",
                             name, loop["repeat"], loop["cache_hits"])
                tripped = True
                break
            reject = ""
            if not _known_tool(name):
                from .run_budget import unknown_tool_message
                hint = (_UNKNOWN_ASK["zh" if lang == "zh" else "en"] if _tool_leaf(name) == "ask_human"
                        else unknown_tool_message(name, args, known=_KNOWN_TOOLS, lang=lang))
                reject = "[tool error] " + hint
            from .skill_output import is_single, output_of, single_image_skip
            base_gens = int(getattr(run, "single_image_gens", 0) or 0) if run is not None else 0
            if failed_quote and failed_quote.get("single_image") and _tool_base(name) == "generate_image":
                # Tentatively admit one retry for pricing. Dispatch still requires Start.
                base_gens = 0
            # #979: single-image is per template (packaging eco is 1, gold is 3).
            call_preset = str(args.get("preset") or getattr(run, "current_preset", "") or "")
            skip = single_image_skip(_tool_base(name), args.get("skill") or current_skill, lang,
                                     base_gens + accepted_single, call_preset,
                                     user_text=getattr(turn, "goal_text", ""))
            if _tool_base(name) == "export_artboard" and "reviewed_artboard" not in args:
                # A reviewed binding is checked against the selected board by the MCP handler.
                from .self_check import PREVIEW_HOLD, deferred_preview_export
                if deferred_preview_export(getattr(turn, "goal_text", "")):
                    skip = PREVIEW_HOLD["zh" if lang == "zh" else "en"]
            if skip is None and _tool_base(name) == "generate_image" and is_single(
                    args.get("skill") or current_skill, call_preset):
                accepted_single += 1
            replay = False
            if run is not None and name == "generate_image":
                from .agent_loop import paid_key
                previous = run.paid.get(paid_key(run, name, args, tc_id)) or {}
                replay = previous.get("status") in ("done", "pending", "unknown")
            parsed.append({"name": name, "args": args, "model_args": model_args, "id": tc_id,
                           "skill_key": skill_key, "cached": cached, "reject": reject, "replay": replay,
                           **({"skip": skip} if skip else {})})

        from .shot_plan import bind_generate
        for it in parsed:
            if native or it.get("deferred") or it["name"] != "generate_image":
                continue
            _bound, refuse = bind_generate(run_for_plan, it["args"], consume=False)
            if refuse:
                it["refuse"] = refuse
        # #994: explicit unsupported user ratio is an ordinary visible tool
        # refusal BEFORE any budget quote/approval, never a silently typed call.
        from .skill_output import RATIO_REFUSAL_994
        for it in parsed:
            if it["name"] == "generate_image" and it["args"].get(RATIO_REFUSAL_994):
                it["refuse"] = json.dumps(it["args"][RATIO_REFUSAL_994], ensure_ascii=False)
        quote_item = next((it for it in parsed if it["name"] == QUOTE_TOOL), None) if has_quote else None
        chunks: list[Optional[list]] = [None] * len(parsed)

        ran: list[int] = []

        viewed_canvas = loop.setdefault("viewed_canvas", set())
        previews = _visible_previews(messages, loop.get("canvas_previews", ()),
                                     loop.get("keep_screenshots", KEEP_SCREENSHOTS))
        loop["canvas_previews"] = previews
        live = previews.copy()
        # Keep dimensions beside live image parts, never as extra API fields.
        previous_sizes = loop.get("preview_sizes", {})
        preview_sizes = {id(part): previous_sizes[id(part)] for _, part in previews if id(part) in previous_sizes}
        loop["preview_sizes"] = preview_sizes
        viewed_canvas.intersection_update(_retained_views(previews))
        comparison = _is_view_comparison(parsed, previews.maxlen)
        pending_view = loop.pop("serial_review", None)
        prior_view = None
        if previews.maxlen == 2 and turn.user_text.startswith("[Review: ON]\n\n"):
            if comparison:
                _pack_comparison_views(parsed)
            elif len(parsed) > 2:
                _pack_after_edits(parsed, previews.maxlen)
            elif len(parsed) == 1 and _tool_base(parsed[0]["name"]) == "view_canvas":
                # A new image can evict the prior pair during dispatch. Validate it first.
                prior_view = _prior_review_view(pending_view, messages, previews, viewed_canvas)
                parsed[0]["serial_candidate"] = True
        exact_scale = comparison and _is_scale_pair(parsed)
        # The first fresh scale can evict the other requested scale before its call.
        pinned = {k: part for keys, part in previews if len(keys) == 1 for k in keys if k in viewed_canvas} if exact_scale else {}
        skipped = {}
        completed_implicit = (
            quote_item is None and (not gate.strict or gate.implicit_images)
            and run_for_plan is not None and bool(run_for_plan.confirmed_image_rows)
            and all(row.get("remaining") == 0 for row in run_for_plan.confirmed_image_rows)
            and _confirmed_submit_failure(run_for_plan) is None
            and _has_implicit_frame_history(run_for_plan))

        def reattach(slot, source_key, image):
            label = _cached_view_caption(source_key, parsed[slot]["id"], slot + 1)
            label += preview_sizes.get(id(image), "")
            chunks[slot].append({"role": "user", "content": [
                {"type": "text", "text": label}, image,
            ]})

        async def run_mcp(i: int) -> None:
            ran.append(i)
            key = _preview_key(parsed[i])
            # A pending crop may have displaced just the thumbnail before sheet packing.
            if key.startswith("pair:") and key not in _retained_views(live):
                viewed_canvas.discard(key)
            restore = key in pinned and key not in viewed_canvas
            if restore:
                viewed_canvas.add(key)
            elif (comparison and (not exact_scale or key in viewed_canvas)
                  and (hit := _cached_preview(key, viewed_canvas, live)) is not None):
                skipped.setdefault(id(hit), i)
            chunks[i] = await self._emit_mcp(
                parsed[i], session=session, turn=turn, emit=emit, handle=handle, batch_position=i + 1,
                done=done, lang=lang, skill_cache=skill_cache, llm_model=llm_model,
                run=loop.get("run"), cache_hits=loop["cache_hits"],
                viewed_canvas=viewed_canvas, exact_scale=exact_scale, preview_sizes=preview_sizes,
                crop_baselines=loop.setdefault("crop_baselines", {}),
                review_inputs=loop.setdefault("review_inputs", {}))

            if restore:
                reattach(i, key, pinned[key])

            # A tool can evict a comparison image before the next call in this
            # same batch. Intersect only: a write invalidates even retained images.
            for part in _tool_images(chunks[i]):
                # A,B visible + requests A,C: the cache hit on A has no new
                # image. Reuse its existing pixels only if C would evict it.
                while skipped and len(live) == live.maxlen and id(live[0][1]) in skipped:
                    (source_key,), image = live[0]
                    slot = skipped.pop(id(image))
                    reattach(slot, source_key, image)
                    live.rotate(-1)
                live.append(((key,), part))
            # Multi-crop sheets can still be moved as a unit until this batch is packed.
            if not all("review_crop" in it for it in parsed[:i + 1]):
                retained = _retained_views(live)
                if comparison:
                    retained.update(k for keys, _ in previews if len(keys) > 1 for k in keys)
                viewed_canvas.intersection_update(retained)

        # Only an unfinished batch restores these receipts. Keep the original
        # call slot, even if two writes have identical arguments or no call ID.
        writes = getattr(run_for_plan, "batch_writes", None)
        # Checklist (and any other free tool) lands before the confirm card.
        for i, it in enumerate(parsed):
            if it.get("deferred"):
                chunks[i] = [{"role": "tool", "tool_call_id": it["id"] or it["name"],
                              "content": it["deferred"]["zh" if lang == "zh" else "en"]}]
                continue
            if it.get("reject"):
                chunks[i] = await self._emit_result(
                    it, it["reject"], emit=emit, done=done, lang=lang, is_error=True)
                await emit(BotEvent(t="notify", text=it["reject"].removeprefix("[tool error] ").strip()))
                continue
            # A stale or invented tool call can still arrive despite the filtered
            # catalog. The user's delivery medium wins over any model-supplied skill.
            if native and _tool_base(it["name"]) in _NATIVE_EXCLUDED:
                note = ("本轮只用原生可编辑图层。请直接在画板上创作。" if lang == "zh" else
                        "Use only native editable layers for this turn. Compose directly on the artboard.")
                chunks[i] = await self._emit_result(
                    it, note, emit=emit, done=done, lang=lang, detail="cancelled", not_dispatched=True)
                continue
            if it["replay"]:
                await run_mcp(i)
                continue
            if quote_item is None and it["name"] == "generate_image" and not it.get("refuse"):
                historic = _implicit_repeat_block(run_for_plan, it["args"], it.get("model_args"), chat_id, lang)
                if historic:
                    chunks[i] = await self._emit_result(
                        it, historic, emit=emit, done=done, lang=lang, is_error=True)
                    continue
            next_image = (completed_implicit and it["name"] == "generate_image"
                          and _approved_image_row(run_for_plan, it["args"], it.get("model_args"), chat_id, 0) is None)
            if quote_item is None and not it.get("refuse") and not next_image and gate.blocks(
                    it["name"], it["args"], it.get("model_args")):
                lk = "zh" if lang == "zh" else "en"
                chunks[i] = await self._emit_result(
                    it, _PLAN_REFUSE[lk], emit=emit, done=done, lang=lang, is_error=True)
                continue
            # #1144: a failed submit already spent this quote. Say so instead of the
            # generic single-image skip, and do not send the call.
            if it["name"] == "generate_image" and not it.get("refuse") and quote_item is None:
                block = quote_resubmit_block(
                    run_for_plan, it["args"], lang, model_args=it.get("model_args"), chat_id=chat_id)
                if block == _QUOTE_COUNT_USED["zh" if lang == "zh" else "en"] and next_image:
                    # A fully used implicit approval can never authorize the next image.
                    # A distinct line may still be presented on its own confirmation card.
                    it["needs_image_confirmation"] = True
                elif block:
                    chunks[i] = await self._emit_result(
                        it, block, emit=emit, done=done, lang=lang, is_error=True)
                    continue
            # Only capped plan rows have a per-skill limit enforced by
            # _prepared_plan_steps. Static single-image tools keep their run limit.
            if it.get("skip") and not (
                    it["name"] == "generate_image"
                    and (output_of(it["args"].get("skill")) or {}).get("images_max") == 1
                    and (quote_item is not None or len(getattr(run_for_plan, "confirmed_image_rows", None) or ()) > 1)):
                # #707: single-image skills do not list models, expand, or generate twice.
                chunks[i] = await self._emit_result(it, it["skip"], emit=emit, done=done, lang=lang)
                continue
            if it["name"] not in PAID_TOOLS and it["name"] != QUOTE_TOOL:
                base = _tool_base(it["name"])
                # Refresh reads and job status on resume. Do not repeat a canvas
                # mutation whose receipt was saved with a later paid checkpoint.
                write = writes is not None and base not in _NON_CANVAS_WRITE_TOOLS and base != "wait_generation"
                key = f"{i}:{it['name']}:{it['id']}"
                if write and isinstance(writes.get(key), str):
                    chunks[i] = [{"role": "tool", "tool_call_id": it["id"] or it["name"], "content": writes[key]}]
                    continue
                await run_mcp(i)
                if write and len(chunks[i]) == 1:
                    writes[key] = chunks[i][0]["content"]

        paid = [it for i, it in enumerate(parsed)
                if chunks[i] is None and it["name"] in PAID_TOOLS and not it.get("refuse")]
        decision = ""
        quote = None
        quote_error = ""
        confirmation_id = ""
        narrowed = False
        retry_approved = False
        run = loop.get("run")
        if run is not None and turn is not None:
            from ..api import multi_angle as _ma_plan
            existing_plan = _ma_plan.load_confirmed_plan(turn.chat_id)
            if existing_plan:
                run.tracker.apply_confirmed_plan(existing_plan)
        # #418: a single paid call is quoted too (build_quote returns None under the confirm line,
        # so cheap calls run as before). Not after a strict 开始: there the gate refuses unquoted calls.
        single = quote_item is None and len(paid) == 1
        # Calls the user already started under an approved plan are not quoted again: a second card
        # for the same steps is what looped (Start -> same card). Anything outside the plan still is.
        covered = (quote_item is None and bool(paid) and gate.strict
                   and not any(gate.blocks(it["name"], it["args"], it.get("model_args")) for it in paid))
        if covered:
            decision = "start"
        elif quote_item is not None or len(paid) >= 2 or (
                single and (not gate.strict or paid[0].get("needs_image_confirmation"))):
            if quote_item is not None:
                steps = self._prepared_plan_steps(quote_item["args"].get("steps"), turn, loop.get("run"))
            else:
                steps = []
                for it in paid:
                    st = self._implicit_step(it, lang)
                    st["_raw_key"] = canon_key(it["name"], it.get("model_args") or it["args"], plan=True)
                    steps.append(st)
            try:
                active_skill = _resolve_active_skill(run, messages, chat_id)
                retry_image_quote = bool(failed_quote and any(
                    isinstance(step, dict) and step.get("tool") == "generate_image" for step in steps))
                requires_start = retry_image_quote or any(it.get("needs_image_confirmation") for it in paid)
                confirmation_required = (_fail_sentence(failed_quote["last"], lang) if retry_image_quote else
                                         _QUOTE_COUNT_USED["zh" if lang == "zh" else "en"])
                quote_options = {"active_skill": active_skill}
                if requires_start:
                    quote_options["force_confirm"] = True
                quote = await self._quote_steps(steps, lang, **quote_options)
            except Exception as e:
                _log.exception("[ComfyArt/local-llm] plan quote failed")
                quote_error = f"[error] {type(e).__name__}: {e}"
                decision = "error"
            else:
                if requires_start and (quote is None or not quote.ask):
                    quote_error = confirmation_required
                    decision = "error"
                elif quote is None:
                    decision = "passthrough"
                elif not quote.ask:
                    gate.allow(quote, False, _raw_keys(steps))
                    decision = "start"
                else:
                    from .run_budget import Stop, StopReason
                    run = loop.get("run")
                    unattended = run is not None and run.mode == "unattended"
                    # #418 ruling: unattended (routine / headless / no live client) never waits: the
                    # card is not approved -> zero paid calls, turn ends normally as awaiting_confirm:not_approved.
                    requotes = 0
                    narrowed = False
                    rest = steps
                    while True:
                        spec = quote.ask_spec()
                        try:
                            choice = "unattended" if unattended else await self._confirm_plan(
                                spec, turn, handle, run=run, messages=messages)
                        except Exception as e:
                            # A confirm that raises is not approval. Do not submit the paid tools.
                            _log.exception("[ComfyArt/local-llm] plan confirm failed")
                            quote_error = f"[error] {type(e).__name__}: {e}"
                            choice = "error"
                        confirmation_id = str(spec.get("confirmation_id") or "")
                        if handle.stop_requested:
                            return TurnResult(aborted=True, usage=usage)
                        if choice == "expired" and requotes < MAX_REQUOTES:
                            # The card outlived its lifetime. The same frozen steps are priced again
                            # and a new live card replaces it; the expired Start approved nothing.
                            requotes += 1
                            from .plan_quote import REQUOTED_TEXT
                            await emit(BotEvent(t="notify", text=REQUOTED_TEXT["zh" if lang == "zh" else "en"]))
                            # Only what has not been sent yet is priced again: a step this chat
                            # already submitted under an earlier Start is never quoted a second time.
                            sent = loop.get("submitted") or set()
                            all_steps = steps if isinstance(steps, list) else []
                            narrowed = False
                            try:
                                fresh = await self._quote_steps(all_steps, lang, **quote_options)
                                if fresh is not None and sent and len(fresh.lines) == len(all_steps):
                                    # Line keys are the plan-gate keys, the same space the submitted set uses.
                                    rest = [st for st, ln in zip(all_steps, fresh.lines) if ln.key not in sent]
                                    narrowed = len(rest) < len(all_steps)
                                    if not rest:
                                        from .plan_quote import ALREADY_SENT_TEXT
                                        quote_error = ALREADY_SENT_TEXT["zh" if lang == "zh" else "en"]
                                        decision = "error"
                                        break
                                    if narrowed:
                                        fresh = await self._quote_steps(rest, lang, **quote_options)
                            except Exception as e:
                                _log.exception("[ComfyArt/local-llm] plan requote failed")
                                quote_error = f"[error] {type(e).__name__}: {e}"
                                decision = "error"
                                break
                            if requires_start and (fresh is None or not fresh.ask):
                                quote_error = confirmation_required
                                decision = "error"
                                break
                            if fresh is None:
                                quote, decision = None, "passthrough"
                                break
                            quote = fresh
                            if not quote.ask:
                                gate.allow(quote, narrowed, _raw_keys(rest if narrowed else steps))
                                decision = "start"
                                break
                            continue
                        if choice == "error":
                            decision = "error"
                        elif choice == "expired":
                            # Start after the card's lifetime is not approval. Nothing is submitted.
                            from .plan_quote import EXPIRED_TEXT
                            quote_error = EXPIRED_TEXT["zh" if lang == "zh" else "en"]
                            decision = "error"
                        elif choice == "start":
                            image_units = quote.image_units
                            approved_images = bool(confirmation_id and image_units > 0)
                            if run is not None and approved_images:
                                run.confirmed_image_quote = (confirmation_id, image_units)
                                run.confirmed_image_rows = [
                                    {"key": line.key, "raw_key": line.raw_key, "remaining": line.units,
                                     "implicit": quote_item is None}
                                    for line in quote.lines if line.units > 0 and line.key[0] == "generate_image"
                                ]
                            retry_approved = retry_image_quote and approved_images
                            if retry_approved and failed_quote.get("single_image"):
                                run.single_image_gens = 0
                            if not single or narrowed or (gate.strict and requires_start):
                                # #418: a single OK normally covers only this call. If a new single
                                # image follows a completed batch, replace that batch's scope too.
                                implicit_images = quote_item is None and all(
                                    line.key[0] == "generate_image" for line in quote.lines)
                                gate.allow(quote, True, _raw_keys(rest if narrowed else steps),
                                           implicit_images=implicit_images)
                                if run is not None and confirmation_id:
                                    run.confirmed_plan_scope = gate.snapshot()
                            decision = "start"
                        else:
                            decision = "cancel"
                            if run is not None:
                                step = run.budget.used.steps
                                # only the user's own Cancel is a user stop
                                run.pending_stop = (Stop(StopReason.USER_STOP, "quote_declined", step=step)
                                                    if choice == "cancel" else
                                                    Stop(StopReason.AWAITING_CONFIRM, "not_approved", step=step))
                        break

        if quote is not None and decision == "start":
            # #909: no whole-group count in the user's message -> the plan the card
            # showed sets the paid-guard cap (an explicit "做 3 张" still wins).
            from ..api import paid_guard
            paid_guard.allow_planned_cap(turn.chat_id, quote.units)
            final_ids, slot_amounts = _confirmed_final_plan(paid, quote)
            # A confirmed plan raises the run's image budget to what the card authorized,
            # on top of what this run already generated. Any skill, any number of stages.
            # Only raises: a small card never lowers the default cap. A confirmed final
            # plan (below) sets its own exact cap instead.
            budget_run = loop.get("run")
            if budget_run is not None and quote.units and not final_ids:
                from .run_budget import DEFAULT_PLANNED_IMAGES
                tracker = budget_run.tracker
                need = int(tracker.gen_calls or 0) + int(quote.units)
                if need > int(tracker.planned_images or DEFAULT_PLANNED_IMAGES):
                    tracker.planned_images = need
            if final_ids and confirmation_id and run is not None:
                from ..api import multi_angle as _ma_plan
                try:
                    selected = set(_ma_plan.selection(turn.chat_id))
                except ValueError:
                    selected = set()
                # A panel the composition card did not answer is not authorized,
                # even if this quote also listed it.
                final_ids = [panel for panel in final_ids if panel in selected]
                slot_amounts = {panel: slot_amounts.get(panel, 0.0) for panel in final_ids}
            if final_ids and confirmation_id and run is not None:
                # Before the plan is bound, gen_cap is still the global default.
                run.tracker.note_counts("before_confirm")
                from ..api import multi_angle as _ma_plan
                bound = _ma_plan.register_confirmed_finals(
                    turn.chat_id, confirmation_id, final_ids,
                    round(sum(slot_amounts.values()), 6), len(final_ids), slot_amounts)
                run.tracker.apply_confirmed_plan(bound)
                run.tracker.note_counts("after_confirm")
                _ma_plan.persist_counts(turn.chat_id, run.tracker.count_log)

        if run is not None and run.tracker.confirmed_generates and any(
                it["name"] == "generate_image" and chunks[i] is None and not it.get("refuse")
                for i, it in enumerate(parsed)):
            if not any(isinstance(row, dict) and row.get("point") == "before_dispatch"
                       for row in run.tracker.count_log):
                run.tracker.note_counts("before_dispatch")
                from ..api import multi_angle as _ma_plan
                _ma_plan.persist_counts(turn.chat_id, run.tracker.count_log)
            from ..api import multi_angle as _ma_plan
            decisions = _ma_plan.batch_admission(turn.chat_id, [
                {"index": i, "stage": str((it.get("args") or {}).get("multi_angle_stage") or ""),
                 "composition_id": str((it.get("args") or {}).get("composition_id") or "")}
                for i, it in enumerate(parsed)
                if it["name"] == "generate_image" and chunks[i] is None and not it.get("refuse")
            ])
            for decision_row in decisions:
                if decision_row.get("refuse"):
                    parsed[decision_row["index"]]["refuse"] = json.dumps(
                        decision_row["refuse"], ensure_ascii=False)

        lang_key = "zh" if lang == "zh" else "en"
        for i, it in enumerate(parsed):
            if chunks[i] is not None:
                continue
            name = it["name"]
            if name == QUOTE_TOOL:
                if it is quote_item:
                    it["args"] = {**it["args"], "steps": [
                        {key: value for key, value in step.items() if key != "_raw_key"}
                        for step in (rest if narrowed else steps) if isinstance(step, dict)
                    ]}
                if decision == "error":
                    chunks[i] = await self._emit_result(
                        it, quote_error, emit=emit, done=done, lang=lang, is_error=True)
                elif decision == "cancel":
                    text = quote.cancel_text if quote else CANCEL_TEXT[lang_key]
                    chunks[i] = await self._emit_result(
                        it, text, emit=emit, done=done, lang=lang, detail="cancelled")
                else:
                    text = quote.started_result() if quote else json.dumps({"ok": True, "start": True})
                    chunks[i] = await self._emit_result(
                        it, text, emit=emit, done=done, lang=lang, completed=True)
                continue
            if name in PAID_TOOLS and decision == "error":
                # Quote or confirm failed or expired. Do not call the tool and do not leave a
                # result that a model fallback could resubmit.
                chunks[i] = await self._emit_result(
                    it, quote_error or "[error] quote failed", emit=emit, done=done,
                    lang=lang, is_error=True)
                continue
            if name in PAID_TOOLS and decision == "cancel":
                continue  # do not emit a paid row: the user stopped before anything ran
            if name in PAID_TOOLS and handle.stop_requested:
                continue  # #419: stopped before this step was submitted: skip it, no row, no charge, no placeholder
            if name in PAID_TOOLS and gate.blocks(name, it["args"], it.get("model_args")):
                chunks[i] = await self._emit_result(
                    it, _PLAN_REFUSE[lang_key], emit=emit, done=done, lang=lang, is_error=True)
                continue
            if it.get("refuse"):
                chunks[i] = await self._emit_result(
                    it, it["refuse"], emit=emit, done=done, lang=lang, is_error=True)
                continue
            # #1144: an earlier frame in this same batch may have just failed.
            # That attempt already counts; do not send this one.
            quote_args = dict(it["args"]) if name == "generate_image" else None
            if name == "generate_image":
                if failed_quote and not retry_approved:
                    block = _fail_sentence(failed_quote["last"], lang)
                else:
                    block = quote_resubmit_block(
                        run_for_plan, quote_args, lang, model_args=it.get("model_args"), chat_id=chat_id)
                if block:
                    chunks[i] = await self._emit_result(
                        it, block, emit=emit, done=done, lang=lang, is_error=True)
                    continue
                # A previous single still must not suppress a different approved line.
                # Use the live balance so replayed or duplicate calls get no extra slot.
                if it.get("skip") and not (
                        len(getattr(run_for_plan, "confirmed_image_rows", None) or ()) > 1
                        and _approved_image_row(run_for_plan, quote_args, it.get("model_args"), chat_id, 1)):
                    chunks[i] = await self._emit_result(it, it["skip"], emit=emit, done=done, lang=lang)
                    continue
            plan_key = canon_key(name, it["args"], plan=True) if name in PAID_TOOLS else None
            if name == "generate_image":
                bound, refuse = bind_generate(run_for_plan, it["args"], consume=True)
                if refuse:
                    chunks[i] = await self._emit_result(
                        it, refuse, emit=emit, done=done, lang=lang, is_error=True)
                    continue
                it["args"] = bound
                it["quote_args"] = quote_args
            await run_mcp(i)
            if name in PAID_TOOLS and chunks[i] and not model_call_failed(
                    name, it["args"], str(chunks[i][0].get("content") or "")):
                # The key is the quote line's when this call was quoted, so a later quote of the
                # same step (which carries the model's own arguments) matches it.
                line_key = None
                if quote is not None and len(paid) == len(quote.lines):
                    line_key = next((ln.key for p_it, ln in zip(paid, quote.lines) if p_it is it), None)
                loop.setdefault("submitted", set()).add(line_key or plan_key)

        # All tools and batches share one screenshot cap. Only intersect:
        # a retained screenshot must never restore a view invalidated by a write.
        pending = loop.pop("serial_crops", None)
        series, prior_keys, sheet = [], (), None
        if 1 <= len(parsed) <= 2 and all(
            item.get("native_crop") and isinstance(item["id"], str) and _VIEW_CALL_ID.fullmatch(item["id"])
            for item in parsed
        ):
            series = [{"id": item["id"], "review_crop": item["review_crop"],
                       "review_paper": item.get("review_paper")} for item in parsed]
            prior = _prior_crops(pending, messages, previews, viewed_canvas, series)
            if prior:
                # Rebuild from the validated PNGs, never from a re-encoded sheet.
                sheet = await asyncio.to_thread(_review_sheet, prior + series)
                if sheet:
                    series = prior + series
                    prior_keys, _ = previews.pop()
                    # Keep all tool receipts and indices intact. Do not mutate a sent message.
                    note = f"{_TOOL_IMAGES_PREFIX}view_canvas: included in the next crop sheet."
                    messages[-2] = {"role": "user", "content": [{"type": "text", "text": note}]}
        if not sheet and len(parsed) in (2, 3) and all("review_crop" in item for item in parsed):
            sheet = await asyncio.to_thread(_review_sheet, parsed)
            if not sheet:
                series = []  # Separate previews have no single anchor to extend.
        keep = loop.get("keep_screenshots", KEEP_SCREENSHOTS)
        if sheet:
            messages.extend(ch[0] for ch in chunks)
            messages.append(sheet)
            batch = tuple(_view_canvas_key(item["name"], item["args"]) for item in parsed)
            previews.append((prior_keys + batch, sheet["content"][1]))
        else:
            if len(parsed) == 1 and parsed[0].get("serial_candidate"):
                loop["serial_review"] = await _join_review_views(
                    prior_view, parsed[0], chunks[0], messages, previews, viewed_canvas, preview_sizes)
            _retain_comparison_crop(parsed, chunks, messages, previews, keep, lang)
            for item, ch in zip(parsed, chunks):
                if ch:
                    messages.extend(ch)
                    for message in ch:
                        parts = _tool_image_parts(message)
                        if parts:
                            key = _preview_key(item)
                            previews.extend(((key,), part) for part in parts if part.get("type") == "image_url")
        viewed_canvas.intersection_update(_retained_views(previews))
        if previews and 0 < len(series) < 3:
            loop["serial_crops"] = (previews[-1][1], series)
        if decision == "error":
            # Fail closed: no paid fallback after a quote or confirm failure.
            note = quote_error or "[error] quote failed"
            await emit(BotEvent(t="delta", text=_shown_quote_failure(note, lang)))
            return TurnResult(usage=usage, error=note)
        for i in ran:  # #236: one fallback per failed model call, after its result is in the transcript
            it, ch = parsed[i], chunks[i]
            run = loop.get("run")
            if run is not None and run.pending_stop is not None:
                break  # #393: a declined quote (or any run stop) ends the run here: no fallback, no new quote
            if handle.stop_requested or not ch or it["cached"] or it["replay"] or it["args"].get("fallback_for"):
                continue
            await self._maybe_model_fallback(
                session, turn.mcp_endpoint, handle, emit, lang, messages, done,
                turn.chat_id, it["name"], it["args"], str(ch[0].get("content") or ""),
                loop["gens"], run=run, turn=turn)
        if decision == "cancel":
            text = quote.cancel_text if quote else CANCEL_TEXT[lang_key]
            run = loop.get("run")
            if run is not None and run.pending_stop is not None and run.pending_stop.code == "awaiting_confirm:not_approved":
                from .agent_loop import stop_text
                text = stop_text(run.pending_stop, lang, done)  # not a cancel: nobody was there to confirm
            await emit(BotEvent(t="delta", text=text))
            return TurnResult(usage=usage)
        # Nothing dispatched means no progress observation and no regular
        # repeat guard. Don't exhaust the turn if the planner ignores next_offset.
        waiting_only = parsed and all(it.get("deferred") is _READ_BEFORE_PLAN for it in parsed)
        loop["read_holds"] = loop.get("read_holds", 0) + 1 if waiting_only else 0
        if loop["read_holds"] >= _REPEAT_STOP:
            if loop.get("budget_loop") and run_for_plan is not None:
                from .run_budget import Stop, StopReason
                run_for_plan.pending_stop = Stop(StopReason.STUCK, "no_progress", step=run_for_plan.budget.used.steps)
            tripped = True
        if tripped:
            run = loop.get("run")
            spec = loop.get("identical_stop")
            if run is not None and spec and run.pending_stop is None:
                from .run_budget import Stop, StopReason
                run.pending_stop = Stop(
                    StopReason.STUCK, "repeat", step=run.budget.used.steps,
                    detail=identical_stop_detail(spec[0], spec[1], lang))
            if run is not None and run.pending_stop is not None:
                return TurnResult(usage=usage)  # agent loop finishes stuck:repeat (or an earlier stop)
            return TurnResult(usage=usage, error=_stop_summary(done, lang))
        return None

    async def _speak(self, messages: list[dict], emit: EmitFn, text: str) -> None:
        """Put one line in the reply and in the transcript. It names the model and why nothing else ran."""
        messages.append({"role": "user", "content": text + " Do not submit the failed model again."})
        await emit(BotEvent(t="delta", text=text))

    async def _run_fallback_tool(self, session: aiohttp.ClientSession, endpoint: str,
                                 emit: EmitFn, lang: str, messages: list[dict], done: list[str],
                                 name: str, args: dict) -> str:
        base = _tool_base(name)
        tc_id = f"fb-{base}-{len(messages)}"
        messages.append({"role": "assistant", "content": None, "tool_calls": [{
            "id": tc_id, "type": "function",
            "function": {"name": base, "arguments": json.dumps(args, ensure_ascii=False)},
        }]})
        await emit(BotEvent(t="tool_use", name=base, input=args, id=tc_id))
        images: list[str] = []
        try:
            result_text, images = await self._mcp_call_tool(session, endpoint, base, args)
        except _NET_ERRORS as e:
            result_text = f"[error] {type(e).__name__}: {e}"
        if len(result_text) > TOOL_RESULT_CAP:
            result_text = cap_tool_result(result_text, base, args, lang)
        detail = "cancelled" if _CANCEL_RE.search(result_text) else ""
        messages.append({"role": "tool", "tool_call_id": tc_id, "content": result_text})
        await emit(BotEvent(t="tool_result", name=base, text=result_text, id=tc_id,
                            is_error=(result_text.startswith(("[tool error]", "[error]"))
                                      or bool(model_call_failed(base, args, result_text))),
                            detail=detail))
        done.append(_step_label(base, args, lang))
        if images:
            messages.append({"role": "user", "content": [
                {"type": "text", "text": f"Images returned by {base}:"},
                *({"type": "image_url", "image_url": {"url": planner_image_url(u)}} for u in images),
            ]})
        return result_text

    async def _confirm_fallback(self, session: aiohttp.ClientSession, endpoint: str,
                                emit: EmitFn, lang: str, messages: list[dict], done: list[str],
                                failed: str, target: str) -> bool:
        """#236: a paid fallback asks first. Anything other than an explicit yes does not submit."""
        zh = lang == "zh"
        prompt = (f"「{failed}」调用失败。要按对应表改用备用模型「{target}」再试一次吗？"
                  f"仍会走现有费用确认，不会用同一模型再提交。" if zh else
                  f"{failed} failed. Switch to the fallback model {target} from the table and try once? "
                  f"The usual cost check still applies, and the same model will not be submitted again.")
        args = {"prompt": prompt, "options": [
            {"id": "yes", "label": "换备用模型" if zh else "Use the fallback"},
            {"id": "no", "label": "不换" if zh else "Don't switch"},
        ], "min_selections": 1, "max_selections": 1, "allow_other": False}
        text = await self._run_fallback_tool(
            session, endpoint, emit, lang, messages, done, "ask_user", args)
        data = _json_obj(text) or {}
        return data.get("status") == "answered" and "yes" in (data.get("selected") or [])

    async def _confirm_fallback_quote(self, turn, handle, run, messages, lang: str, tool: str,
                                      fb_args: dict, target: str) -> bool:
        """True when the fallback submit may go: a fresh quote card got Start, or the fresh quote
        needs no card. A quote that fails, no live turn, Cancel or expiry do not submit."""
        if turn is None:
            return False
        step = self._implicit_step({"name": tool, "args": fb_args}, lang)
        step["model"] = target
        try:
            active_skill = _resolve_active_skill(run, messages, getattr(turn, 'chat_id', '') or '')
            quote = await self._quote_steps([step], lang, active_skill=active_skill)
        except Exception:
            _log.exception("[ComfyArt/local-llm] fallback quote failed")
            return False
        if quote is None or not quote.ask:
            return True
        spec = quote.ask_spec()
        if run is not None and run.mode == "unattended":
            return False
        try:
            choice = await self._confirm_plan(spec, turn, handle, run=run, messages=messages)
        except Exception:
            _log.exception("[ComfyArt/local-llm] fallback confirm failed")
            return False
        if choice == "start":
            from ..api import paid_guard
            paid_guard.allow_planned_cap(turn.chat_id, quote.units)
        return choice == "start" and not handle.stop_requested

    async def _maybe_model_fallback(self, session: aiohttp.ClientSession, endpoint: str,
                                    handle: TurnHandle, emit: EmitFn, lang: str,
                                    messages: list[dict], done: list[str], chat_id: str,
                                    name: str, args: dict, result_text: str,
                                    gens: dict, run=None, turn=None) -> None:
        """#236: on a model failure, switch once to the #133 backup. Never the same paid model.
        #393: a paid fallback goes through the same paid_gate as any paid call (never around it). The
        post-step `break` on pending_stop is what stops the fallback loop after 先到这里 / Esc."""
        if handle.stop_requested or not endpoint or (args or {}).get("fallback_for"):
            return
        _remember_generation(gens, name, args, result_text)
        signal = model_call_failed(name, args, result_text)
        if signal is None:
            return
        # #872: only 5xx / timeout / model-offline may Flare; balance, moderation, bad params do not
        from ..api.auto_models import fallback_kind_eligible
        kind = _result_error_kind(result_text)
        if kind is not None and not fallback_kind_eligible(kind):
            _log.warning(
                "[ComfyArt/local-llm] #872: kind %s is not fallback-eligible; not switching models", kind)
            return
        base = _tool_base(name)
        if base == "wait_generation":
            data = _json_obj(result_text) or {}
            bad = [r for r in data.get("results") or []
                   if isinstance(r, dict) and r.get("status") == "error" and not r.get("cancelled")]
            if not bad:
                return
            info = gens.get(str(bad[0].get("id") or ""))
            if not info or not info.get("name"):
                return
            tool, call_args = info["name"], dict(info["args"])
            failed = signal or str(info.get("model") or "")
        else:
            tool = base
            call_args = {k: v for k, v in args.items() if k != "fallback_for"}
            failed = signal or str(args.get("model") or args.get("edit_model") or "")
        if not failed:
            from ..api.mcp_tools.canvas import _auto_choice
            picked = _auto_choice(tool, call_args)
            failed = str((picked or {}).get("model") or "")
        if not failed or not tool:
            return
        from ..api.mcp_tools.canvas import _fallback_choice
        choice = _fallback_choice(tool, call_args, failed)
        if not choice or choice["model"] == failed:
            _log.warning("[ComfyArt/local-llm] no distinct #133 fallback for %s; not submitting it again", failed)
            return
        target = str(choice["model"])
        from ..api.paid_guard import fallback_allowed
        if not fallback_allowed(chat_id, tool, call_args):
            _log.warning("[ComfyArt/local-llm] fallback to %s blocked by the cost rules", target)
            await self._speak(messages, emit, _cost_block_note(failed, target, lang))
            return
        if tool in PAID_TOOLS:
            agreed = await self._confirm_fallback(
                session, endpoint, emit, lang, messages, done, failed, target)
            if handle.stop_requested or not agreed:
                if not handle.stop_requested:
                    await self._speak(messages, emit, _no_switch_note(failed, target, lang))
                return
            # Switching the model is a new paid submit: it gets its own quote card and runs only
            # after Start. The confirmation of the failed call is never reused.
            if not await self._confirm_fallback_quote(
                    turn, handle, run, messages, lang, tool, {**call_args, "fallback_for": failed}, target):
                await self._speak(messages, emit, _no_switch_note(failed, target, lang))
                return
        fb_args = {**call_args, "fallback_for": failed}
        price = 0.0
        gated = run is not None and tool in PAID_TOOLS
        cid = f"fb-{failed}-{len(messages)}"
        if gated:
            from . import agent_loop

            async def ask(n, a, p, left):
                return await self._confirm_over_quote(turn, handle, lang, n, p, left)
            action, _txt, price = await agent_loop.paid_gate(
                run, tool, fb_args, ask, call_id=cid, should_stop=lambda: handle.stop_requested)
            if action != "call":
                return  # declined / stopping / pending: the fallback does not run and spends nothing
        text = await self._run_fallback_tool(
            session, endpoint, emit, lang, messages, done, tool, fb_args)
        if gated:
            agent_loop.paid_done(run, tool, fb_args, text, price, bool(model_call_failed(tool, fb_args, text)),
                                 call_id=cid,
                                 billing_unknown=tool == "generate_image" and _submit_charge(text) == "possibly_billed")
        _remember_generation(gens, tool, fb_args, text)

    async def send(self, turn: TurnRequest, emit: EmitFn,
                   handle: TurnHandle) -> TurnResult:
        lang = turn.lang if getattr(turn, "lang", "") in ("zh", "en") else "zh"
        from .llm_usd_gate import LlmBudgetBlocked
        self._model_blocked = ""
        handle.model_blocked = ""
        self.llm_call_accounts = []
        project = str(getattr(turn, "project_id", "") or "")
        # "local" is the run-log sentinel, not a canvas project. A requested canvas
        # project must already be the live browser tab; this does not register one.
        if project and project != "local":
            from ..api.mcp_commands import require_project_tab
            try:
                require_project_tab(project)
            except ValueError as exc:
                return TurnResult(error=str(exc))
        base = self._base_url()
        if not base:
            return TurnResult(
                error="no Local LLM endpoint configured — set the endpoint "
                      "URL under Agent Settings")
        from .llm_usd_gate import bind_llm_project, reset_llm_project
        from ..api.mcp_tools._context import BOT_CHAT_ID
        project_token = bind_llm_project(project or turn.chat_id or "local")
        # Quote routing runs in-process, unlike submission over MCP. Give both
        # paths the same chat so the reference aliases resolve to the same files.
        chat_token = BOT_CHAT_ID.set(turn.chat_id or "")
        try:
            async with aiohttp.ClientSession() as session:
                handle.process = session
                model = turn.model
                if not model:
                    models = await self.list_models()
                    model = models[0] if models else ""
                if not model:
                    return TurnResult(
                        error="no model available on the Local LLM endpoint")

                tools = self._build_tools(
                    await self._mcp_list_tools(session, turn.mcp_endpoint)) if turn.mcp_endpoint else []
                native = _native_turn(turn)
                if native:
                    tools = [t for t in tools if _tool_base(t["function"]["name"]) not in _NATIVE_EXCLUDED]
                elif tools:  # #235 synthetic tool: not an MCP tool, so external agents never see it
                    tools = [*tools, _QUOTE_PLAN_TOOL]
                system = ""
                if tools:
                    system = (system_prompt_for_turn(turn.goal_text, turn.lang, native_artboard=True)
                              if native else system_prompt_for_turn(turn.goal_text, turn.lang))
                user_msg = _user_content(turn.user_text, turn.attachments)
                window = await self._context_window(session, model)
                history_msgs = await self._history_with_model_summary(
                    session, base, model, turn, window,
                    reserved=_content_tokens(system) + _content_tokens(user_msg))
                messages: list[dict] = [
                    *([{"role": "system", "content": system}] if system else []),
                    *history_msgs,
                    {"role": "user", "content": user_msg},
                ]

                usage: Optional[dict] = None
                done: list[str] = []
                lang = (turn.lang if turn.lang in ("zh", "en")
                        else _reply_lang(turn.user_text))
                policy = self._run_policy()
                if policy.enabled:  # #391 budget loop; flag agent.budget_loop off = legacy loop below
                    from . import agent_loop
                    return await agent_loop.run(
                        self, session=session, turn=turn, emit=emit, handle=handle, base=base,
                        model=model, tools=tools, messages=messages, window=window, lang=lang,
                        policy=policy, store=self._run_store(), clock=self._run_clock)
                # #400: legacy path is still reachable (settings agent-budget-loop / env
                # COMFYART_AGENT_BUDGET_LOOP=0). Attach a RunContext so paid tools and paid
                # fallbacks hit the same paid_gate as agent-loop (decline / unattended = 0 charge).
                skill_cache: dict[str, str] = {}
                gens: dict[str, dict] = {}
                run_ctx = self._paid_run_context(turn, window=window, lang=lang, policy=policy)
                # #979: same run-scoped skill/template the budget loop resolves from the first turn.
                from .agent_loop import current_preset_from_messages, current_skill_from_chat, current_skill_from_messages
                run_ctx.current_skill = (current_skill_from_messages(messages)
                                         or current_skill_from_chat(turn.chat_id))
                run_ctx.current_preset = current_preset_from_messages(messages)
                loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": gens, "run": run_ctx}
                gate = _PlanGate(turn.chat_id)
                from .closing_copy import delivered_pixels_from_blocks, scrub_closing_copy

                wait_results: list[dict] = []

                async def emit_legacy(event: BotEvent) -> None:
                    if event.t == "tool_result" and _tool_base(event.name) == "wait_generation":
                        wait_results.append({
                            "type": "tool_result", "name": event.name, "text": event.text,
                            "status": "cancelled" if event.detail == "cancelled" else ("error" if event.is_error else "success"),
                        })
                    await emit(event)

                limit = self._max_steps()
                for _ in range(limit):
                    if handle.stop_requested:
                        return TurnResult(aborted=True, usage=usage)
                    try:
                        from .llm_call_guard import AttemptBudget, LlmOutputTruncated
                        data, fitted = await self._llm_request_fit(
                            session, f"{base}/chat/completions", {
                                "model": model,
                                "messages": _prune_screenshots(hide_unanswered_ask_choices(messages)),
                                **({"tools": tools, "tool_choice": "auto"} if tools else {}),
                                "temperature": 0.2,
                            }, emit, handle, model=model, window=window,
                            refit=lambda m, w: refit_messages(m, w, self._declared_max_input(model)),
                            attempts=AttemptBudget())
                        if fitted != window:  # #493: later steps of this turn use the real window
                            window = fitted
                            messages[:] = refit_messages(messages, window, self._declared_max_input(model))
                    except LlmOutputTruncated as e:
                        from .llm_call_guard import truncated_text
                        return TurnResult(usage=usage, error=truncated_text(lang))
                    except (asyncio.TimeoutError, LlmHttpError) as e:
                        if handle.stop_requested:
                            return TurnResult(aborted=True, usage=usage)
                        kind = _retry_kind(e)
                        if not kind:
                            raise
                        return TurnResult(usage=usage,
                                          error=_llm_fail_summary(kind, e, done, lang))
                    usage = merge_usage(usage, data.get("usage"))
                    message = (data.get("choices") or [{}])[0].get("message") or {}
                    content = self._extract_text(message.get("content") or "")
                    thought = _THINK_RE.search(content)
                    reasoning = str(message.get("reasoning_content") or message.get("reasoning") or "") or (thought.group(1) or thought.group(2) or "" if thought else "")
                    content = _THINK_RE.sub("", content).strip()
                    tool_calls = message.get("tool_calls") or []

                    if reasoning.strip():
                        await emit(BotEvent(t="thinking", text=reasoning.strip()))
                    content = _batch_content(content, tool_calls, run_ctx, skill_cache)
                    if content:
                        content = scrub_closing_copy(content, delivered_pixels_from_blocks(wait_results))
                        await emit(BotEvent(t="delta", text=content))
                    if not tool_calls:
                        return TurnResult(usage=usage)

                    messages.append(assistant_history_message(message, content, tool_calls))
                    sent_before = len(messages)
                    stopped = await self._dispatch_tools(
                        tool_calls, session=session, turn=turn, emit=emit_legacy, handle=handle,
                        messages=messages, done=done, lang=lang, skill_cache=skill_cache,
                        loop=loop, gate=gate, usage=usage, llm_model=model)
                    if stopped is not None:
                        return stopped
                    from ..api.mcp_commands import mandatory_browser_stop
                    blocked = ""
                    for m in messages[sent_before:]:
                        if m.get("role") != "tool":
                            continue
                        blocked = mandatory_browser_stop(str(m.get("content") or ""))
                        if blocked:
                            break
                    if blocked:
                        handle.model_blocked = blocked
                        self._model_blocked = blocked
                        return TurnResult(usage=usage, error=blocked)
                    # #400: paid_gate decline / unattended skip sets pending_stop; do not keep looping
                    if run_ctx.pending_stop is not None:
                        from .run_budget import StopReason
                        stop = run_ctx.pending_stop
                        if stop.reason == StopReason.USER_STOP:
                            return TurnResult(aborted=True, usage=usage)
                        if stop.reason == StopReason.AWAITING_CONFIRM:
                            return TurnResult(usage=usage)  # #418: not approved ends normally
                        from .agent_loop import stop_text
                        return TurnResult(usage=usage, error=stop_text(stop, lang, done))
                return TurnResult(error=_step_limit_summary(done, limit, lang),
                                  usage=usage)
        except asyncio.CancelledError:
            raise
        except LlmBudgetBlocked as e:
            _log.warning("llm gate blocked before http code=%s detail=%s", e.code, e)
            from .llm_usd_gate import user_notice
            shown = user_notice(e.code, lang)
            return TurnResult(error=shown or str(e))
        except Exception as e:
            if handle.stop_requested:
                return TurnResult(aborted=True)
            _log.exception("[ComfyArt/local-llm] turn failed")
            return TurnResult(error=str(e) or type(e).__name__)
        finally:
            BOT_CHAT_ID.reset(chat_token)
            reset_llm_project(project_token)
            handle.process = None

    async def stop(self, handle: TurnHandle) -> None:
        handle.stop_requested = True
        session = handle.process
        if isinstance(session, aiohttp.ClientSession):
            await session.close()
