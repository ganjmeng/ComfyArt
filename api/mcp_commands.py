import asyncio
import uuid

from aiohttp import web
from server import PromptServer

from ._common import json_body, request_user, routes

COMMAND_EVENT = "comfyart-mcp-command"
DEFAULT_TIMEOUT_S = 20.0

_pending: dict[str, asyncio.Future] = {}
_pending_owners: dict[str, str] = {}
_pages: dict[str, str] = {}
_page_owners: dict[str, str] = {}


class BrowserReplyUncertain(ValueError):
    """A command was sent to the browser, but no completion reply arrived."""


class OwnedBrowserTabUnavailable(ValueError):
    """An owner-scoped command has not been dispatched."""


def _open_pages() -> dict[str, str]:
    live = PromptServer.instance.sockets
    for client in [c for c in _pages if c not in live]:
        del _pages[client]
    for client in [c for c in _page_owners if c not in _pages]:
        del _page_owners[client]
    return _pages


def _target(project: str, *, owner: str | None = None) -> tuple[str, str]:
    pages = _open_pages()
    if owner is not None:
        if not owner or not project:
            raise OwnedBrowserTabUnavailable("an owned browser command requires a user and project")
        clients = [client for client, page in pages.items()
                   if page == project and _page_owners.get(client) == owner]
        if not clients:
            raise OwnedBrowserTabUnavailable(
                f"project {project} is not open in any browser tab for this user — open it in ComfyArt and retry")
        return clients[-1], project
    if project:
        clients = [c for c, p in pages.items() if p == project]
        if not clients:
            raise ValueError(f"project {project} is not open in any browser tab — open it in ComfyArt and retry")
        return clients[-1], project
    projects = list(dict.fromkeys(pages.values()))
    if not projects:
        raise ValueError("no ComfyArt project is open in a browser tab — open one and retry")
    if len(projects) > 1:
        raise ValueError(f"several ComfyArt projects are open ({', '.join(projects)}); connect with ?project=<id> to pick one")
    return _target(projects[0])


def require_project_tab(project: str) -> str:
    """Read the live tab table. Does not register a page, open a socket, or start a session.

    Missing, mismatched, stale, and disconnected tabs all fail through ``_target``
    with the same actionable error the tool would raise later.
    """
    _client, resolved = _target(project)
    return resolved


def mandatory_browser_stop(text: str) -> str:
    """Return *text* when the live-tab prerequisite failed, else ``""``.

    Only the prerequisite failures raised by ``_target`` and a tab that closed
    during the command. A page timeout or any other tool error stays recoverable.
    """
    if "is not open in any browser tab" in text or "no ComfyArt project is open in a browser tab" in text:
        return text
    if "several ComfyArt projects are open" in text:
        return text
    if "the ComfyArt tab of project " in text and " closed before " in text:
        return text
    return ""


async def submit_command(action: str, payload: dict, project: str,
                         timeout: float = DEFAULT_TIMEOUT_S, chat: str = "",
                         *, owner: str | None = None) -> dict:
    client, project = _target(project, owner=owner)
    command_id = uuid.uuid4().hex
    future: asyncio.Future = asyncio.get_running_loop().create_future()
    _pending[command_id] = future
    if owner is not None:
        _pending_owners[command_id] = owner
    try:
        PromptServer.instance.send_sync(COMMAND_EVENT, {"id": command_id, "action": action, "project": project, "chat": chat, "args": payload}, client)
        try:
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError as exc:
            if client not in _open_pages():
                raise BrowserReplyUncertain(f"the ComfyArt tab of project {project} closed before {action!r} finished") from exc
            raise BrowserReplyUncertain(
                f"the ComfyArt page did not finish {action!r} within {timeout:.0f}s; it may still complete — "
                "check get_canvas before retrying") from exc
    finally:
        _pending.pop(command_id, None)
        _pending_owners.pop(command_id, None)


@routes.post("/comfyart/mcp_page")
async def register_page(request: web.Request) -> web.Response:
    body = await json_body(request)
    client, project = str(body.get("client_id") or ""), str(body.get("project") or "")
    if not client or not project:
        return web.json_response({"error": "client_id and project are required"}, status=400)
    _pages.pop(client, None)
    _pages[client] = project
    _page_owners.pop(client, None)
    try:
        owner = request_user(request)
    except web.HTTPForbidden:
        owner = None
    if owner:
        _page_owners[client] = owner
    return web.json_response({"ok": True})


@routes.post("/comfyart/mcp_command_result")
async def post_command_result(request: web.Request) -> web.Response:
    body = await json_body(request)
    command_id = str(body.get("command_id") or "")
    future = _pending.get(command_id)
    if future is None or future.done():
        return web.json_response({"ok": False, "reason": "unknown or expired command"})
    owner = _pending_owners.get(command_id)
    if owner is not None and request_user(request) != owner:
        return web.json_response({"ok": False, "reason": "unknown or expired command"}, status=403)
    if body.get("ok"):
        result = body.get("result")
        future.set_result(result if isinstance(result, dict) else {"result": result})
    else:
        future.set_exception(ValueError(str(body.get("error") or "command failed in the ComfyArt page")))
    return web.json_response({"ok": True})
