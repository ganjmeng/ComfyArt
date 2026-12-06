import contextvars
import hmac
import json
import logging
import secrets
import uuid

from aiohttp import web

from . import chat_store, paid_guard
from .bot_turns import ACTIVE_TURNS, MANAGED_MCP_PROVIDERS, MCP_TURN_HEADER
from ._common import routes
from .mcp_tools import TOOLS, bot_tools, canvas
from .mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID, MCP_EXTERNAL, PROJECT

from .settings import mcp_enabled
from ..bot.guide import CORE_MCP_TOOLS, PAID_TOOLS
from ..bot.plan_quote import QUOTE_TOOL
from ..bot.run_budget import unknown_tool_message

_log = logging.getLogger(__name__)
_MCP_IMAGE_RUN = contextvars.ContextVar("comfyart_mcp_image_run", default=None)

SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

INSTRUCTIONS = (
    "Window into ComfyArt, a design canvas. Images, videos and audio are generated "
    "by cloud models called through WaveSpeed, and ComfyUI is only the host app. Call "
    "get_canvas first. Every canvas tool is executed by the open ComfyArt page "
    "of the project; without that browser tab they fail with a timeout. "
    "Generation tools return ids at once: wait_generation on them, then "
    "view_canvas to check the result."
)


def _result(msg_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _initialize(params: dict) -> dict:
    requested = params.get("protocolVersion")
    version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
    return {
        "protocolVersion": version,
        "capabilities": {"tools": {}},
        "serverInfo": {"name": "comfyart-mcp", "title": "ComfyArt", "version": "0.1.0"},
        "instructions": INSTRUCTIONS,
    }


def _tool_visible(name: str) -> bool:
    return name not in bot_tools.TOOLS or bool(BOT_CHAT_ID.get())


def _payload_to_content(payload) -> list[dict]:
    images = payload.pop("_images", None) if isinstance(payload, dict) else None
    blocks = [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}]
    for img in images or []:
        blocks.append({"type": "image", "data": img["data"], "mimeType": img.get("mime", "image/png")})
    return blocks


def _multi_angle_preflight(name: str, arguments: dict, chat_id: str) -> tuple[dict, dict | None]:
    """#1002 / Refs #911: resolve staged refs/replays before paid unit accounting.

    Other skills' missing-parameter and paid guards are not changed. In particular,
    replaying an existing holder must not consume another paid generation unit.
    """
    if name != "generate_image":
        return arguments, None
    from . import multi_angle
    prepared, result = multi_angle.prepare(arguments, chat_id)
    if result is None:
        multi_angle.allow_selected_cap(prepared, chat_id)
    return prepared, result


def _wrap_paid_handler(name: str, original):
    """#730: direct handler() calls still hit before_call/after_call (no bot turn / no _tools_call)."""

    async def handler(arguments: dict):
        if name == "generate_image" and _MCP_IMAGE_RUN.get() is not None:
            raise paid_guard.PaidRefused("Call generate_image directly so ComfyArt can confirm and track this image.")
        chat_id = paid_guard.resolve_guard_chat_id()
        if not chat_id or chat_id.startswith(paid_guard.NOTURN_PREFIX):
            chat_id = chat_id if chat_id.startswith(paid_guard.NOTURN_PREFIX) else paid_guard.noturn_key("anonymous")
            paid_guard.ensure_noturn(chat_id)
        external = bool(MCP_EXTERNAL.get())
        arguments, staged_result = _multi_angle_preflight(name, arguments, chat_id)
        if staged_result is not None:
            return staged_result
        refused = paid_guard.before_call(chat_id, name, arguments, external=external)
        if refused:
            raise paid_guard.PaidRefused(refused)
        payload = await original(arguments)
        paid_guard.after_call(chat_id, name, arguments, payload, True)
        return payload

    handler._paid_inner = original  # type: ignore[attr-defined]
    return handler


def _install_paid_handler_guards() -> None:
    for name in PAID_TOOLS:
        spec = TOOLS.get(name)
        if not spec or spec.get("_paid_guarded"):
            continue
        spec["handler"] = _wrap_paid_handler(name, spec["handler"])
        spec["_paid_guarded"] = True


def _handler_inner(spec: dict):
    """Unwrap the #730 paid guard so _tools_call can apply before/after once for every tool."""
    handler = spec["handler"]
    return getattr(handler, "_paid_inner", handler)


_install_paid_handler_guards()


async def _tools_call(params: dict, *, external: bool = False) -> dict | None:
    name = params.get("name")
    image_run = _MCP_IMAGE_RUN.get()
    spec = TOOLS.get(name)
    if image_run is not None and name == QUOTE_TOOL:
        spec = {"handler": image_run.quote}
    if spec is None or not _tool_visible(name):
        return None
    arguments = params.get("arguments") or {}
    if not isinstance(arguments, dict):
        arguments = {}
    managed_image = image_run is not None and name == "generate_image"
    raw_arguments = dict(arguments) if managed_image else arguments
    chat_id = paid_guard.resolve_guard_chat_id()
    if chat_id.startswith(paid_guard.NOTURN_PREFIX):
        paid_guard.ensure_noturn(chat_id)
    turn_guard = paid_guard.TURNS.get(chat_id)

    def record_result(args: dict, payload) -> None:
        if chat_id and (image_run is None or paid_guard.TURNS.get(chat_id) is turn_guard):
            paid_guard.after_call(chat_id, name, args, payload, True)

    # #142/#238/#730: guard every tool call when we have a chat or no-turn bucket.
    arguments, staged_result = _multi_angle_preflight(name, arguments, chat_id)
    if staged_result is not None:
        return {"content": _payload_to_content(staged_result), "isError": False}
    # Paid handlers are also wrapped for direct calls; use _paid_inner here to avoid double-counting.
    try:
        handler = _handler_inner(spec)

        def check_guard(prepared: dict) -> None:
            refused = paid_guard.before_call(chat_id, name, prepared, external=external) if chat_id else None
            if refused:
                raise paid_guard.PaidRefused(refused)

        async def invoke(prepared: dict, **kwargs) -> dict:
            payload = await handler(prepared, **kwargs)
            record_result(prepared, payload)
            return payload

        if managed_image:
            async def before_admission(prepared: dict) -> dict | None:
                check_guard(arguments if arguments != raw_arguments else prepared)
                blocked = await canvas.request_run_approval(name, prepared)
                if blocked is not None:
                    record_result(prepared, blocked)
                return blocked

            async def dispatch(prepared: dict) -> dict:
                return await invoke(prepared, approval_checked=True)

            payload = await image_run.generate(raw_arguments, dispatch, before_admission=before_admission)
        else:
            check_guard(arguments)
            if image_run is not None and name == "wait_generation":
                payload = await image_run.wait_generation(arguments, invoke)
            else:
                payload = await invoke(arguments)
        content = _payload_to_content(payload)
        if external and chat_id:
            content = paid_guard.clip_external_screenshots(chat_id, content)
        return {"content": content, "isError": False}
    except paid_guard.PaidRefused as e:
        return {"content": [{"type": "text", "text": e.message}], "isError": True}
    except (ValueError, TypeError, KeyError) as e:
        return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
    except Exception as e:
        _log.exception("[ComfyArt/mcp] tool %s failed", name)
        return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}


async def _dispatch(msg: dict, *, external: bool = False) -> dict | None:
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}
    if "id" not in msg:
        return None
    if method == "initialize":
        return _result(msg_id, _initialize(params))
    if method == "ping":
        return _result(msg_id, {})
    if method == "tools/list":
        return _result(msg_id, _tools_list())
    if method == "tools/call":
        outcome = await _tools_call(params, external=external)
        if outcome is None:
            # #706: garbled / missing tool names name a real tool (action=read → skill) instead of
            # a bare "unknown tool" that the agent used to retry.
            return _error(msg_id, -32602, unknown_tool_message(
                params.get("name"), params.get("arguments"), known=CORE_MCP_TOOLS))
        return _result(msg_id, outcome)
    if method == "resources/list":
        return _result(msg_id, {"resources": []})
    if method == "resources/templates/list":
        return _result(msg_id, {"resourceTemplates": []})
    if method == "prompts/list":
        return _result(msg_id, {"prompts": []})
    return _error(msg_id, -32601, f"method not found: {method}")


def _tools_list() -> dict:
    tools = [{"name": name, "description": spec["description"], "inputSchema": spec["inputSchema"]}
             for name, spec in TOOLS.items() if _tool_visible(name)]
    if _MCP_IMAGE_RUN.get() is not None:
        from ..bot.local_llm import _QUOTE_PLAN_TOOL

        tool = _QUOTE_PLAN_TOOL["function"]
        tools.append({"name": QUOTE_TOOL, "inputSchema": tool["parameters"], "description": (
            "Quote a set of generate_image steps or a retry. Pass the exact arguments for each image "
            "and wait for Start before generating. This tool does not generate or charge."
        )})
    return {"tools": tools}


# #219: the built-in agent calls this endpoint in-process with a per-process secret header, so it works while
# the external MCP switch is off; every other caller (local MCP clients, external tools) needs the switch on.
INTERNAL_HEADER = "X-ComfyArt-Internal"
INTERNAL_TOKEN = secrets.token_urlsafe(32)


def internal_request(request: web.Request) -> bool:
    return hmac.compare_digest(request.headers.get(INTERNAL_HEADER, ""), INTERNAL_TOKEN)


def _guard_key_for_request(request: web.Request) -> str:
    """No-turn bucket: prefer Mcp-Session-Id, else client IP (#730)."""
    session = (request.headers.get("Mcp-Session-Id") or "").strip()
    peer = (request.remote or "").strip()
    return paid_guard.noturn_key(session or peer or "anonymous")


@routes.post("/comfyart/mcp")
async def mcp_post(request: web.Request) -> web.Response:
    external = not internal_request(request)
    if not mcp_enabled() and external:
        return web.json_response(_error(None, -32000, "ComfyArt MCP is off: turn it on in Agent settings"), status=403)
    try:
        msg = await request.json()
    except ValueError:
        return web.json_response(_error(None, -32700, "parse error"), status=400)
    if isinstance(msg, list):
        return web.json_response(_error(None, -32600, "batch requests are not supported"), status=400)
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return web.json_response(_error(None, -32600, "invalid JSON-RPC 2.0 message"), status=400)

    raw_chat = str(request.query.get("bot_chat") or "").strip()
    image_run = None
    if raw_chat:
        chat = chat_store.get_chat(raw_chat)
        if chat is None:
            # #730: forged/unknown bot_chat must not silently degrade to an unguarded call
            return web.json_response(
                _error(msg.get("id"), -32000, f"unknown bot_chat {raw_chat!r}"), status=403)
        bot_chat_id = raw_chat
        guard_id = raw_chat
        project = chat["project"]
        if external and chat["provider"] in MANAGED_MCP_PROVIDERS:
            state = ACTIVE_TURNS.get(raw_chat)
            supplied = request.headers.get(MCP_TURN_HEADER, "")
            if (state is None or state.handle.stop_requested or state.mcp_image_run is None
                    or not state.mcp_turn_token or not supplied.isascii()
                    or not hmac.compare_digest(supplied, state.mcp_turn_token)):
                return web.json_response(_error(msg.get("id"), -32000, "No active MCP turn"), status=403)
            image_run = state.mcp_image_run
    else:
        chat = None
        bot_chat_id = ""
        guard_id = _guard_key_for_request(request)
        paid_guard.ensure_noturn(guard_id)
        project = str(request.query.get("project") or "")

    chat_token = BOT_CHAT_ID.set(bot_chat_id)
    guard_token = GUARD_CHAT_ID.set(guard_id)
    project_token = PROJECT.set(project)
    external_token = MCP_EXTERNAL.set(external)
    image_run_token = _MCP_IMAGE_RUN.set(image_run)
    try:
        response = await _dispatch(msg, external=external)
    finally:
        BOT_CHAT_ID.reset(chat_token)
        GUARD_CHAT_ID.reset(guard_token)
        PROJECT.reset(project_token)
        MCP_EXTERNAL.reset(external_token)
        _MCP_IMAGE_RUN.reset(image_run_token)
    if response is None:
        return web.Response(status=202)
    http_response = web.json_response(response)
    if msg.get("method") == "initialize" and "result" in response:
        http_response.headers["Mcp-Session-Id"] = uuid.uuid4().hex
    return http_response


@routes.get("/comfyart/mcp")
async def mcp_get(_request: web.Request) -> web.Response:
    return web.json_response({"error": "SSE streams are not supported; POST JSON-RPC messages instead"}, status=405)


@routes.delete("/comfyart/mcp")
async def mcp_delete(_request: web.Request) -> web.Response:
    return web.Response(status=200)
