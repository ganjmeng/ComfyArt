import re

from aiohttp import web

from ..bot import get_provider, list_providers
from ..bot.providers import ProviderStatus
from . import bot_asks, chat_store
from . import bot_send as send_core
from ._common import error, json_body, request_user, routes
from .bot_turns import ACTIVE_TURNS, QUEUED, broadcast, reference_note_fields
from .settings import bot_disabled, bot_enabled, get_setting, mcp_enabled

EXTERNAL_NEEDS_MCP = "external agents need MCP: turn on MCP in Agent settings"


def _draft_local_llm_key(body: dict, url: str) -> str:
    """Resolve a draft or saved key for /local-llm/test and /models. Never returns a WaveSpeed image key to a non-WaveSpeed host."""
    import os

    from ..bot.local_llm import _API_KEY_ENV
    from .llm_key import is_wavespeed_url, llm_api_key
    from .settings import MASK

    raw_key = body.get("key")
    env = os.environ.get(_API_KEY_ENV, "")
    if env:
        return env
    if raw_key is not None and raw_key != MASK:
        key = str(raw_key).strip()
        if not key and is_wavespeed_url(url):
            return llm_api_key(url)
        return key
    return llm_api_key(url)


def _llm_status() -> dict:
    from .llm_byo import infer_llm_provider
    from .provider_admin import llm_route, llm_settings_host, llm_source
    from .settings import OFFICIAL_LLM_DISPLAY_NAME, OFFICIAL_LLM_MODEL, get_setting, official_llm_ready
    source = llm_source()
    url = str(get_setting("bot-local-llm-url") or "")
    out = {
        "source": source,
        "host": llm_settings_host() if source == "settings" else "",
        "official_model": OFFICIAL_LLM_MODEL,
        "official_display_name": OFFICIAL_LLM_DISPLAY_NAME,
        "official_ready": official_llm_ready(),
        "provider": infer_llm_provider(url, str(get_setting("llm_provider") or "")),
    }
    if source == "admin":
        route = llm_route()
        if route:
            out["url"] = route.get("base_url") or ""
            out["model"] = route.get("catalog_model") or route.get("model") or ""
        else:
            out["url"] = str(get_setting("bot-local-llm-url") or "")
            out["model"] = str(get_setting("bot-model-local-llm") or "")
    return out


@routes.get("/comfyart/bot/status")
async def bot_status(request: web.Request) -> web.Response:
    user = request_user(request)
    if not bot_enabled():
        return web.json_response({"enabled": False, "user": user, "providers": []})
    llm = _llm_status()
    refresh = request.rel_url.query.get("refresh") == "1"
    out = []
    for provider in list_providers():
        if refresh:
            provider.clear_probe_cache()
        try:
            st = await provider.probe()
        except Exception as e:
            st = ProviderStatus(available=False, detail=f"probe failed: {e}")
        caps = provider.capabilities()
        entry = {
            "id": provider.id,
            "label": provider.label,
            "available": st.available,
            "version": st.version,
            "logged_in": st.logged_in,
            "detail": st.detail,
            "stateful": caps.stateful,
            "attachments": caps.attachments,
            "branch": provider.supports_branch,
            "models": await provider.list_models(),
        }
        options = provider.model_options()
        if options:
            entry["model_options"] = options
        out.append(entry)
    return web.json_response({"enabled": True, "user": user, "providers": out, "llm": llm})


def _owned_chat(request: web.Request) -> dict:
    chat = chat_store.get_chat(request.match_info["cid"])
    if chat is None or chat["user"] != request_user(request):
        raise web.HTTPNotFound(text='{"error": "chat not found"}', content_type="application/json")
    return chat


@routes.get("/comfyart/bot/chats")
async def bot_list_chats(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    chats = chat_store.list_chats(request_user(request), request.query.get("project", ""),
                                  include_archived=request.query.get("archived") == "1")
    for c in chats:
        c["busy"] = c["id"] in ACTIVE_TURNS
    return web.json_response({"chats": chats})


@routes.post("/comfyart/bot/chats")
async def bot_create_chat(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    body = await json_body(request)
    provider_id = str(body.get("provider") or "")
    if get_provider(provider_id) is None:
        return error(f"unknown provider {provider_id!r}", 400)
    project = str(body.get("project") or "")
    if not project:
        return error("project required", 400)
    run_mode = body.get("run_mode") or "auto"
    if run_mode not in ("auto", "ask"):
        return error("run_mode must be 'auto' or 'ask'", 400)
    chat = chat_store.create_chat(user=request_user(request), project=project, provider=provider_id,
                                  title=str(body.get("title") or ""), run_mode=run_mode)
    broadcast("chat_created", {"chat": chat})
    return web.json_response({"chat": chat})


@routes.get("/comfyart/bot/chats/{cid}")
async def bot_get_chat(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    chat = _owned_chat(request)
    from . import multi_angle
    multi_angle.sync_progress(chat["id"], live=chat["id"] in ACTIVE_TURNS)
    messages = chat_store.list_messages(chat["id"])
    state = ACTIVE_TURNS.get(chat["id"])
    if state is not None:
        for m in messages:
            if m["id"] == state.message_id:
                m["blocks"] = state.blocks
    bot_asks.mark_expired_blocks(messages)
    chat["busy"] = state is not None
    return web.json_response({"chat": chat, "messages": messages})


@routes.patch("/comfyart/bot/chats/{cid}")
async def bot_update_chat(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    chat = _owned_chat(request)
    body = await json_body(request)
    run_mode = body.get("run_mode")
    if run_mode is not None and run_mode not in ("auto", "ask"):
        return error("run_mode must be 'auto' or 'ask'", 400)
    title = body.get("title")
    updated = chat_store.update_chat(
        chat["id"],
        title=str(title) if title is not None else None,
        run_mode=run_mode,
        pinned=bool(body["pinned"]) if "pinned" in body else None,
        archived=bool(body["archived"]) if "archived" in body else None,
    )
    broadcast("chat_updated", {"chat": updated})
    return web.json_response({"chat": updated})


@routes.delete("/comfyart/bot/chats/{cid}")
async def bot_delete_chat(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    await remove_chat(_owned_chat(request))
    return web.json_response({"ok": True})


async def remove_chat(chat: dict) -> None:
    QUEUED.pop(chat["id"], None)
    state = ACTIVE_TURNS.get(chat["id"])
    if state is not None:
        await get_provider(chat["provider"]).stop(state.handle)
    chat_store.delete_chat(chat["id"])
    broadcast("chat_deleted", {"chat_id": chat["id"]})


@routes.post("/comfyart/bot/chats/{cid}/send")
async def bot_send(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    chat = _owned_chat(request)
    body = await json_body(request)
    text = str(body.get("text") or "").strip()
    try:
        refs = send_core.parse_refs(body.get("refs"))
        kits = send_core.parse_kits(body.get("kits"))
        docs = send_core.parse_docs(body.get("docs"))
    except ValueError as e:
        return error(str(e), 400)
    if not text and not refs and not docs:
        return error("text, refs or docs required", 400)
    provider = get_provider(chat["provider"])
    # #219: external tools reach the canvas through the external MCP endpoint, which stays closed while the switch is off
    if provider is not None and chat["provider"] != "local-llm" and not mcp_enabled():
        return error(EXTERNAL_NEEDS_MCP, 403)
    if provider is None:
        return error(f"unknown provider {chat['provider']!r}", 400)
    can_see = provider.capabilities().attachments
    if (send_core.visual_refs(refs) or any(k["images"] for k in kits)) and not can_see:
        return error(f"{provider.label} cannot take images; pick another agent or remove the references", 400)
    raw_skill_id = body.get("skill_id")
    skill_id = raw_skill_id.strip() if isinstance(raw_skill_id, str) else ""
    skill_name = str(body.get("skill") or "").strip() or skill_id
    lang = str(body.get("lang") or "")
    notice_lang = lang if lang in ("zh", "en") else "zh"
    try:
        attachments, lines = await send_core.prepare_attachments(refs, kits, docs, page_images=can_see)
    except send_core.PlannerPixelOverflow:
        from ..bot.llm_usd_gate import user_notice
        return error(user_notice("image_too_large", notice_lang), 400)
    except send_core.ImageUnreadable:
        from ..bot.llm_usd_gate import user_notice
        return error(user_notice("unbounded_multimodal", notice_lang), 400)
    except ValueError as e:
        return error(str(e), 400)
    display_blocks = [{"type": r["kind"], "url": r["src"], "shape": r["id"],
                       **({"name": r["name"]} if r["id"].startswith("loose:") and r["name"] else {}),
                       **reference_note_fields(r)} for r in refs]
    display_blocks += [{"type": "file", "url": d["src"], "name": d["name"]} for d in docs]
    display_blocks += [{"type": "kit", "name": k["name"],
                        **({"kit_revision": k["kit_revision"]} if "kit_revision" in k else {})} for k in kits]
    # #491: display-only chip (技能创建器) — rendered like a skill chip in the bubble, not added to provider_text
    chip_name = str(body.get("chip") or "").strip()[:80]
    preset = body.get("preset")
    preset_id = send_core.parse_preset_id(preset)
    preset_prompt = send_core.parse_preset(preset)
    if skill_name:
        from ..bot.skill_output import OUTPUTS, resolve
        # Templates can change art direction without having a server output plan.
        # Keep only the selector. The client rechecks membership on Regenerate,
        # and the planner independently requires an exact catalog match.
        catalog = OUTPUTS.get(skill_id or resolve(skill_name), {}).get("presets") or {}
        client_template = (not catalog and skill_id and preset_prompt
                           and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", preset_id)
                           and preset["id"] == preset_id)
        display_blocks.append({"type": "skill", "name": skill_name,
                               **({"skill_id": skill_id} if skill_id else {}),
                               **({"preset_id": preset_id} if preset_id in catalog or client_template else {})})
    elif chip_name:
        display_blocks.append({"type": "skill", "name": chip_name})
    if text:
        display_blocks.append({"type": "text", "text": text})
    context = str(body.get("context") or "").strip()
    # Keep only the brief actually sent with this turn, never the live canvas
    # snapshot. The first block exists even for an attachment-only message.
    frame_brief = body.get("frame_brief")
    if isinstance(frame_brief, str) and frame_brief and context.endswith(f" {frame_brief}]"):
        display_blocks[0]["frame_brief"] = frame_brief
    # #364: Review default ON — flag steers Done post-image 审图思考 in AGENT_GUIDE
    review_on = get_setting("bot-enable-review") is not False
    from ..bot.ref_orientation import first_image_bytes
    provider_text = send_core.compose_provider_text(
        text, skill_name=skill_name, skill_id=skill_id, memory=str(body.get("memory") or ""),
        has_non_image_inputs=bool(docs) or any(r["kind"] != "image" for r in refs),
        lines=[*lines, *([context] if context else [])], review=review_on,
        ref_image=first_image_bytes(attachments) if skill_name else None,
        preset_prompt=preset_prompt,
        preset_id=preset_id)
    # #388: turn run_mode (interactive|unattended) — distinct from chat auto|ask
    turn_run_mode = str(body.get("run_mode") or "interactive")
    if turn_run_mode not in ("interactive", "unattended"):
        return error("run_mode must be 'interactive' or 'unattended'", 400)
    user_msg, assistant_msg = send_core.queue_or_begin(
        chat, text=text, provider_text=provider_text,
        attachments=attachments, display_blocks=display_blocks,
        lang=lang if lang in ("zh", "en") else "",
        run_mode=turn_run_mode)
    if assistant_msg is None:
        return web.json_response({"queued": True, "user_message": user_msg})
    return web.json_response({"user_message": user_msg, "assistant_message": assistant_msg})


@routes.post("/comfyart/bot/chats/{cid}/log")
async def bot_log(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    chat = _owned_chat(request)
    body = await json_body(request)
    blocks = body.get("blocks")
    if not isinstance(blocks, list):
        return error("blocks must be a list", 400)
    text = str(body.get("text") or "").strip()
    user_msg = chat_store.create_message(chat_id=chat["id"], role="user", blocks=[{"type": "text", "text": text}])
    assistant_msg = chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=blocks, parent_id=user_msg["id"])
    if not chat["title"]:
        broadcast("chat_updated", {"chat": chat_store.update_chat(chat["id"], title=" ".join(text.split())[:48])})
    broadcast("messages_logged", {"chat_id": chat["id"], "messages": [user_msg, assistant_msg]})
    return web.json_response({"messages": [user_msg, assistant_msg]})


@routes.patch("/comfyart/bot/chats/{cid}/messages/{mid}")
async def bot_patch_message(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    chat = _owned_chat(request)
    body = await json_body(request)
    if not isinstance(body.get("blocks"), list):
        return error("blocks must be a list", 400)
    state = ACTIVE_TURNS.get(chat["id"])
    if state is not None and state.message_id == request.match_info["mid"]:
        return error("message is streaming", 409)
    message = chat_store.update_message(chat["id"], request.match_info["mid"], blocks=body["blocks"])
    if message is None:
        return error("message not found", 404)
    return web.json_response({"message": message})


@routes.post("/comfyart/bot/chats/{cid}/stop")
async def bot_stop(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    chat = _owned_chat(request)
    state = ACTIVE_TURNS.get(chat["id"])
    if state is None:
        return error("no active turn", 409)
    bot_asks.cancel_chat_asks(chat["id"])
    await get_provider(chat["provider"]).stop(state.handle)
    return web.json_response({"ok": True})


@routes.post("/comfyart/bot/chats/{cid}/branch")
async def bot_branch_chat(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    chat = _owned_chat(request)
    body = await json_body(request)
    message_id = str(body.get("message_id") or "")
    if not message_id:
        return error("message_id required", 400)
    provider = get_provider(chat["provider"])
    if not provider.supports_branch:
        return error(f"{provider.label} sessions cannot be forked, so this chat cannot be branched. Start a new chat instead.", 400)
    branch = chat_store.branch_chat(chat["id"], message_id)
    if branch is None:
        return error("message not found", 404)
    broadcast("chat_created", {"chat": branch})
    return web.json_response({"chat": branch, "messages": chat_store.list_messages(branch["id"])})



@routes.get("/comfyart/bot/chats/{cid}/asks")
async def bot_list_asks(request: web.Request) -> web.Response:
    """#387: pending asks for a chat (survives process restart via AskStore)."""
    if not bot_enabled():
        return bot_disabled()
    chat = _owned_chat(request)
    asks = []
    for pending in bot_asks.list_pending_for_chat(chat["id"]):
        # A confirm card past its declared lifetime cannot be started any more.
        if bot_asks.confirm_expired(pending.spec):
            continue
        asks.append(bot_asks.pending_ask_to_block(pending))
    return web.json_response({"asks": asks})


@routes.get("/comfyart/bot/chats/{cid}/asks/{aid}/review-image")
async def bot_review_image(request: web.Request) -> web.Response:
    """Serve a pending review option only after verifying the pinned original."""
    if not bot_enabled():
        return bot_disabled()
    chat = _owned_chat(request)
    ask = bot_asks.PENDING.get(request.match_info["aid"])
    if ask is None or ask.chat_id != chat["id"]:
        return error("ask not found or already resolved", 404)
    from . import reviewed_artboard
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if reviewed_artboard.PINS in ask.spec:
        try:
            data = reviewed_artboard.preview_image(
                chat["id"], ask.spec, request.query.get("option_id", ""), request.query.get("question_id"),
            )
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=409, headers=headers)
        return web.Response(body=data, content_type="image/png", headers=headers)
    return error("artboard review not found", 404)


def _resolved_ask_blocks(blocks, ask, status, selected, other_text, answers, *, recover=False):
    updates = {"status": status}
    if status == "answered":
        updates["selected"] = selected
        if other_text:
            updates["other_text"] = other_text
        if answers is not None:
            updates["answers"] = answers
    result = list(blocks)
    for i, block in enumerate(result):
        if isinstance(block, dict) and block.get("type") == "ask" and block.get("ask_id") == ask.id:
            result[i] = {**block, **updates}
            break
    else:
        if recover:
            result.append({**ask.spec, "type": "ask", "ask_id": ask.id, **updates})
    return result


@routes.post("/comfyart/bot/chats/{cid}/asks/{aid}/answer")
async def bot_answer_ask(request: web.Request) -> web.Response:
    if not bot_enabled():
        return bot_disabled()
    chat = _owned_chat(request)
    body = await json_body(request)
    raw_selected = body.get("selected")
    if raw_selected is None:
        selected: list[str] = []
    elif isinstance(raw_selected, list):
        selected = [str(s) for s in raw_selected]
    else:
        return error("selected must be a list", 400)
    other_text = str(body.get("other_text") or "")
    ask = bot_asks.PENDING.get(request.match_info["aid"])
    if ask is None or ask.chat_id != chat["id"]:
        return error("ask not found or already resolved", 409)
    raw_answers = body.get("answers")
    answers = None
    if raw_answers is not None:
        if not isinstance(raw_answers, dict):
            return error("answers must be an object", 400)
        qs = ask.spec.get("questions") or []
        questions_by_id = {question["id"]: question for question in qs}
        records_reasons = any(question.get("collect_option_reasons") for question in qs)
        if records_reasons and len(qs) == 1:
            other_text = other_text.strip()
        answers = {}
        for qid, ans in raw_answers.items():
            if not isinstance(ans, dict):
                return error(f"answers[{qid}] must be an object", 400)
            choices = ans.get("selected")
            if choices is not None and not isinstance(choices, list):
                return error(f"answers[{qid}].selected must be a list", 400)
            entry = {"selected": [str(s) for s in (choices or [])]}
            oth = str(ans.get("other_text") or "")
            question = questions_by_id.get(qid, {})
            if question.get("collect_option_reasons"):
                oth = oth.strip()
            if oth:
                entry["other_text"] = oth
            if "option_reasons" in ans:
                try:
                    reasons = bot_asks.normalize_option_reasons(question, ans["option_reasons"])
                except ValueError as e:
                    return error(str(e), 422)
                if reasons:
                    entry["option_reasons"] = reasons
            answers[str(qid)] = entry
        # The top-level fields mirror a single question for legacy tool consumers.
        if records_reasons:
            flat = answers.get(qs[0]["id"], {}) if len(qs) == 1 else {}
            expected_selected = flat.get("selected", [])
            expected_text = flat.get("other_text", "")
            if ("selected" in body and selected != expected_selected) or (
                "other_text" in body and other_text != expected_text
            ):
                return error("answer choices do not match the submitted review", 422)
            selected, other_text = expected_selected, expected_text
        elif len(qs) == 1 and qs[0]["id"] in answers and not selected and not other_text:
            flat = answers[qs[0]["id"]]
            selected = list(flat.get("selected") or [])
            other_text = str(flat.get("other_text") or "")
    from . import reviewed_artboard
    if answers is None and ask.spec.get(reviewed_artboard.PINS) and (selected or other_text):
        questions = ask.spec["questions"]
        if len(questions) != 1:
            return error("submit answers by question for this image review", 422)
        other_text = other_text.strip()
        answers = {questions[0]["id"]: {"selected": selected}}
        if other_text:
            answers[questions[0]["id"]]["other_text"] = other_text
    try:
        bot_asks.validate_answer(ask.spec, selected, other_text, answers)
    except ValueError as e:
        return error(str(e), 422)
    try:
        reviewed_artboard.verify_answer(chat["id"], ask.spec, answers)
    except ValueError as e:
        return error(str(e), 409)
    # Snapshot before resolve pops PENDING — abandoned/restored asks have no live
    # _await_ask waiter, so this handler must update the message + broadcast.
    needs_persist = ask.abandoned or ask.future_done()
    msg_id = ask.message_id
    ask_id = ask.id
    target = chat_store.get_message(chat["id"], msg_id) if needs_persist and msg_id else None

    # AskStore is written before the streaming assistant message. After a
    # restart the UI can recover a card from /asks even if its block is absent.
    # Save ordinary answers before consuming the pending record. Approval
    # and expiry decisions still belong to resolve_confirm_answer.
    restore = (needs_persist and ask.spec.get("kind") == bot_asks.QUESTION_KIND
               and "expires_at" not in ask.spec)
    if restore:
        if target is None or target["role"] != "assistant":
            return error("question message is no longer available", 409)
        before = target["blocks"]
        blocks = _resolved_ask_blocks(before, ask, "answered", selected, other_text, answers, recover=True)
        if not chat_store.compare_message_blocks(chat["id"], msg_id, before, blocks):
            return error("question message changed, refresh and answer again", 409)

    outcome = bot_asks.resolve_confirm_answer(ask, selected, other_text or None, answers)
    if outcome == "lost":
        return error("ask not found or already resolved", 409)
    status = "expired" if outcome == "expired" else "answered"
    if target is not None:
        if not restore:
            blocks = _resolved_ask_blocks(target["blocks"], ask, status, selected, other_text, answers)
            chat_store.update_message(chat["id"], msg_id, blocks=blocks)
        payload = {
            "chat_id": chat["id"], "message_id": msg_id,
            "ask_id": ask_id, "status": status,
            "selected": selected if status == "answered" else None,
            "other_text": other_text or None,
        }
        if answers is not None and status == "answered":
            payload["answers"] = answers
        broadcast("turn_ask_resolved", payload)
    if outcome == "expired":
        from ..bot.plan_quote import EXPIRED_TEXT
        lang = "en" if str((ask.spec or {}).get("lang") or "zh") == "en" else "zh"
        return error(EXPIRED_TEXT[lang], 409)
    return web.json_response({"ok": True}, status=202)



@routes.post("/comfyart/bot/local-llm/test")
async def bot_test_local_llm(request: web.Request) -> web.Response:
    """#321: test Local LLM URL / key / model from the settings draft (no chat turn)."""
    import os

    from ..bot.local_llm import _API_KEY_ENV, test_local_llm
    from .llm_key import is_wavespeed_url, llm_api_key
    from .settings import MASK, get_setting

    body = await json_body(request)
    url = str(body["url"] if "url" in body else get_setting("bot-local-llm-url") or "").strip()
    model = str(body["model"] if "model" in body else get_setting("bot-model-local-llm") or "").strip()
    raw_key = body.get("key")
    env = os.environ.get(_API_KEY_ENV, "")
    if env:
        key = env
    elif raw_key is not None and raw_key != MASK:
        key = str(raw_key).strip()
        if not key and is_wavespeed_url(url):
            key = llm_api_key(url)
    else:
        key = llm_api_key(url)
    result = await test_local_llm(base_url=url, api_key=key, model=model)
    return web.json_response(result)



@routes.post("/comfyart/bot/local-llm/models")
async def bot_list_local_llm_models(request: web.Request) -> web.Response:
    """#877 v2: proxy GET {base}/models. Frontend must never send the user key to a third party."""
    from ..bot.local_llm import fetch_local_llm_models
    from .llm_byo import public_models_payload
    from .settings import get_setting

    body = await json_body(request)
    url = str(body["url"] if "url" in body else get_setting("bot-local-llm-url") or "").strip()
    key = _draft_local_llm_key(body, url)
    result = await fetch_local_llm_models(base_url=url, api_key=key)
    payload = public_models_payload(result)
    # Never echo a key, even if an upstream body somehow included one.
    for banned in ("key", "api_key", "authorization", "token"):
        payload.pop(banned, None)
    return web.json_response(payload)


def reap_stale_messages() -> None:

    chat_store.abort_unfinished()


# #391: continue a paused run from its server-side checkpoint. The DB lease makes it idempotent:
# of two concurrent "Continue" presses exactly one starts a turn, the other gets 409.
_CONTINUE_TEXT = {"zh": "继续", "en": "Continue"}


def request_owner_id(request: web.Request) -> str:
    """Who is asking. The local build has one owner ("local"); a hosted build resolves it from its
    auth layer here. Kept as the single place so /continue never hard-codes the owner."""
    from ..bot.run_budget import LOCAL_OWNER_ID
    return str(request.get("comfyart_owner_id") or LOCAL_OWNER_ID)


@routes.post("/comfyart/bot/runs/{rid}/continue")
async def bot_run_continue(request: web.Request) -> web.Response:
    import uuid

    from ..bot.run_budget import resolve_policy
    from .bot_turns import begin_turn
    from .providers import ensure_run_store, user_policy_layer

    if not bot_enabled():
        return bot_disabled()
    body = await json_body(request)
    lang = str(body.get("lang") or "")
    lang = lang if lang in ("zh", "en") else "zh"
    store = ensure_run_store()
    run = store.get_run(request.match_info["rid"], owner_id=request_owner_id(request))
    if run is None:
        return error("run not found", 404)
    if run["status"] != "paused":
        return error(f"run is {run['status']}, not paused", 409)
    chat = chat_store.get_chat(run["chat_id"])
    if chat is None:
        return error("chat not found", 404)
    if chat["id"] in ACTIVE_TURNS:
        return error("this chat is busy", 409)
    lease_owner = f"lease-{uuid.uuid4().hex}"
    ttl = resolve_policy(user=user_policy_layer())["lease_s"]
    if not store.acquire_lease(run["id"], lease_owner, ttl):
        return error("this run is already being continued", 409)
    user_msg = chat_store.create_message(chat_id=chat["id"], role="user",
                                         blocks=[{"type": "text", "text": _CONTINUE_TEXT[lang]}])
    assistant_msg = begin_turn(chat, text="", provider_text="", attachments=[], user_msg=user_msg,
                               lang=lang, resume_run_id=run["id"], lease_owner=lease_owner)
    return web.json_response({"run_id": run["id"], "user_message": user_msg, "assistant_message": assistant_msg})
