import asyncio
from typing import Optional

from . import chat_store
from .bot_docs import DOC_ERRORS, document_line, read_document
from .bot_media import ATTACH_MAX_COUNT, MEDIA_ERRORS, SHEET_FRAMES, ImageUnreadable, PlannerPixelOverflow, render_attachment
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


def _skill_task_hint(skill: str, text: str, ref_image: bytes | None, preset_id: str) -> str:
    """Keep the default kit available without turning a partial request into a full order."""
    from ..bot.skill_output import (
        CALL_PLAN_SKILLS, OUTPUTS, USER_RATIOS, requested_ratio_994, resolve, run_hint,
    )

    sid = resolve(skill)
    if sid not in CALL_PLAN_SKILLS:
        return run_hint(skill, text, ref_image, preset_id=preset_id)
    ratio = requested_ratio_994(text)
    if ratio and ratio not in USER_RATIOS[sid]:
        return run_hint(skill, text, ref_image, preset_id=preset_id)  # keep the refusal
    row = OUTPUTS[sid]
    # List roles, not numbered steps. A previous delivery need not be in kit order.
    roles = []
    for call in row["calls"]:
        role = call["label"].removesuffix(" " + call["ratio"])
        if not ratio:
            role += f" (width={call['width']} height={call['height']} ratio={call['ratio']})"
        roles.append(role)
    geometry = "Use the selected role's dimensions."
    if ratio:
        w, h = USER_RATIOS[sid][ratio]
        geometry = (f"Use width={w} height={h} ratio={ratio} for each requested item. "
                    "If unsupported, refuse with alternatives. Never substitute a default or switch models.")
    return (
        "Output lock: plan and quote only the requested outputs. For one asset or revision, "
        "make one call for that target. If unclear, ask before quoting. "
        f"For the full set only, deliver {row['images']} separate images. "
        f"Available roles: {', '.join(roles)}. {geometry} "
        f"Pass skill={sid!r}, count=1 and all uploaded refs per generate_image."
        + (" PROVISIONAL: default set pending visual review." if row.get("provisional") else "")
    )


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
        from ..bot.skill_output import TEMPLATE_BLOCK_END, TEMPLATE_BLOCK_START
        hint = _skill_task_hint(selected_skill, text or "", ref_image, preset_id)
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
                   lang: str = "", run_mode: str = "interactive") -> tuple[dict, Optional[dict]]:
    if chat["id"] in ACTIVE_TURNS:
        user_msg = chat_store.create_message(chat_id=chat["id"], role="user", blocks=display_blocks, status="queued")
        QUEUED.setdefault(chat["id"], []).append({
            "user_msg": user_msg,
            "text": text,
            "provider_text": provider_text,
            "attachments": attachments,
            "lang": lang,
            "run_mode": run_mode,
        })
        broadcast("message_queued", {"chat_id": chat["id"], "user_message": user_msg})
        return user_msg, None
    user_msg = chat_store.create_message(chat_id=chat["id"], role="user", blocks=display_blocks)
    assistant_msg = begin_turn(chat, text=text, provider_text=provider_text,
                               attachments=attachments, user_msg=user_msg, lang=lang,
                               run_mode=run_mode)
    return user_msg, assistant_msg
