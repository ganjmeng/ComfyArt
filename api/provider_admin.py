"""Admin provider settings for image jobs and the LLM.

Nothing here runs unless an admin has saved that section. Unsaved, or saved as
the existing WaveSpeed route, the current image and LLM code paths are used
unchanged. A save affects only new tasks. Jobs already started keep the provider
they locked. Secrets stay in environment variables and are never stored or returned.

Deployment:
  COMFYART_ADMIN_USERS   comma-separated ComfyUI user ids (default: default)
  REPLICATE_API_TOKEN    Replicate, server only. Absence shows 未配置 and blocks paid calls.
  DEEPSEEK_API_KEY       Official DeepSeek, server only. Same rule.
  WAVESPEED_API_KEY      existing WaveSpeed key. This page does not collect it.
Do not put tokens in settings.json, this file, logs, or screenshots.
"""
from __future__ import annotations

import contextvars
from urllib.parse import urlparse
import json
import logging
import os
import re
import time

from aiohttp import web

from ._common import app_path, error, json_body, read_json, request_user, routes, write_json
from .provider_catalog import (
    IMAGE_CAPS,
    audit_summary,
    image_model,
    image_provider,
    llm_model,
    llm_provider,
    model_supports,
    public_image_providers,
    public_llm_providers,
)
from .replicate_image import PayloadError, prediction_body, prediction_url

log = logging.getLogger("comfyart.provider_admin")

FILE = "media_provider.json"
TICKET_TTL = 600
_llm_lock: contextvars.ContextVar = contextvars.ContextVar("comfyart_llm_lock", default=None)
_tickets: dict[str, dict] = {}
_image_orig = None
_estimate_orig = None
_quote_orig = None
_poll_orig = None
_llm_http = None
_llm_orig_send = None
_replicate_jobs: dict[str, dict] = {}
_quote_override = None  # tests only: async (model, capability, inputs) -> (price, source)


def reset_runtime() -> None:
    """Drop in-memory route tickets and idempotency locks. Does not touch saved provider config."""
    _tickets.clear()
    _replicate_jobs.clear()
    _runs.clear()
    _run_locks.clear()
    _audit.clear()
    try:
        os.remove(_confirm_path())
    except OSError:
        pass


_runs: dict[str, dict] = {}
_run_locks: dict[str, object] = {}
_audit: list[dict] = []
_confirm_user: contextvars.ContextVar[str] = contextvars.ContextVar("comfyart_confirm_user", default="")
CONFIRM_TTL = 600
CONFIRM_FILE = "confirm_tokens.json"


def bind_confirm_user(user: str):
    return _confirm_user.set(user or "")


def reset_confirm_user(token) -> None:
    _confirm_user.reset(token)


def _path() -> str:
    return app_path(FILE)


def _empty_section() -> dict:
    return {"revision": 0, "active": None, "previous": None}


def _section(value) -> dict:
    if not isinstance(value, dict):
        return _empty_section()
    try:
        revision = int(value.get("revision") or 0)
    except (TypeError, ValueError):
        revision = 0
    active = value.get("active") if isinstance(value.get("active"), dict) else None
    previous = value.get("previous") if isinstance(value.get("previous"), dict) else None
    return {"revision": max(0, revision), "active": active, "previous": previous}


def load_doc() -> dict:
    raw = read_json(_path(), {})
    if not isinstance(raw, dict):
        raw = {}
    tools = raw.get("tools") if isinstance(raw.get("tools"), dict) else {}
    return {"image": _section(raw.get("image")), "llm": _section(raw.get("llm")), "tools": tools}


def _write(doc: dict) -> None:
    write_json(_path(), doc, mode=0o600)


def admin_ids() -> set[str]:
    raw = os.environ.get("COMFYART_ADMIN_USERS", "default")
    return {part.strip() for part in raw.split(",") if part.strip()}


def require_admin(request: web.Request) -> str:
    user = request_user(request)
    if user not in admin_ids():
        raise web.HTTPForbidden(
            text=json.dumps({"error": "admin only"}),
            content_type="application/json",
        )
    return user


def _env_configured(name: str) -> bool:
    return bool(name and os.environ.get(name, "").strip())


def _wavespeed_configured() -> bool:
    from .wavespeed import key_source
    return bool(key_source()[0])


def _configured_map() -> tuple[dict[str, bool], dict[str, bool]]:
    image = {
        "wavespeed": _wavespeed_configured(),
        "replicate": _env_configured("REPLICATE_API_TOKEN"),
    }
    llm = {
        "wavespeed": True,
        "deepseek": _env_configured("DEEPSEEK_API_KEY"),
    }
    return image, llm


def _reject_secrets(body: dict) -> web.Response | None:
    blocked = {"token", "api_key", "apikey", "key", "secret", "authorization", "password"}
    found = [k for k in body if str(k).lower() in blocked or str(k).upper().endswith("_KEY") or str(k).upper().endswith("_TOKEN")]
    if found:
        return error("secrets are not accepted here; set them in the server environment", 400)
    return None


def _valid_image(active: dict | None) -> dict | None:
    if not active:
        return None
    provider_id = str(active.get("provider") or "")
    provider = image_provider(provider_id)
    if not provider:
        return None
    if provider["mode"] == "existing":
        return {"provider": "wavespeed"}
    models = active.get("models") if isinstance(active.get("models"), dict) else None
    if not models:
        return None
    cleaned = {}
    for cap in IMAGE_CAPS:
        model_id = str(models.get(cap) or "")
        model = image_model(provider_id, model_id)
        if not model or model.get("adapter") not in ("replicate_gpt_image_26",) or not model_supports(model, cap):
            return None
        cleaned[cap] = model_id
    return {"provider": provider_id, "models": cleaned}


def _valid_llm(active: dict | None) -> dict | None:
    if not active:
        return None
    provider_id = str(active.get("provider") or "")
    model_id = str(active.get("model") or "")
    model = llm_model(provider_id, model_id)
    if not model or model.get("adapter") not in ("existing", "deepseek_official"):
        return None
    if model.get("passthrough"):
        return {"provider": "wavespeed", "model": "existing"}
    if not model.get("request_model") or not (llm_provider(provider_id) or {}).get("base_url"):
        return None
    return {"provider": provider_id, "model": model_id}


def active_image() -> dict | None:
    return _valid_llm_safe(load_doc()["image"]["active"], _valid_image)


def active_llm() -> dict | None:
    return _valid_llm_safe(load_doc()["llm"]["active"], _valid_llm)


def _valid_llm_safe(active, checker):
    try:
        return checker(active)
    except Exception:
        log.warning("ignoring unreadable provider config")
        return None


def image_revision() -> int:
    return int(load_doc()["image"]["revision"])


OFFICIAL_LLM_NOT_READY = {
    "zh": "Loomi 内置模型还没就绪。请联系管理员完成服务端配置，或改用你自己的 API Key。",
    "en": "The Loomi built-in model isn't ready. Ask your admin to finish server setup, or switch to your own API key.",
}

OFFICIAL_NO_KEY_ERROR = (
    f'{OFFICIAL_LLM_NOT_READY["zh"]} / {OFFICIAL_LLM_NOT_READY["en"]}'
)

# Official default catalog / request id and display name live in settings (the defaults module).
from .settings import OFFICIAL_LLM_DISPLAY_NAME, OFFICIAL_LLM_MODEL

# #877: full user-facing lines (must match botSettings.customLlmFail* in zh.json / en.json).
_SETTINGS_FAIL = {
    "zh": {
        "host": "你设置的模型服务连接失败：连不上该地址，请检查地址是否正确、服务是否已启动",
        "auth": "你设置的模型服务拒绝了访问：请检查 API Key 是否正确、是否还有效",
        "timeout": "你设置的模型服务响应超时：服务可能繁忙或网络较慢，请稍后再试",
    },
    "en": {
        "host": "Couldn't connect to your model service. Check that the address is correct and the service is running.",
        "auth": "Your model service rejected the request. Check that your API key is correct and still valid.",
        "timeout": "Your model service took too long to respond. It may be busy or the network may be slow, so try again later.",
    },
}


def _norm_setting(value) -> str:
    return str(value or "").strip().rstrip("/")


def settings_llm_is_custom() -> bool:
    """True when the saved URL or model differs from SETTINGS_SPEC (used only to infer an empty llm_mode)."""
    from .settings import llm_values_are_custom
    return llm_values_are_custom()


def llm_settings_host() -> str:
    from .settings import get_setting
    return (urlparse(str(get_setting("bot-local-llm-url") or "").strip()).hostname or "")


def llm_source() -> str:
    """How the built-in agent picks an LLM: admin, then llm_mode, else infer from URL/model vs default.

    Never writes back. Empty llm_mode uses the old differ-from-default rule.
    llm_mode=custom uses the saved URL and model as they are (no extra has-a-custom-value check).
    """
    if active_llm() is not None:
        return "admin"
    from .settings import get_setting
    mode = str(get_setting("llm_mode") or "").strip()
    if mode == "custom":
        return "settings"
    if mode == "official":
        return "default"
    if settings_llm_is_custom():
        return "settings"
    return "default"


def settings_llm_incomplete() -> bool:
    """Custom mode with a blank URL or blank model (default WaveSpeed values are valid)."""
    if llm_source() != "settings":
        return False
    from .settings import get_setting
    url = str(get_setting("bot-local-llm-url") or "").strip()
    model = str(get_setting("bot-model-local-llm") or "").strip()
    return not url or not model


CUSTOM_LLM_NOT_SETUP = {
    "zh": "还没配好：请选择服务商并填写 API Key，再选择模型",
    "en": "Your model isn't set up yet. Choose a provider, enter your API key, then pick a model.",
}

CUSTOM_LLM_NOT_SETUP_MODEL = {
    "zh": "还没配好：请选择模型。",
    "en": "Your model isn't set up yet. Please choose a model.",
}


def settings_llm_not_setup_copy(lang: str = "") -> str:
    """Settings-page and chat copy for an incomplete custom source.

    Keep the long sentence when the URL is missing. When the URL is present
    and only the model is blank, use the short 'please choose a model' line.
    """
    from .settings import get_setting
    url = str(get_setting("bot-local-llm-url") or "").strip()
    model = str(get_setting("bot-model-local-llm") or "").strip()
    table = CUSTOM_LLM_NOT_SETUP_MODEL if url and not model else CUSTOM_LLM_NOT_SETUP
    if lang == "zh":
        return table["zh"]
    if lang == "en":
        return table["en"]
    return f'{table["zh"]} / {table["en"]}'


def _http_status_number(value) -> int | None:
    try:
        code = int(value)
    except (TypeError, ValueError):
        return None
    if 400 <= code <= 599:
        return code
    return None


def _structured_http_status(error=None, status=None) -> int | None:
    """Prefer a structured status from the provider result or exception, if present."""
    found = _http_status_number(status)
    if found is not None:
        return found
    if error is None:
        return None
    for attr in ("status", "status_code", "http_status"):
        found = _http_status_number(getattr(error, attr, None))
        if found is not None:
            return found
    return None


# Only read a status when it sits next to HTTP / status / status_code (not a bare port like :443).
_HTTP_STATUS_RE = re.compile(r"(?:http(?:/\d+\.\d+)?|status_code|status)\s*[=:/]?\s*(\d{3})", re.IGNORECASE)


def _settings_fail_http_status(error: str | BaseException | None = None, status: int | None = None) -> int | None:
    """HTTP 4xx/5xx from a structured status, or from text next to HTTP / status / status_code."""
    found = _structured_http_status(error, status)
    if found is not None:
        return found
    text = _error_text(error)
    for m in _HTTP_STATUS_RE.finditer(text):
        found = _http_status_number(m.group(1))
        if found is not None:
            return found
    return None


def _error_text(error: str | BaseException | None) -> str:
    if isinstance(error, BaseException):
        return (str(error) or type(error).__name__ or "")
    return error or ""


def _settings_fail_reason(error: str | BaseException | None, status: int | None = None) -> str | None:
    """Map a settings-source connection failure to host / auth / timeout / http. None if it is some other error."""
    text = _error_text(error).lower()
    if not text:
        return None
    code = _settings_fail_http_status(error, status)
    if code in (401, 403):
        return "auth"
    if code is not None:
        return "http"
    if any(k in text for k in ("timeout", "timed out", "超时")):
        return "timeout"
    if any(k in text for k in ("401", "403", "unauthorized", "forbidden", "invalid api", "authentication", "鉴权")):
        return "auth"
    # Never count "http ", "429" or "5xx" as host-unreachable; those belong to the HTTP-n service line.
    if any(k in text for k in (
        "cannot connect", "connecterror", "clientconnector", "connection refused",
        "name or service not known", "nodename nor servname", "network is unreachable",
        "unreachable", "ssl", "connection reset", "主机连不上",
        "server disconnected", "clienterror", "网络中断", "network dropped", "network error",
    )):
        return "host"
    return None


def settings_llm_fail_copy(error: str | BaseException | None, lang: str = "", status: int | None = None) -> str | None:
    """#877: never silently switch; return the failure copy + one reason, or None if this is not a connect fail."""
    reason = _settings_fail_reason(error, status)
    if not reason:
        return None
    code = _settings_fail_http_status(error, status)
    if reason == "http" and code is not None:
        zh_line = f"你设置的模型服务返回了错误（HTTP {code}），请检查模型名是否正确，或稍后再试"
        en_line = (
            f"Your model service returned an error (HTTP {code}). "
            "Check the model name, or try again later."
        )
    else:
        zh_line = _SETTINGS_FAIL["zh"][reason]
        en_line = _SETTINGS_FAIL["en"][reason]
    if lang == "zh":
        return zh_line
    if lang == "en":
        return en_line
    return f"{zh_line} / {en_line}"


def llm_model_override() -> str | None:
    """Model id for a new turn. None keeps the existing settings model."""
    route = llm_route()
    if not route:
        return None
    return str(route.get("model") or "") or None


def _llm_choice(active: dict | None) -> dict | None:
    """Admin section first; else custom settings (leave URL/model alone); else official DeepSeek."""
    if active is not None:
        return active
    if llm_source() == "settings":
        return None
    return {"provider": "deepseek", "model": OFFICIAL_LLM_MODEL}


def llm_route(active: dict | None = None) -> dict | None:
    """Resolved official route, or None when settings/WaveSpeed must be left alone."""
    if active is None:
        active = _llm_choice(active_llm())
    else:
        active = _valid_llm(active)
    if not active or active.get("provider") == "wavespeed":
        return None
    provider = llm_provider(active["provider"])
    model = llm_model(active["provider"], active["model"])
    if not provider or not model or model.get("passthrough"):
        return None
    return {
        "provider": provider["id"],
        "model": model["request_model"],
        "catalog_model": model["id"],
        "base_url": str(provider.get("base_url") or "").rstrip("/"),
        "secret_env": provider.get("secret_env") or "",
        "adapter": model.get("adapter") or "",
        "passthrough": False,
        "quote": model.get("quote") or "unknown",
    }


def adapt_llm_body(body: dict | None, url: str) -> dict | None:
    """Official DeepSeek defaults thinking on when the field is omitted.

    Ordinary agent turns still set an explicit disabled value so they keep the
    documented non-thinking cap. A body that already enables thinking is left
    unchanged. Assistant history echoes canonical reasoning_content when present.
    Streaming stays off: the agent reads one JSON body. This is not a drop-in conversion.
    """
    lock = _llm_lock.get()
    if not lock or lock.get("passthrough") or not isinstance(body, dict):
        return body
    if not str(url).rstrip("/").endswith("/chat/completions"):
        return body
    adapted = dict(body)
    adapted.setdefault("thinking", {"type": "disabled"})
    if adapted.get("stream") is True:
        adapted["stream"] = False
    return adapted


def _public_state() -> dict:
    doc = load_doc()
    image_on, llm_on = _configured_map()
    image_active = _valid_image(doc["image"]["active"])
    llm_active = _valid_llm(doc["llm"]["active"])
    return {
        "admin": True,
        "image": {
            "saved": image_active is not None,
            "revision": doc["image"]["revision"],
            "active": image_active,
            "ignored": doc["image"]["active"] is not None and image_active is None,
            "can_restore": doc["image"]["previous"] is not None or image_active is not None,
            "providers": public_image_providers(image_on),
        },
        "llm": {
            "saved": llm_active is not None,
            "revision": doc["llm"]["revision"],
            "active": llm_active,
            "effective": llm_route(),
            "source": llm_source(),
            "ignored": doc["llm"]["active"] is not None and llm_active is None,
            "can_restore": doc["llm"]["previous"] is not None or (llm_active is not None and doc["llm"]["revision"] > 0),
            "providers": public_llm_providers(llm_on),
            "probe": "off",
        },
        "audit": {
            "summary": {
                "checked_at": audit_summary()["checked_at"],
                "model_counts": audit_summary()["model_counts"],
                "models_listed": audit_summary()["models_listed"],
                "capabilities": audit_summary()["capabilities"],
            },
            "note": {
                "zh": "未核实不是不支持。没接通的工具保持原来的 WaveSpeed。",
                "en": "Unverified is not unsupported. Tools that are not wired stay on WaveSpeed.",
            },
        },
        "tools": _tools_view(),
        "policy": {
            "fallback_default": False,
            "max_attempts": "primary once, then one backup",
            "eligible": ["not_accepted", "auth", "balance", "rate_limit", "unsupported"],
            "human": ["unknown", "accepted", "safety", "invalid_params", "confirm", "price", "incompatible"],
        },
    }


def _save_section(name: str, active: dict | None) -> dict:
    doc = load_doc()
    section = doc[name]
    section["previous"] = section["active"]
    section["active"] = active
    section["revision"] = int(section["revision"]) + 1
    doc[name] = section
    _write(doc)
    return _public_state()


def _restore_section(name: str) -> dict:
    doc = load_doc()
    section = doc[name]
    current = section["active"]
    section["active"] = section["previous"]
    section["previous"] = current
    section["revision"] = int(section["revision"]) + 1
    doc[name] = section
    _write(doc)
    return _public_state()


def _issues_image(body: dict) -> list[str]:
    provider_id = str(body.get("provider") or "")
    provider = image_provider(provider_id)
    if not provider:
        return ["unknown image provider"]
    if provider["mode"] == "existing":
        return []
    models = body.get("models") if isinstance(body.get("models"), dict) else {}
    issues = []
    for cap in IMAGE_CAPS:
        cap_info = (provider.get("capabilities") or {}).get(cap) or {}
        if cap_info.get("supported") is False:
            issues.append(f"{cap} is not supported on {provider_id}")
            continue
        model = image_model(provider_id, str(models.get(cap) or ""))
        if not model:
            issues.append(f"{cap} needs a catalog model")
        elif not model_supports(model, cap):
            issues.append(f"{model['id']} does not support {cap}")
        elif model.get("adapter") != "replicate_gpt_image_26":
            issues.append(f"{model['id']} has no implemented adapter")
    return issues


def _issues_llm(body: dict) -> list[str]:
    model = llm_model(str(body.get("provider") or ""), str(body.get("model") or ""))
    if not model:
        return ["unknown llm provider or model"]
    if model.get("adapter") not in ("existing", "deepseek_official"):
        return ["that model has no implemented adapter"]
    return []


@routes.get("/comfyart/provider-admin")
async def get_provider_admin(request: web.Request) -> web.Response:
    require_admin(request)
    return web.json_response(_public_state())


@routes.put("/comfyart/provider-admin/image")
async def put_image_provider(request: web.Request) -> web.Response:
    require_admin(request)
    body = await json_body(request)
    blocked = _reject_secrets(body)
    if blocked:
        return blocked
    issues = _issues_image(body)
    if issues:
        return web.json_response({"error": "invalid image provider", "issues": issues}, status=400)
    active = {"provider": "wavespeed"} if body.get("provider") == "wavespeed" else {
        "provider": body["provider"],
        "models": {cap: str(body["models"][cap]) for cap in IMAGE_CAPS},
    }
    state = _save_section("image", active)
    log.info("image provider saved provider=%s revision=%s", active["provider"], state["image"]["revision"])
    return web.json_response(state)


@routes.post("/comfyart/provider-admin/image/restore")
async def restore_image_provider(request: web.Request) -> web.Response:
    require_admin(request)
    state = _restore_section("image")
    log.info("image provider restored revision=%s", state["image"]["revision"])
    return web.json_response(state)


@routes.put("/comfyart/provider-admin/llm")
async def put_llm_provider(request: web.Request) -> web.Response:
    require_admin(request)
    body = await json_body(request)
    blocked = _reject_secrets(body)
    if blocked:
        return blocked
    issues = _issues_llm(body)
    if issues:
        return web.json_response({"error": "invalid llm provider", "issues": issues}, status=400)
    provider = str(body["provider"])
    model = str(body["model"])
    # Gap 4: no-key draft — DeepSeek may be edited in UI, but activate/save requires DEEPSEEK_API_KEY.
    if provider == "deepseek" and not _env_configured("DEEPSEEK_API_KEY"):
        return web.json_response({"error": "needs_key", "saved": False, "activated": False}, status=409)
    active = {"provider": provider, "model": model}
    state = _save_section("llm", active)
    log.info("llm provider saved provider=%s model=%s revision=%s", active["provider"], active["model"], state["llm"]["revision"])
    return web.json_response(state)


@routes.post("/comfyart/provider-admin/llm/restore")
async def restore_llm_provider(request: web.Request) -> web.Response:
    require_admin(request)
    state = _restore_section("llm")
    log.info("llm provider restored revision=%s", state["llm"]["revision"])
    return web.json_response(state)


def _refs(inputs: dict) -> list:
    images = inputs.get("images") if isinstance(inputs.get("images"), list) else []
    refs = inputs.get("refs") if isinstance(inputs.get("refs"), list) else []
    return [v for v in [inputs.get("image"), inputs.get("base"), *images, *refs] if v]


def capability_of(inputs: dict) -> str | None:
    """Image capabilities this settings page is allowed to move. Everything else stays put."""
    if not isinstance(inputs, dict) or inputs.get("custom") or isinstance(inputs.get("scenes"), list):
        return None
    if inputs.get("paste") is not None or inputs.get("feature") in {"move_object", "mockup_surface"}:
        return None
    raw = str(inputs.get("feature") or "")
    if raw and raw not in {"text_to_image", "image_edit", "generate_image", "edit_image"}:
        return None
    from .wavespeed import feature_of
    mapped = feature_of(raw) or raw
    if mapped not in {"text_to_image", "image_edit"}:
        return None
    fmt = ""
    params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
    fmt = str(params.get("output_format") or inputs.get("output_format") or "").lower()
    if fmt == "svg":
        return None
    from . import gif_image
    gif = gif_image.requests_gif(inputs)
    refs = _refs(inputs)
    if gif and refs:
        return "reference_gif"
    if gif:
        return "text_to_gif"
    if refs:
        return "image_edit"
    return "text_to_image"


def _fingerprint(inputs: dict) -> str:
    params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
    payload = {
        "feature": str(inputs.get("feature") or ""),
        "fmt": str(params.get("output_format") or inputs.get("output_format") or "").lower(),
        "has_image": bool(_refs(inputs)),
        "model": str(inputs.get("model") or ""),
        "w": inputs.get("width"),
        "h": inputs.get("height"),
        "frames": params.get("frame_count", inputs.get("frame_count")),
        "ms": params.get("frame_duration_ms", inputs.get("frame_duration_ms")),
        "prompt": str(inputs.get("prompt") or ""),
    }
    return json.dumps(payload, sort_keys=True, default=str)


def decide_image(inputs: dict) -> dict:
    active = active_image()
    if not active or active.get("provider") == "wavespeed":
        return {"passthrough": True, "revision": image_revision()}
    cap = capability_of(inputs)
    if not cap:
        return {"passthrough": True, "revision": image_revision()}
    model_id = str((active.get("models") or {}).get(cap) or "")
    model = image_model("replicate", model_id)
    if not model or not model_supports(model, cap):
        return {"passthrough": False, "unsupported": True, "capability": cap, "revision": image_revision(),
                "provider": "replicate", "model": model_id}
    return {
        "passthrough": False,
        "unsupported": False,
        "provider": "replicate",
        "model": model_id,
        "capability": cap,
        "revision": image_revision(),
        "quote": "unknown",
    }


def _remember(inputs: dict, decision: dict) -> None:
    _tickets[_fingerprint(inputs)] = {**decision, "at": time.time(), "fp": _fingerprint(inputs)}


def _route_changed(inputs: dict, decision: dict) -> bool:
    ticket = _tickets.get(_fingerprint(inputs))
    if not ticket or time.time() - float(ticket.get("at") or 0) > TICKET_TTL:
        return False
    if int(ticket.get("revision") or 0) == int(decision.get("revision") or 0):
        return False
    return not (ticket.get("passthrough") and decision.get("passthrough"))


async def _quote_status(decision: dict, inputs: dict):
    if _quote_override is not None:
        return await _quote_override(decision.get("model"), decision.get("capability"), inputs)
    return None, "unknown"


def _estimate_body(decision: dict) -> dict:
    from .wavespeed import confirm_usd
    return {
        "price": None,
        "currency": "USD",
        "source": "unpriced",
        "confirm_usd": confirm_usd(),
        "confirm": True,
        "quote_status": "unknown",
        "provider": decision.get("provider"),
        "model": decision.get("model"),
        "capability": decision.get("capability"),
        "blocked": "needs_user_confirm",
        "billing": "token_no_cap",
    }


def _confirm_path() -> str:
    return app_path(CONFIRM_FILE)


def _billable_digest(decision: dict, inputs: dict) -> str:
    """Hash every input that can change a Replicate bill. The token is not this hash."""
    import hashlib
    params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}

    def pick(key: str):
        return params.get(key, inputs.get(key))

    images = []
    for key in ("image", "base", "mask"):
        if inputs.get(key):
            images.append(str(inputs.get(key)))
    for key in ("images", "refs"):
        values = inputs.get(key)
        if isinstance(values, list):
            images.extend(str(v) for v in values if v)
    payload = {
        "user": _confirm_user.get() or "",
        "tool": decision.get("tool"),
        "provider": decision.get("provider"),
        "model": decision.get("model"),
        "revision": decision.get("revision"),
        "capability": decision.get("capability"),
        "prompt": str(inputs.get("prompt") or ""),
        "fmt": str(pick("output_format") or ""),
        "quality": str(pick("quality") or ""),
        "complexity": str(pick("complexity") or ""),
        "frames": pick("frame_count"),
        "frame_ms": pick("frame_duration_ms"),
        "count": pick("number_of_images") if pick("number_of_images") is not None else pick("count"),
        "aspect": str(pick("aspect_ratio") or pick("ratio") or ""),
        "background": str(pick("background") or ""),
        "moderation": str(pick("moderation") or ""),
        "w": inputs.get("width"),
        "h": inputs.get("height"),
        "images": images,
    }
    raw = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def _mutate_tokens(change):
    import fcntl
    path = _confirm_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    os.chmod(path, 0o600)
    with os.fdopen(fd, "r+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            raw = handle.read()
            data = json.loads(raw) if raw.strip() else {}
            if not isinstance(data, dict):
                data = {}
            result = change(data)
            handle.seek(0)
            handle.truncate()
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
            return result
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _issue_confirm(decision: dict, inputs: dict) -> str:
    import secrets
    token = secrets.token_urlsafe(32)
    digest = _billable_digest(decision, inputs)

    def add(data: dict):
        now = time.time()
        for key, row in list(data.items()):
            if not isinstance(row, dict) or row.get("used") or float(row.get("exp") or 0) <= now:
                data.pop(key, None)
        data[token] = {
            "user": _confirm_user.get() or "",
            "tool": decision.get("tool"),
            "provider": decision.get("provider"),
            "model": decision.get("model"),
            "revision": decision.get("revision"),
            "digest": digest,
            "exp": now + CONFIRM_TTL,
            "used": False,
        }
        return token

    return _mutate_tokens(add)


def _take_confirm(token: str, decision: dict, inputs: dict) -> bool:
    """Mark one matching token used. A second caller, even in another process, gets False."""
    digest = _billable_digest(decision, inputs)
    user = _confirm_user.get() or ""

    def take(data: dict):
        row = data.get(token)
        if not isinstance(row, dict) or row.get("used"):
            return False
        if float(row.get("exp") or 0) <= time.time():
            return False
        if row.get("user") != user or row.get("digest") != digest:
            return False
        if row.get("tool") != decision.get("tool") or row.get("provider") != decision.get("provider"):
            return False
        if row.get("model") != decision.get("model") or row.get("revision") != decision.get("revision"):
            return False
        row["used"] = True
        return True

    return bool(token) and _mutate_tokens(take)


def _known_quote(price, source: str) -> bool:
    return source == "quote" and isinstance(price, (int, float)) and not isinstance(price, bool)


def _reject_still_gif(inputs: dict) -> None:
    """Still + GIF is refused on every provider path before quote or POST."""
    from . import gif_image
    from .wavespeed import WaveSpeedError
    if isinstance(inputs, dict) and gif_image.requests_gif(inputs) and gif_image.has_still(inputs):
        raise WaveSpeedError(gif_image.refusal_text(), 400, kind="gifStillUnsupported")


def _prepare_gif_inputs(inputs: dict) -> dict:
    """Clamp GIF frames onto the request the confirm and Replicate POST will share."""
    from . import gif_image
    if not isinstance(inputs, dict) or not gif_image.requests_gif(inputs):
        return inputs
    return gif_image.route_gif(dict(inputs))


def _gif_tier_label(inputs: dict) -> str:
    params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
    count = params.get("frame_count", inputs.get("frame_count"))
    ms = params.get("frame_duration_ms", inputs.get("frame_duration_ms"))
    parts = ["GIF"]
    if count not in (None, ""):
        parts.append(f"{count}f")
    if ms not in (None, ""):
        parts.append(f"{ms}ms")
    return " · ".join(parts)


def _estimate_gif_body(inputs: dict) -> dict | None:
    if not inputs.get("gif_route"):
        return None
    params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
    return {
        "output_format": "gif",
        "frame_count": params.get("frame_count"),
        "frame_duration_ms": params.get("frame_duration_ms"),
        "priced_as": "still",
    }


async def _replicate_execute(decision: dict, inputs: dict) -> str:
    from .tool_routing import ELIGIBLE, classify_failure
    from .wavespeed import WaveSpeedError, _gif_confirm, _handoff_local_usage, feature_of
    if decision.get("unsupported"):
        raise WaveSpeedError("这个能力没有已实现的 Replicate 路由，未发送请求", 400, kind="unsupported")
    if not _env_configured("REPLICATE_API_TOKEN"):
        raise WaveSpeedError("Replicate 未配置 REPLICATE_API_TOKEN，未发送请求", 400, kind="provider_unconfigured")
    _reject_still_gif(inputs)
    if decision.get("capability") in {"text_to_gif", "reference_gif"}:
        inputs = _prepare_gif_inputs(inputs)
    price, source = await _quote_status(decision, inputs)
    if not _known_quote(price, source):
        presented = str(inputs.get("confirm_token") or "")
        if not _take_confirm(presented, decision, inputs):
            issued = _issue_confirm(decision, inputs)
            err = WaveSpeedError(
                "这次没有可核对的封顶价。确认只表示同意按实际用量计费，不确认就不会发送。",
                409, unpriced=True, kind="confirm",
                tier=_gif_tier_label(inputs) if inputs.get("gif_route") else "",
                model=str(decision.get("model") or ""),
                gif=_gif_confirm(inputs),
                gif_note=str(inputs.get("gif_note") or ""),
            )
            err.confirm_token = issued
            raise err
        price = None
    try:
        body = prediction_body(decision["capability"], inputs)
    except PayloadError as e:
        raise WaveSpeedError(str(e), 400, kind="unsupported") from e
    if decision["capability"] == "reference_gif" and not (body.get("input") or {}).get("input_images"):
        raise WaveSpeedError("参考图 GIF 缺少 input_images，未发送", 400, kind="unsupported")
    url = prediction_url(decision["model"])
    token = os.environ.get("REPLICATE_API_TOKEN", "").strip()
    local_usage = _handoff_local_usage(feature_of(str(inputs.get("feature") or "")))
    try:
        prediction_id = await _post_prediction(url, body, token)
    except TimeoutError as e:
        from . import gen_ledger
        gen_ledger.record_failure(None, "replicate", decision["model"], "submit timeout", kind="unknown", feature=decision["capability"])
        raise WaveSpeedError("Replicate 提交超时，状态未知，没有改走其他供应商", 504, kind="unknown") from e
    except Exception as exc:
        if local_usage is not None and classify_failure(exc) in ELIGIBLE | {"safety", "invalid_params"}:
            # Only a known rejection may reopen the command for an eligible backup.
            local_usage.phase = "checking"
        raise
    if local_usage is not None:
        local_usage.phase = "accepted"
    from . import gen_ledger
    gen_ledger.record_submit(
        prediction_id, "replicate", decision["model"], decision["capability"],
        float(price) if _known_quote(price, source) else None,
    )
    _replicate_jobs[prediction_id] = {
        "provider": "replicate", "model": decision["model"], "capability": decision["capability"],
        "revision": decision["revision"], "started": time.time(),
    }
    log.info("replicate task %s submitted model=%s capability=%s", prediction_id, decision["model"], decision["capability"])
    return prediction_id


async def _post_prediction(url: str, body: dict, token: str) -> str:
    import aiohttp
    from .wavespeed import WaveSpeedError
    if os.environ.get("COMFYART_REPLICATE_DRY_RUN") == "1":
        return "dry-run-no-network"
    timeout = aiohttp.ClientTimeout(total=60)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, json=body, headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }) as res:
                text = await res.text()
                if res.status == 429:
                    raise WaveSpeedError("Replicate 限流，请稍后再试。没有自动改走其他供应商", 429, kind="rate_limit")
                if res.status >= 400:
                    log.warning("replicate prediction failed status=%s", res.status)
                    raise WaveSpeedError(f"Replicate 拒绝了请求 (HTTP {res.status})，没有改走其他供应商", res.status, kind="failed")
                try:
                    data = json.loads(text) if text else {}
                except ValueError:
                    data = {}
    except WaveSpeedError:
        raise
    except RouteFailure:
        raise
    except TimeoutError:
        raise
    except Exception as e:
        log.warning("replicate prediction transport %s", type(e).__name__)
        raise WaveSpeedError("Replicate 提交失败，状态未知，没有改走其他供应商", 502, kind="unknown") from e
    prediction_id = str((data or {}).get("id") or "")
    if not prediction_id:
        raise WaveSpeedError("Replicate 没有返回任务 id，没有重试", 502, kind="unknown")
    return prediction_id


def _tool_record(tool_id: str) -> dict:
    raw = (load_doc().get("tools") or {}).get(tool_id)
    if not isinstance(raw, dict):
        return {"revision": 0, "active": None, "previous": None, "draft": None}
    active = raw.get("active") if isinstance(raw.get("active"), dict) else None
    previous = raw.get("previous") if isinstance(raw.get("previous"), dict) else None
    draft = raw.get("draft") if isinstance(raw.get("draft"), dict) else None
    try:
        revision = int(raw.get("revision") or 0)
    except (TypeError, ValueError):
        revision = 0
    return {"revision": revision, "active": active, "previous": previous, "draft": draft}


def _tools_view() -> list[dict]:
    from .tool_routing import TOOLS, public_choices
    key_ok = _env_configured("REPLICATE_API_TOKEN")
    rows = []
    for tool in TOOLS:
        rec = _tool_record(tool["id"])
        active = rec["active"]
        gif_tool = tool["id"] == "to_gif"
        if active:
            primary = active.get("primary") or {"provider": "wavespeed", "model": "existing"}
            source = "saved"
        elif gif_tool:
            primary = {"provider": "replicate", "model": "openai/gpt-image-2.6-flare"}
            source = "default"
        else:
            primary = {"provider": "wavespeed", "model": "existing"}
            source = "default"
        replicate = primary.get("provider") == "replicate"
        if replicate and not key_ok:
            blocked = "needs_key"
        elif replicate:
            blocked = "needs_user_confirm"
        else:
            blocked = ""
        rows.append({
            "id": tool["id"],
            "group": tool["group"],
            "label": tool["label"],
            "blurb": tool["blurb"],
            "connected": bool(tool["caps"]),
            "active": active,
            "draft": rec["draft"],
            "revision": rec["revision"],
            "can_restore": rec["previous"] is not None or active is not None,
            "choices": public_choices(tool),
            "key_ok": key_ok,
            "usable": not replicate,
            "blocked": blocked,
            "gif_default": {"provider": "replicate", "model": "openai/gpt-image-2.6-flare"} if tool["id"] in {"to_gif", "generate_image"} and not active else None,
            "effective": {
                "provider": primary.get("provider") or "wavespeed",
                "model": primary.get("model") or "existing",
                "source": source,
                "fallback": bool((active or {}).get("fallback")),
                "backup": (active or {}).get("backup"),
            },
        })
    return rows


def _gif_replicate_model(inputs: dict) -> str:
    """Same 2.6 family the GIF path already picks. Unnamed stays flare. Never 2.5."""
    from .gif_image import pick_t2i
    picked = pick_t2i(str(inputs.get("model") or ""))
    if "sunburst" in picked:
        return "openai/gpt-image-2.6-sunburst"
    return "openai/gpt-image-2.6-flare"


def _default_gif_route(tool: str | None, inputs: dict, revision: int) -> dict | None:
    """Pure text GIF defaults to Replicate 2.6. Still+GIF is refused, never reference_gif."""
    from .tool_routing import capability_for
    if tool not in {"to_gif", "generate_image"}:
        return None
    cap = capability_for(tool, inputs)
    # Still+GIF is refused before quote/POST; default never opens reference_gif.
    if cap != "text_to_gif":
        return None
    return {
        "passthrough": False,
        "tool": tool,
        "revision": revision,
        "primary": {"provider": "replicate", "model": _gif_replicate_model(inputs)},
        "backup": None,
        "fallback": False,
        "capability": cap,
        "source": "default",
    }


def _snapshot(inputs: dict) -> dict:
    from .tool_routing import capability_for, tool_of
    params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
    fmt = str(params.get("output_format") or inputs.get("output_format") or "").lower()
    tool = tool_of(inputs)
    if fmt == "svg":
        return {"passthrough": True, "tool": tool, "revision": 0}
    rec = _tool_record(tool) if tool else {"revision": 0, "active": None}
    active = rec.get("active")
    if not tool or not active:
        gif = _default_gif_route(tool, inputs, int(rec.get("revision") or 0))
        if gif:
            return gif
        return {"passthrough": True, "tool": tool, "revision": rec.get("revision") or 0}
    return {
        "passthrough": False,
        "tool": tool,
        "revision": rec["revision"],
        "primary": active["primary"],
        "backup": active.get("backup"),
        "fallback": bool(active.get("fallback")),
        "capability": capability_for(tool, inputs),
    }


def _note(route: dict, *, fallback: bool, kind: str, task: str | None) -> None:
    row = {
        "tool": route.get("tool"),
        "primary": route.get("primary"),
        "backup": route.get("backup"),
        "fallback_used": fallback,
        "reason": kind,
        "task_id": task,
    }
    _audit.append(row)
    if len(_audit) > 50:
        del _audit[:-50]
    log.info("route tool=%s fallback=%s reason=%s task=%s", row["tool"], fallback, kind, task or "-")


async def _quote_endpoint(ep: dict, inputs: dict, cap: str | None):
    if _quote_override is not None:
        return await _quote_override(ep.get("model"), cap, inputs)
    if ep.get("provider") == "wavespeed" and _quote_orig is not None:
        return await _quote_orig(str(inputs.get("model") or ""), inputs)
    return None, "unknown"


async def _prices_allow(route: dict, inputs: dict, cap: str | None) -> bool:
    primary_price, primary_src = await _quote_endpoint(route["primary"], inputs, cap)
    backup_price, backup_src = await _quote_endpoint(route["backup"], inputs, cap)
    if primary_src != "quote" or backup_src != "quote":
        return False
    if isinstance(primary_price, bool) or isinstance(backup_price, bool):
        return False
    if not isinstance(primary_price, (int, float)) or not isinstance(backup_price, (int, float)):
        return False
    return float(backup_price) <= float(primary_price)


async def _call_endpoint(ep: dict, inputs: dict, cap: str | None, orig, route: dict):
    from .tool_routing import RouteFailure
    if ep.get("provider") == "wavespeed":
        return await orig(inputs)
    if not cap:
        raise RouteFailure("unsupported", "这次请求不在该工具已接通的能力里")
    return await _replicate_execute({
        "provider": "replicate", "model": ep["model"], "capability": cap,
        "revision": route.get("revision"), "tool": route.get("tool"),
    }, inputs)


def _stop(kind: str):
    from .tool_routing import explain
    from .wavespeed import WaveSpeedError
    return WaveSpeedError(explain(kind), 409 if kind == "route_changed" else 400, kind=kind)


async def _execute_route(route: dict, inputs: dict, orig):
    from .tool_routing import BY_ID, ELIGIBLE, backup_ok, classify_failure
    cap = route.get("capability")
    try:
        task = await _call_endpoint(route["primary"], inputs, cap, orig, route)
        _note(route, fallback=False, kind="primary", task=str(task))
        return task
    except Exception as exc:
        if getattr(exc, "kind", "") == "local_usage_unavailable":
            raise  # An expired Local command must stop before any other route is tried.
        kind = classify_failure(exc)
        if kind == "confirm":
            _note(route, fallback=False, kind=kind, task=None)
            raise
        if kind == "accepted" and getattr(exc, "task_id", None):
            _note(route, fallback=False, kind=kind, task=exc.task_id)
            return exc.task_id
        backup = route.get("backup")
        if not route.get("fallback") or not backup:
            _note(route, fallback=False, kind=kind, task=getattr(exc, "task_id", None))
            raise
        if kind not in ELIGIBLE:
            _note(route, fallback=False, kind=kind, task=getattr(exc, "task_id", None))
            raise _stop(kind) from exc
        tool = BY_ID[route["tool"]]
        if not backup_ok(tool, backup["provider"], backup["model"], cap):
            _note(route, fallback=False, kind="incompatible", task=None)
            raise _stop("incompatible") from exc
        if not await _prices_allow(route, inputs, cap):
            _note(route, fallback=False, kind="price", task=None)
            raise _stop("price") from exc
        task = await _call_endpoint(backup, inputs, cap, orig, route)
        _note(route, fallback=True, kind=kind, task=str(task))
        return task


async def dispatch_submit(inputs, orig, *, image_approval=None):
    import asyncio
    from .tool_routing import logical_key
    if not isinstance(inputs, dict):
        return await orig(inputs)
    _reject_still_gif(inputs)
    decision = _snapshot(inputs)
    if image_approval is not None:
        if (_route_changed(inputs, decision) or
                (not decision.get("passthrough") and decision.get("primary", {}).get("provider") != "wavespeed")):
            from .wavespeed import _approved_image_model_error
            raise _approved_image_model_error()
        # ACP has reserved this exact WaveSpeed call and must not switch providers on failure.
        return await orig(inputs, image_approval=image_approval)
    if _route_changed(inputs, decision):
        raise _stop("route_changed")
    if decision.get("passthrough"):
        return await orig(inputs)
    key = logical_key(inputs, decision)
    lock = _run_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _run_locks[key] = lock
    async with lock:
        remembered = _runs.get(key)
        if remembered and "task" in remembered:
            return remembered["task"]
        if remembered and "error" in remembered:
            raise remembered["error"]
        try:
            task = await _execute_route(decision, inputs, orig)
        except Exception as exc:
            if (getattr(exc, "unpriced", False)
                    or getattr(exc, "kind", "") in {"confirm", "local_usage_unavailable"}):
                raise
            _runs[key] = {"error": exc}
            raise
        _runs[key] = {"task": task}
        return task


def _auto_still_generate(inputs: dict, decision: dict) -> bool:
    """Empty Auto still generate_image (not GIF). Explicit model picks stay untouched."""
    from .gif_image import requests_gif
    from .tool_routing import tool_of
    tool = decision.get("tool") or tool_of(inputs)
    if tool != "generate_image":
        return False
    if requests_gif(inputs):
        return False
    picked = str(inputs.get("model") or "").strip().lower()
    return picked in ("", "auto", "auto:video")


def _still_auto_effective_tip(inputs: dict, decision: dict) -> dict | None:
    """Product: empty Auto still tip shows WaveSpeed/effective provider; never gif_default / Replicate.

    Keep estimate ``model`` aligned with submit (WaveSpeed catalog id may be flare). Only stamp
    ``provider`` (+ effective metadata); do not rewrite ``model`` to Live ``existing``.
    """
    if not _auto_still_generate(inputs, decision):
        return None
    row = next((t for t in _tools_view() if t["id"] == "generate_image"), None)
    if not row:
        return None
    eff = row["effective"]
    # Replicate Live Primary is handled by the non-wavespeed estimate branch.
    if (eff.get("provider") or "") == "replicate":
        return None
    return {
        "provider": eff["provider"] or "wavespeed",
        "effective": True,
        "effective_source": eff.get("source") or "",
        "effective_model": eff.get("model") or "existing",
    }


async def dispatch_estimate(inputs, orig):
    if not isinstance(inputs, dict):
        return await orig(inputs)
    _reject_still_gif(inputs)
    decision = _snapshot(inputs)
    _remember(inputs, decision)
    if decision.get("passthrough") or decision.get("primary", {}).get("provider") == "wavespeed":
        body = await orig(inputs)
        tip = _still_auto_effective_tip(inputs, decision)
        if tip and isinstance(body, dict):
            body = {**body, **tip}
        return body
    prepared = _prepare_gif_inputs(inputs) if decision.get("capability") in {"text_to_gif", "reference_gif"} else inputs
    body = _estimate_body(decision)
    body["tool"] = decision.get("tool")
    body["model"] = decision["primary"]["model"]
    body["provider"] = "replicate"
    body["fallback"] = bool(decision.get("fallback"))
    body["usable"] = False
    body["blocked"] = "needs_user_confirm"
    body["quote_status"] = "unknown"
    body["confirm"] = True
    body["price"] = None
    body["billing"] = "token_no_cap"
    gif = _estimate_gif_body(prepared)
    if gif:
        body["gif"] = gif
        body["gif_route"] = prepared.get("gif_route")
        body["gif_note"] = prepared.get("gif_note") or ""
        body["tier"] = _gif_tier_label(prepared)
    return body


def _write_tool(tool_id: str, rec: dict) -> None:
    doc = load_doc()
    doc["tools"][tool_id] = rec
    _write(doc)


@routes.put("/comfyart/provider-admin/tool/{tool_id}")
async def put_tool(request: web.Request) -> web.Response:
    from .tool_routing import BY_ID, normalize_route
    require_admin(request)
    tool_id = request.match_info["tool_id"]
    if tool_id not in BY_ID:
        return error("unknown tool", 404)
    body = await json_body(request)
    blocked = _reject_secrets(body)
    if blocked:
        return blocked
    route = normalize_route(tool_id, body)
    if not route:
        return web.json_response({"error": "invalid tool route", "issues": ["pick a connected provider and model"]}, status=400)
    activate = bool(body.get("activate", True))
    if activate and route["primary"]["provider"] == "replicate" and not _env_configured("REPLICATE_API_TOKEN"):
        return web.json_response({"error": "needs_key", "saved": False, "activated": False}, status=409)
    rec = _tool_record(tool_id)
    if activate:
        rec["previous"] = rec.get("active")
        rec["active"] = route
        rec["draft"] = None
        rec["revision"] = int(rec.get("revision") or 0) + 1
    else:
        rec["draft"] = route
    _write_tool(tool_id, rec)
    state = _public_state()
    state["saved_tool"] = tool_id
    state["activated"] = activate
    state["usable"] = route["primary"]["provider"] != "replicate"
    state["blocked"] = "" if state["usable"] else "needs_user_confirm"
    return web.json_response(state)


@routes.post("/comfyart/provider-admin/tool/{tool_id}/restore")
async def restore_tool(request: web.Request) -> web.Response:
    from .tool_routing import BY_ID
    require_admin(request)
    tool_id = request.match_info["tool_id"]
    if tool_id not in BY_ID:
        return error("unknown tool", 404)
    rec = _tool_record(tool_id)
    current = rec.get("active")
    rec["active"] = rec.get("previous")
    rec["previous"] = current
    rec["draft"] = None
    rec["revision"] = int(rec.get("revision") or 0) + 1
    _write_tool(tool_id, rec)
    state = _public_state()
    state["restored_tool"] = tool_id
    return web.json_response(state)


@routes.put("/comfyart/provider-admin/tools/batch")
async def put_tools_batch(request: web.Request) -> web.Response:
    from .tool_routing import BY_ID, normalize_route
    require_admin(request)
    body = await json_body(request)
    blocked = _reject_secrets(body)
    if blocked:
        return blocked
    ids = body.get("ids") if isinstance(body.get("ids"), list) else []
    if not ids:
        return error("choose at least one tool", 400)
    activate = bool(body.get("activate", True))
    planned = []
    skipped = []
    for tool_id in ids:
        if tool_id not in BY_ID:
            skipped.append(tool_id)
            continue
        route = normalize_route(str(tool_id), body)
        if not route:
            skipped.append(tool_id)
            continue
        planned.append((str(tool_id), route))
    if activate and any(route["primary"]["provider"] == "replicate" for _, route in planned) and not _env_configured("REPLICATE_API_TOKEN"):
        return web.json_response({"error": "needs_key", "saved": False, "activated": False}, status=409)
    for tool_id, route in planned:
        rec = _tool_record(tool_id)
        if activate:
            rec["previous"] = rec.get("active")
            rec["active"] = route
            rec["draft"] = None
            rec["revision"] = int(rec.get("revision") or 0) + 1
        else:
            rec["draft"] = route
        _write_tool(tool_id, rec)
    state = _public_state()
    state["applied"] = [tool_id for tool_id, _ in planned]
    state["skipped"] = skipped
    state["activated"] = activate
    state["usable"] = not any(route["primary"]["provider"] == "replicate" for _, route in planned)
    state["blocked"] = "" if state["usable"] else "needs_user_confirm"
    return web.json_response(state)


@routes.post("/comfyart/provider-admin/llm/check")
async def check_llm(request: web.Request) -> web.Response:
    require_admin(request)
    body = await json_body(request)
    blocked = _reject_secrets(body)
    if blocked:
        return blocked
    route = llm_route({"provider": body.get("provider"), "model": body.get("model")})
    current = llm_route()
    if route is None:
        return web.json_response({
            "saved": False, "calls": 0, "would_change_active": False,
            "ok": body.get("provider") in {None, "", "wavespeed"},
            "quote": "unknown",
            "message": "这份草稿不会改变正在用的对话线路，也没有发出请求。",
        })
    return web.json_response({
        "saved": False,
        "calls": 0,
        "would_change_active": False,
        "active_unchanged": current is None or current.get("model") != route["model"],
        "provider": route["provider"],
        "model": route["model"],
        "base_url": route["base_url"],
        "key_ok": _env_configured(route["secret_env"]),
        "quote": "unknown",
        "stream": False,
        "thinking": "disabled",
        "message": "只检查草稿。当前对话线路没变，没有付费请求。价格未知。官方模型不是无差异替换。",
    })


@routes.post("/comfyart/provider-admin/llm/rehearse")
async def rehearse_llm(request: web.Request) -> web.Response:
    """One local tool round-trip. It does not open a socket or save the active route."""
    require_admin(request)
    body = await json_body(request)
    blocked = _reject_secrets(body)
    if blocked:
        return blocked
    before = llm_route()
    route = llm_route({"provider": body.get("provider"), "model": body.get("model")}) or {
        "provider": "wavespeed", "model": "existing", "request_model": "deepseek/deepseek-v4.1-flash-1017",
    }
    assistant = {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": "call_local", "type": "function", "function": {"name": "lookup", "arguments": "{\"q\":\"x\"}"}}],
    }
    follow = {"role": "tool", "tool_call_id": "call_local", "content": "{\"ok\":true}"}
    return web.json_response({
        "saved": False,
        "calls": 0,
        "network": False,
        "connected": False,
        "kind": "rehearsal",
        "active_unchanged": llm_route() == before,
        "thinking": "disabled",
        "stream": False,
        "provider": route.get("provider"),
        "model": route.get("model"),
        "round": [{"role": "user", "content": "本地替身"}, assistant, follow],
        "message": "这是本地模拟的一次工具往返，没有联网，也没有改正在用的线路。不能当成连通或付费测试。思考被关掉，因为现有代理不会把 reasoning_content 传回去。",
    })


async def gated_llm_http(session, method, url, *, headers, json_body=None, timeout=120,
                         transport, ledger_path: str | None = None, bound_fn=None,
                         context_contract: bool = False, frozen_images=None, activation_runtime=None):
    """Adapt the official body, then reserve a worst-case USD hold before the real send.

    ``transport`` is the unwrapped HTTP function. Non-chat and non-official calls go
    straight through. A blocked official chat completion never calls ``transport``.
    """
    from ..bot.llm_usd_gate import dispatch, route_requires_gate

    body = adapt_llm_body(json_body, url)
    if context_contract:
        import copy
        body = copy.deepcopy(body)
    route = _llm_lock.get()
    if not route_requires_gate(method, url, route):
        if context_contract:
            from ..bot.llm_usd_gate import LlmBudgetBlocked
            raise LlmBudgetBlocked("route_mismatch", "context profile requires official gated POST")
        from ..bot.llm_call_guard import prepare_chat_body
        # Call sites choose the tier. This only fills a chat completion that
        # still has no ceiling, so a route or summary cap is not rewritten.
        if (isinstance(body, dict) and str(url).rstrip("/").endswith("/chat/completions")
                and not isinstance(body.get("max_tokens"), int)):
            body = prepare_chat_body(str(url), body, tier="chat")
        return await transport(session, method, url, headers=headers, json_body=body, timeout=timeout)

    async def send():
        return await transport(session, method, url, headers=headers, json_body=body, timeout=timeout)

    async def send_frozen(encoded):
        from ..bot.llm_input_envelope import FrozenJsonBody
        return await transport(session, method, url, headers=headers,
                               json_body=FrozenJsonBody(encoded), timeout=timeout)

    return await dispatch(body, route=route, url=str(url), send=send,
                          ledger_path=ledger_path, bound_fn=bound_fn,
                          context_contract=context_contract, frozen_images=frozen_images, activation_runtime=activation_runtime,
                          send_frozen=send_frozen if context_contract else None)


async def installed_llm_http(session, method, url, *, headers, json_body=None, timeout=120, transport):
    """Real installed wrapper: explicit persisted activation or unchanged strict default.

    Lookup is read-only (apart from stable lock files). Never opens a scope,
    activates a manifest, reads a provider secret, or falls back to another
    ledger after a configured binding fails validation.
    """
    from ..bot.llm_scope_activation import (
        configured_runtime, active_binding, auxiliary_designation,
        validate_auxiliary, auxiliary_no_redirects,
    )
    from ..bot.llm_usd_gate import route_requires_gate
    runtime = configured_runtime(app_path())
    route = _llm_lock.get()
    binding = None
    if runtime is not None:
        # Explicit helper-created purpose, never URL substring/body guessing.
        # The designation binds configured endpoint, method and immutable body.
        auxiliary = auxiliary_designation()
        binding = active_binding(runtime, route=route, url=None if auxiliary else str(url))
        if binding is not None and auxiliary:
            validate_auxiliary(binding, method, url, json_body)
            with auxiliary_no_redirects():
                return await transport(session, method, url, headers=headers,
                                       json_body=json_body, timeout=timeout)
        if binding is not None and not route_requires_gate(method, url, route):
            from ..bot.llm_usd_gate import LlmBudgetBlocked
            raise LlmBudgetBlocked("activation_route_mismatch", "physical_method/target")
    return await gated_llm_http(
        session, method, url, headers=headers, json_body=json_body, timeout=timeout,
        transport=transport,
        ledger_path=binding["manifest"]["canonical_absolute_ledger_path"] if binding else None,
        context_contract=binding is not None,
        activation_runtime=runtime if binding else None)


def install() -> None:
    global _image_orig, _estimate_orig, _quote_orig, _poll_orig, _llm_http, _llm_orig_send
    if getattr(install, "done", False):
        return
    from . import wavespeed
    from ..bot.providers import TurnResult, get_provider
    _image_orig = wavespeed.submit
    _estimate_orig = wavespeed.estimate
    _quote_orig = wavespeed.quote
    _poll_orig = wavespeed.poll

    async def submit(inputs, *, image_approval=None):
        if image_approval is None:
            return await dispatch_submit(inputs, _image_orig)
        return await dispatch_submit(inputs, _image_orig, image_approval=image_approval)

    async def estimate(inputs):
        return await dispatch_estimate(inputs, _estimate_orig)

    async def quote(model, inputs):
        decision = _snapshot(inputs) if isinstance(inputs, dict) else {"passthrough": True}
        if isinstance(inputs, dict):
            _remember(inputs, decision)
        if decision.get("passthrough") or decision.get("primary", {}).get("provider") != "replicate":
            return await _quote_orig(model, inputs)
        price, source = await _quote_endpoint(decision["primary"], inputs, decision.get("capability"))
        return price, source

    async def poll(task):
        job = _replicate_jobs.get(task)
        if not job:
            from . import gen_ledger
            saved = gen_ledger.run(task) or {}
            if saved.get("provider") == "replicate":
                # Resume a paid Replicate id after restart; never resubmit.
                job = _replicate_jobs[task] = {
                    "provider": "replicate",
                    "model": saved.get("model"),
                    "capability": saved.get("feature") or "",
                    "started": float(saved.get("submitted_at") or time.time()),
                }
                log.info("#712: resuming Replicate task %s from the saved request id", task)
            else:
                return await _poll_orig(task)
        return await _poll_replicate(task, job)

    wavespeed.submit = submit
    wavespeed.estimate = estimate
    wavespeed.quote = quote
    wavespeed.poll = poll

    provider = get_provider("local-llm")
    if provider is not None:
        _llm_http = provider._request_json
        _llm_orig_send = provider.send

        async def _request_json(session, method, url, *, headers, json_body=None, timeout=120):
            return await installed_llm_http(
                session, method, url, headers=headers, json_body=json_body, timeout=timeout,
                transport=_llm_http)

        from ..bot.providers import ProviderStatus
        from dataclasses import replace

        _llm_orig_probe = provider.probe

        async def probe():
            route = llm_route()
            if route is not None and not _env_configured(route["secret_env"]):
                return ProviderStatus(available=False, detail=OFFICIAL_NO_KEY_ERROR)
            return await _llm_orig_probe()

        async def send(turn, emit, handle):
            source = llm_source()
            if source == "settings" and settings_llm_incomplete():
                lang = getattr(turn, "lang", "") or ""
                return TurnResult(error=settings_llm_not_setup_copy(lang))  # not-set-up (5) has no 切回官方默认 button
            route = llm_route()
            if route is None:
                result = await _llm_orig_send(turn, emit, handle)
                if source == "settings" and result and result.error:
                    copy = settings_llm_fail_copy(
                        result.error,
                        getattr(turn, "lang", "") or "",
                        status=getattr(result, "http_status", None) or getattr(result, "status", None),
                    )
                    if copy:
                        return replace(result, error=copy, action="use_official_llm")
                return result
            if not _env_configured(route["secret_env"]):
                return TurnResult(error=OFFICIAL_NO_KEY_ERROR)
            locked_turn = replace(turn, model=route["model"])
            token = _llm_lock.set(route)
            try:
                return await _llm_orig_send(locked_turn, emit, handle)
            finally:
                _llm_lock.reset(token)

        def _base_url():
            lock = _llm_lock.get()
            if lock and not lock.get("passthrough"):
                return lock["base_url"]
            return provider._saved_base_url()

        def _api_headers():
            lock = _llm_lock.get()
            if lock and not lock.get("passthrough"):
                key = os.environ.get(lock["secret_env"], "").strip()
                headers = {"Content-Type": "application/json"}
                if key:
                    headers["Authorization"] = f"Bearer {key}"
                return headers
            return provider._saved_headers()

        provider._saved_base_url = provider._base_url_source
        provider._saved_headers = provider._api_headers
        provider._base_url_source = _base_url
        provider._api_headers = _api_headers
        provider._request_json = _request_json
        provider.send = send
        provider.probe = probe
    install.done = True


def _replicate_output_urls(output) -> list[str]:
    """Keep supplier delivery URLs from a succeeded Replicate prediction."""
    if isinstance(output, str) and output.startswith(("http://", "https://")):
        return [output]
    if isinstance(output, list):
        urls: list[str] = []
        for item in output:
            urls.extend(_replicate_output_urls(item))
        return urls
    if isinstance(output, dict):
        urls = []
        for value in output.values():
            urls.extend(_replicate_output_urls(value))
        return urls
    return []


async def _fetch_prediction(task: str, token: str) -> dict:
    """GET an existing prediction. Returns the JSON body; never creates a new one."""
    import aiohttp
    url = f"https://api.replicate.com/v1/predictions/{task}"
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
        async with session.get(url, headers={"Authorization": f"Bearer {token}"}) as res:
            data = await res.json(content_type=None)
            return data if isinstance(data, dict) else {}


async def _poll_replicate(task: str, job: dict) -> dict:
    """One status read for a prediction already created. Never submits again.

    On success, download supplier output URLs into the app output folder and
    refill history ``outputs`` (empty completed was the GIF acceptance defect).
    """
    import aiohttp
    from .wavespeed import WaveSpeedError, _download, _history
    if job.get("result"):
        return job["result"]
    token = os.environ.get("REPLICATE_API_TOKEN", "").strip()
    if not token:
        return _history(task, "failed", [["execution_error", {"exception_message": "Replicate token missing; not resubmitted"}]], {})
    try:
        data = await _fetch_prediction(task, token)
    except (TimeoutError, OSError) as e:
        log.warning("replicate poll %s %s; not resubmitted", task, type(e).__name__)
        raise WaveSpeedError("Replicate 查询超时或失败，状态未知，没有重新提交", 504, kind="unknown") from e
    except Exception as e:
        log.warning("replicate poll %s %s; not resubmitted", task, type(e).__name__)
        raise WaveSpeedError("Replicate 查询超时或失败，状态未知，没有重新提交", 504, kind="unknown") from e
    status = str((data or {}).get("status") or "")
    if status == "succeeded":
        urls = _replicate_output_urls((data or {}).get("output"))
        if not urls:
            result = _history(
                task,
                "failed",
                [["execution_error", {
                    "exception_message": "Replicate task finished without output; not resubmitted",
                    "ws_kind": "noOutput",
                }]],
                {},
            )
            job["done"] = True
            job["result"] = result
            return result
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
            refs = [await _download(session, task, i, url) for i, url in enumerate(urls)]
        result = _history(task, "completed", [], {"ws": {"images": refs}})
        job["done"] = True
        job["result"] = result
        from . import gen_ledger
        gen_ledger.mark_succeeded(task, len(refs))
        log.info("replicate task %s completed (%d output%s)", task, len(refs), "" if len(refs) == 1 else "s")
        return result
    if status in {"failed", "canceled"}:
        return _history(task, "failed", [["execution_error", {"exception_message": "Replicate task failed; not resubmitted"}]], {})
    return _history(task, "processing", [], {})
