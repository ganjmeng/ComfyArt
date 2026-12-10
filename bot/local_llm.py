import asyncio
import json
import logging
import os
import re
import time
import uuid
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
from .plan_quote import CANCEL_TEXT, MAX_REQUOTES, QUOTE_TOOL, canon_key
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
    """Deduplicate full views by target and cropped reviews by target, region, and size."""
    if _tool_base(name) != "view_canvas":
        return ""
    ids = args.get("ids") if isinstance(args, dict) else None
    if isinstance(args, dict) and "crop" in args:
        return "crop:" + json.dumps(
            [ids, args["crop"], args.get("max_px", 1024)], sort_keys=True, separators=(",", ":"),
        )
    if isinstance(ids, list):
        norm = sorted({str(i).strip() for i in ids if str(i).strip()})
        if norm:
            return "ids:" + ",".join(norm)
    return "page"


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


def cap_tool_result(text: str, name: str, args: dict, lang: str) -> str:
    """#960: keep the head, but say the tail is missing and how to fetch it.

    A head-only cut used to end with a bare `…[truncated N chars]`, so the model could
    mistake it for the full text (e.g. a skill's card spec in the dropped tail).
    """
    if len(text) <= TOOL_RESULT_CAP:
        return text
    dropped = len(text) - TOOL_RESULT_CAP
    zh = lang == "zh"
    base = _tool_base(name)
    if base == "place_html":
        result = _json_obj(text) or {}
        receipt = result.get("reviewed_html")
        if result.get("reviewed_html_status") == "verified" and result.get("id") and isinstance(receipt, dict):
            slots = receipt.get("slots")
            if isinstance(slots, dict):
                # The page stores the full per-slot receipt. Keep a valid outcome for the run.
                return json.dumps({"id": result["id"], "reviewed_html_status": "verified",
                                   "reviewed_html": {"slot_count": len(slots)}})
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
    from ..api.paid_guard import REF_BLOCK_NOTICE, REF_BLOCK_PREFIX

    ref_notice = REF_BLOCK_NOTICE[lk] if why.startswith(REF_BLOCK_PREFIX) else ""
    if lk == "zh":
        instruction = (f"如需向用户说明，请只使用这段提示：{ref_notice} 不要转述工具详情，"
                       if ref_notice else "请把这个原因原文告诉用户，")
        agent = (f"[tool error] 生成图像没有提交，未扣费。原因：{why}。"
                 f"{instruction}不要用相同参数再次调用 generate_image。")
        user = ref_notice or f"生成图像没有提交，未扣费。原因：{why}"
    else:
        instruction = (f"If you tell the user, use only this notice: {ref_notice} Do not reveal the tool details."
                       if ref_notice else "Tell the user this reason and")
        retry = "Do not" if ref_notice else "do not"
        agent = (f"[tool error] generate_image did not submit and nothing was charged. Reason: {why}. "
                 f"{instruction} {retry} call generate_image again with the same arguments.")
        user = ref_notice or f"The image was not submitted and nothing was charged. Reason: {why}"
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
    "When the user asks to see the price before starting, call quote_plan with "
    "require_confirmation=true even for one paid step and wait for Start. "
    "Other single paid generations follow the user's configured confirmation limit. "
    "Use the confirmation card to display costs."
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


def _placement_canvas(args: dict) -> tuple | None:
    from .skill_output import output_of, resolve

    skill = resolve(args.get("skill"))
    row = output_of(skill) or {}
    stage = str(args.get("stage") or "")
    if stage not in (row.get("agent_ratio_stages") or {}) or not row.get("placement_card_labels"):
        return None
    return (skill, stage, args.get("ratio"), args.get("width"), args.get("height"))


def _quoted_placement_canvas_matches(args: dict, quote_key: tuple) -> bool:
    """Only opted-in placement stages require canvas agreement on a raw-key fallback."""
    canvas = _placement_canvas(args)
    if canvas is None:
        return True
    if len(quote_key) != 3 or quote_key[0] != "generate_image":
        return False
    try:
        prepared = json.loads(quote_key[2])
    except (TypeError, ValueError):
        return False
    return isinstance(prepared, dict) and _placement_canvas(prepared) == canvas


def _approved_image_row(run, args: dict, model_args: dict | None, chat_id: str, units: int) -> dict | None:
    if not run.confirmed_image_rows:
        return None
    key, raw_key = _quote_call_keys("generate_image", args, model_args, chat_id)
    for row in run.confirmed_image_rows:
        approved_key = tuple(row.get("key") or ())
        if (approved_key == key
                or (raw_key is not None and tuple(row.get("raw_key") or ()) == raw_key
                    and _quoted_placement_canvas_matches(args, approved_key))):
            remaining = row.get("remaining")
            if type(remaining) is int and remaining >= units:
                return row
    return None


def _placement_primary_scope(name: str, args: dict) -> bool:
    from ..api.paid_handoff import primary_supported

    return name == "generate_image" and _placement_canvas(args) is not None and primary_supported(args)


def _native_content_edit(args: dict) -> bool:
    from ..api.paid_handoff import native_image_frame

    return (native_image_frame(args) is not None and len(args.get("refs") or []) == 1
            and args.get("ref_modes") == ["content"])


def _quoted_native_content_key(quote, explicit: bool, *, require_confirmation: bool) -> tuple | None:
    from ..api.paid_handoff import HandoffRefused, primary_frame

    if not explicit or len(quote.lines) != 1:
        return None
    line = quote.lines[0]
    if line.key[0] != "generate_image" or line.units != 1:
        return None
    args = json.loads(line.key[2])
    if _native_content_edit(args):
        return line.key
    # Placement stages already have their own approved-frame handoff.
    if not require_confirmation or _placement_primary_scope(line.key[0], args):
        return None
    refs = args.get("refs")
    if not isinstance(refs, list) or not refs or args.get("ref_modes") != ["content"] * len(refs):
        return None
    try:
        primary_frame(args)
    except HandoffRefused:
        return None
    return line.key


async def _quote_reference_proofs(quote, chat_id: str, native_content_key=None) -> dict:
    from ..api import paid_handoff

    proofs = {}
    for line in quote.lines:
        if line.key[0] != "generate_image" or not line.units:
            continue
        args = json.loads(line.key[2])
        if not args.get("refs") or (line.key != native_content_key and not _placement_primary_scope(line.key[0], args)):
            continue
        try:
            paths = paid_handoff.reference_paths(chat_id, args)
        except paid_handoff.UndeliveredReference:
            continue
        seals = await asyncio.to_thread(paid_handoff.seal_references, paths)
        proofs[line.key] = paid_handoff.reference_proof(seals)
    return proofs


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
        if kind == "approvedQuoteChanged" and data.get("submitted") is False:
            return "not_charged"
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


def _book_submit_failure(text: str, charge: str, args: dict | None, *, attempt_id: str | None = None) -> None:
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
    if attempt_id is None:
        for row in reversed(gen_ledger.failures()[-8:]):
            if row.get("attempt_id"):
                continue
            prior = str(row.get("reason") or "")
            if prior and (prior == reason or prior in (text or "")):
                if possibly and not row.get("possibly_billed"):
                    gen_ledger.mark_possibly_billed(prior)
                return
    model = str((args or {}).get("model") or "generate_image")
    gen_ledger.record_failure(
        None, "wavespeed", model, reason, kind=kind, cost_usd=None,
        feature=str((args or {}).get("skill") or ""), possibly_billed=possibly, attempt_id=attempt_id)


def note_submit_outcome(run, args: dict, text: str, *, model_args: dict | None = None,
                        chat_id: str = "", attempt_id: str | None = None,
                        priced_before_submit: bool = False) -> str | None:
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
    if not priced_before_submit or charge == "possibly_billed":
        _book_submit_failure(text, charge, args, attempt_id=attempt_id if charge == "possibly_billed" else None)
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
            "Estimate the total of paid steps and, when it reaches "
            "the user's confirm limit, ask before any paid tool runs. Does not "
            "generate or charge. steps: one object per paid step with text (step "
            "name), tool, model (the selected model only; do not pass a fallback "
            "model), and arguments (the exact arguments you will pass to that "
            "tool). Call it after update_plan and before any paid tool when the "
            "task needs two or more paid generations. When the user asks to see "
            "the price before starting, set require_confirmation=true even for one paid step. "
            "If the result says start, call each paid tool "
            "with the same arguments. A staged task may quote one segment at a time "
            "(only the paid steps run before the next user choice). If the user "
            "declines, stop and do not retry."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "require_confirmation": {
                    "type": "boolean",
                    "description": "Show the user the quote and wait for Start even below the configured confirmation limit.",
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
    if isinstance(content, str):
        return count_tokens(content)
    if isinstance(content, list):
        return sum(count_tokens(str(part.get("text") or ""))
                   for part in content
                   if isinstance(part, dict) and part.get("type") == "text")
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
    return sum(count_tokens(str(m.get("content") or "")) for m in messages)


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


def _quote_call_keys(name: str, args: dict, model_args: dict | None, chat_id: str):
    # #963: only the placed packaging anchor matches the semantic slot shown on the quote.
    anchor = ""
    if chat_id and name == "generate_image":
        from ..api import product_packaging
        anchor = product_packaging.anchor_for(chat_id)
    if name == "generate_video" and args.get("_reference_video"):
        model_args = None  # only the prepared route, including its source and tier, is authorized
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
        if key in self.keys:
            return False
        if raw_key not in self.raw_keys:
            return True
        if name == "generate_image" and _placement_canvas(args) is not None:
            return not any(_quoted_placement_canvas_matches(args, approved) for approved in self.keys)
        return False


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
            functions.append({
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": str(tool.get("description") or "").strip(),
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
        if name == "generate_video" and args.get("_reference_video"):
            from ..api import reference_video
            plan = args[reference_video.CONTRACT]
            video_price = await self._price_one(plan["model"],
                                               {**reference_video.priced_fields(plan), reference_video.CONTRACT: plan})
            return video_price[0] if isinstance(video_price, tuple) else video_price
        if args.get("fallback_for"):
            step = self._implicit_step({"name": name, "args": args}, "en")
            quote = await self._quote_steps([step], "en", force_confirm=True)
            if quote is None or not quote.units or quote.price_state != "quote":
                raise ValueError("The routed fallback has no exact price")
            return quote.total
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

    @staticmethod
    def _turn_placement_answer(chat_id: str, handle: TurnHandle, skill: str) -> tuple[dict | None, str | None]:
        from ..api.bot_asks import QUESTION_KIND
        from ..api.bot_turns import ACTIVE_TURNS
        from .skill_output import latest_placement_answer

        state = ACTIVE_TURNS.get(chat_id)
        if state is None or getattr(state, "handle", None) is not handle:
            return None, None
        return latest_placement_answer(skill, (
            block for block in reversed(state.blocks)
            if block.get("type") == "ask" and block.get("kind") == QUESTION_KIND
        ))

    @staticmethod
    def _turn_placement_ratio(chat_id: str, handle: TurnHandle, skill: str) -> str | None:
        return LocalLlmProvider._turn_placement_answer(chat_id, handle, skill)[1]

    def _prepared_plan_steps(self, raw_steps, turn, run, *, active_skill="", video_catalog=None,
                             placement_ratio_for, placement_active_skill: str) -> list:
        """quote_plan steps as they will be submitted: an image step gets the same skill sizing and
        model pin as its tool call, so the card prices what runs. Each keeps the key of the model's
        own arguments (`_raw_key`) for the plan gate."""
        if not isinstance(raw_steps, list):
            return []
        from ..api import reference_video
        out = []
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
                    from .skill_output import apply_generate, required_placement_skill
                    from .ref_orientation import ref_image_bytes
                    _ut = getattr(turn, "user_text", "") or ""
                    prepared = apply_generate(
                        dict(raw_args), getattr(run, "current_skill", "")
                        or required_placement_skill(raw_args, placement_active_skill),
                        user_text=_ut,
                        ref_image=ref_image_bytes(raw_args.get("refs"), _ut, getattr(turn, "attachments", None)),
                        current_preset=getattr(run, "current_preset", "") if run is not None else "",
                        confirmed_images=confirmed_quote_budget(run)[1],
                        placement_ratio=placement_ratio_for(raw_args))
                except Exception:
                    _log.warning("[ComfyArt/local-llm] quote step prep failed; pricing as written", exc_info=True)
                    prepared = dict(raw_args)
                new["arguments"] = prepared
                if prepared.get("model"):
                    new["model"] = prepared["model"]
            if _tool_base(tool) == "generate_video":
                prepared = {k: v for k, v in raw_args.items() if k not in (reference_video.CONTRACT, reference_video.REFUSAL)}
                if reference_video.missing_source(prepared, active_skill):
                    prepared[reference_video.REFUSAL] = "missing_source"
                    new.pop("_raw_key", None)
                elif reference_video.requested(prepared):
                    try:
                        prepared = reference_video.prepare(prepared, video_catalog, getattr(turn, "chat_id", ""))
                    except reference_video.ReferenceVideoRefused:
                        # quote_route emits the user-visible zero-unit refusal.
                        prepared[reference_video.REFUSAL] = True
                    else:
                        new["model"] = prepared["model"]
                        new.pop("_raw_key", None)
                new["arguments"] = prepared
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

    async def _approve_primary_reprice(self, item, offer, *, turn, handle, run, lang) -> str:
        """Accept only a fresh native confirmation for the supplier's exact higher quote."""
        from ..api import paid_handoff
        from ..api.bot_turns import ACTIVE_TURNS
        from .agent_loop import lease_heartbeat
        from .plan_quote import build_quote
        from .run_budget import Stop, StopReason, ui_credits

        placement = _placement_canvas(item.get("quote_args", item["args"]))
        placement_scope = item.get("placement_scope")
        if placement_scope is None and placement is not None:
            placement_skill = placement[0]
            agreed_placement = self._turn_placement_ratio(turn.chat_id, handle, placement_skill)

            def placement_scope():
                return self._turn_placement_ratio(turn.chat_id, handle, placement_skill) == agreed_placement

        def require_current():
            state = ACTIVE_TURNS.get(turn.chat_id)
            if state is None or state.handle is not handle or handle.stop_requested or not run.has_live_lease():
                raise paid_handoff.HandoffRefused(primary=True)
            if placement_scope is not None and not placement_scope():
                raise paid_handoff.HandoffRefused(primary=True)
            if paid_handoff.reference_paths(turn.chat_id, item["args"]) != tuple(ref.path for ref in offer.references):
                raise paid_handoff.HandoffRefused(primary=True)
            offer.require_route()

        async def exact_price(_model, _inputs):
            return offer.amount, "quote", ""

        try:
            require_current()
            paths = tuple(ref.path for ref in offer.references)
            if await asyncio.to_thread(paid_handoff.seal_references, paths) != offer.references:
                return ""
            step = self._implicit_step(item, lang)
            step["text"] = ("最新报价 · " if lang == "zh" else "Updated quote · ") + step["text"]
            quote = await build_quote([step], lang, threshold=self._threshold(), pricer=exact_price,
                                      models_for=self._models_for, force_confirm=True,
                                      router=lambda *_: (offer.model, {}))
            if (not quote or not quote.ask or quote.price_state != "quote" or quote.image_units != 1
                    or quote.total_credits != ui_credits(offer.amount)):
                return ""
            spec = quote.ask_spec()
            import time

            deadline = time.time() + paid_handoff.WINDOW_S
            spec["expires_at"] = min(spec.get("expires_at", deadline), deadline)
            require_current()
            async with lease_heartbeat(run):
                choice = await self._confirm_plan(spec, turn, handle, run=run)
            confirmation = spec.get("confirmation_id")
            if choice != "start":
                reason = StopReason.USER_STOP if choice == "cancel" else StopReason.AWAITING_CONFIRM
                sub = "quote_declined" if choice == "cancel" else "not_approved"
                run.pending_stop = Stop(reason, sub, step=run.budget.used.steps)
                return ""
            require_current()
            if time.time() >= spec["expires_at"] or not confirmation or confirmation == confirmed_quote_budget(run)[0]:
                return ""
            return confirmation
        except paid_handoff.HandoffRefused:
            return ""

    async def _emit_mcp(self, item: dict, *, session, turn, emit, handle,
                        done: list, lang: str, skill_cache: dict, llm_model: str,
                        run=None, cache_hits: int = 0,
                        viewed_canvas: Optional[set] = None, reprice=None) -> list[dict]:
        """Run one real MCP tool and return the chat messages for it. Emits the tool row."""
        name, args, tc_id = item["name"], item["args"], item["id"]
        skill_key = item["skill_key"]
        cached = item["cached"] = item["cached"] and skill_key in skill_cache
        view_key = _view_canvas_key(name, args)
        view_unchanged = bool(view_key) and viewed_canvas is not None and view_key in viewed_canvas
        price = 0.0
        from ..api import paid_handoff

        frame_args = item.get("quote_args", args)
        can_submit_image = run is not None and not item.get("replay") and name == "generate_image"
        placement = can_submit_image and _placement_canvas(frame_args) is not None
        offer, approved_line = reprice if reprice is not None else (None, None)
        line = approved_line if offer is not None else (
            (_approved_image_row(run, frame_args, item.get("model_args"), turn.chat_id, 1) or {}) if can_submit_image else {}
        )
        proof = line.get("reference_proof")
        native_content = line.get("native_content") is True
        unsealed_native_content = (line and line.get("implicit") is not True and not native_content
                                   and _native_content_edit(frame_args))
        protected_primary = native_content or (placement and (proof is not None or (
            _placement_primary_scope(name, frame_args) and not frame_args.get("refs"))))
        if unsealed_native_content or (native_content and not proof):
            return await self._emit_result(item, _PLAN_REFUSE["zh" if lang == "zh" else "en"],
                                           emit=emit, done=done, lang=lang, is_error=True)
        placement_scope = item.get("placement_scope") if protected_primary else None
        if protected_primary:
            item["primary_submitted"] = False
            model, cap = line.get("provider_model"), line.get("price_cap_usd")
            if offer is not None:
                cap = offer.amount
            try:
                approved_args = json.loads(line["key"][2])
                frame = paid_handoff.primary_frame(approved_args)
                modes = tuple(approved_args.get("ref_modes") or ())
                if (not isinstance(model, str) or not model or type(cap) not in (int, float)
                        or not 0 <= cap < float("inf") or frame != paid_handoff.primary_frame(args)
                        or modes != tuple(args.get("ref_modes") or ())):
                    raise paid_handoff.HandoffRefused(primary=True)
                references = ()
                if proof is not None:
                    paths = paid_handoff.reference_paths(turn.chat_id, args)
                    references = await asyncio.to_thread(paid_handoff.seal_references, paths)
                    if not references or paid_handoff.reference_proof(references) != proof:
                        raise paid_handoff.HandoffRefused(primary=True)
            except (KeyError, IndexError, TypeError, ValueError):
                return await self._emit_result(item, _PLAN_REFUSE["zh" if lang == "zh" else "en"],
                                               emit=emit, done=done, lang=lang, is_error=True)
        if run is not None and name in PAID_TOOLS:
            from . import agent_loop

            async def ask(n, a, p, left):
                return await self._confirm_over_quote(turn, handle, lang, n, p, left)

            def reserve():
                return reserve_image_attempt(
                    run, args, item.get("quote_args", args), item.get("model_args"), turn.chat_id, lang)

            admission = (reserve if name == "generate_image" else item.get("on_reference_video_admitted"))
            action, text, price = await agent_loop.paid_gate(
                run, name, args, ask, call_id=tc_id or "",
                on_admitted=admission if offer is None else None,
                should_stop=lambda: handle.stop_requested,
                protected_handoff=protected_primary,
                approved_price=offer.amount if offer is not None else None)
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
                    t="tool_result", name=name, text=notice or shown, id=tc_id,
                    is_error=bool(notice) or shown.startswith(("[error]", "[tool error]")),
                    detail="" if notice else ("cancelled" if action == "skip" else "")))
                if notice:
                    await emit(BotEvent(t="notify", text=notice))
                return [{"role": "tool", "tool_call_id": tc_id or name, "content": shown}]
        await emit(BotEvent(t="tool_use", name=name, input=args, id=tc_id))
        tool_failed = False
        images: list[str] = []
        handoff = None
        increased_quote = None
        question_turn = None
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
                    # #1051: do not re-attach full canvas images for unchanged shape ids (even if max_px changed).
                    _log.info("[ComfyArt/agent] view_canvas unchanged, skipping image attach: %s", view_key)
                    result_text = _VIEW_CANVAS_UNCHANGED_NOTE["zh" if lang == "zh" else "en"]
                elif name == "wait_generation":
                    result_text = await self._wait_stage_done(
                        session, turn.mcp_endpoint, args, llm_model, handle)
                    result_text = _append_wait_refs_hint(result_text, lang)
                else:
                    if run is not None and (protected_primary or (name == "generate_video" and args.get("_reference_video"))):
                        from ..api.bot_turns import ACTIVE_TURNS

                        state = ACTIVE_TURNS.get(turn.chat_id)
                        if state is not None and state.handle is handle:
                            state.run_lease_check = run.has_live_lease
                    tool_args = args
                    if name == "ask_user":
                        from ..api import bot_asks
                        from ..api.bot_turns import ACTIVE_TURNS
                        from ..api.mcp import INTERNAL_HEADER, INTERNAL_TOKEN

                        tool_args = dict(args)
                        tool_args.pop(bot_asks.RUN_ASK_ID_KEY, None)
                        state = ACTIVE_TURNS.get(turn.chat_id)
                        if (run is not None and run.store is not None and tc_id
                                and getattr(state, "handle", None) is handle
                                and self._mcp_headers().get(INTERNAL_HEADER) == INTERNAL_TOKEN):
                            ask_id = uuid.uuid4().hex
                            run.pending_question = {"ask_id": ask_id, "message_id": state.message_id,
                                                    "tool_call_id": tc_id}
                            run.checkpoint()
                            question_turn = state
                            state.run_ask_id = ask_id
                            tool_args[bot_asks.RUN_ASK_ID_KEY] = ask_id
                    if protected_primary:
                        handoff = paid_handoff.issue(turn.chat_id, handle, "", model, cap, references,
                                                      frame=frame, ref_modes=modes, reprice=offer,
                                                      scope_current=placement_scope)
                        tool_args = {**args, paid_handoff.KEY: handoff}
                    result_text, images = await self._mcp_call_tool(
                        session, turn.mcp_endpoint, name, tool_args)
                    if question_turn is not None:
                        run.pending_question = None
        except paid_handoff.HandoffRefused as exc:
            result_text = json.dumps({"status": "failed", "submitted": False, "kind": exc.kind,
                                      "fallback_blocked": True, "error": str(exc)}, ensure_ascii=False)
            tool_failed = True
        except _NET_ERRORS as e:
            result_text = f"[error] {type(e).__name__}: {e}"
            if handoff is not None:
                result_text = json.dumps({"status": "unknown", "kind": "timeout", "possibly_billed": True,
                                          "fallback_blocked": True, "error": result_text})
            tool_failed = True
        finally:
            if question_turn is not None:
                question_turn.run_ask_id = ""
            if handoff is not None:
                receipt = paid_handoff.receipt(handoff)
                increased_quote = paid_handoff.reprice_offer(handoff)
                paid_handoff.finish(handoff)
                if receipt is not None:
                    price = receipt
        attempt_id = paid_handoff.diagnostic_attempt_id(handoff) if handoff is not None else None
        submit_charge = (note_submit_outcome(run, item.get("quote_args", args), result_text,
                                             model_args=item.get("model_args"), chat_id=turn.chat_id, attempt_id=attempt_id,
                                             priced_before_submit=increased_quote is not None)
                         if name == "generate_image" else None)
        native_result = _payload_of(result_text) or {}
        placement_refused = (placement_scope is not None and submit_charge == "not_charged"
                             and native_result.get("kind") == "approvedQuoteChanged" and not placement_scope())
        if protected_primary:
            item["primary_submitted"] = submit_charge is None and not tool_failed and _generation_submitted(native_result)
        if offer is not None and item["primary_submitted"]:
            key, _ = confirmed_quote_budget(run)
            book = _charge_book(run, key or _UNQUOTED_ATTEMPTS)
            if book["last"] == "not_charged" and not book["frames"]:
                book["last"] = ""
        if name == "generate_video" and args.get("_reference_video"):
            submit_charge = _submit_charge(result_text)
            tool_failed = tool_failed or submit_charge is not None or native_result.get("submitted") is False
            repriced = native_result.get("provider_quote_usd")
            cap = args["_reference_video"].get("price_cap_usd")
            if not tool_failed and cap is not None and type(repriced) in (int, float) and 0 <= repriced <= cap:
                price = float(repriced)
        # #706: quote-only / model refusal / empty generate_image — say why, do not look like a submit.
        user_notice = ""
        explained = explain_unsubmitted(name, result_text, lang)
        if explained:
            result_text, user_notice = explained
            tool_failed = True
        capped_text = cap_tool_result(result_text, name, args, lang)
        model_failed = bool(model_call_failed(name, args, capped_text))
        rejected = capped_text.lstrip().startswith(("[tool error]", "[error]"))
        is_error = tool_failed or model_failed or rejected
        if not (tool_failed or rejected):
            if skill_key:
                skill_cache.setdefault(skill_key, result_text)
            if viewed_canvas is not None:
                if view_key:
                    viewed_canvas.add(view_key)
                elif _tool_base(name) not in _NON_CANVAS_WRITE_TOOLS:
                    viewed_canvas.clear()
        if not (cached or is_error or increased_quote is not None or placement_refused):
            done.append(_step_label(name, args, lang))
        result_text = capped_text
        if run is not None and name in PAID_TOOLS:
            from . import agent_loop
            agent_loop.paid_done(run, name, args, result_text, price, is_error, call_id=tc_id or "",
                                 billing_unknown=submit_charge == "possibly_billed")
        # #421: model/payload failures (not only transport) must be is_error so the UI
        # shows a failed step instead of the success/done generation row.
        await emit(BotEvent(
            t="tool_result", name=name, text=user_notice or result_text, id=tc_id,
            is_error=is_error,
            detail="cancelled" if _CANCEL_RE.search(result_text) else ""))
        if user_notice:
            await emit(BotEvent(t="notify", text=user_notice))
        if (increased_quote is not None and submit_charge == "not_charged"
                and native_result.get("kind") == "approvedQuoteChanged"
                and native_result.get("submitted") is False and native_result.get("fallback_blocked") is True
                and run.pending_stop is None):
            confirmation = await self._approve_primary_reprice(
                item, increased_quote, turn=turn, handle=handle, run=run, lang=lang)
            if confirmation:
                retry_item = {**item, "id": "reprice-" + confirmation}
                retried = await self._emit_mcp(
                    retry_item, session=session, turn=turn, emit=emit, handle=handle, done=done,
                    lang=lang, skill_cache=skill_cache, llm_model=llm_model, run=run,
                    cache_hits=cache_hits, viewed_canvas=viewed_canvas, reprice=(increased_quote, line))
                # The native attempts need distinct rails, while the planner owns one tool_call_id.
                retried[0]["tool_call_id"] = tc_id or name
                item["primary_submitted"] = retry_item["primary_submitted"]
                if not item["primary_submitted"] and run.pending_stop is None:
                    from .run_budget import Stop, StopReason

                    run.pending_stop = Stop(StopReason.STUCK, "non_retryable", step=run.budget.used.steps)
                return retried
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
        from ..api import reference_video
        parsed = []
        video_catalog = None
        tripped = False
        accepted_single = 0  # #707: a second generate in the same step is still the extra call
        run_for_plan = loop.get("run")
        chat_id = getattr(turn, "chat_id", "") or ""
        from .skill_output import explicit_placement_ratio, output_of, required_placement_skill

        tool_names = {_tool_base(str((call.get("function") or {}).get("name") or "")) for call in tool_calls}
        paid_tools = PAID_TOOLS | {QUOTE_TOOL}
        current_skill = getattr(run_for_plan, "current_skill", "")
        from ..api.bot_asks import has_pending_question
        from ..api.bot_turns import ACTIVE_TURNS

        state = ACTIVE_TURNS.get(chat_id)
        defer_paid = getattr(state, "handle", None) is handle and has_pending_question(state.blocks)
        if not defer_paid and "ask_user" in tool_names and tool_names & paid_tools:
            row = output_of(_resolve_active_skill(run_for_plan, messages, chat_id)) or {}
            defer_paid = bool(row.get("placement_card_labels"))
        # Quote and tool preparation use the same verified placement for each dependent skill.
        placement_snapshot = {}
        placement_prompt = ("请先确认这张投放图的版位或明确成图比例。本次未提交生成。"
                            if lang == "zh" else
                            "Choose a placement or specify the final image's aspect ratio. No image was submitted.")
        placement_changed = ("投放版位已变更，请按当前选择重新报价。本次未提交生成。"
                             if lang == "zh" else
                             "The placement changed. Get a new quote for the current choice. No image was submitted.")
        placement_active_skill = current_skill or _resolve_active_skill(run_for_plan, messages, chat_id)
        placement_ratio = self._turn_placement_ratio(chat_id, handle, placement_active_skill)

        def current_placement(skill):
            block, ratio = self._turn_placement_answer(chat_id, handle, skill)
            if block is not None:
                return block.get("ask_id"), ratio
            return None, explicit_placement_ratio(skill, getattr(turn, "goal_text", "") or "")

        def placement_ratio_for(args):
            skill = required_placement_skill(args, placement_active_skill)
            if not skill:
                return placement_ratio
            if skill not in placement_snapshot:
                placement_snapshot[skill] = current_placement(skill)
            return placement_snapshot[skill][1]

        has_quote = not defer_paid and any((call.get("function") or {}).get("name") == QUOTE_TOOL for call in tool_calls)
        failed_quote = _confirmed_submit_failure(run_for_plan) if has_quote else None
        for tool_call in tool_calls:
            if handle.stop_requested:
                return TurnResult(aborted=True, usage=usage)
            fn = tool_call.get("function") or {}
            name = str(fn.get("name") or "")
            tc_id = str(tool_call.get("id") or "")
            if defer_paid and _tool_base(name) in paid_tools:
                parsed.append({"name": name, "id": tc_id, "deferred": True})
                continue
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except ValueError:
                args = {}
            if not isinstance(args, dict):
                args = {}
            model_args = dict(args)  # what the model sent, before the skill fills sizes and models
            video_refusal = None
            if _tool_base(name) == "generate_video":
                args.pop(reference_video.CONTRACT, None)
                args.pop(reference_video.REFUSAL, None)
                active_skill = _resolve_active_skill(run_for_plan, messages, chat_id)
                if reference_video.missing_source(args, active_skill):
                    video_refusal = json.dumps(reference_video.source_needed(), ensure_ascii=False)
                elif reference_video.requested(args):
                    if video_catalog is None:
                        video_catalog = await reference_video.catalog()
                    try:
                        args = reference_video.prepare(args, video_catalog, chat_id)
                    except reference_video.ReferenceVideoRefused as exc:
                        video_refusal = json.dumps(exc.result(), ensure_ascii=False)
                    else:
                        refusal = reference_video.image_format_refusal(args[reference_video.CONTRACT])
                        if refusal:
                            message = refusal["user_message"]["zh" if lang == "zh" else "en"]
                            video_refusal = json.dumps(
                                {**refusal, "error": message, "user_message": message}, ensure_ascii=False)
            run = run_for_plan
            current_skill = getattr(run, "current_skill", "") if run is not None else ""
            if run is not None:  # #705: empty skill read in a skill run -> the run's skill
                from .agent_loop import autofill_skill_read
                filled = autofill_skill_read(run, name, args)
                if filled is not args:
                    args = filled
            placement_skills = set()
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
                ratio = placement_ratio_for(args)
                skill = required_placement_skill(args, placement_active_skill)
                if skill:
                    placement_skills.add(skill)
                args = apply_generate(args, current_skill or skill, user_text=_ut,
                                      ref_image=ref_image_bytes(args.get("refs"), _ut, getattr(turn, "attachments", None)),
                                      current_preset=getattr(run, "current_preset", "") if run is not None else "",
                                      confirmed_images=confirmed_quote_budget(run)[1],
                                      placement_ratio=ratio)
                preview, early_refuse = bind_generate(run, args, consume=False)
                if not early_refuse:
                    args = preview
            elif name == QUOTE_TOOL and isinstance(args.get("steps"), list):
                for step in args["steps"]:
                    if not isinstance(step, dict) or _tool_base(str(step.get("tool") or "")) != "generate_image":
                        continue
                    step_args = step.get("arguments")
                    if isinstance(step_args, dict) and (skill := required_placement_skill(
                            step_args, placement_active_skill)):
                        placement_skills.add(skill)
                        placement_ratio_for(step_args)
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
            from .skill_output import is_single, single_image_skip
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
            if run is not None and (name == "generate_image" or args.get(reference_video.CONTRACT)):
                from .agent_loop import paid_key
                previous = run.paid.get(paid_key(run, name, args, tc_id)) or {}
                replay = previous.get("status") in ("done", "pending", "unknown")
            parsed.append({"name": name, "args": args, "model_args": model_args, "id": tc_id,
                           "skill_key": skill_key, "cached": cached, "reject": reject, "replay": replay,
                           **({"refuse": video_refusal} if video_refusal else {}),
                           "placement_skills": placement_skills,
                           **({"skip": skip} if skip else {})})

        from .shot_plan import bind_generate
        for it in parsed:
            if it["name"] != "generate_image" or it.get("deferred"):
                continue
            _bound, refuse = bind_generate(run_for_plan, it["args"], consume=False)
            if refuse:
                it["refuse"] = refuse
        # #994: explicit unsupported user ratio is an ordinary visible tool
        # refusal BEFORE any budget quote/approval, never a silently typed call.
        from .skill_output import RATIO_REFUSAL_994
        for it in parsed:
            if it["name"] == "generate_image" and not it.get("deferred") and it["args"].get(RATIO_REFUSAL_994):
                it["refuse"] = json.dumps(it["args"][RATIO_REFUSAL_994], ensure_ascii=False)
        def placement_admits(skills):
            return all(placement_snapshot[skill][1]
                       and placement_snapshot[skill] == current_placement(skill) for skill in skills)

        chunks: list[Optional[list]] = [None] * len(parsed)
        for i, it in enumerate(parsed):
            if (not it.get("deferred") and not it["replay"]
                    and any(not placement_snapshot[skill][1] for skill in it["placement_skills"])):
                chunks[i] = await self._emit_result(
                    it, placement_prompt, emit=emit, done=done, lang=lang, is_error=True)
        quote_item = next((it for i, it in enumerate(parsed)
                           if it["name"] == QUOTE_TOOL and not it.get("deferred") and chunks[i] is None), None)
        explicit_confirmation = quote_item is not None and quote_item["args"].get("require_confirmation") is True

        ran: list[int] = []

        viewed_canvas = loop.setdefault("viewed_canvas", set())
        completed_implicit = (
            quote_item is None and (not gate.strict or gate.implicit_images)
            and run_for_plan is not None and bool(run_for_plan.confirmed_image_rows)
            and all(row.get("remaining") == 0 for row in run_for_plan.confirmed_image_rows)
            and _confirmed_submit_failure(run_for_plan) is None
            and _has_implicit_frame_history(run_for_plan))

        async def run_mcp(i: int) -> None:
            ran.append(i)
            chunks[i] = await self._emit_mcp(
                parsed[i], session=session, turn=turn, emit=emit, handle=handle,
                done=done, lang=lang, skill_cache=skill_cache, llm_model=llm_model,
                run=loop.get("run"), cache_hits=loop["cache_hits"],
                viewed_canvas=viewed_canvas)

        # Checklist (and any other free tool) lands before the confirm card.
        for i, it in enumerate(parsed):
            if it.get("deferred") or chunks[i] is not None:
                continue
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
            if it.get("skip"):
                # #707: single-image skills do not list models, expand, or generate twice.
                chunks[i] = await self._emit_result(it, it["skip"], emit=emit, done=done, lang=lang)
                continue
            if it["name"] not in PAID_TOOLS and it["name"] != QUOTE_TOOL:
                await run_mcp(i)

        if run_for_plan is not None:
            from .agent_loop import unavailable_delivery_task

            task = next((task for i in ran if chunks[i]
                         and (task := unavailable_delivery_task(parsed[i]["name"], chunks[i][0]["content"]))), None)
            if task:
                # Keep every result already returned by a free tool. Close outstanding tool IDs
                # so neither the quote nor fallback path can send another paid job.
                blocked = json.dumps({
                    "status": "deferred", "reason": "local_delivery_unavailable",
                    "provider_task_id": task, "submitted": False, "fallback_blocked": True,
                })
                for it, chunk in zip(parsed, chunks):
                    messages.extend(chunk or [{
                        "role": "tool", "tool_call_id": it["id"] or it["name"], "content": blocked,
                    }])
                return None

        # The planner must see the actual answer before it prepares a paid call.
        # These results close its original tool IDs without making a quote or spending a gate.
        if defer_paid:
            note = ("请先读取问询的结果，再为本轮重新准备付费操作。" if lang == "zh"
                    else "Read the question result and prepare a fresh paid call in your next response.")
            content = json.dumps({
                "status": "deferred", "reason": "awaiting_user_answer", "submitted": False, "note": note,
            }, ensure_ascii=False)
            for i, it in enumerate(parsed):
                if it.get("deferred"):
                    chunks[i] = [{"role": "tool", "tool_call_id": it["id"] or it["name"], "content": content}]

        paid = [it for i, it in enumerate(parsed)
                if chunks[i] is None and it["name"] in PAID_TOOLS and not it.get("refuse")]
        decision = ""
        quote = None
        quote_error = ""
        confirmation_id = ""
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
            active_skill = _resolve_active_skill(run, messages, chat_id)
            quoted_placements = set()
            if quote_item is not None:
                raw_steps = quote_item["args"].get("steps")
                if video_catalog is None and isinstance(raw_steps, list) and any(
                    isinstance(step, dict) and _tool_base(str(step.get("tool") or "")) == "generate_video"
                    and isinstance(step.get("arguments"), dict) and reference_video.requested(step["arguments"])
                    and not reference_video.missing_source(step["arguments"], active_skill)
                    for step in raw_steps
                ):
                    video_catalog = await reference_video.catalog()
                steps = self._prepared_plan_steps(
                    raw_steps, turn, run, active_skill=active_skill, video_catalog=video_catalog,
                    placement_ratio_for=placement_ratio_for, placement_active_skill=placement_active_skill)
                quoted_placements.update(quote_item["placement_skills"])
            else:
                steps = []
                for it in paid:
                    quoted_placements.update(it["placement_skills"])
                    st = self._implicit_step(it, lang)
                    if not it["args"].get(reference_video.CONTRACT):
                        st["_raw_key"] = canon_key(it["name"], it.get("model_args") or it["args"], plan=True)
                    steps.append(st)
            native_video_quote = any(
                isinstance(step, dict) and isinstance(step.get("arguments"), dict)
                and step["arguments"].get(reference_video.CONTRACT) for step in steps
            )
            try:
                retry_image_quote = bool(failed_quote and any(
                    isinstance(step, dict) and step.get("tool") == "generate_image" for step in steps))
                requires_start = explicit_confirmation or retry_image_quote or any(it.get("needs_image_confirmation") for it in paid)
                quote_lang = "zh" if lang == "zh" else "en"
                real_card_required = requires_start or native_video_quote
                confirmation_required = (
                    _PLAN_REFUSE if explicit_confirmation or native_video_quote else _QUOTE_COUNT_USED
                )[quote_lang]
                if retry_image_quote:
                    confirmation_required = _fail_sentence(failed_quote["last"], lang)
                quote_options = {"active_skill": active_skill}
                if requires_start:
                    quote_options["force_confirm"] = True
                missing_video_source = any(
                    isinstance(step, dict) and isinstance(step.get("arguments"), dict)
                    and step["arguments"].get(reference_video.REFUSAL) == "missing_source"
                    for step in steps
                )
                if placement_admits(quoted_placements):
                    quote = await self._quote_steps(steps, lang, **quote_options)
            except Exception as e:
                _log.exception("[ComfyArt/local-llm] plan quote failed")
                quote_error = f"[error] {type(e).__name__}: {e}"
                decision = "error"
            else:
                format_error = ""
                if quote is not None and not quote.units:
                    format_error = next((line.text for line in quote.lines
                                         if line.reason == reference_video.IMAGE_FORMAT_REFUSED), "")
                if not placement_admits(quoted_placements):
                    quote_error, decision = placement_changed, "error"
                elif format_error:
                    quote_error, decision = format_error, "error"
                    await emit(BotEvent(t="notify", text=format_error))
                elif missing_video_source and quote is not None and not quote.units:
                    decision = "needs_source"
                elif real_card_required and (quote is None or not quote.ask):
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
                        if not placement_admits(quoted_placements):
                            quote_error, decision = placement_changed, "error"
                            break
                        spec = quote.ask_spec()
                        try:
                            native_content_key = _quoted_native_content_key(
                                quote, quote_item is not None, require_confirmation=explicit_confirmation)
                            reference_proofs = (await _quote_reference_proofs(quote, turn.chat_id, native_content_key)
                                                if run is not None else {})
                            if native_content_key is not None and (
                                    quote.lines[0].source != "quote" or not reference_proofs.get(native_content_key)):
                                quote_error, decision = _PLAN_REFUSE[quote_lang], "error"
                                break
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
                        if choice in {"start", "expired"} and not placement_admits(quoted_placements):
                            quote_error, decision = placement_changed, "error"
                            break
                        if choice == "expired" and requotes < MAX_REQUOTES:
                            # The card outlived its lifetime. The same frozen steps are priced again
                            # and a new live card replaces it; the expired Start approved nothing.
                            requotes += 1
                            from .plan_quote import REQUOTED_TEXT
                            await emit(BotEvent(t="notify", text=REQUOTED_TEXT["zh" if lang == "zh" else "en"]))
                            if not placement_admits(quoted_placements):
                                quote_error, decision = placement_changed, "error"
                                break
                            # Only what has not been sent yet is priced again: a step this chat
                            # already submitted under an earlier Start is never quoted a second time.
                            sent = loop.get("submitted") or set()
                            all_steps = steps if isinstance(steps, list) else []
                            narrowed = False
                            try:
                                fresh = await self._quote_steps(all_steps, lang, **quote_options)
                                if not placement_admits(quoted_placements):
                                    quote_error, decision = placement_changed, "error"
                                    break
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
                            if real_card_required and (fresh is None or not fresh.ask):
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
                            if (explicit_confirmation or native_video_quote) and not confirmation_id:
                                quote_error, decision = confirmation_required, "error"
                                break
                            image_units = quote.image_units
                            approved_images = bool(confirmation_id and image_units > 0)
                            if run is not None and approved_images:
                                run.confirmed_image_quote = (confirmation_id, image_units)
                                run.confirmed_image_rows = [
                                    {"key": line.key, "raw_key": line.raw_key, "remaining": line.units,
                                     "implicit": quote_item is None,
                                     **({"provider_model": line.model, "price_cap_usd": line.amount}
                                        if line.units == 1 and line.source == "quote" else {}),
                                     **({"native_content": True} if line.key == native_content_key else {}),
                                     **({"reference_proof": reference_proofs[line.key]}
                                        if line.key in reference_proofs else {})}
                                    for line in quote.lines if line.units > 0 and line.key[0] == "generate_image"
                                ]
                            retry_approved = retry_image_quote and approved_images
                            if retry_approved and failed_quote.get("single_image"):
                                run.single_image_gens = 0
                            if not single or narrowed or native_video_quote or (gate.strict and requires_start):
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
                if decision == "error":
                    chunks[i] = await self._emit_result(
                        it, quote_error, emit=emit, done=done, lang=lang, is_error=True)
                elif decision == "cancel":
                    text = quote.cancel_text if quote else CANCEL_TEXT[lang_key]
                    chunks[i] = await self._emit_result(
                        it, text, emit=emit, done=done, lang=lang, detail="cancelled")
                elif decision == "needs_source":
                    chunks[i] = await self._emit_result(
                        it, json.dumps(reference_video.source_needed(), ensure_ascii=False),
                        emit=emit, done=done, lang=lang)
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
            if name == "generate_video" and it.get("refuse"):
                refusal = _payload_of(it["refuse"])
                if refusal and refusal.get("kind") == reference_video.IMAGE_FORMAT_REFUSED:
                    await emit(BotEvent(t="notify", text=refusal["error"]))
                chunks[i] = await self._emit_result(
                    it, it["refuse"], emit=emit, done=done, lang=lang, is_error=True)
                continue
            if it["placement_skills"] and not placement_admits(it["placement_skills"]):
                chunks[i] = await self._emit_result(
                    it, placement_changed, emit=emit, done=done, lang=lang, is_error=True)
                continue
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
            plan_key = canon_key(name, it["args"], plan=True) if name in PAID_TOOLS else None
            if name == "generate_video" and it["args"].get(reference_video.CONTRACT):
                def consume_video_approval(key=plan_key):
                    if not gate.strict or key not in gate.keys:
                        return _PLAN_REFUSE[lang_key]
                    gate.keys.remove(key)
                    if run_for_plan is not None:
                        run_for_plan.confirmed_plan_scope = gate.snapshot()
                    return None

                if run_for_plan is None:
                    refusal = consume_video_approval()
                    if refusal:
                        chunks[i] = await self._emit_result(
                            it, refusal, emit=emit, done=done, lang=lang, is_error=True)
                        continue
                else:
                    it["on_reference_video_admitted"] = consume_video_approval
            if name == "generate_image":
                bound, refuse = bind_generate(run_for_plan, it["args"], consume=True)
                if refuse:
                    chunks[i] = await self._emit_result(
                        it, refuse, emit=emit, done=done, lang=lang, is_error=True)
                    continue
                it["args"] = bound
                it["quote_args"] = quote_args
                if it["placement_skills"]:
                    it["placement_scope"] = lambda skills=frozenset(it["placement_skills"]): placement_admits(skills)
            await run_mcp(i)
            if name in PAID_TOOLS and chunks[i] and (
                    it["primary_submitted"] if "primary_submitted" in it else not model_call_failed(
                        name, it["args"], str(chunks[i][0].get("content") or ""))):
                # The key is the quote line's when this call was quoted, so a later quote of the
                # same step (which carries the model's own arguments) matches it.
                line_key = None
                if quote is not None and len(paid) == len(quote.lines):
                    line_key = next((ln.key for p_it, ln in zip(paid, quote.lines) if p_it is it), None)
                loop.setdefault("submitted", set()).add(line_key or plan_key)

        for ch in chunks:
            if ch:
                messages.extend(ch)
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
                                 name: str, args: dict, *, handoff: str = "") -> str:
        base = _tool_base(name)
        tc_id = f"fb-{base}-{len(messages)}"
        messages.append({"role": "assistant", "content": None, "tool_calls": [{
            "id": tc_id, "type": "function",
            "function": {"name": base, "arguments": json.dumps(args, ensure_ascii=False)},
        }]})
        await emit(BotEvent(t="tool_use", name=base, input=args, id=tc_id))
        images: list[str] = []
        try:
            tool_args = args
            if handoff:
                from ..api.paid_handoff import KEY
                tool_args = {**args, KEY: handoff}
            result_text, images = await self._mcp_call_tool(session, endpoint, base, tool_args)
        except _NET_ERRORS as e:
            result_text = f"[error] {type(e).__name__}: {e}"
        if len(result_text) > TOOL_RESULT_CAP:
            result_text = cap_tool_result(result_text, base, args, lang)
        detail = "cancelled" if _CANCEL_RE.search(result_text) else ""
        is_error = (result_text.lstrip().startswith(("[tool error]", "[error]"))
                    or bool(model_call_failed(base, args, result_text)))
        messages.append({"role": "tool", "tool_call_id": tc_id, "content": result_text})
        await emit(BotEvent(t="tool_result", name=base, text=result_text, id=tc_id,
                            is_error=is_error, detail=detail))
        if not is_error:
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
                                      fb_args: dict, target: str) -> float | None:
        """Require a fresh exact quote and Start for a billable model switch."""
        if turn is None or handle.stop_requested:
            return None
        step = self._implicit_step({"name": tool, "args": fb_args}, lang)
        step["model"] = target
        try:
            active_skill = _resolve_active_skill(run, messages, getattr(turn, 'chat_id', '') or '')
            quote = await self._quote_steps([step], lang, active_skill=active_skill, force_confirm=True)
        except Exception:
            _log.exception("[ComfyArt/local-llm] fallback quote failed")
            return None
        if (handle.stop_requested or quote is None or not quote.units or quote.price_state != "quote"
                or len(quote.lines) != 1 or quote.lines[0].model != target):
            return None
        if quote.total == 0 and self._threshold() > 0:
            return quote.lines[0].amount
        spec = quote.ask_spec()
        if run is not None and run.mode == "unattended":
            return None
        try:
            choice = await self._confirm_plan(spec, turn, handle, run=run, messages=messages)
        except Exception:
            _log.exception("[ComfyArt/local-llm] fallback confirm failed")
            return None
        if choice != "start" or handle.stop_requested:
            return None
        from ..api import paid_guard
        paid_guard.allow_planned_cap(turn.chat_id, quote.units)
        return quote.lines[0].amount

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
        if args.get("_reference_video"):
            return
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
            if call_args.get("_reference_video"):
                return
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
        fb_args = {**call_args, "fallback_for": failed}
        approved_amount = None
        from ..api import paid_handoff
        bound = paid_handoff.applies(tool, fb_args)
        references = ()
        region = None
        quote_args = fb_args
        if tool in PAID_TOOLS:
            agreed = await self._confirm_fallback(
                session, endpoint, emit, lang, messages, done, failed, target)
            if handle.stop_requested or not agreed:
                if not handle.stop_requested:
                    await self._speak(messages, emit, _no_switch_note(failed, target, lang))
                return
            if bound:
                try:
                    paths = paid_handoff.reference_paths(chat_id, fb_args, tool)
                    if paths:
                        references = await asyncio.to_thread(paid_handoff.seal_references, paths)
                    if tool == "edit_region":
                        region = await asyncio.to_thread(paid_handoff.plan_region, fb_args, references[0])
                        quote_args = {**fb_args, "width": region.crop[2], "height": region.crop[3], "images": ["crop"]}
                except paid_handoff.HandoffRefused:
                    await self._speak(messages, emit, paid_handoff.ERROR)
                    return
            # Switching the model is a new paid submit: it gets its own quote card and runs only
            # after Start. The confirmation of the failed call is never reused.
            approved_amount = await self._confirm_fallback_quote(turn, handle, run, messages, lang, tool,
                                                                quote_args, target)
            if approved_amount is None:
                await self._speak(messages, emit, _no_switch_note(failed, target, lang))
                return
        price = 0.0
        gated = run is not None and tool in PAID_TOOLS
        cid = f"fb-{failed}-{len(messages)}"
        if gated:
            from . import agent_loop

            async def ask(n, a, p, left):
                return await self._confirm_over_quote(turn, handle, lang, n, p, left)
            action, _txt, price = await agent_loop.paid_gate(
                run, tool, quote_args, ask, call_id=cid, should_stop=lambda: handle.stop_requested,
                protected_handoff=approved_amount is not None and bound)
            if action != "call":
                return  # declined / stopping / pending: the fallback does not run and spends nothing
        handoff = ""
        try:
            if approved_amount is not None and bound:
                handoff = paid_handoff.issue(chat_id, handle, failed, target, approved_amount, references, region)
            text = await self._run_fallback_tool(
                session, endpoint, emit, lang, messages, done, tool, fb_args, handoff=handoff)
        except paid_handoff.HandoffRefused as exc:
            text = json.dumps({"status": "failed", "error": str(exc), "submitted": False})
        finally:
            if handoff:
                paid_handoff.finish(handoff)
        if gated:
            agent_loop.paid_done(run, tool, fb_args, text, price, bool(model_call_failed(tool, fb_args, text)),
                                 call_id=cid,
                                 billing_unknown=tool in {"generate_image", "edit_region"}
                                 and _submit_charge(text) == "possibly_billed")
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
                            "status": "error" if event.is_error else "success",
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
