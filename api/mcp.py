import contextvars
import hmac
import json
import logging
import math
import secrets
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from aiohttp import web

from . import chat_store, paid_guard
from .bot_turns import ACTIVE_TURNS, MANAGED_MCP_PROVIDERS, MCP_TURN_HEADER, _TurnState
from ._common import routes
from .mcp_tools import TOOLS, bot_tools, canvas
from .mcp_tools._context import (APPROVED_IMAGE_MAX_USD, APPROVED_IMAGE_MODEL, BOT_CHAT_ID, GUARD_CHAT_ID,
                                 MCP_EXTERNAL, PROJECT)

from .settings import mcp_enabled
from ..bot.guide import CORE_MCP_TOOLS, PAID_TOOLS
from ..bot.plan_quote import QUOTE_TOOL
from ..bot.run_budget import unknown_tool_message

if TYPE_CHECKING:
    from ..bot.agent_loop import RunContext
    from ..bot.providers import TurnHandle, TurnRequest

_log = logging.getLogger(__name__)
_MCP_IMAGE_RUN = contextvars.ContextVar("comfyart_mcp_image_run", default=None)
_OUTGOING_LOCAL_ADMISSION = contextvars.ContextVar("comfyart_outgoing_local_admission", default="")
LOCAL_ADMISSION_HEADER = "X-ComfyArt-Local-Admission"
LOCAL_ADMISSION_TOOLS = frozenset({"generate_image", "animate_image"})


@dataclass
class _LocalAdmission:
    run: "RunContext" = field(repr=False)
    paid_key: str = field(repr=False)
    event_id: int
    tool: str
    project: str
    turn: _TurnState
    arguments: str = field(repr=False)
    claimed: bool = False


_local_admissions: dict[str, _LocalAdmission] = {}


def _admission_arguments(arguments: dict) -> str:
    return json.dumps(arguments, sort_keys=True, separators=(",", ":"))


def _pending_local_event(run: "RunContext", chat_id: str, project: str, paid_key: str) -> int | None:
    if run.store is None:
        return None
    stored = run.store.get_run(run.run_id, owner_id=run.owner_id, workspace_id=run.workspace_id)
    if (not stored or stored["lease_owner"] != run.lease_owner or stored["status"] != "running"
            or stored["chat_id"] != chat_id or stored["project_id"] != project):
        return None
    pending = stored["state"].get("paid", {}).get(paid_key, {})
    event_id = pending.get("event_id")
    return event_id if pending.get("status") == "pending" and type(event_id) is int and event_id > 0 else None


@contextmanager
def local_paid_admission(run: "RunContext", turn: "TurnRequest", handle: "TurnHandle",
                         tool: str, arguments: dict, paid_key: str):
    """Make the existing durable reservation available to one internal JSON-RPC call."""
    active = ACTIVE_TURNS.get(turn.chat_id)
    if (active is None or active.handle is not handle or handle.stop_requested
            or active.mcp_image_run is not None or tool not in LOCAL_ADMISSION_TOOLS):
        raise ValueError("The paid call no longer belongs to an active turn.")
    event_id = _pending_local_event(run, turn.chat_id, turn.project_id, paid_key)
    if event_id is None:
        raise ValueError("The paid call has no current reservation.")
    receipt = _LocalAdmission(run, paid_key, event_id, tool, turn.project_id, active, _admission_arguments(arguments))
    key = secrets.token_urlsafe(32)
    _local_admissions[key] = receipt
    token = _OUTGOING_LOCAL_ADMISSION.set(key)
    try:
        yield receipt
    finally:
        _OUTGOING_LOCAL_ADMISSION.reset(token)
        _local_admissions.pop(key, None)


def with_local_admission(headers: dict) -> dict:
    """Send the opaque receipt only with the built-in MCP authentication."""
    receipt = _OUTGOING_LOCAL_ADMISSION.get()
    if receipt and headers.get(INTERNAL_HEADER) == INTERNAL_TOKEN:
        return {**headers, LOCAL_ADMISSION_HEADER: receipt}
    return headers


def _claim_local_admission(key: str, msg: dict, chat_id: str, project: str) -> _LocalAdmission | None:
    receipt = _local_admissions.get(key)
    params = msg.get("params")
    if (receipt is None or receipt.turn.chat_id != chat_id or ACTIVE_TURNS.get(chat_id) is not receipt.turn
            or receipt.turn.handle.stop_requested or receipt.turn.mcp_image_run is not None
            or (project or "local") != receipt.project or msg.get("method") != "tools/call" or "id" not in msg
            or not isinstance(params, dict) or params.get("name") != receipt.tool
            or _admission_arguments(params.get("arguments")) != receipt.arguments
            or _pending_local_event(receipt.run, chat_id, receipt.project, receipt.paid_key) != receipt.event_id):
        return None
    del _local_admissions[key]
    receipt.claimed = True
    return receipt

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
    reserved = {k for k in arguments if k.startswith("_approved_")}
    private_image = not external and name == "generate_image" and reserved == {"_approved_image"}
    private_animation = (not external and name == "animate_image"
                         and reserved == {"_approved_source", "_approved_animation"})
    private_wait = not external and name == "wait_generation" and reserved == {"_approved_receipt"}
    if reserved and (image_run is not None or not (private_image or private_animation or private_wait)):
        return {"content": [{"type": "text", "text": "[tool error] Invalid approval parameters."}], "isError": True}
    if private_animation:
        source = arguments["_approved_source"]
        if (not isinstance(source, dict) or source.get("kind") != "image"
                or not all(isinstance(source.get(key), str) and source[key] for key in ("shape_id", "asset_id", "src"))
                or source["shape_id"] != arguments.get("id")):
            return {"content": [{"type": "text", "text": "[tool error] Invalid approved animation source."}], "isError": True}
    if private_image or private_animation:
        output = "image" if private_image else "animation"
        approval = arguments[f"_approved_{output}"]
        model = approval.get("model") if isinstance(approval, dict) else None
        amount = approval.get("max_usd") if isinstance(approval, dict) else None
        if not isinstance(model, str) or not model or type(amount) not in (int, float) or not math.isfinite(amount) or amount < 0:
            return {"content": [{"type": "text", "text": f"[tool error] Invalid {output} approval."}], "isError": True}
    if private_image:
        arguments = dict(arguments)
        arguments.pop("_approved_image")
    managed_image = image_run is not None and name == "generate_image"
    raw_arguments = dict(arguments) if managed_image else arguments
    chat_id = paid_guard.resolve_guard_chat_id()
    if chat_id.startswith(paid_guard.NOTURN_PREFIX):
        paid_guard.ensure_noturn(chat_id)
    turn_guard = paid_guard.TURNS.get(chat_id)

    def record_result(args: dict, payload, *, approved_dependency: bool = False) -> None:
        turn_bound = image_run is not None or approved_dependency or private_wait
        if chat_id and (not turn_bound or paid_guard.TURNS.get(chat_id) is turn_guard):
            paid_guard.after_call(chat_id, name, args, payload, True, approved_dependency=approved_dependency)

    # #142/#238/#730: guard every tool call when we have a chat or no-turn bucket.
    arguments, staged_result = _multi_angle_preflight(name, arguments, chat_id)
    if staged_result is not None:
        return {"content": _payload_to_content(staged_result), "isError": False}
    # Paid handlers are also wrapped for direct calls; use _paid_inner here to avoid double-counting.
    try:
        handler = _handler_inner(spec)

        def check_guard(prepared: dict, *, approved_dependency: bool = False) -> None:
            refused = paid_guard.before_call(chat_id, name, prepared, external=external,
                                             approved_dependency=approved_dependency) if chat_id else None
            if refused:
                raise paid_guard.PaidRefused(refused)

        async def invoke(prepared: dict, *, approved_dependency: bool = False, **kwargs) -> dict:
            payload = await handler(prepared, **kwargs)
            record_result(prepared, payload, approved_dependency=approved_dependency)
            return payload

        if managed_image:
            async def before_admission(prepared: dict) -> dict | None:
                check_guard(arguments if arguments != raw_arguments else prepared)
                if image_run.plan_gate.execution(name, prepared, raw_arguments, image_run.run) is not None:
                    return None  # Start already approved this exact source row.
                blocked = await canvas.request_run_approval(name, prepared)
                if blocked is not None:
                    record_result(prepared, blocked)
                return blocked

            async def dispatch(prepared: dict) -> dict:
                return await invoke(prepared, approval_checked=True)

            payload = await image_run.generate(raw_arguments, dispatch, before_admission=before_admission)
        elif image_run is not None and name == "animate_image":
            payload = await image_run.animate(arguments, invoke, before_admission=check_guard)
        else:
            check_guard(arguments, approved_dependency=private_animation)
            if private_image:
                model_token = APPROVED_IMAGE_MODEL.set(model)
                price_token = APPROVED_IMAGE_MAX_USD.set(amount)
                try:
                    payload = await invoke(arguments, approval_checked=True)
                finally:
                    APPROVED_IMAGE_MAX_USD.reset(price_token)
                    APPROVED_IMAGE_MODEL.reset(model_token)
            elif private_animation:
                payload = await invoke(arguments, approval_checked=True, approved_dependency=True)
            elif image_run is not None and name == "wait_generation":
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
            "Quote generate_image steps or a retry, with animate_image using source_step when it depends "
            "on an earlier still. Pass the exact options for each step and wait for Start. Then wait_generation "
            "on the still and pass the placed shape ID to animate_image. This tool does not generate or charge."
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
    local_admission_key = request.headers.get(LOCAL_ADMISSION_HEADER)
    if local_admission_key is not None and (external or not raw_chat):
        return web.json_response(_error(msg.get("id"), -32000, "Invalid paid admission"), status=403)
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

    local_admission = None
    if local_admission_key is not None:
        if chat["provider"] not in MANAGED_MCP_PROVIDERS:
            local_admission = _claim_local_admission(local_admission_key, msg, bot_chat_id, project)
        if local_admission is None:
            return web.json_response(_error(msg.get("id"), -32000, "Invalid paid admission"), status=403)
    chat_token = BOT_CHAT_ID.set(bot_chat_id)
    guard_token = GUARD_CHAT_ID.set(guard_id)
    project_token = PROJECT.set(project)
    external_token = MCP_EXTERNAL.set(external)
    image_run_token = _MCP_IMAGE_RUN.set(image_run)
    usage_token = None
    try:
        if local_admission is not None:
            from .mcp_tools._context import APPROVED_LOCAL_USAGE
            usage_token = APPROVED_LOCAL_USAGE.set((local_admission.run.run_id, local_admission.event_id))
        response = await _dispatch(msg, external=external)
    finally:
        if usage_token is not None:
            APPROVED_LOCAL_USAGE.reset(usage_token)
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
