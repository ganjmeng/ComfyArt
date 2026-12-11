import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit

from server import PromptServer

from ..bot import BotEvent, TurnHandle, TurnRequest, get_provider
from ..bot.local_llm import (
    ask_card_lang, is_english_skill_first_prefix, localize_first_sentence,
    turn_result_from_blocks,
)
from ..bot._cli_common import resolve_comfy_mcp_argv
from ..bot.agent_host import COMFY_MCP_ALLOWED_TOOLS
from . import bot_asks, chat_store, paid_guard, project_store
from .settings import SETTINGS_SPEC, get_setting

_log = logging.getLogger(__name__)

_ALLOWED_TOOLS = ["mcp__comfyart__*"]
_PERSIST_INTERVAL_S = 3.0
_TITLE_MAX = 48


class _TurnState:
    def __init__(self, handle: TurnHandle, chat_id: str, message_id: str) -> None:
        self.handle = handle
        self.chat_id = chat_id
        self.message_id = message_id
        self.blocks: list[dict] = []
        self.last_persist = 0.0
        self.tool_started: dict[str, float] = {}
        self.run_budget: dict = {}
        self.run_lease_check: Callable[[], bool] | None = None
        self.run_ask_id = ""
        self.reviewed_html_inflight = False
        self.awaiting = ""  # #418: "confirm" while a quote card waits for the user
        self.lang = ""  # #949: ask-card / reply language for the first visible sentence
        self._first_buf = ""
        self._first_flushed = False


ACTIVE_TURNS: dict[str, _TurnState] = {}

QUEUED: dict[str, list[dict]] = {}


def broadcast(event: str, payload: dict) -> None:
    PromptServer.instance.send_sync("comfyart-bot", {"event": event, **payload})


def _mcp_endpoint(chat_id: str, message_id: str) -> str:
    query = urlencode({"bot_chat": chat_id, "bot_turn": message_id})
    return f"http://127.0.0.1:{PromptServer.instance.port}/comfyart/mcp?{query}"


def _comfy_mcp_argv() -> list[str]:
    if not get_setting("bot-enable-comfy-mcp"):
        return []
    argv = resolve_comfy_mcp_argv(str(get_setting("bot-comfy-mcp-command") or ""))
    if not argv:
        _log.warning("[ComfyArt/bot] bot-enable-comfy-mcp is on but no "
                     "comfy-mcp executable was found — set "
                     "bot-comfy-mcp-command or install comfy-mcp on PATH")
    return argv


def _allowed_tools(comfy_mcp_argv: list[str]) -> list[str]:
    tools = list(_ALLOWED_TOOLS)
    if comfy_mcp_argv:
        tools += [f"mcp__comfy__{t}" for t in COMFY_MCP_ALLOWED_TOOLS]
    return tools


def provider_model(provider_id: str) -> str:
    if provider_id == "local-llm":
        from .provider_admin import llm_model_override
        override = llm_model_override()
        if override:
            return override
    key = f"bot-model-{provider_id}"
    return str(get_setting(key) or "").strip() if key in SETTINGS_SPEC else ""


def refs_from_blocks(blocks: list[dict]) -> list[dict]:
    """#422: image/video/audio refs (shape id + src) from a stored message.

    Thinking blocks are ignored — only media the user attached (or that was
    saved on the message) become refs for later turns.
    """
    out: list[dict] = []
    for b in blocks or []:
        kind = b.get("type")
        if kind not in ("image", "video", "audio"):
            continue
        out.append({
            "id": str(b.get("shape") or ""),
            "src": str(b.get("url") or ""),
            "name": str(b.get("name") or ""),
            "kind": kind,
            "transcript": str(b.get("transcript") or ""),
            **({"notes": b["notes"][:1000]} if kind == "image" and isinstance(b.get("notes"), str) else {}),
        })
    return out


# #952: chat uploads are minted as loose:N (src/agent.ts) and stored on the user
# message as display blocks {type, url, shape}. generate_image (and other tools
# that take a shape/ref id) must resolve that id to the upload URL before the
# page looks the id up as a canvas shape.
_LOOSE_ID = re.compile(r"^loose:(\d+)$")
_LOOSE_REF_KEYS = (
    "refs", "base", "reference_images", "reference_videos", "reference_audios",
    "first_frame", "last_frame", "motion_video", "speech_audio", "ref", "design", "views",
)


def delivered_user_reference_map(chat_id: str) -> dict[str, dict]:
    """Use the latest attachment for each ID from user messages sent to the planner."""
    if not chat_id:
        return {}
    found = {}
    for message in chat_store.list_messages(chat_id):
        # A queued message must not replace an attachment on an active quote.
        if message["role"] != "user" or message["status"] != "done":
            continue
        for ref in refs_from_blocks(message.get("blocks") or []):
            if ref["id"] and ref["src"]:
                found[ref["id"]] = ref
    return found


def loose_src_map(chat_id: str) -> dict[str, str]:
    """Resolve aliases from messages delivered to the planner of this chat."""
    return {ref_id: ref["src"] for ref_id, ref in delivered_user_reference_map(chat_id).items()
            if _LOOSE_ID.match(ref_id)}


def resolve_loose_ref(value: str, srcs: dict[str, str]) -> str:
    """Return value unchanged unless it is loose:N. Unknown index raises ValueError."""
    if not isinstance(value, str) or not _LOOSE_ID.match(value):
        return value
    if value in srcs:
        return srcs[value]
    raise ValueError(f"no loose upload {json.dumps(value)}")


def resolve_loose_refs(args: dict, chat_id: str = "") -> dict:
    """Rewrite loose:N ids in generate/ref fields to the upload URL. Same dict is returned."""
    if not isinstance(args, dict):
        return args
    srcs = None
    for key in _LOOSE_REF_KEYS:
        raw = args.get(key)
        if raw is None:
            continue
        if srcs is None:
            srcs = loose_src_map(chat_id)
        if isinstance(raw, list):
            args[key] = [resolve_loose_ref(v, srcs) if isinstance(v, str) else v for v in raw]
        elif isinstance(raw, str):
            args[key] = resolve_loose_ref(raw, srcs)
    return args


def format_ref_lines(refs: list[dict], *, sheet_frames: int = 4) -> list[str]:
    """Canonical Attached-lines with shape ids — same form as the current turn.

    History used to emit `[attached image: url]` without the shape id, so a
    follow-up turn could not pass previous images as generation refs. #422.
    """
    lines: list[str] = []
    for i, r in enumerate(refs or []):
        if not isinstance(r, dict):
            continue
        kind = r.get("kind") if r.get("kind") in ("image", "video", "audio") else "image"
        label = f' "{r["name"]}"' if r.get("name") else ""
        target = f"shape id {r['id']}" if r.get("id") else "not on the canvas"
        src = r.get("src") or ""
        if kind == "audio":
            heard = (f' Transcript: "{r["transcript"]}"' if r.get("transcript")
                     else " No speech was recognised in it.")
            lines.append(
                f"[Attached audio {i + 1}{label}: {target} — {src}. "
                f"Use the shape id as reference_audios, speech_audio or a voice "
                f"reference.{heard}]")
            continue
        frames = (f" Its picture shows {sheet_frames} frames across the video; "
                  f"call view_video for more.") if kind == "video" else ""
        notes = f" User's intended use: {json.dumps(r['notes'], ensure_ascii=False)}." if r.get("notes") else ""
        lines.append(
            f"[Attached {kind} {i + 1}{label}: {target} — {src}. "
            f"Use the shape id with edit tools or as a generation ref.{frames}{notes}]")
    return lines


_ViewIdentity = tuple[str, str, str]
_INVALID_VIEW_URL = re.compile(r"[\x00-\x20\x7f#]|%(?![0-9a-fA-F]{2})")
_INVALID_VIEW_COMPONENT = re.compile(r"[\x00-\x1f\x7f\\:]")
_REVIEW_SHAPE_ID = re.compile(r"shape:[A-Za-z0-9_-]+")


def _review_view_identity(url: object) -> _ViewIdentity | None:
    if not isinstance(url, str) or not url.startswith(("/api/view?", "/view?")) or _INVALID_VIEW_URL.search(url):
        return None
    try:
        params = parse_qsl(urlsplit(url).query, keep_blank_values=True, strict_parsing=True,
                           max_num_fields=4, errors="strict")
    except ValueError:
        return None
    query = dict(params)
    if len(query) != len(params) or query.keys() - {"filename", "subfolder", "type", "rand"}:
        return None
    filename, subfolder, kind = query.get("filename", ""), query.get("subfolder", ""), query.get("type", "output")
    if kind not in ("input", "output", "temp") or "/" in filename or filename.endswith((" [input]", " [output]", " [temp]")):
        return None
    parts = [filename, *subfolder.split("/")] if subfolder else [filename]
    if any(not part or part in (".", "..") or _INVALID_VIEW_COMPONENT.search(part) for part in parts):
        return None
    return filename, subfolder, kind


@dataclass(frozen=True)
class ProjectReviewImage:
    shape_id: str
    source_url: str


def _project_review_images(chat_id: str) -> dict[_ViewIdentity, ProjectReviewImage | None]:
    """Index only this chat's saved image shapes. Repeated sources are ambiguous."""
    chat = chat_store.get_chat(chat_id)
    if not chat or not chat["user"] or not chat["project"]:
        return {}
    snapshot = project_store.get_snapshot(chat["user"], chat["project"])
    try:
        data = json.loads(snapshot) if snapshot else None
    except (ValueError, RecursionError):
        return {}
    document = data.get("document") if isinstance(data, dict) else None
    store = document.get("store") if isinstance(document, dict) else None
    if not isinstance(store, dict):
        return {}
    images = {}
    for shape_id, shape in store.items():
        if not isinstance(shape, dict) or shape.get("typeName") != "shape" or shape.get("type") != "image":
            continue
        if shape.get("id") != shape_id or not _REVIEW_SHAPE_ID.fullmatch(shape_id):
            continue
        props = shape.get("props")
        asset_id = props.get("assetId") if isinstance(props, dict) else None
        asset = store.get(asset_id) if isinstance(asset_id, str) and asset_id.startswith("asset:") else None
        if not isinstance(asset, dict) or asset.get("id") != asset_id or asset.get("typeName") != "asset" or asset.get("type") != "image":
            continue
        props = asset.get("props")
        source_url = props.get("src") if isinstance(props, dict) else None
        key = _review_view_identity(source_url)
        if key is not None:
            images[key] = None if key in images else ProjectReviewImage(shape_id, source_url)
    return images


def _recorded_option_reviews(
    block: dict, review_image: Callable[[_ViewIdentity], str | None] | None = None,
    html_selections: dict[str, tuple[str, str]] | None = None,
) -> list[str]:
    questions, answers = block.get("questions"), block.get("answers")
    if block.get("status") != "answered" or not isinstance(questions, list) or not isinstance(answers, dict):
        return []
    lines = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        question_id, options = question.get("id"), question.get("options")
        if not isinstance(question_id, str) or not isinstance(options, list):
            continue
        collect_reasons = question.get("collect_option_reasons") is True
        html_selection = (html_selections or {}).get(question_id)
        if not collect_reasons and not html_selection:
            continue
        answer = answers.get(question_id)
        if not isinstance(answer, dict) or not isinstance(answer.get("selected"), list):
            continue
        selected = answer["selected"]
        reasons = answer.get("option_reasons") if collect_reasons else None
        reasons = reasons if isinstance(reasons, dict) else {}
        choices = []
        for option in options:
            if not isinstance(option, dict) or not isinstance(option.get("id"), str) or not isinstance(option.get("label"), str):
                continue
            option_id = option["id"]
            reason = reasons.get(option_id)
            choices.append({"id": option_id, "label": option["label"], "selected": option_id in selected,
                            "reason": reason if isinstance(reason, str) and len(reason) <= 500 else None})
        other = answer.get("other_text")
        other = other.strip() if isinstance(other, str) else ""
        if not other and not any(choice["selected"] for choice in choices):
            continue
        ask_id = block.get("ask_id")
        if (review_image is not None and block.get("kind") == bot_asks.QUESTION_KIND
                and isinstance(ask_id, str) and ask_id and len(selected) == 1 and len(choices) == len(options)):
            selected_indexes = [index for index, choice in enumerate(choices) if choice["selected"]]
            if len(selected_indexes) == 1:
                index = selected_indexes[0]
                sources = [_review_view_identity(option.get("image_url")) for option in options]
                source = sources[index]
                if source is not None and sources.count(source) == 1 and (image_shape_id := review_image(source)):
                    if (not question.get("reviewed_html_slot")
                            or (html_selection and image_shape_id == html_selection[1])):
                        choices[index]["image_shape_id"] = image_shape_id
        review = {"ask_id": block.get("ask_id"), "question_id": question_id, "choices": choices}
        if question.get("reviewed_artboards"):
            from .reviewed_artboard import binding

            delivery = binding(block, block, question_id)
            if delivery:
                review["reviewed_artboard"], review["reviewed_artboard_frame_id"] = delivery
        if html_selection:
            review["reviewed_html_slot"] = html_selection[0]
        if other:
            review["other_text"] = other
        lines.append("[Historical user option review; no new action or approval: "
                     + json.dumps(review, ensure_ascii=False) + "]")
    return lines



def _recorded_question_answers(block: dict, html_selections: dict[str, tuple[str, str]]) -> list[str]:
    """Project ordinary saved answers into a fresh provider's chat history."""
    if block.get("kind") != bot_asks.QUESTION_KIND or block.get("status") != "answered":
        return []
    questions = block.get("questions")
    if not isinstance(questions, list) or not questions:
        questions = [block]
    answers = block.get("answers")
    lines = []
    for question in questions:
        if not isinstance(question, dict) or question.get("collect_option_reasons") is True:
            continue
        prompt = question.get("prompt")
        options = question.get("options")
        if not isinstance(prompt, str) or not prompt.strip() or not isinstance(options, list):
            continue
        question_id = question.get("id")
        if isinstance(question_id, str) and question_id in html_selections:
            continue
        answer = answers.get(question_id) if isinstance(answers, dict) and isinstance(question_id, str) else None
        if answer is None and len(questions) == 1:
            answer = block
        if not isinstance(answer, dict):
            continue
        selected = answer.get("selected")
        selected = selected if isinstance(selected, list) else []
        picked = [
            {"id": option["id"], "label": option["label"]}
            for option in options
            if isinstance(option, dict) and isinstance(option.get("id"), str)
            and isinstance(option.get("label"), str) and option["id"] in selected
        ]
        other = answer.get("other_text")
        record = {"question": prompt}
        if picked:
            record["selected"] = picked
        if isinstance(other, str) and other.strip():
            record["other_text"] = other
        if len(record) > 1:
            lines.append("[Historical user answer; no new action or approval: "
                         + json.dumps(record, ensure_ascii=False) + "]")
    return lines


def blocks_text(
    blocks: list[dict], *, review_image: Callable[[_ViewIdentity], str | None] | None = None,
) -> str:
    """Plain text, recorded answers and reviews, and canonical image-ref lines."""
    parts = []
    for b in blocks:
        kind = b.get("type")
        if kind == "text":
            parts.append(str(b.get("text") or ""))
        elif kind in ("image", "video", "audio"):
            continue  # #422: emitted via format_ref_lines below (with shape id)
        elif kind == "file":
            parts.append(f"[attached document {b.get('name') or ''}: {b.get('url') or ''}]")
        elif kind == "notice" and b.get("text"):
            parts.append(f"[notice: {b.get('text')}]")
        elif kind == "ask":
            from .reviewed_html import history_selections
            html_selections = history_selections(b)
            parts.extend(_recorded_option_reviews(b, review_image, html_selections))
            parts.extend(_recorded_question_answers(b, html_selections))
        # thinking / tool_use / tool_result / kit / skill: omitted on purpose
    parts.extend(format_ref_lines(refs_from_blocks(blocks)))
    return "\n".join(p for p in parts if p.strip()).strip()


_WRITE_TOOL_RE = re.compile(
    r"\b(generate_image|generate_video|edit_image|animate_image|upscale_image|"
    r"remove_background|expand_image|split_layers|place_html|create_slides|"
    r"add_text|add_shape|add_gradient_shape|create_frame|update_shapes|delete_shapes)\b")


def unverified_write_notice(blocks: list[dict]) -> dict | None:
    if any(b.get("type") == "tool_use" for b in blocks):
        return None
    text = "\n".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text")
    if not _WRITE_TOOL_RE.search(text):
        return None
    return {"type": "notice", "level": "warn",
            "text": "This turn made no tool calls, so nothing it describes was "
                    "actually done — the canvas is unchanged."}


def _replay_history(chat_id: str, current_message_id: str) -> list[dict]:
    rows = chat_store.list_messages(chat_id)
    current = next((r for r in rows if r["id"] == current_message_id), None)
    skip = {current_message_id}
    if current and current.get("parent_id"):
        skip.add(current["parent_id"])
    images: dict[_ViewIdentity, ProjectReviewImage | None] | None = None

    def review_image(source: _ViewIdentity) -> str | None:
        nonlocal images
        if images is None:
            images = _project_review_images(chat_id)
        image = images.get(source)
        return image.shape_id if image else None

    history = []
    for row in rows:
        if row["id"] in skip or row["role"] not in ("user", "assistant") or row["status"] == "queued":
            continue
        text = blocks_text(row["blocks"], review_image=review_image if row["role"] == "assistant" else None)
        refs = refs_from_blocks(row["blocks"])
        item = {"role": row["role"], "text": text}
        if refs:
            item["refs"] = refs  # #422: previous-turn image refs for fit_history
        # #234: each assistant turn records the shapes it placed and the failures,
        # so later context can keep id / type / model / prompt without the raw tool output.
        if row["role"] == "assistant":
            recorded = turn_result_from_blocks(row["blocks"])
            if recorded:
                item["result"] = recorded
        if text or item.get("result") or refs:
            history.append(item)
    return history


def _derive_title(text: str) -> str:
    line = " ".join(text.split())
    return line[:_TITLE_MAX]


def memory_updated_block(blocks: list[dict], call_id: str, name: str, text: str, status: str) -> Optional[dict]:
    """#413: a successful memory add from the agent loop becomes one memory_updated block."""
    if status != "success" or str(name or "").split("__")[-1] != "memory":
        return None
    use = next((b for b in reversed(blocks) if b.get("type") == "tool_use" and call_id and b.get("id") == call_id), None)
    if use is None or str((use.get("input") or {}).get("action") or "") != "add":
        return None
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        m = re.search(r"\{.*\}", str(text or ""), re.S)
        try:
            data = json.loads(m.group(0)) if m else {}
        except ValueError:
            data = {}
    ids = [str(i) for i in (data.get("memory_ids") or []) if i] if isinstance(data, dict) else []
    if not ids:
        return None
    texts = [str(x) for x in (data.get("texts") or []) if x] or [str(data.get("added") or "")]
    upd = [str(i) for i in (data.get("updated_ids") or []) if i]
    # #423: one 记忆已更新 › row per turn. Later adds merge into the first block (ids / texts deduped).
    prev = next((b for b in blocks if b.get("type") == "memory_updated"), None)
    if prev is not None:
        for i in ids:
            if i not in prev.setdefault("memory_ids", []):
                prev["memory_ids"].append(i)
                if i in upd:  # first written this turn as an update; an entry added earlier this turn stays "new"
                    prev.setdefault("updated_ids", []).append(i)
        for x in texts:
            if x and x not in prev.setdefault("texts", []):
                prev["texts"].append(x)
        if call_id and call_id not in prev.setdefault("tool_ids", [t for t in [prev.get("tool_id")] if t]):
            prev["tool_ids"].append(call_id)
        _counts(prev)
        return prev
    return _counts({"type": "memory_updated", "memory_ids": ids, "texts": texts, "tool_id": call_id,
                    "tool_ids": [call_id], "updated_ids": [i for i in ids if i in upd]})


def _counts(b: dict) -> dict:
    """#423: N = new + updated; both count toward the row appearing."""
    b["updated_ids"] = [i for i in b.get("updated_ids", []) if i in b["memory_ids"]]
    b["count"] = len(b["memory_ids"])
    b["updated"] = len(b["updated_ids"])
    b["added_count"] = b["count"] - b["updated"]
    return b


def flush_first_sentence(state: _TurnState) -> Optional[dict]:
    """#949: emit a buffered first text block, rewritten if it is the English boot line."""
    if state._first_flushed:
        return None
    if not state._first_buf:
        # No text yet: a later first sentence may still need rewriting.
        return None
    text = localize_first_sentence(state._first_buf, state.lang)
    state._first_buf = ""
    state._first_flushed = True
    if state.blocks and state.blocks[-1].get("type") == "text":
        state.blocks[-1]["text"] += text
    else:
        state.blocks.append({"type": "text", "text": text})
    return {"event": "turn_delta", "text": text}


def _apply_event(state: _TurnState, ev: BotEvent) -> Optional[dict]:

    if ev.t == "delta":
        # #949: buffer a possible English "I'll read the skill first." until we
        # know it is complete (or that it is not that boot line), then rewrite
        # it when the conversation is Chinese so the UI never appends English.
        if not state._first_flushed and state.lang == "zh":
            state._first_buf += ev.text or ""
            rewritten = localize_first_sentence(state._first_buf, state.lang)
            diverged = not is_english_skill_first_prefix(state._first_buf)
            ended = state._first_buf.rstrip().endswith((".", "!", "?", "。", "！", "？")) or "\n" in state._first_buf
            if rewritten != state._first_buf or diverged or ended:
                return flush_first_sentence(state)
            return None
        if state.blocks and state.blocks[-1].get("type") == "text":
            state.blocks[-1]["text"] += ev.text
        else:
            state.blocks.append({"type": "text", "text": ev.text})
        return {"event": "turn_delta", "text": ev.text}
    if ev.t == "thinking":
        if state.blocks and state.blocks[-1].get("type") == "thinking":
            state.blocks[-1]["text"] += ev.text
        else:
            state.blocks.append({"type": "thinking", "text": ev.text})
        return {"event": "turn_thinking", "text": ev.text}
    if ev.t == "tool_use":
        block = {"type": "tool_use", "name": ev.name, "input": ev.input or {}}
        payload = {"event": "turn_tool_use", "name": ev.name,
                   "input": ev.input or {}}
        if ev.id:
            block["id"] = payload["id"] = ev.id
            state.tool_started[ev.id] = time.monotonic()
        state.blocks.append(block)
        return payload
    if ev.t == "tool_result":
        # #232: a declined / guard-refused paid step is "cancelled", never success
        tool_status = "cancelled" if ev.detail == "cancelled" else ("error" if ev.is_error else "success")
        block = {"type": "tool_result", "name": ev.name, "text": ev.text,
                 "status": tool_status}
        payload = {"event": "turn_tool_result", "name": ev.name,
                   "text": ev.text, "status": tool_status}
        if ev.id:
            block["id"] = payload["id"] = ev.id
            started = state.tool_started.pop(ev.id, None)
            if started is not None:
                duration_ms = int((time.monotonic() - started) * 1000)
                block["duration_ms"] = payload["duration_ms"] = duration_ms
        state.blocks.append(block)
        mem = memory_updated_block(state.blocks, ev.id, ev.name, ev.text, tool_status)
        if mem:  # #413: the agent saved memory in-loop -> 记忆已更新 › row right after the call
            if not any(b is mem for b in state.blocks):  # #423: a merged add updates the turn's one row
                state.blocks.append(mem)
            payload["memory_updated"] = dict(mem)
        return payload
    if ev.t == "run_budget":  # #391: live budget bar (not persisted; the stop card keeps the final numbers)
        state.run_budget = dict(ev.input or {})
        return {"event": "turn_run_budget", "budget": state.run_budget}
    if ev.t == "run_stop":  # #391: stop reason + done / remaining / estimate (+ Continue when allowed)
        block = {"type": "run_stop", **(ev.input or {})}
        state.blocks.append(block)
        return {"event": "turn_run_stop", "block": block}
    if ev.t == "notify":  # #391/#388: unattended runs notify instead of waiting
        block = {"type": "notice", "level": "warn", "text": ev.text, "notify": True, **(ev.input or {})}
        state.blocks.append(block)
        return {"event": "turn_notify", "block": block}
    if ev.t == "retry":  # #232: LLM timeout / 429 / 5xx retry row (429 shows a countdown)
        block = {"type": "retry", "kind": ev.name, **(ev.input or {})}
        state.blocks.append(block)
        return {"event": "turn_retry", "block": block}
    return None


async def _run_turn(chat: dict, text: str, state: _TurnState, *,
                    provider_text: str | None = None,
                    attachments: list[dict] | None = None,
                    lang: str = "", resume_run_id: str = "", lease_owner: str = "",
                    run_mode: str = "interactive") -> None:
    chat_id = chat["id"]
    provider = get_provider(chat["provider"])
    await asyncio.sleep(0.1)

    async def emit(ev: BotEvent) -> None:
        if ev.t == "session":
            if not ev.id:
                return
            if chat_store.update_message(chat_id, state.message_id, resume_token_after=ev.id) is None:
                raise RuntimeError("bot message no longer exists")
            if chat_store.update_chat(chat_id, resume_token=ev.id) is None:
                raise RuntimeError("bot chat no longer exists")
            return
        payloads = []
        if ev.t != "delta" and not state._first_flushed:
            flushed = flush_first_sentence(state)
            if flushed is not None:
                payloads.append(flushed)
        payload = _apply_event(state, ev)
        if payload is not None:
            payloads.append(payload)
        if ev.t in ("tool_use", "tool_result"):
            from . import multi_angle
            multi_angle.sync_progress(chat_id, live=True)
        if not payloads:
            return
        now = time.monotonic()
        persist = ev.t in ("tool_use", "tool_result", "retry", "run_stop", "notify") or now - state.last_persist > _PERSIST_INTERVAL_S
        for payload in payloads:
            payload.update({"chat_id": chat_id, "message_id": state.message_id})
            broadcast(payload.pop("event"), payload)
        if persist:
            state.last_persist = now
            chat_store.update_message(chat_id, state.message_id, blocks=state.blocks)

    # #238: external CLIs keep their own resumed session, but a cold start still needs
    # this history so the same token budget can be applied. They ignore it when resuming.
    history = _replay_history(chat_id, state.message_id)

    comfy_mcp_argv = _comfy_mcp_argv()
    paid_guard.begin_turn(chat_id, text=text,
                          provider_text=provider_text if provider_text is not None else text,
                          lang=lang, on_stop=paid_guard.stop_later(provider, state.handle),
                          message_id=state.message_id)
    try:
        result = await provider.send(
            TurnRequest(
                chat_id=chat_id,
                user_text=provider_text if provider_text is not None else text,
                resume_token=chat.get("resume_token"),
                history=history,
                mcp_endpoint=_mcp_endpoint(chat_id, state.message_id),
                allowed_tools=_allowed_tools(comfy_mcp_argv),
                attachments=attachments or [],
                model=provider_model(chat["provider"]),
                comfy_mcp_argv=comfy_mcp_argv,
                lang=lang,
                goal_text=text,
                run_mode=run_mode,
                resume_run_id=resume_run_id,
                lease_owner=lease_owner,
                project_id=str(chat.get("project") or "local"),
            ),
            emit,
            state.handle,
        )
    except Exception as e:
        _log.exception("[ComfyArt/bot] turn failed for chat %s", chat_id)
        result = None
        error = str(e) or type(e).__name__
        status = "error"
    else:
        error = result.error
        status = "aborted" if result.aborted else ("error" if error else "done")
    paid_stop = paid_guard.end_turn(chat_id)
    if paid_stop:  # #142: the paid cap stopped this turn -> its notice, whatever the provider returned
        error, status = paid_stop, "error"

    from . import multi_angle
    multi_angle.sync_progress(chat_id, live=False)
    ACTIVE_TURNS.pop(chat_id, None)
    bot_asks.cancel_chat_asks(chat_id, current_message_id=state.message_id)
    token = result.resume_token if result else None
    usage = result.usage if result else None
    run = result.run if result else None
    # #383: goal self-check for every provider. Never report "done" over missing deliverables.
    self_check_info: dict = {"self_check": "skip"}
    if status in ("done", "error"):
        from ..bot import self_check as _sc
        goal_text = text if not resume_run_id else ""
        if run and run.get("self_check"):
            # the budget loop already ran the check (with a live canvas read): trust it, scrub on fail
            self_check_info = run["self_check"]
            if goal_text and self_check_info.get("self_check") == "fail":
                state.blocks = [({**b, "text": _sc.scrub_done_claims(str(b.get("text") or ""))}
                                 if b.get("type") == "text" else b) for b in state.blocks]
        elif goal_text:
            already = bool(error) and any(k in error for k in ("目标核对未通过", "Goal check failed"))
            state.blocks, self_check_info = _sc.apply_to_blocks(goal_text, state.blocks, lang, note=not already)
        if self_check_info.get("self_check") == "fail" and error:
            error = _sc.scrub_done_claims(error)
    if error:
        notice = {"type": "notice", "level": "error", "text": error,
                  **({"self_check": self_check_info} if self_check_info.get("self_check") == "fail" else {})}
        if result and getattr(result, "action", ""):
            notice["action"] = result.action
        state.blocks.append(notice)
    elif status == "done":
        notice = unverified_write_notice(state.blocks)
        if notice:
            state.blocks.append(notice)
    if not state._first_flushed and state._first_buf:
        leftover = flush_first_sentence(state)
        if leftover is not None:
            leftover.update({"chat_id": chat_id, "message_id": state.message_id})
            broadcast(leftover.pop("event"), leftover)
    chat_store.update_message(chat_id, state.message_id, blocks=state.blocks, status=status,
                              resume_token_after=token, usage=usage)
    updates: dict = {"resume_token": token} if token else {}
    # #227: a failed/aborted turn (e.g. no WaveSpeed Key) must not name the chat or its board
    if status == "done" and not (chat.get("title") or "").strip():
        updates["title"] = _derive_title(text)
    if updates:
        chat_store.update_chat(chat_id, **updates)
    broadcast("turn_done", {
        "chat_id": chat_id,
        "message_id": state.message_id,
        "status": status,
        "error": error,
        "title": updates.get("title"),
        "usage": usage,
        "self_check": self_check_info,
        "run": ({k: run.get(k) for k in ("run_id", "status", "stop")} if run else None),
    })
    _drain_queue(chat_id)


def begin_turn(chat: dict, *, text: str, provider_text: str,
               attachments: list[dict], user_msg: dict, lang: str = "",
               resume_run_id: str = "", lease_owner: str = "",
               run_mode: str = "interactive") -> dict:
    assistant_msg = chat_store.create_message(
        chat_id=chat["id"], role="assistant", blocks=[], status="streaming",
        parent_id=user_msg["id"],
    )
    state = _TurnState(TurnHandle(), chat["id"], assistant_msg["id"])
    state.lang = ask_card_lang(text, lang)
    ACTIVE_TURNS[chat["id"]] = state
    broadcast("turn_start", {
        "chat_id": chat["id"],
        "user_message": user_msg,
        "assistant_message": assistant_msg,
    })
    asyncio.create_task(
        _run_turn(chat, text, state, provider_text=provider_text,
                  attachments=attachments, lang=lang, resume_run_id=resume_run_id,
                  lease_owner=lease_owner, run_mode=run_mode),
        name=f"comfyart-bot-{chat['id'][:8]}",
    )
    return assistant_msg


def _drain_queue(chat_id: str) -> None:
    queue = QUEUED.get(chat_id)
    if not queue:
        QUEUED.pop(chat_id, None)
        return
    item = queue.pop(0)
    if not queue:
        QUEUED.pop(chat_id, None)
    chat = chat_store.get_chat(chat_id)
    if chat is None:
        return
    user_msg = chat_store.update_message(chat_id, item["user_msg"]["id"], status="done")
    begin_turn(chat, text=item["text"],
               provider_text=item["provider_text"],
               attachments=item["attachments"],
               lang=item.get("lang", ""),
               user_msg=user_msg or item["user_msg"],
               run_mode=item.get("run_mode") or "interactive")
