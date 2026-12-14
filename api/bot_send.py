import asyncio
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlsplit

import folder_paths

from . import chat_store
from .bot_docs import DOC_ERRORS, document_line, read_document
from .bot_media import (ATTACH_MAX_COUNT, MEDIA_ERRORS, SHEET_FRAMES, ImageUnreadable, PlannerPixelOverflow,
                        original_still_digest, render_attachment)
from .bot_turns import (ACTIVE_TURNS, QUEUED, begin_turn, broadcast,
                        format_ref_lines)


def _strings(raw, name: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise ValueError(f"{name} must be an array of strings")
    return raw


def parse_refs(raw) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("refs must be an array")
    refs = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict) or not isinstance(item.get("src"), str):
            raise ValueError(f"refs[{i}] needs src")
        ref = {"id": str(item.get("id") or ""), "src": item["src"], "name": str(item.get("name") or ""),
               "kind": item.get("kind") if item.get("kind") in ("video", "audio") else "image",
               "transcript": str(item.get("transcript") or "")}
        notes = item.get("notes")
        if ref["kind"] == "image" and isinstance(notes, str) and notes.strip():
            ref["notes"] = notes.strip()[:1000]
        if ref["kind"] == "image" and isinstance(item.get("asset_id"), str):
            ref["asset_id"] = item["asset_id"]
        refs.append(ref)
    return refs


def parse_docs(raw) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("docs must be an array")
    docs = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict) or not isinstance(item.get("src"), str):
            raise ValueError(f"docs[{i}] needs src")
        docs.append({"src": item["src"], "name": str(item.get("name") or "document")})
    return docs


def parse_kits(raw) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("kits must be an array")
    kits = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise ValueError(f"kits[{i}] needs name")
        kits.append({"name": item["name"], "description": str(item.get("description") or ""),
                     "images": _strings(item.get("images"), f"kits[{i}].images")})
    return kits


def visual_refs(refs: list[dict]) -> list[dict]:
    return [r for r in refs if r["kind"] != "audio"]


def freeze_input_image_source(chat: dict, refs: list[dict], producer_stage: int, lang: str) -> dict | None:
    """Capture the original input referenced by this authenticated Send."""
    from ..bot.generated_choice import restore_input_source
    from ._common import view_path

    images = [ref for ref in refs if ref["kind"] == "image"]
    if not images:
        return None
    scope = dict(user=chat["user"], project=chat["project"], chat=chat["id"], producer_stage=producer_stage)
    message = ("请在本条消息中仅附加一张可用的主参考图。" if lang == "zh"
               else "Attach exactly one available source image to this message.")
    if len(images) != 1:
        return {**scope, "ambiguous": True}
    ref = images[0]
    src = ref["src"]
    parts = urlsplit(src)
    query = parse_qs(parts.query, keep_blank_values=True)
    source_type = query.get("type", ["output"])
    loose = ref["id"].startswith("loose:")
    if (parts.scheme or parts.netloc or parts.fragment or parts.path not in ("/api/view", "/view")
            or set(query) - {"filename", "type", "subfolder"} or any(len(v) != 1 for v in query.values())
            or source_type[0] not in ("input", "output", "temp") or (loose and source_type[0] != "input")):
        raise ValueError(message)
    try:
        path = Path(view_path(src)).resolve(strict=True)
        root = Path(folder_paths.get_directory_by_type(source_type[0])).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError(message)
        digest = original_still_digest(path)
    except (ValueError, OSError, TypeError, ImageUnreadable):
        raise ValueError(message) from None
    source = restore_input_source(dict(ref_id=ref["id"], shape_id="" if loose else ref["id"],
                                       asset_id="" if loose else ref.get("asset_id", ""), src=src,
                                       digest=digest, **scope))
    if source is None:
        raise ValueError(message)
    return source


async def prepare_attachments(refs: list[dict], kits: list[dict], docs: list[dict] = (),
                              page_images: bool = True) -> tuple[list[dict], list[str]]:
    attachments = []
    for r in visual_refs(refs)[:ATTACH_MAX_COUNT]:
        try:
            attachments.append(await asyncio.to_thread(render_attachment, r["src"]))
        except (ImageUnreadable, PlannerPixelOverflow):
            raise
        except MEDIA_ERRORS as e:
            raise ValueError(f"could not read {r['src']} ({e})") from e
    doc_lines = []
    for d in docs:
        try:
            text, pages, images = await asyncio.to_thread(read_document, d["src"])
        except DOC_ERRORS as e:
            raise ValueError(f"could not read {d['name']} ({e})") from e
        images = images[:max(0, ATTACH_MAX_COUNT - len(attachments))] if page_images else []
        attachments += images
        doc_lines.append(document_line(d["name"], d["src"], text, pages, len(images)))
    lines = format_ref_lines(refs, sheet_frames=SHEET_FRAMES)
    if len(visual_refs(refs)) > ATTACH_MAX_COUNT:
        lines.append(f"[Only the first {ATTACH_MAX_COUNT} visual references are attached; look at the rest with view_canvas.]")
    lines += doc_lines
    # Limit decode attempts even when an asset fails. Number only actual previews.
    attempts_left = ATTACH_MAX_COUNT - len(attachments)
    for kit in kits:
        entries = [f"[Referenced asset: {kit['description'] or kit['name']}. Pass image URLs as refs to follow them.]"]
        for src in kit["images"]:
            if not attempts_left:
                entries.append(f"  - not attached (limit): {src}")
                continue
            attempts_left -= 1
            try:
                attachments.append(await asyncio.to_thread(render_attachment, src))
            except (ImageUnreadable, PlannerPixelOverflow, *MEDIA_ERRORS):
                entries.append(f"  - could not be attached: {src}")
            else:
                entries.append(f"  - attached image {len(attachments)}: {src}")
        lines.append("\n".join(entries))
    return attachments, lines


# #978: a template prompt is short by design; cap a malformed/hostile body instead of growing the turn.
PRESET_PROMPT_MAX = 4000


def parse_preset(raw) -> str:
    """#978: the selected template's prompt from the send body ({id, prompt}); unset/invalid → ''."""
    if not isinstance(raw, dict):
        return ""
    prompt = raw.get("prompt")
    return prompt.strip()[:PRESET_PROMPT_MAX] if isinstance(prompt, str) else ""


def parse_preset_id(raw) -> str:
    """#979: the selected template id from the same send body; unset/invalid → '' (skill default)."""
    if not isinstance(raw, dict):
        return ""
    pid = raw.get("id")
    return pid.strip()[:80] if isinstance(pid, str) else ""


def compose_provider_text(text: str, *, skill_name: str = "", skill_id: str = "", memory: str = "",
                          lines: list[str] = (), review: bool | None = None,
                          has_non_image_inputs: bool = False,
                          ref_image: bytes | None = None, preset_prompt: str = "",
                          preset_id: str = "") -> str:
    # #911: a selected skill with no typed text gets a neutral, model-only line
    # (no image-content words) so the skill runs instead of a describe-and-stop.
    # Keep the original image-only prompts and never rewrite typed text.
    # Kept inside this function: some tests exec it standalone.
    # #905: ref_image is forwarded to run_hint so a before-after lock can follow the card.
    selected_skill = skill_id or skill_name
    if text:
        provider_text = text
    elif has_non_image_inputs:
        provider_text = ("Process the attached materials with the selected skill." if selected_skill
                         else "Summarize the attached materials.")
    elif selected_skill:
        provider_text = "Process the attached images with the selected skill."
    else:
        provider_text = "Look at the attached images and tell me what you see."
    if selected_skill:
        from ..bot.skill_output import TEMPLATE_BLOCK_END, TEMPLATE_BLOCK_START, run_hint
        hint = run_hint(selected_skill, text or "", ref_image, preset_id=preset_id)
        lookup_key = "id" if skill_id else "name"
        provider_text = (
            f"Use the ComfyArt skill {selected_skill!r} for this task: first call "
            f"the comfyart MCP tool skill with action='read' and "
            f"{lookup_key}={selected_skill!r}, then follow those instructions."
            + (f"\n{hint}" if hint else "")
            # #978: the template the user selected is part of this run's task, not display-only. It arrives
            # already interpolated by the client (values of this run); the base skill remains the read payload.
            + (f"\n\n{TEMPLATE_BLOCK_START}\nSelected template instructions (apply these to this run; "
               f"where they conflict with the skill's base instructions, follow the template):\n"
               f"{preset_prompt}\n{TEMPLATE_BLOCK_END}" if preset_prompt else "")
            + "\n\n"
            + provider_text)
    if lines:
        provider_text += "\n\n" + "\n".join(lines)
    if memory:
        provider_text = memory + "\n\n" + provider_text
    # #364: Agent Review (审核) — ON inserts post-image 审图思考; OFF skips it
    if review is False:
        provider_text = (
            "After wait_generation delivers images or video, confirm only count and placement. "
            "Skip visual commentary. Never present requested details as observed facts.\n\n" + provider_text
        )
    if review is not None:
        provider_text = f"[Review: {'ON' if review else 'OFF'}]\n\n" + provider_text
    return provider_text


def queue_or_begin(chat: dict, *, text: str, provider_text: str,
                   attachments: list[dict], display_blocks: list[dict],
                   lang: str = "", run_mode: str = "interactive",
                   input_image_source: dict | None = None) -> tuple[dict, Optional[dict]]:
    if chat["id"] in ACTIVE_TURNS:
        user_msg = chat_store.create_message(chat_id=chat["id"], role="user", blocks=display_blocks, status="queued")
        QUEUED.setdefault(chat["id"], []).append({
            "user_msg": user_msg,
            "text": text,
            "provider_text": provider_text,
            "attachments": attachments,
            "input_image_source": input_image_source,
            "lang": lang,
            "run_mode": run_mode,
        })
        broadcast("message_queued", {"chat_id": chat["id"], "user_message": user_msg})
        return user_msg, None
    user_msg = chat_store.create_message(chat_id=chat["id"], role="user", blocks=display_blocks)
    assistant_msg = begin_turn(chat, text=text, provider_text=provider_text,
                               attachments=attachments, user_msg=user_msg, lang=lang,
                               run_mode=run_mode, input_image_source=input_image_source)
    return user_msg, assistant_msg
