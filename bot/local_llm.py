import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import re
import time
from itertools import groupby
from pathlib import Path
from typing import Callable, Optional

import aiohttp

from ._cli_common import (
    PROBE_CACHE_S,
    TOOL_RESULT_CAP,
    merge_usage,
)
from . import lms
from .assistant_history import assistant_history_message, hide_unanswered_ask_choices
from . import robustness as _rb
from .agent_host import AgentHost
from .guide import AGENT_GUIDE, CORE_MCP_TOOLS, PAID_TOOLS, resolve_host  # noqa: F401
from .plan_quote import CANCEL_TEXT, MAX_REQUOTES, QUOTE_TOOL, canon_key, normalize_steps, units_of
from .skill_output import TEMPLATE_BLOCK_END, TEMPLATE_BLOCK_START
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


def _view_canvas_key(name: str, args: dict) -> str:
    """Track zoom for single targets and exact regions for pixel crops."""
    if _tool_base(name) != "view_canvas":
        return ""
    ids = args.get("ids") if isinstance(args, dict) else None
    # Installed files can change independently of the page, including under the same id and path.
    if isinstance(args, dict) and "skill_image" in args:
        return ""
    if (isinstance(args, dict) and ("tile_crops" in args or "tile_width" in args)
            and args.get("contact_sheet") is not True):
        return ""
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
        return "crop:" + json.dumps(
            [ids, args["crop"], args.get("max_px", 1024)], sort_keys=True, separators=(",", ":"),
        )
    if isinstance(ids, list):
        norm = sorted({str(i).strip() for i in ids if str(i).strip()})
        if len(norm) == 1:
            limit = args.get("max_px")
            size = max(1, min(2048, limit)) if type(limit) is int and limit else 1024
            return f"single:{size}:{norm[0]}"
        if norm:
            return "ids:" + ",".join(norm)
    return "page"


def _crop_readback(args: dict, reply: dict, image: str):
    """Validate source geometry at any preview size. Fingerprint only full-resolution pixels."""
    from PIL import Image

    crop = args.get("crop")
    target = reply.get("id")
    if (not isinstance(crop, dict) or not isinstance(target, str) or not target.startswith("shape:")
            or args.get("ids") != [target] or not image.startswith("data:image/png;base64,")):
        return None
    rect = {k: crop.get(k) for k in ("x", "y", "width", "height")}
    x, y, w, h = rect.values()
    sw, sh = reply.get("source_width"), reply.get("source_height")
    limit = args.get("max_px", 1024)
    if (not all(type(n) is int and 0 <= n < 2**53 for n in (x, y, w, h, sw, sh, limit))
            or min(w, h, limit) < 1 or x + w > sw or y + h > sh or reply.get("crop") != rect):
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
            digest = hashlib.sha256(png.convert("RGBA").tobytes()).digest() if size == (w, h) else None
            return (target, sw, sh, x, y, w, h), digest
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def _board_views(previews, viewed):
    """Check the retained planner copy, since max_px is only an upper bound."""
    from ..api.bot_media import PLANNER_LONG_EDGE
    from .llm_usd_gate import _inline_image

    usable = set()
    # After a repaint an older part can still have the same key.
    for key, part in dict(previews).items():
        if key not in viewed or not key.startswith("single:"):
            continue
        size = _inline_image(part["image_url"]["url"])
        # Exclude thumbnails and thin strips. The user can still choose by plan.
        if size and min(size) >= 32 and 128 <= max(size) <= PLANNER_LONG_EDGE:
            usable.add(key)
    return usable


def _already_viewed(key: str, viewed: Optional[set]) -> bool:
    """Allow half and full size checks without resending pixels for small zoom changes."""
    if not key or not viewed:
        return False
    if key in viewed:
        return True
    if not key.startswith("single:"):
        return False
    _, size, target = key.split(":", 2)
    for previous in viewed:
        if previous.startswith("single:"):
            _, prior, other = previous.split(":", 2)
            if target == other and int(size) < 2 * int(prior) and int(prior) < 2 * int(size):
                return True
    return False


def _append_wait_refs_hint(raw: str, lang: str = "en") -> str:
    """#1051: when wait_generation places new shapes on canvas, attach a general refs_hint in JSON."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    if not isinstance(data, dict) or data.get("status") != "done" or data.get("refs_hint"):
        return raw
    placed: list[str] = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        if (item.get("status") != "done" or item.get("placed") is False
                or item.get("generation_succeeded") is False):
            continue
        raw_ids = item.get("shapes") if (isinstance(item.get("shapes"), list) and item.get("shapes")) else (
            [item["id"]] if isinstance(item.get("id"), str) and item.get("id") else []
        )
        for sid in raw_ids:
            s = str(sid).strip()
            if s and s not in placed:
                placed.append(s)
    if not placed:
        return raw
    ids_str = ", ".join(placed[:6])
    data["review_hint"] = (
        "这里只确认交付，未返回成品像素。未看到成品或审核关闭时，只报件数和放置状态，不描述画面，"
        "不把提示词当作实测结果。预览失败请明确说未能核实，不要重做。"
        if lang == "zh" else
        "Delivery receipt only, no output pixels. Without a preview or with review off, report only count "
        "and placement. Do not describe the prompt as observed. If preview fails, say it is unverified. "
        "Do not regenerate for review."
    )
    data["refs_hint"] = (
        f"画布已落图 {ids_str}。如果下一步 quote_plan / generate_image 是该设计的后续视角、背面、细节图或生活场景延展，"
        f"请在 arguments.refs 中传入对应 shapeId（例如 {placed[0]}）以保持视觉一致。"
        if lang == "zh" else
        f"Placed shape id(s): {ids_str}. If your next quote_plan / generate_image is a follow-up view, "
        f"back panel, detail shot, or scene extension of this design, pass the placed shape id "
        f"(e.g. {placed[0]}) in arguments.refs so visual identity stays consistent."
    )
    return json.dumps(data, ensure_ascii=False)


_VIEW_CANVAS_UNCHANGED_NOTE = {
    "zh": ("[unchanged] 这些画布元素自上次查看以来未发生任何变化，不再重复附图。"
           "如果要求的成品均已落到画布，请停止继续调用 view_canvas，直接向用户输出最终总结；"
           "若需修改画布，请直接执行编辑或生成工具。"),
    "en": ("[unchanged] These canvas shapes have not changed since you last inspected them, so no image "
           "is re-attached. If all requested deliverables are already on the canvas, stop calling "
           "view_canvas and write the final summary for the user; otherwise proceed directly to the "
           "next edit or generation tool."),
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


def _compact_wait_result(text: str) -> Optional[str]:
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
    return packed if len(packed) <= TOOL_RESULT_CAP else None


def cap_tool_result(text: str, name: str, args: dict, lang: str) -> str:
    """#960: keep the head, but say the tail is missing and how to fetch it.

    A head-only cut used to end with a bare `…[truncated N chars]`, so the model could
    mistake it for the full text (e.g. a skill's card spec in the dropped tail).
    """
    if len(text) <= TOOL_RESULT_CAP:
        return text
    if _tool_base(name) == "wait_generation":
        packed = _compact_wait_result(text)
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
    "Skip quote_plan for a standalone image. For a skill that generates a reference before delivery, "
    "quote stage 1 separately even for one image. On quote_plan set reference_mode to choose for "
    "user-approved directions or single for one reference generated without inputs or selection. "
    "Use one generate_image step per image with stage=1 and count=1. For multiple directions "
    "within one board, quote one image with choose and board_panels listing positions and short "
    "descriptions in reading order. Keep the same order in the image prompt. Wait for Start and "
    "wait_generation. For choose, call ask_user even for one board and wait for the answer. "
    "For board_panels with Review ON, inspect the placed board alone using view_canvas with its "
    "shape ID, then in a separate call use ask_user.options with IDs A, B, ... in reading order. "
    "Describe the visible positions and distinguishing features, correcting planned descriptions. "
    "If panels are missing, extra or unclear, stop and explain instead of guessing or regenerating. "
    "Omit reference_mode on later quotes. Use stage=2 with the verified shape first in refs "
    "and matching content ref_modes. Never substitute another image. "
    "Do not tell the user a per-step or running cost; the confirm card is the "
    "only cost display, and only when the total reaches the threshold."
)
_SYSTEM_PROMPT = AGENT_GUIDE + "\n\n" + _PLAN_QUOTE_RULE + "\n\n" + _ASK_CARD_LANG_RULE + "\n\n" + _REPLY_LANG_FIRST_RULE


def system_prompt_for_turn(goal_text: str = "", ui_lang: str = "") -> str:
    lang = ask_card_lang(goal_text, ui_lang)
    return (_SYSTEM_PROMPT + "\n\n"
            + _ask_card_lang_directive(lang) + "\n\n"
            + _reply_lang_first_directive(lang))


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
            "task needs two or more paid generations. Quote a generated reference "
            "stage even for one image. Skip quote_plan for ordinary standalone generations. "
            "Only if the result says start, call each paid tool "
            "with the same arguments. A staged task may quote one segment at a time "
            "(only the paid steps run before the next user choice). If the user "
            "declines, stop and do not retry."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "board_panels": {
                    "type": "array", "minItems": 2, "maxItems": 12,
                    "items": {"type": "string", "maxLength": 120},
                    "description": "Only for choose with one composite image. List distinct panel positions "
                                   "and visual directions in reading order, in the user's language. "
                                   "For separate images omit this field.",
                },
                "reference_mode": {
                    "type": "string",
                    "enum": ["choose", "single"],
                    "description": (
                        "Set only on the Stage 1 quote for generated reference images. "
                        "Every step must be generate_image, one step per image with count=1. "
                        "Use choose when the user must select or approve a direction, even on "
                        "one board. After wait_generation, call ask_user and wait for their choice. "
                        "Use single for exactly one source with no attached references and no "
                        "selection needed. Omit on downstream quotes. Neither mode grants Start."
                    ),
                },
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


def _summarize_turns(turns: list[list[dict]]) -> str:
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
        lines.append("Failures:")
        for fail in failures:
            attempt = str(fail.get("attempt") or "tool")
            reason = _one_sentence(_strip_screenshots(str(fail.get("reason") or "")), 160)
            if attempt or reason:
                lines.append(f"- {attempt}: {reason}")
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


def fit_history(history: Optional[list[dict]], *, context_window: Optional[int] = None,
                reserved_tokens: int = 0, max_input_tokens: int = 0) -> list[dict]:
    """History that fits the input budget. Over the budget, the last 6 turns stay
    verbatim and earlier turns are one summary of at most summary_token_cap(window) tokens."""
    budget = max(0, input_token_budget(context_window, max_input_tokens) - max(0, int(reserved_tokens or 0)))
    turns = _group_turns(history)
    verbatim = _render_turns(turns)
    if _message_tokens(verbatim) <= budget:
        return verbatim
    head, tail = turns[:-_VERBATIM_TURNS], turns[-_VERBATIM_TURNS:]
    tail_msgs = _render_turns(tail)
    room = min(summary_token_cap(context_window), max(0, budget - _message_tokens(tail_msgs)))
    summary = truncate_to_tokens(_summarize_turns(head), room) if head and room else ""
    out: list[dict] = []
    if summary.strip():
        out.append({"role": "system", "content": summary})
    out.extend(tail_msgs)
    return out


def planner_image_url(url: str) -> str:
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
        planned = planner_jpeg(raw)
    except PlannerPixelOverflow:
        from .llm_usd_gate import LlmBudgetBlocked
        raise LlmBudgetBlocked("image_too_large", "declared pixel count exceeds the planner decode limit")
    except MemoryError:
        from .llm_usd_gate import LlmBudgetBlocked
        raise LlmBudgetBlocked("image_too_large", "image decode ran out of memory")
    except (binascii.Error, ValueError, OSError, SyntaxError):
        return url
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


def _tool_image_parts(message: dict) -> list[dict] | None:
    content = message.get("content")
    if (message.get("role") == "user" and isinstance(content, list) and content and isinstance(content[0], dict)
            and str(content[0].get("text", "")).startswith(_TOOL_IMAGES_PREFIX)):
        return content
    return None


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


def _image_goal_text(turn, run) -> str:
    goal = getattr(turn, "goal_text", "")
    resumed_id = getattr(turn, "resume_run_id", "")
    if not goal and resumed_id and resumed_id == getattr(run, "run_id", None):
        return getattr(run, "goal", "") or ""
    return goal


_CHOICE_SOURCE_NEEDED = {
    "zh": "请先在画布候选卡选择一张方向图，再为后续图像报价或提交。",
    "en": "Choose a generated direction on the canvas card before pricing or submitting the next image.",
}
_CHOICE_SOURCE_WRONG = {
    "zh": "用户已选定方向。请使用 {shape} 作为首个内容参考，再重新报价或提交。",
    "en": "A direction is already selected. Put {shape} first as a content reference, then requote or submit again.",
}
_CHOICE_SOURCE_CHANGED = {
    "zh": "无法核对这张来源图的画布素材。这次没有提交。",
    "en": "Couldn't verify the source image on the canvas. Nothing was submitted.",
}
_CHOICE_PRODUCER_INVALID = {
    "zh": "方向板需要在同一份报价中逐项确认，每个独立报价行只生成一张图。",
    "en": "Price the direction boards in one approval, with one image on each distinct line.",
}
_SINGLE_PRODUCER_INVALID = {
    "zh": "请单独报价并确认一张基准图。基准图落板后，为后续稿件逐项报价，每项一张。",
    "en": "Quote one source image on its own. After it is placed, quote each dependent image on a separate line.",
}
_CHOICE_REQUOTE_REQUIRED = {
    "zh": "这个方向步骤没有提交，也未扣费。仅为此步骤重新报价并确认开始。",
    "en": "This direction step was not submitted or charged. Requote this step and confirm Start.",
}
_CHOICE_WAIT_UNAVAILABLE = {
    "zh": "无法继续核对已提交的方向板。需要原先提交任务的浏览器页面及有效的任务记录。",
    "en": "The approved board couldn't be recovered. Waiting requires the original open browser page and its saved submission.",
}

_CHOICE_EXPLICIT_QUOTE = {
    "zh": "这一步需要先单独给出报价，并由用户确认开始。",
    "en": "Quote this stage explicitly and wait for the user to start it.",
}

_SINGLE_SOURCE_AMBIGUOUS = {
    "zh": "本条消息附有多张图片。请让用户重新发送并只附加一张主参考图片。",
    "en": "Several images are attached. Ask the user to send a new message with one primary source image.",
}


_SINGLE_SOURCE_NEEDED = {
    "zh": "请上传一张主参考图，或先确认生成一张基准图并等它落到画布。后续报价和提交请引用该图。",
    "en": "Upload one primary reference image, or approve and place one base image first. Use that image for the next quote and submission.",
}
_SINGLE_SOURCE_WRONG = {
    "zh": "请仅用 {shape} 作为内容参考，再重新报价或提交。",
    "en": "Use only {shape} as the content reference, then quote or submit again.",
}


def _single_source_producer(args: dict) -> bool:
    return (type(args.get("count", 1)) is int and args.get("count", 1) == 1
            and not any(args.get(key) for key in ("refs", "ref_modes", "base", "image", "images",
                                                   "reference_images", "params")))


def _choice_requote_rows(run, role: str, keys: list[tuple]) -> list[dict] | None:
    """Match a retry to original, definitely unsubmitted rows in the protected batch."""
    eligible = {tuple(row["key"]): row for row in getattr(run, "confirmed_image_rows", None) or []
                if row.get("choice_role") == role and row.get("choice_status") == "requote"}
    if not keys or len(keys) != len(set(keys)) or any(key not in eligible for key in keys):
        return None
    return [eligible[key] for key in keys]


def _replace_choice_requote_rows(rows: list[dict], old_rows: list[dict], new_rows: list[dict]) -> list[dict]:
    replacements = {id(old): new for old, new in zip(old_rows, new_rows)}
    role = old_rows[0]["choice_role"]
    updated = []
    for row in rows:
        if id(row) in replacements:
            updated.append(replacements[id(row)])
        elif row.get("choice_role") == role and row.get("remaining", 0) > 0:
            # A positive untouched row belonged to the superseded Start.
            updated.append({**row, "remaining": 0, "choice_status": "requote"})
        else:
            updated.append(row)
    return updated


def _choice_known_zero(data: dict) -> bool:
    return (data.get("kind") in ("approved_model_changed", "approved_price_changed", "approved_source_changed",
                                 "approved_image_unsubmitted", "approved_image_cancelled")
            and data.get("submitted") is False and data.get("charged") is False
            and data.get("status") not in ("unknown", "pending", "done")
            and not any(data.get(key) for key in ("possibly_billed", "generation_succeeded", "ids", "task_id", "prompt_id", "id")))


def _release_choice_attempt(run, row: dict, name: str, args: dict, frame_args: dict,
                            model_args: dict | None, chat_id: str) -> bool:
    from .skill_output import is_single

    quote_id, _ = confirmed_quote_budget(run)
    frames = _charge_book(run, quote_id)["frames"]
    fingerprint = _image_attempt_key(run, frame_args, model_args, chat_id)
    if row.get("choice_status") != "reserved" or frames.get(fingerprint) != "pending":
        return False
    del frames[fingerprint]
    used = _charge_book(run, quote_id).get("implicit_frames") or {}
    for key in [key for key, attempt in used.items() if attempt == fingerprint]:
        del used[key]
    run.count_table_sent[quote_id] = max(0, run.count_table_sent.get(quote_id, 0) - units_of(name, args))
    if is_single(args.get("skill"), args.get("preset")):
        run.single_image_gens = max(0, run.single_image_gens - 1)
    row.update(remaining=0, choice_status="requote")
    return True


def _mixed_image_sources(run) -> bool:
    return (getattr(run, "generated_choice", None) is not None
            and getattr(run, "input_image_source", None) is not None)


def _single_source_stage(run, skill: str) -> int | None:
    from .skill_output import single_image_source_stage

    # The persisted batch determines the mode even if the active skill changes.
    state = getattr(run, "generated_choice", None)
    if state:
        return state["producer_stage"] if state.get("mode") == "single" else None
    if attached := getattr(run, "input_image_source", None):
        return attached["producer_stage"]
    return single_image_source_stage(skill, getattr(run, "current_preset", ""))


def _choice_stage(run, skill: str, project_id: str) -> int | None:
    from .skill_output import generated_choice_stage

    state = getattr(run, "generated_choice", None) or {}
    if not state and project_id in ("", "local"):
        return None  # The local sentinel has no registered canvas identity to bind.
    return state.get("producer_stage") or generated_choice_stage(skill, getattr(run, "current_preset", ""))


def _bind_selected_panel(run, args):
    from .generated_choice import selected_panel

    record = getattr(run, "generated_choice", None)
    label = selected_panel(record)
    prompt = args.get("prompt")
    if not label or not isinstance(prompt, str) or not prompt.strip():
        return args
    suffix = f'Use only panel {record["selected"]} ({label}) of the first reference. Deliver one composition.'
    return args if prompt.endswith(suffix) else dict(args, prompt=f"{prompt}\n{suffix}")


def _reference_proposal_valid(mode, steps, run, skill, project, *, choice_stage, source_stage, attachments):
    """A planner may request a binding. Only a confirmed producer quote can create one."""
    if (mode not in ("choose", "single") or not skill or not project or project == "local"
            or getattr(run, "store", None) is None or getattr(run, "input_image_source", None) is not None
            or not isinstance(steps, list) or not steps):
        return False
    if choice_stage is not None and (choice_stage != 1 or bool(source_stage) != (mode == "single")):
        return False
    if mode == "single" and (len(steps) != 1 or attachments):
        return False
    for step in steps:
        if not isinstance(step, dict) or step.get("tool") != "generate_image" or step.get("fallback"):
            return False
        args = step.get("arguments")
        if (not isinstance(args, dict) or type(args.get("stage")) is not int or args["stage"] != 1
                or type(args.get("count", 1)) is not int or args.get("count", 1) != 1
                or (mode == "single" and not _single_source_producer(args))):
            return False
    return True


def _choice_role(run, stage: int | None, name: str, args: dict, *, single: bool = False) -> str:
    if stage is None:
        return ""
    state = getattr(run, "generated_choice", None)
    if _tool_base(str(name or "")) != "generate_image":
        return "unsupported" if (state or single) and name in PAID_TOOLS else ""
    if single:
        return "producer" if type(args.get("stage")) is int and args["stage"] == stage else "consumer"
    call_stage = _positive_int(args.get("stage"))
    if not call_stage:
        return "consumer" if state and state.get("status") == "selected" else "producer"
    if call_stage == stage:
        return "producer"
    return "consumer"


def _choice_source_refusal(run, args: dict, lang: str) -> str:
    from .generated_choice import selected_source

    lang = "zh" if lang == "zh" else "en"
    if _mixed_image_sources(run):
        return _CHOICE_SOURCE_CHANGED[lang]
    attached = getattr(run, "input_image_source", None)
    if attached and attached.get("ambiguous") is True:
        return _SINGLE_SOURCE_AMBIGUOUS[lang]
    source = selected_source(run)
    if not source:
        return (_SINGLE_SOURCE_NEEDED if _single_source_stage(run, getattr(run, "current_skill", ""))
                else _CHOICE_SOURCE_NEEDED)[lang]
    if attached or run.generated_choice.get("mode") == "single":
        shape = source.get("ref_id") or source["shape_id"]
        if (args.get("refs") != [shape] or args.get("ref_modes") != ["content"]
                or type(args.get("count", 1)) is not int or args.get("count", 1) != 1
                or any(args.get(key) for key in ("base", "image", "images", "reference_images", "params"))):
            return _SINGLE_SOURCE_WRONG[lang].format(shape=shape)
        return ""
    shape = source["shape_id"]
    refs, modes = args.get("refs"), args.get("ref_modes")
    user_refs = set(run.generated_choice.get("user_refs") or [])
    if (not isinstance(refs, list) or not refs or refs[0] != shape or refs.count(shape) != 1
            or any(not isinstance(ref, str) or ref not in user_refs for ref in refs[1:])
            or (modes is not None and (not isinstance(modes, list) or len(modes) != len(refs)
                                       or modes[0] != "content"))
            or any(args.get(key) for key in ("base", "image", "images", "reference_images"))):
        return _CHOICE_SOURCE_WRONG[lang].format(shape=shape)
    return ""


def _choice_owner(run, turn, handle):
    from ..api.bot_turns import ACTIVE_TURNS
    from ..api.chat_store import get_chat

    state = ACTIVE_TURNS.get(turn.chat_id)
    chat = get_chat(turn.chat_id)

    def active():
        return (run is not None and state is not None and state.handle is handle
                and ACTIVE_TURNS.get(turn.chat_id) is state and not handle.stop_requested
                and run.chat_id == turn.chat_id and run.project_id == turn.project_id
                and run.pending_stop is None and run.owns_lease())

    user = chat.get("user") if chat and chat.get("project") == turn.project_id else None
    return user, active


def _quote_call_keys(name: str, args: dict, model_args: dict | None, chat_id: str):
    # #963: only the placed packaging anchor matches the semantic slot shown on the quote.
    anchor = ""
    if chat_id and name == "generate_image":
        from ..api import product_packaging
        anchor = product_packaging.anchor_for(chat_id)
    if name == "generate_image":
        from .skill_output import uses_mixed_frame_ratios
        if uses_mixed_frame_ratios(args.get("skill")):
            # The same proposal can normalize differently after a Start or a resume.
            # For mixed-frame plans only the prepared geometry authorizes execution.
            model_args = None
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
        msgs = self._history_messages(turn.history, context_window=window, reserved_tokens=reserved,
                                      max_input_tokens=max_input)
        if not msgs or msgs[0].get("role") != "system":
            return msgs  # fits verbatim (or nothing fits): no model call
        turns = _group_turns(turn.history)
        kept = sum(1 for m in msgs[1:] if m.get("role") == "user")
        head = turns[:max(0, len(turns) - kept)]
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
        budget = max(0, input_token_budget(window, max_input) - reserved - _message_tokens(msgs[1:]))
        text = truncate_to_tokens(f"{_SUMMARY_HEADER}\n{text}", min(summary_token_cap(window), budget))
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
                           force_confirm: bool = False, chat_id: str | None = None,
                           input_source: tuple[str, str] | None = None):
        from .plan_quote import build_quote
        from ..api.mcp_tools.canvas import preflight_quote

        def route_args(tool, args):
            # Both paths route the frozen file. The approval key keeps the attachment ID.
            if input_source and tool == "generate_image" and args.get("refs") == [input_source[0]]:
                return {**args, "refs": [input_source[1]]}
            return args

        def route(tool, args, position):
            return self._quote_route(tool, route_args(tool, args), position)

        def preflight(prepared, positions):
            if input_source:
                prepared = [
                    {**step, "arguments": route_args(step["tool"], step["arguments"])}
                    for step in prepared
                ]
            return preflight_quote(prepared, positions, active_skill=active_skill, chat_id=chat_id, lang=lang)

        return await build_quote(steps, lang, threshold=self._threshold(),
                                 pricer=self._price_one, models_for=self._models_for,
                                 router=route if input_source else self._quote_route,
                                 preflight=preflight if chat_id is not None else None,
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
                        confirmed_images=confirmed_quote_budget(run)[1],
                        goal_text=_image_goal_text(turn, run))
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
                new["arguments"] = _bind_selected_panel(run, prepared)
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

    async def _verify_chosen_image(self, run, turn, handle):
        from .generated_choice import selected_source
        from ..api.mcp_commands import (ImagePlacement, accepted_image_receipt, image_placement_client,
                                       verify_image_placement)

        source = selected_source(run)
        user, active = _choice_owner(run, turn, handle)
        if not source or _mixed_image_sources(run) or not user or not active():
            return None
        if getattr(run, "input_image_source", None):
            if (source["chat"], source["project"], source["user"]) != (turn.chat_id, turn.project_id, user):
                return None
            client = image_placement_client(turn.chat_id, turn.project_id, user=user)
            if not client or not active():
                return None
            placement = ImagePlacement(source["shape_id"], source["asset_id"], source["src"],
                                       source["digest"], client, sole_reference=True, ref_id=source["ref_id"])
            return placement if await verify_image_placement(turn.chat_id, turn.project_id, placement,
                                                            user=user, active=active) else None
        holder, task = source["holder_id"], source["task_id"]
        receipt = accepted_image_receipt(turn.chat_id, turn.project_id, holder, user=user)
        preferred = source.get("client_id") or next((
            row["choice_client"] for row in run.confirmed_image_rows or []
            if row.get("choice_role") == "producer" and row.get("choice_client")
            and row.get("choice_holder") == holder and row.get("choice_task") == task
        ), "")
        if receipt is not None and receipt.task_id == task:
            preferred = receipt.client
        client = image_placement_client(turn.chat_id, turn.project_id, user=user, preferred=preferred)
        if not client or not active():
            return None
        placement = ImagePlacement(source["shape_id"], source["asset_id"], source["src"], source.get("digest") or "",
                                   client, sole_reference=run.generated_choice.get("mode") == "single")
        verified = await verify_image_placement(turn.chat_id, turn.project_id, placement, user=user, active=active)
        return placement if verified else None

    async def _check_choice_quote(self, run, turn, handle, lang: str, stage: int | None, steps: list[dict],
                                  *, single: bool | None = None):
        from ..api.bot_asks import _MAX_OPTIONS

        if _mixed_image_sources(run):
            return "", _CHOICE_SOURCE_CHANGED[lang]
        if stage is None:
            return "", ""
        if (getattr(run, "input_image_source", None) or {}).get("ambiguous") is True:
            return "", _SINGLE_SOURCE_AMBIGUOUS[lang]
        if single is None:
            single = bool(_single_source_stage(run, getattr(run, "current_skill", "")))
        invalid = (_SINGLE_PRODUCER_INVALID if single else _CHOICE_PRODUCER_INVALID)[lang]
        try:
            primary_steps = normalize_steps(steps)
        except ValueError:
            return "", invalid
        calls = [(step["tool"], step["arguments"]) for step in primary_steps]
        keys = [canon_key(step["tool"], step["arguments"], step["model"], plan=True) for step in primary_steps]
        roles = {_choice_role(run, stage, name, args, single=single) for name, args in calls}
        protected = roles - {""}
        if not protected:
            return "", ""
        if roles == {"producer"}:
            if single and (len(calls) != 1 or getattr(run, "input_image_source", None)
                           or not _single_source_producer(calls[0][1])):
                return "producer", invalid
            batch = getattr(run, "generated_choice", None) or {}
            retry = batch.get("status") == "collecting" and _choice_requote_rows(run, "producer", keys)
            if (batch and batch.get("status") != "revise" and not retry) or not 1 <= len(calls) <= _MAX_OPTIONS:
                return "producer", invalid
            if len(set(keys)) != len(calls) or any(units_of(name, args) != 1 for name, args in calls):
                return "producer", invalid
            user, active = _choice_owner(run, turn, handle)
            return "producer", "" if user and active() else _CHOICE_SOURCE_CHANGED[lang]
        if roles == {"consumer"}:
            rows = getattr(run, "confirmed_image_rows", None) or []
            old = {tuple(row["key"]) for row in rows
                   if row.get("choice_role") == "consumer" and row.get("remaining") == 0
                   and row.get("choice_status") != "requote"}
            if any(key in old for key in keys) or (
                    any(row.get("choice_role") == "consumer" and row.get("choice_status") == "requote" for row in rows)
                    and not _choice_requote_rows(run, "consumer", keys)):
                return "consumer", invalid
            for _name, args in calls:
                if problem := _choice_source_refusal(run, args, lang):
                    return "consumer", problem
            placement = await self._verify_chosen_image(run, turn, handle)
            return "consumer", "" if placement else _CHOICE_SOURCE_CHANGED[lang]
        return "", invalid

    def _record_choice_placements(self, run, turn, handle, holders) -> None:
        from .generated_choice import record_placement
        from ..api.mcp_commands import placed_image_receipt

        user, active = _choice_owner(run, turn, handle)
        if not user or not active():
            return
        batch_id = run.generated_choice.get("batch_id")
        for row in run.confirmed_image_rows or []:
            holder = row.get("choice_holder")
            if not holder or holder not in holders or row.get("choice_role") != "producer":
                continue
            receipt = placed_image_receipt(turn.chat_id, turn.project_id, holder, user=user)
            if receipt and receipt.placement and receipt.task_id == row.get("choice_task"):
                placement = receipt.placement
                record_placement(run, batch_id, row["choice_row_id"], holder_id=holder, task_id=receipt.task_id,
                                 shape_id=placement.shape_id, asset_id=placement.asset_id,
                                 src=placement.src, digest=placement.digest, client_id=receipt.client)

    def _recover_choice_wait(self, run, turn, handle, holders: list[str]) -> bool:
        from ..api.mcp_commands import (ApprovedImageReceipt, accepted_image_receipt,
                                       restore_accepted_image_receipts)

        user, active = _choice_owner(run, turn, handle)
        if (_mixed_image_sources(run) or not user or not active() or turn.resume_run_id != run.run_id
                or not holders or len(holders) != len(set(holders))):
            return False
        if all(accepted_image_receipt(turn.chat_id, turn.project_id, holder, user=user) for holder in holders):
            return True
        saved = run.store.get_run(run.run_id, owner_id=run.owner_id, workspace_id=run.workspace_id)
        if (not saved or saved["lease_owner"] != run.lease_owner or saved["chat_id"] != turn.chat_id
                or saved["project_id"] != turn.project_id):
            return False
        state = saved["state"]
        if state.get("generated_choice") and state.get("input_image_source"):
            return False
        prior_choice = state.get("generated_choice") or {}
        choice = getattr(run, "generated_choice", None) or {}
        attached = getattr(run, "input_image_source", None) or {}
        same_source = bool(attached.get("ref_id") and attached == state.get("input_image_source"))
        same_batch = bool(choice.get("batch_id") and choice == prior_choice)
        producer_ids = ({row["row_id"] for row in choice["rows"]}
                        if same_batch and prior_choice.get("status") == "collecting" else set())
        consumers = same_source or (same_batch and prior_choice.get("status") in ("bound", "selected"))
        saved_rows = {row.get("choice_holder"): row for row in state.get("confirmed_image_rows") or []
                      if row.get("choice_status") == "accepted" and row.get("remaining") == 0
                      and ((row.get("choice_role") == "producer" and row.get("choice_row_id") in producer_ids)
                           or (row.get("choice_role") == "consumer" and consumers))}
        proofs = {}
        for holder in holders:
            row = saved_rows.get(holder) or {}
            client, task, key = (row.get(field) for field in ("choice_client", "choice_task", "choice_paid_key"))
            if not all(isinstance(value, str) and value for value in (client, task, key)) or not task.startswith("ws:"):
                return False
            paid = (state.get("paid") or {}).get(key) or {}
            if (paid.get("status") != "done" or paid.get("tool") != "generate_image"
                    or paid.get("ids") != [holder] or holder in (paid.get("voided") or [])):
                return False
            proofs[holder] = ApprovedImageReceipt(client, task)
        return restore_accepted_image_receipts(turn.chat_id, turn.project_id, proofs, user=user, active=active)

    async def _emit_mcp(self, item: dict, *, session, turn, emit, handle,
                        done: list, lang: str, skill_cache: dict, llm_model: str,
                        run=None, cache_hits: int = 0,
                        viewed_canvas: Optional[set] = None, crop_baselines: Optional[dict] = None) -> list[dict]:
        """Run one real MCP tool and return the chat messages for it. Emits the tool row."""
        from .agent_loop import LeaseLost, paid_key

        name, args, tc_id = item["name"], item["args"], item["id"]
        skill_key = item["skill_key"]
        cached = item["cached"] = item["cached"] and skill_key in skill_cache
        view_key = _view_canvas_key(name, args)
        view_unchanged = _already_viewed(view_key, viewed_canvas)
        price = 0.0
        choice_role = item.get("choice_role")
        source_stage = _single_source_stage(run, getattr(run, "current_skill", ""))
        if _mixed_image_sources(run) and (name in PAID_TOOLS or name in ("wait_generation", "ask_user")):
            return await self._emit_result(item, f"[tool error] {_CHOICE_SOURCE_CHANGED[lang]}", emit=emit,
                                           done=[], lang=lang, is_error=True)
        choice_row = None
        placement = None
        if choice_role and not item.get("replay"):
            problem = ""
            if choice_role == "consumer":
                problem = _choice_source_refusal(run, args, lang)
                if not problem:
                    placement = await self._verify_chosen_image(run, turn, handle)
                    if placement is None:
                        problem = _CHOICE_SOURCE_CHANGED[lang]
            if (source_stage and choice_role == "producer"
                    and (getattr(run, "input_image_source", None) or not _single_source_producer(args))):
                problem = _SINGLE_PRODUCER_INVALID[lang]
            if choice_role in ("producer", "consumer") and run is not None:
                choice_row = _approved_image_row(run, item.get("quote_args", args), item.get("model_args"),
                                                 turn.chat_id, units_of(name, args))
            user, active = _choice_owner(run, turn, handle)
            if not (choice_row and choice_row.get("choice_role") == choice_role and active() and user):
                problem = problem or (_SINGLE_PRODUCER_INVALID if source_stage else _CHOICE_PRODUCER_INVALID)[lang]
            if problem:
                return await self._emit_result(item, f"[tool error] {problem}", emit=emit, done=[], lang=lang, is_error=True)
        if run is not None and name in PAID_TOOLS:
            from . import agent_loop

            async def ask(n, a, p, left):
                return await self._confirm_over_quote(turn, handle, lang, n, p, left)

            def reserve():
                refusal = reserve_image_attempt(
                    run, args, item.get("quote_args", args), item.get("model_args"), turn.chat_id, lang)
                if not refusal and choice_row is not None:
                    choice_row["choice_status"] = "reserved"
                return refusal

            price_args = None
            if placement and placement.ref_id.startswith("loose:"):
                price_args = {**args, "refs": [placement.src]}
            action, text, price = await agent_loop.paid_gate(
                run, name, args, ask, call_id=tc_id or "",
                on_admitted=reserve if name == "generate_image" else None,
                should_stop=lambda: handle.stop_requested, price_args=price_args)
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
        protected_dispatch = False
        choice_receipt_key = ""
        images: list[str] = []
        from .agent_loop import lease_heartbeat
        if name == "skill" and args.get("action") == "save":
            # A save can change a name alias or update storage before its reply arrives.
            skill_cache.clear()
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
                    # Skip repeat views at a scale already inspected.
                    _log.info("[ComfyArt/agent] view_canvas unchanged, skipping image attach: %s", view_key)
                    result_text = _VIEW_CANVAS_UNCHANGED_NOTE["zh" if lang == "zh" else "en"]
                elif name == "wait_generation":
                    holders = _shape_ids(args.get("ids") or args.get("id"))
                    protected_wait = bool(holders and source_stage)
                    if holders and not protected_wait and getattr(run, "generated_choice", None):
                        from ..api.mcp_commands import accepted_image_receipt

                        wait_user, _active = _choice_owner(run, turn, handle)
                        protected_wait = (any(row.get("choice_holder") in holders for row in (run.confirmed_image_rows or []))
                                          or bool(wait_user and any(accepted_image_receipt(
                                              turn.chat_id, turn.project_id, holder, user=wait_user) for holder in holders)))
                    if protected_wait and turn.resume_run_id and not self._recover_choice_wait(run, turn, handle, holders):
                        result_text = f"[tool error] {_CHOICE_WAIT_UNAVAILABLE[lang]}"
                        tool_failed = True
                    else:
                        result_text = await self._wait_stage_done(
                            session, turn.mcp_endpoint,
                            {**args, "ids": holders, "_approved_receipt": True} if protected_wait else args,
                            llm_model, handle)
                        if protected_wait and getattr(run, "generated_choice", None):
                            self._record_choice_placements(run, turn, handle, holders)
                        result_text = _append_wait_refs_hint(result_text, lang)
                elif name == "ask_user" and not source_stage and getattr(run, "generated_choice", None):
                    from . import generated_choice

                    if generated_choice.selected_source(run) is None:
                        answer = await generated_choice.ask(
                            run, turn, handle, options=args.get("options"), previews=item.get("board_views", ()))
                        result_text = json.dumps(answer, ensure_ascii=False)
                    else:
                        result_text, images = await self._mcp_call_tool(session, turn.mcp_endpoint, name, args)
                elif choice_row is not None:
                    from ..api.mcp_commands import (accepted_image_receipt, discard_image_admission,
                                                     issue_image_admission)

                    ticket = ""
                    try:
                        options = {"reference_free": True} if source_stage and choice_role == "producer" else {}
                        ticket = issue_image_admission(turn.chat_id, turn.project_id, choice_row["routed_model"],
                                                       choice_row["unit_price"], active=active, placement=placement, **options)
                    except ValueError:
                        from ..api.mcp_tools.canvas import approved_image_refusal

                        tool_failed = True
                        result_text = json.dumps(approved_image_refusal("approved_image_unsubmitted", lang), ensure_ascii=False)
                    if ticket:
                        try:
                            protected_dispatch = True
                            result_text, images = await self._mcp_call_tool(
                                session, turn.mcp_endpoint, name, {**args, "_approved_image": ticket})
                        finally:
                            discard_image_admission(turn.chat_id, ticket)
                        ids = (_payload_of(result_text) or {}).get("ids") or []
                        holder = ids[0] if len(ids) == 1 and isinstance(ids[0], str) else ""
                        receipt = accepted_image_receipt(turn.chat_id, turn.project_id, holder, user=user) if holder else None
                        if receipt and active():
                            choice_receipt_key = paid_key(run, name, args, tc_id or "")
                            choice_row.update(choice_holder=holder, choice_task=receipt.task_id,
                                              choice_client=receipt.client, choice_paid_key=choice_receipt_key)
                else:
                    result_text, images = await self._mcp_call_tool(
                        session, turn.mcp_endpoint, name, args)
        except LeaseLost:
            raise
        except _NET_ERRORS as e:
            if protected_dispatch:
                result_text = json.dumps({"status": "unknown", "possibly_billed": True, "fallback_blocked": True,
                                          "error": type(e).__name__})
            else:
                result_text = f"[error] {type(e).__name__}: {e}"
            tool_failed = True
        frame_args, model_args = item.get("quote_args", args), item.get("model_args")
        payload = (_payload_of(result_text) or {}) if choice_row is not None else {}
        known_zero = (choice_row is not None and _choice_known_zero(payload) and _release_choice_attempt(
            run, choice_row, name, args, frame_args, model_args, turn.chat_id))
        submit_charge = (note_submit_outcome(run, frame_args, result_text,
                                             model_args=model_args, chat_id=turn.chat_id)
                         if name == "generate_image" and not known_zero else None)
        if choice_row is not None and not known_zero and _generation_submitted(payload):
            choice_row["choice_status"] = "accepted"
        accounting_text = result_text if known_zero else None
        # #706: quote-only / model refusal / empty generate_image — say why, do not look like a submit.
        user_notice = ""
        explained = explain_unsubmitted(name, result_text, lang)
        if explained:
            result_text, user_notice = explained
            tool_failed = True
        if known_zero:
            result_text = f"[tool error] {_CHOICE_REQUOTE_REQUIRED[lang]}"
            tool_failed = True
        successful_tool = not tool_failed and not result_text.lstrip().startswith(("[tool error]", "[error]"))
        if (crop_baselines is not None and successful_tool and view_key.startswith("crop:")
                and len(images) == 1 and (reply := _json_obj(result_text))):
            sample = await asyncio.to_thread(_crop_readback, args, reply, images[0])
            if sample is not None:
                key, digest = sample
                _, sw, sh, x, y, w, h = key
                reply["crop_area_percent"] = round(100 * w * h / (sw * sh), 4)
                reply["crop_margins_px"] = {
                    "left": x, "top": y, "right": sw - x - w, "bottom": sh - y - h,
                }
                # A canvas edit invalidates preview deduplication, but keep the first sample this turn.
                if digest is not None:
                    if key not in crop_baselines:
                        crop_baselines[key] = digest
                        reply["crop_pixels"] = "baseline"
                    else:
                        reply["crop_pixels"] = "unchanged" if crop_baselines[key] == digest else "changed"
                result_text = json.dumps(reply, ensure_ascii=False)
        if skill_key and successful_tool:
            skill_cache.setdefault(skill_key, result_text)
        if viewed_canvas is not None and successful_tool and not view_unchanged:
            if view_key and images:
                viewed_canvas.add(view_key)
            elif _tool_base(name) not in _NON_CANVAS_WRITE_TOOLS:
                viewed_canvas.clear()
        if not cached:
            done.append(_step_label(name, args, lang))
        result_text = cap_tool_result(result_text, name, args, lang)
        model_failed = bool(model_call_failed(name, args, result_text))
        rejected = result_text.lstrip().startswith(("[tool error]", "[error]"))
        if run is not None and name in PAID_TOOLS:
            from . import agent_loop
            agent_loop.paid_done(run, name, args, accounting_text or result_text, price,
                                 tool_failed or model_failed or rejected, call_id=tc_id or "",
                                 billing_unknown=submit_charge == "possibly_billed")
            if known_zero:
                run.paid_sent.discard(agent_loop.paid_key(run, name, args, tc_id or ""))
                run.checkpoint()
            elif choice_receipt_key and (run.paid.get(choice_receipt_key) or {}).get("status") == "done":
                run.checkpoint()
        # #421: model/payload failures (not only transport) must be is_error so the UI
        # shows a failed step instead of the success/done generation row.
        await emit(BotEvent(
            t="tool_result", name=name, text=result_text, id=tc_id,
            is_error=tool_failed or model_failed or rejected,
            detail="cancelled" if _CANCEL_RE.search(result_text) else ""))
        if user_notice:
            await emit(BotEvent(t="notify", text=user_notice))
        out = [{"role": "tool", "tool_call_id": tc_id or name, "content": result_text}]
        if images:
            out.append({"role": "user", "content": [
                {"type": "text", "text": f"{_TOOL_IMAGES_PREFIX}{name}:"},
                *({"type": "image_url", "image_url": {"url": planner_image_url(u)}} for u in images),
            ]})
        return out

    async def _emit_result(self, item: dict, text: str, *, emit, done: list, lang: str,
                           is_error: bool = False, detail: str = "", completed: bool = False) -> list[dict]:
        name, args, tc_id = item["name"], item["args"], item["id"]
        # #994: args retain the machine refusal packet; chat and the next LLM
        # reply receive only the current-language own explanation.
        if _tool_base(name) == "generate_image":
            ratio_copy = ratio_refusal_display(text, lang)
            if ratio_copy is not None:
                text = ratio_copy
        await emit(BotEvent(t="tool_use", name=name, input=args, id=tc_id))
        if completed and not item["cached"]:
            done.append(_step_label(name, args, lang))
        await emit(BotEvent(
            t="tool_result", name=name, text=text, id=tc_id, is_error=is_error, detail=detail))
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
        has_quote = any((call.get("function") or {}).get("name") == QUOTE_TOOL for call in tool_calls)
        failed_quote = _confirmed_submit_failure(run_for_plan) if has_quote else None
        for tool_call in tool_calls:
            if handle.stop_requested:
                return TurnResult(aborted=True, usage=usage)
            fn = tool_call.get("function") or {}
            name = str(fn.get("name") or "")
            tc_id = str(tool_call.get("id") or "")
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except ValueError:
                args = {}
            if not isinstance(args, dict):
                args = {}
            for key in ("_approved_image", "_approved_receipt", "_approved_source"):
                args.pop(key, None)
            model_args = dict(args)  # what the model sent, before the skill fills sizes and models
            run = run_for_plan
            current_skill = getattr(run, "current_skill", "") if run is not None else ""
            if run is not None:  # #705: empty skill read in a skill run -> the run's skill
                from .agent_loop import autofill_skill_read
                filled = autofill_skill_read(run, name, args)
                if filled is not args:
                    args = filled
            if _tool_base(name) == "generate_image":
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
                                      confirmed_images=confirmed_quote_budget(run)[1],
                                      goal_text=_image_goal_text(turn, run))
                preview, early_refuse = bind_generate(run, args, consume=False)
                if not early_refuse:
                    args = _bind_selected_panel(run, preview)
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
                reject = "[tool error] " + unknown_tool_message(name, args, known=_KNOWN_TOOLS, lang=lang)
            from .skill_output import is_single, output_of, single_image_skip
            base_gens = int(getattr(run, "single_image_gens", 0) or 0) if run is not None else 0
            if failed_quote and failed_quote.get("single_image") and _tool_base(name) == "generate_image":
                # Tentatively admit one retry for pricing. Dispatch still requires Start.
                base_gens = 0
            # #979: single-image is per template (packaging eco is 1, gold is 3).
            call_preset = str(args.get("preset") or getattr(run, "current_preset", "") or "")
            skip = single_image_skip(_tool_base(name), args.get("skill") or current_skill, lang,
                                     base_gens + accepted_single, call_preset)
            if skip is None and _tool_base(name) == "generate_image" and is_single(
                    args.get("skill") or current_skill, call_preset):
                accepted_single += 1
            replay = False
            if run is not None and name in PAID_TOOLS:
                from .agent_loop import paid_key
                previous = run.paid.get(paid_key(run, name, args, tc_id)) or {}
                replay = previous.get("status") in ("done", "pending", "unknown")
            parsed.append({"name": name, "args": args, "model_args": model_args, "id": tc_id,
                           "skill_key": skill_key, "cached": cached, "reject": reject, "replay": replay,
                           **({"skip": skip} if skip else {})})

        from .shot_plan import bind_generate
        for it in parsed:
            if it["name"] != "generate_image":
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
        quote_item = next((it for it in parsed if it["name"] == QUOTE_TOOL), None)
        chunks: list[Optional[list]] = [None] * len(parsed)

        ran: list[int] = []

        viewed_canvas = loop.setdefault("viewed_canvas", set())
        # Compression can remove a preview even before the screenshot cap does.
        # Match the retained parts by identity, never by equal image bytes.
        previews = loop.setdefault("canvas_previews", [])
        if previews:
            retained = {id(part) for message in messages for part in _tool_image_parts(message) or ()
                        if part.get("type") == "image_url"}
            previews[:] = [(key, part) for key, part in previews if id(part) in retained]
            viewed_canvas.intersection_update(key for key, _ in previews)
        # A preview requested in this same batch could not have informed the model's labels.
        prior_views = set()
        choice = getattr(run_for_plan, "generated_choice", None)
        if choice and choice.get("board_panels") and any(it["name"] == "ask_user" for it in parsed):
            prior_views = await asyncio.to_thread(_board_views, previews, viewed_canvas.copy())
        completed_implicit = (
            quote_item is None and (not gate.strict or gate.implicit_images)
            and run_for_plan is not None and bool(run_for_plan.confirmed_image_rows)
            and all(row.get("remaining") == 0 for row in run_for_plan.confirmed_image_rows)
            and _confirmed_submit_failure(run_for_plan) is None
            and _has_implicit_frame_history(run_for_plan))
        active_skill = _resolve_active_skill(run_for_plan, messages, chat_id)
        source_stage = _single_source_stage(run_for_plan, active_skill)
        choice_stage = source_stage or _choice_stage(run_for_plan, active_skill, turn.project_id)
        declarations = [it["args"] for it in parsed if it["name"] == QUOTE_TOOL
                        and ("reference_mode" in it["args"] or "board_panels" in it["args"])]
        if declarations:
            args = declarations[0]
            from .generated_choice import valid_panels
            mode = args.get("reference_mode")
            steps = args.get("steps")
            panels = args.get("board_panels")
            if (sum(it["name"] == QUOTE_TOOL for it in parsed) != 1
                    or any(it["name"] in PAID_TOOLS for it in parsed)
                    or ("board_panels" in args and (mode != "choose" or not valid_panels(panels)
                                                    or not isinstance(steps, list) or len(steps) != 1))
                    or not _reference_proposal_valid(
                        mode, args.get("steps"), run_for_plan, active_skill, turn.project_id,
                        choice_stage=choice_stage, source_stage=source_stage, attachments=turn.attachments)):
                reason = ("请在项目中用当前技能单独报价第一阶段参考图，每步一张。不要更改已绑定的模式或同时发起生成。"
                          if lang == "zh" else "Quote stage 1 separately in a project with an active skill. "
                          "Use one image per step, keep the bound mode and do not submit paid calls together.")
                for it in parsed:
                    messages.extend(await self._emit_result(
                        it, f"[tool error] {reason}", emit=emit, done=[], lang=lang, is_error=True))
                return None
            choice_stage = 1
            source_stage = 1 if mode == "single" else None
        invalid_plan = (_SINGLE_PRODUCER_INVALID if source_stage else _CHOICE_PRODUCER_INVALID)[lang]

        async def run_mcp(i: int) -> None:
            ran.append(i)
            if parsed[i]["name"] == "ask_user":
                parsed[i]["board_views"] = frozenset(prior_views)
            chunks[i] = await self._emit_mcp(
                parsed[i], session=session, turn=turn, emit=emit, handle=handle,
                done=done, lang=lang, skill_cache=skill_cache, llm_model=llm_model,
                run=loop.get("run"), cache_hits=loop["cache_hits"],
                viewed_canvas=viewed_canvas, crop_baselines=loop.setdefault("crop_baselines", {}))
            prior_views.intersection_update(viewed_canvas)

        # Checklist (and any other free tool) lands before the confirm card.
        for i, it in enumerate(parsed):
            if it.get("reject"):
                chunks[i] = await self._emit_result(
                    it, it["reject"], emit=emit, done=done, lang=lang, is_error=True)
                await emit(BotEvent(t="notify", text=it["reject"].removeprefix("[tool error] ").strip()))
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
            role = _choice_role(run_for_plan, choice_stage, it["name"], it["args"], single=bool(source_stage))
            it["choice_role"] = role
            if source_stage and quote_item is None and role:
                row = _approved_image_row(run_for_plan, it["args"], it.get("model_args"), chat_id,
                                          units_of(it["name"], it["args"])) if role != "unsupported" else None
                if not gate.strict or not row or row.get("choice_role") != role:
                    chunks[i] = await self._emit_result(it, f"[tool error] {_CHOICE_EXPLICIT_QUOTE[lang]}",
                                                        emit=emit, done=[], lang=lang, is_error=True)
                    continue
            if role in ("producer", "consumer") and quote_item is None and _choice_requote_rows(
                    run_for_plan, role, [canon_key(it["name"], it["args"], plan=True)]):
                it["needs_image_confirmation"] = True
            if role == "consumer" and quote_item is None:
                if problem := _choice_source_refusal(run_for_plan, it["args"], lang):
                    chunks[i] = await self._emit_result(it, f"[tool error] {problem}", emit=emit, done=[],
                                                        lang=lang, is_error=True)
                    continue
                rows = run_for_plan.confirmed_image_rows or []
                if not any(row.get("choice_role") == "consumer" for row in rows):
                    # A selected board does not extend the producer approval to new work.
                    it["needs_image_confirmation"] = True
            if (quote_item is None and not it.get("refuse") and not next_image
                    and not it.get("needs_image_confirmation")
                    and gate.blocks(it["name"], it["args"], it.get("model_args"))):
                lk = "zh" if lang == "zh" else "en"
                chunks[i] = await self._emit_result(
                    it, _PLAN_REFUSE[lk], emit=emit, done=done, lang=lang, is_error=True)
                continue
            # #1144: a failed submit already spent this quote. Say so instead of the
            # generic single-image skip, and do not send the call.
            if (it["name"] == "generate_image" and not it.get("refuse") and quote_item is None
                    and not it.get("needs_image_confirmation")):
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
                await run_mcp(i)

        paid = [it for i, it in enumerate(parsed)
                if chunks[i] is None and it["name"] in PAID_TOOLS and not it.get("refuse")]
        decision = ""
        quote = None
        quote_error = ""
        preflight_refusal = None
        confirmation_id = ""
        narrowed = False
        retry_approved = False
        run = loop.get("run")
        for it in paid:
            it["choice_role"] = _choice_role(run, choice_stage, it["name"], it["args"], single=bool(source_stage))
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
                   and not any(it.get("needs_image_confirmation") or gate.blocks(
                       it["name"], it["args"], it.get("model_args")) for it in paid))
        from .agent_loop import hard_quantity_refusal
        quota_error = hard_quantity_refusal(run) if quote_item is not None or paid else None
        if quota_error:
            # An exhausted run cannot accept a new priced generation. The paid
            # admission check still reserves the exact units for each call.
            quote_error, decision = quota_error, "error"
        elif covered:
            decision = "start"
        elif quote_item is not None or len(paid) >= 2 or (
                single and (not gate.strict or paid[0].get("needs_image_confirmation"))):
            from .plan_quote import QuotePreparationRefused
            from ..api.mcp_tools.canvas import needs_quote_preflight
            if quote_item is not None:
                steps = self._prepared_plan_steps(quote_item["args"].get("steps"), turn, loop.get("run"))
            else:
                steps = []
                for it in paid:
                    st = self._implicit_step(it, lang)
                    st["_raw_key"] = canon_key(it["name"], it.get("model_args") or it["args"], plan=True)
                    steps.append(st)
            choice_role, source_error = await self._check_choice_quote(
                run, turn, handle, lang, choice_stage, steps, single=bool(source_stage))
            if declarations and (choice_role != "producer" or len(steps) != len(declarations[0]["steps"])):
                source_error = invalid_plan
            if choice_role and not source_error:
                for it in paid:
                    if it["choice_role"] != choice_role:
                        source_error = invalid_plan
                    elif choice_role == "consumer":
                        source_error = _choice_source_refusal(run, it["args"], lang)
                    elif source_stage and choice_role == "producer" and not _single_source_producer(it["args"]):
                        source_error = _SINGLE_PRODUCER_INVALID[lang]
                    if source_error:
                        break
            if source_error:
                # A mistaken proposal is recoverable without showing a price or consuming approval.
                for i, it in enumerate(parsed):
                    if chunks[i] is None and (it["name"] == QUOTE_TOOL or it["name"] in PAID_TOOLS):
                        chunks[i] = await self._emit_result(it, f"[tool error] {source_error}", emit=emit,
                                                            done=[], lang=lang, is_error=True)
                for chunk in chunks:
                    if chunk:
                        messages.extend(chunk)
                return None
            try:
                retry_image_quote = bool(failed_quote and any(
                    isinstance(step, dict) and step.get("tool") == "generate_image" for step in steps))
                requires_start = bool(choice_role) or retry_image_quote or any(it.get("needs_image_confirmation") for it in paid)
                confirmation_required = (invalid_plan if choice_role else
                                         _fail_sentence(failed_quote["last"], lang) if retry_image_quote else
                                         _QUOTE_COUNT_USED["zh" if lang == "zh" else "en"])
                quote_options = {"active_skill": active_skill}
                if needs_quote_preflight(steps, active_skill):
                    quote_options["chat_id"] = chat_id
                if requires_start:
                    quote_options["force_confirm"] = True
                attached = getattr(run, "input_image_source", None) or {}
                if choice_role == "consumer" and attached.get("ref_id", "").startswith("loose:"):
                    quote_options["input_source"] = (attached["ref_id"], attached["src"])
                quote = await self._quote_steps(steps, lang, **quote_options)
            except QuotePreparationRefused as exc:
                preflight_refusal = exc.result
            except Exception as e:
                _log.exception("[ComfyArt/local-llm] plan quote failed")
                quote_error = f"[error] {type(e).__name__}: {e}"
                decision = "error"
            else:
                if requires_start and (quote is None or not quote.ask or (choice_role and any(
                        line.unpriced or not line.routed_model or line.units < 1 for line in quote.lines))):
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
                                if choice_role == "consumer" and not await self._verify_chosen_image(run, turn, handle):
                                    quote_error, decision = _CHOICE_SOURCE_CHANGED[lang], "error"
                                    break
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
                            except QuotePreparationRefused as exc:
                                preflight_refusal = exc.result
                                break
                            except Exception as e:
                                _log.exception("[ComfyArt/local-llm] plan requote failed")
                                quote_error = f"[error] {type(e).__name__}: {e}"
                                decision = "error"
                                break
                            if requires_start and (fresh is None or not fresh.ask or (choice_role and any(
                                    line.unpriced or not line.routed_model or line.units < 1 for line in fresh.lines))):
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
                            retry_rows = (_choice_requote_rows(run, choice_role, [line.key for line in quote.lines])
                                          if choice_role and approved_images else None)
                            if retry_rows and confirmation_id == confirmed_quote_budget(run)[0]:
                                quote_error, decision = confirmation_required, "error"
                                break
                            if choice_role == "producer" and approved_images and not retry_rows:
                                from .generated_choice import configure

                                candidates = [{"row_id": str(i + 1), "label": getattr(line, "step_label", "") or line.text}
                                              for i, line in enumerate(quote.lines)]
                                user_refs = [a.get("id") for a in turn.attachments if isinstance(a, dict)]
                                if not configure(run, confirmation_id, candidates, user_refs=user_refs,
                                                 producer_stage=choice_stage, single=bool(source_stage),
                                                 board_panels=declarations[0].get("board_panels") if declarations else None):
                                    quote_error, decision = invalid_plan, "error"
                                    break
                            if choice_role and not approved_images:
                                quote_error, decision = confirmation_required, "error"
                                break
                            if run is not None and approved_images:
                                run.confirmed_image_quote = (confirmation_id, image_units)
                                new_rows = [
                                    {"key": line.key, "raw_key": line.raw_key, "remaining": line.units,
                                     "implicit": quote_item is None,
                                     **({"choice_role": choice_role,
                                         "choice_row_id": retry_rows[i]["choice_row_id"] if retry_rows else str(i + 1),
                                         "routed_model": line.routed_model, "unit_price": line.amount / line.units}
                                        if choice_role else {})}
                                    for i, line in enumerate(quote.lines) if line.units > 0 and line.key[0] == "generate_image"
                                ]
                                if retry_rows:
                                    run.confirmed_image_rows = _replace_choice_requote_rows(
                                        run.confirmed_image_rows, retry_rows, new_rows)
                                elif choice_role == "consumer":
                                    # A new Start replaces unused consumer authority. Preserve the
                                    # producer provenance and previously settled or unresolved rows.
                                    previous_rows = [row for row in run.confirmed_image_rows or []
                                                     if row.get("choice_role") == "producer"
                                                     or (row.get("choice_role") == "consumer" and not row.get("remaining"))]
                                    run.confirmed_image_rows = [*previous_rows, *new_rows]
                                else:
                                    run.confirmed_image_rows = new_rows
                            retry_approved = retry_image_quote and approved_images
                            if retry_approved and failed_quote.get("single_image"):
                                run.single_image_gens = 0
                            if not single or narrowed or choice_role or (gate.strict and requires_start):
                                # #418: a single OK normally covers only this call. If a new single
                                # image follows a completed batch, replace that batch's scope too.
                                implicit_images = quote_item is None and all(
                                    line.key[0] == "generate_image" for line in quote.lines)
                                gate.allow(quote, True, _raw_keys(rest if narrowed else steps),
                                           implicit_images=implicit_images)
                                if run is not None and confirmation_id:
                                    run.confirmed_plan_scope = gate.snapshot()
                            if choice_role:
                                run.checkpoint(messages)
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
            if quota_error and (name == QUOTE_TOOL or name in PAID_TOOLS):
                # The refusal is visible, but it does not complete a step.
                chunks[i] = await self._emit_result(
                    it, quota_error, emit=emit, done=[], lang=lang, is_error=True)
                continue
            if preflight_refusal is not None and (name == QUOTE_TOOL or name in PAID_TOOLS):
                chunks[i] = await self._emit_result(
                    it, json.dumps(preflight_refusal, ensure_ascii=False), emit=emit, done=done, lang=lang,
                    is_error=preflight_refusal["status"] != "needs_input")
                continue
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
                it["args"] = _bind_selected_panel(run_for_plan, bound)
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
        for item, ch in zip(parsed, chunks):
            if ch:
                messages.extend(ch)
                for message in ch:
                    parts = _tool_image_parts(message)
                    if parts:
                        key = _view_canvas_key(item["name"], item["args"])
                        previews.extend((key, part) for part in parts if part.get("type") == "image_url")
        keep = loop.get("keep_screenshots", KEEP_SCREENSHOTS)
        if len(previews) > keep:
            del previews[:len(previews) - keep]
            viewed_canvas.intersection_update(key for key, _ in previews)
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
            if (handle.stop_requested or not ch or it["cached"] or it["replay"]
                    or it.get("choice_role") or it["args"].get("fallback_for")):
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
        from ..api.paid_guard import fallback_allowed, gen_units
        from .agent_loop import hard_quantity_refusal
        quota_blocked = tool in PAID_TOOLS and hard_quantity_refusal(run, gen_units(tool, call_args))
        if quota_blocked or not fallback_allowed(chat_id, tool, call_args):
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
            policy = self._run_policy()
            from .agent_loop import current_preset_from_messages
            from .skill_output import generated_choice_stage, single_image_source_stage

            initial_messages = [{"role": "user", "content": turn.user_text}]
            initial_skill = _resolve_active_skill(None, initial_messages, turn.chat_id)
            initial_preset = current_preset_from_messages(initial_messages)
            choice_required = (project not in ("", "local")
                               and generated_choice_stage(initial_skill, initial_preset) is not None)
            budgeted = (policy.enabled or bool(turn.resume_run_id) or choice_required
                        or single_image_source_stage(initial_skill, initial_preset) is not None)
            store = self._run_store() if budgeted else None
            if turn.resume_run_id and store is None:
                return TurnResult(error=("无法读取原任务记录，续跑未开始。" if lang == "zh"
                                         else "Couldn't load the original run. Nothing was resumed."))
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
                if tools:  # #235 synthetic tool: not an MCP tool, so external agents never see it
                    tools = [*tools, _QUOTE_PLAN_TOOL]
                system = (system_prompt_for_turn(turn.goal_text, turn.lang) if tools else "")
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
                if budgeted:  # A saved run must retain its durable budgets and paid approvals.
                    from . import agent_loop
                    return await agent_loop.run(
                        self, session=session, turn=turn, emit=emit, handle=handle, base=base,
                        model=model, tools=tools, messages=messages, window=window, lang=lang,
                        policy=policy, store=store, clock=self._run_clock)
                # #400: legacy path is still reachable (settings agent-budget-loop / env
                # COMFYART_AGENT_BUDGET_LOOP=0). Attach a RunContext so paid tools and paid
                # fallbacks hit the same paid_gate as agent-loop (decline / unattended = 0 charge).
                skill_cache: dict[str, str] = {}
                gens: dict[str, dict] = {}
                run_ctx = self._paid_run_context(turn, window=window, lang=lang, policy=policy)
                # #979: same run-scoped skill/template the budget loop resolves from the first turn.
                from .agent_loop import current_skill_from_chat, current_skill_from_messages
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
