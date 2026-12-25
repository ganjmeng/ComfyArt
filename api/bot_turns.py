import asyncio
import hashlib
import json
import logging
import re
import time
from typing import Optional

from server import PromptServer

from ..bot import BotEvent, TurnHandle, TurnRequest, get_provider
from ..bot.local_llm import (
    ask_card_lang, is_english_skill_first_prefix, localize_first_sentence,
    turn_result_from_blocks,
)
from ..bot._cli_common import resolve_comfy_mcp_argv
from ..bot.agent_host import COMFY_MCP_ALLOWED_TOOLS
from . import bot_asks, chat_store, paid_guard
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
        self.prior_thumbnails: dict[str, str] = {}
        self.last_persist = 0.0
        self.tool_started: dict[str, float] = {}
        self.run_budget: dict = {}
        self.awaiting = ""  # #418: "confirm" while a quote card waits for the user
        self.lang = ""  # #949: ask-card / reply language for the first visible sentence
        self._first_buf = ""
        self._first_flushed = False


ACTIVE_TURNS: dict[str, _TurnState] = {}

QUEUED: dict[str, list[dict]] = {}


def broadcast(event: str, payload: dict) -> None:
    PromptServer.instance.send_sync("comfyart-bot", {"event": event, **payload})


def _mcp_endpoint(chat_id: str) -> str:
    return f"http://127.0.0.1:{PromptServer.instance.port}/comfyart/mcp?bot_chat={chat_id}"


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


def reference_note_fields(record: dict) -> dict:
    """Only untouched project analysis carries a source flag. Never infer it from text."""
    notes = record.get("notes")
    if not isinstance(notes, str) or not notes.strip():
        return {}
    fields = {"notes": notes.strip()[:1000]}
    if record.get("note_source") == "analysis":
        fields["note_source"] = "analysis"
    return fields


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
            **(reference_note_fields(b) if kind == "image" else {}),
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


def _replay_uploads(rows: list[dict]) -> list[dict]:
    """Keep the newest loose:N and disambiguate earlier uploads in a read-only copy.

    History and tools derive identical labels from delivered messages.
    The current turn participates even when its parent is omitted from history.
    """
    # Queued uploads (including those aborted on restart) were never sent.
    result = [row for row in rows if row["role"] != "user" or row["status"] == "done"]
    used = {b["shape"] for row in result if row["role"] == "user" for b in row["blocks"]
            if isinstance(b.get("shape"), str)}
    latest = {}
    for i in reversed(range(len(result))):
        row = result[i]
        if row["role"] != "user":
            continue
        blocks = list(row.get("blocks") or [])
        for j in reversed(range(len(blocks))):
            block = blocks[j]
            rid = str(block.get("shape") or "")
            if block.get("type") not in ("image", "video", "audio") or not _LOOSE_ID.fullmatch(rid):
                continue
            source = (block["type"], block.get("url"))
            if latest.setdefault(rid, source) == source:
                continue
            # The browser accepts decimal loose ids. Derive one from immutable
            # message data so dropping unrelated turns does not renumber it.
            key = json.dumps([row["id"], j, rid, source]).encode()
            alias = f"loose:{int.from_bytes(hashlib.sha256(key).digest()[:8], 'big')}"
            while alias in used:
                alias += "0"
            used.add(alias)
            blocks[j] = dict(block, shape=alias)
            result[i] = dict(row, blocks=blocks)
    return result


def loose_src_map(chat_id: str, *, images_only: bool = False, history: bool = False) -> dict[str, str]:
    """Resolve aliases from messages delivered to the planner of this chat."""
    if not chat_id:
        return {}
    found: dict[str, str] = {}
    rows = chat_store.list_messages(chat_id)
    if history:
        rows = _replay_uploads(rows)
    for msg in rows:
        # A queued message has not been sent to the model. It must not replace
        # a live turn's reference after its quote card has been shown.
        if msg["role"] != "user" or msg["status"] != "done":
            continue
        for r in refs_from_blocks(msg.get("blocks") or []):
            rid, src = r.get("id") or "", r.get("src") or ""
            if not _LOOSE_ID.fullmatch(rid):
                continue
            if images_only and (r["kind"] != "image" or not src):
                # A reused alias must not fall back to an older photo.
                found.pop(rid, None)
            elif src:
                found[rid] = src
    return found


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
            srcs = loose_src_map(chat_id, history=True)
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
        note_label = ("Style analysis (automatic observation, subordinate to the brief)"
                      if r.get("note_source") == "analysis" else "User's intended use")
        notes = f" {note_label}: {json.dumps(r['notes'], ensure_ascii=False)}." if r.get("notes") else ""
        if kind == "image" and _LOOSE_ID.fullmatch(str(r.get("id") or "")):
            lines.append(
                f"[Attached image {i + 1}{label}: {target} — {src}. "
                f"Use view_canvas(ids=['{r['id']}']) for original dimensions or detail, "
                f"place_image(id='{r['id']}', ...) to place in a frame, or the id as a generation ref. "
                f"Use the returned shape id for get_canvas after placement.{notes}]")
            continue
        lines.append(
            f"[Attached {kind} {i + 1}{label}: {target} — {src}. "
            f"Use the shape id with edit tools or as a generation ref.{frames}{notes}]")
    return lines


def _remember_thumbnails(block: dict, records: list[dict], evidence: bot_asks.ThumbnailEvidence,
                         prior: dict[str, str]) -> None:
    """Index server-pinned alternatives locally. Never send rejected options to the provider."""
    answered = {r["question_id"] for r in records if r.get("selected")}
    if not answered:
        return
    for question in block["questions"]:
        if (not isinstance(question, dict) or not isinstance(question.get("id"), str)
                or question["id"] not in answered or not isinstance(question.get("options"), list)):
            continue
        for option in question["options"]:
            if not isinstance(option, dict):
                continue
            url, sid = option.get("image_url"), option.get("shape_id")
            if not isinstance(url, str) or not url or not bot_asks.valid_option_shape(sid):
                continue
            if not evidence.matches(sid, url) or prior.setdefault(url, sid) != sid:
                prior[url] = ""  # stale or conflicting pins cannot be revived by older cards


def _replay_cards(
    rows: list[dict], skip: set[str], prior: dict[str, str] | None = None,
) -> tuple[dict, dict[str, tuple[int, int]]]:
    """Only later assistant receipts may disprove a previously pinned thumbnail."""
    evidence = bot_asks.ThumbnailEvidence()
    cards = {}
    stale_before: dict[str, tuple[int, int]] = {}
    for row_index in reversed(range(len(rows))):
        row = rows[row_index]
        if row["id"] in skip or row["role"] != "assistant" or row["status"] == "queued":
            continue
        answers = []
        for index in reversed(range(len(row["blocks"]))):
            block = row["blocks"][index]
            if block.get("type") == "ask":
                stale: set[str] = set()
                records = _recorded_question_answers(block, evidence=evidence, stale=stale)
                # A reselected thumbnail may have been generated several turns earlier.
                # Keep the newest invalidated card as the cutoff, never a later replacement.
                for sid in stale:
                    stale_before.setdefault(sid, (row_index, index))
                if records and prior is not None:
                    _remember_thumbnails(block, records, evidence, prior)
                answers.extend(reversed(records))
            elif block.get("type") == "tool_result":
                evidence.read(block)
        if answers:
            cards[row["id"]] = list(reversed(answers))
    return cards, stale_before


def _recorded_question_answers(block: dict, *, evidence: bot_asks.ThumbnailEvidence | None = None,
                               stale: set[str] | None = None) -> list[dict]:
    """Only submitted design choices. A restored card has no live tool result."""
    if (block.get("type") != "ask" or block.get("kind") != bot_asks.QUESTION_KIND
            or block.get("status") != "answered" or block.get("skipped")):
        return []
    questions, answers = block.get("questions"), block.get("answers")
    if not isinstance(questions, list):
        return []
    records = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        qid, prompt = question.get("id"), question.get("prompt")
        if not isinstance(qid, str) or not isinstance(prompt, str):
            continue
        # Flat mirrors are meaningful only for a single question without a map.
        if isinstance(answers, dict):
            answer = answers.get(qid)
        elif answers is None and len(questions) == 1:
            answer = block
        else:
            continue
        if not isinstance(answer, dict):
            continue
        selected, other = answer.get("selected", []), answer.get("other_text")
        options = question.get("options", [])
        if not isinstance(selected, list) or not isinstance(options, list):
            continue
        labels = {o["id"]: o["label"] for o in options if isinstance(o, dict)
                  and isinstance(o.get("id"), str) and isinstance(o.get("label"), str)}
        if any(not isinstance(key, str) or key not in labels for key in selected):
            continue
        record = {"ask_id": block.get("ask_id"), "question_id": qid, "prompt": prompt}
        if question.get("collect_option_reasons") is True:
            # Keep rejected alternatives and their reasons with the selected one.
            raw = answer.get("option_reasons")
            reasons = raw if isinstance(raw, dict) else {}
            record["choices"] = []
            for key, label in labels.items():
                reason = reasons.get(key)
                record["choices"].append({
                    "id": key, "label": label, "selected": key in selected,
                    "reason": reason if isinstance(reason, str) and len(reason) <= 500 else None,
                })
            if question.get("reviewed_artboards"):
                from .reviewed_artboard import binding

                delivery = binding(block, block, qid)
                if delivery:
                    record["reviewed_artboard"], record["reviewed_artboard_frame_id"] = delivery
        elif selected:
            shapes = bot_asks.option_shapes(options)
            record["selected"] = [{"id": key, "label": labels[key]} for key in selected]
            for item in record["selected"]:
                key = item["id"]
                if key not in shapes:
                    continue
                sid = shapes[key]
                if evidence is not None and stale is not None:
                    source = next(o.get("image_url") for o in options if isinstance(o, dict) and o.get("id") == key)
                    if not evidence.matches(sid, source):
                        item["needs_reference_check"] = True
                        stale.add(sid)
                        continue
                item["shape_id"] = sid
        if question.get("allow_other") and isinstance(other, str) and other.strip():
            record["other_text"] = other.strip()
        if selected or "other_text" in record:
            records.append(record)
    return records


def blocks_text(blocks: list[dict], *, include_reviews: bool = True) -> str:
    """Plain text, recorded option reviews, and canonical image-ref lines."""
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
        elif kind == "ask" and include_reviews:
            for record in _recorded_question_answers(b):
                if "choices" in record:
                    parts.append("[Historical user option review; no new action or approval: "
                                 + json.dumps(record, ensure_ascii=False) + "]")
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
    return _replay_with_thumbnails(chat_id, current_message_id, {})


def _replay_with_thumbnails(chat_id: str, current_message_id: str, prior: dict[str, str]) -> list[dict]:
    rows = _replay_uploads(chat_store.list_messages(chat_id))
    current = next((r for r in rows if r["id"] == current_message_id), None)
    skip = {current_message_id}
    if current and current.get("parent_id"):
        skip.add(current["parent_id"])
    cards, stale_before = _replay_cards(rows, skip, prior)
    history = []
    for row_index, row in enumerate(rows):
        if row["id"] in skip or row["role"] not in ("user", "assistant") or row["status"] == "queued":
            continue
        # Assistant cards travel once as structured answers, outside free-text summaries.
        text = blocks_text(row["blocks"], include_reviews=False)
        refs = refs_from_blocks(row["blocks"])
        item = {"role": row["role"], "text": text}
        if refs:
            item["refs"] = refs  # #422: previous-turn image refs for fit_history
        # #234: each assistant turn records the shapes it placed and the failures,
        # so later context can keep id / type / model / prompt without the raw tool output.
        if row["role"] == "assistant":
            if answers := cards.get(row["id"]):
                item["question_answers"] = answers
            recorded = turn_result_from_blocks(row["blocks"], row_index=row_index, stale_before=stale_before)
            if recorded:
                item["result"] = recorded
        if text or item.get("result") or refs or item.get("question_answers"):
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
    history = _replay_with_thumbnails(chat_id, state.message_id, prior=state.prior_thumbnails)

    comfy_mcp_argv = _comfy_mcp_argv()
    paid_guard.begin_turn(chat_id, text=text,
                          provider_text=provider_text if provider_text is not None else text,
                          lang=lang, on_stop=paid_guard.stop_later(provider, state.handle))
    try:
        result = await provider.send(
            TurnRequest(
                chat_id=chat_id,
                user_text=provider_text if provider_text is not None else text,
                resume_token=chat.get("resume_token"),
                history=history,
                mcp_endpoint=_mcp_endpoint(chat_id),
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
    bot_asks.cancel_chat_asks(chat_id)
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
