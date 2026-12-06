import asyncio
import hmac
import secrets
import uuid
from dataclasses import dataclass
from typing import Callable

from aiohttp import web
from server import PromptServer

from ._common import json_body, request_user, routes

COMMAND_EVENT = "comfyart-mcp-command"
DEFAULT_TIMEOUT_S = 20.0
WAIT_REPLY_GRACE_S = 15

_pending: dict[str, asyncio.Future] = {}
_pages: dict[str, str] = {}
_page_users: dict[str, str] = {}
_wait_capable: set[str] = set()


@dataclass(frozen=True)
class _WaitOrigin:
    client: str
    project: str
    user: str
    deadline: float
    active: Callable[[], bool]


_wait_origins: dict[str, _WaitOrigin] = {}


@dataclass
class _WaitContinuation:
    token: str
    client: str
    project: str
    user: str
    deadline: float
    active: Callable[[], bool]
    successor: asyncio.Future[str]


_wait_continuations: dict[str, _WaitContinuation] = {}


class BrowserReplyUncertain(ValueError):
    """A command was sent to the browser, but no completion reply arrived."""


def _socket_open(client: str) -> bool:
    socket = PromptServer.instance.sockets.get(client)
    return socket is not None and not getattr(socket, "closed", False)


def _open_pages() -> dict[str, str]:
    for client in [client for client in _pages if not _socket_open(client)]:
        del _pages[client]
        _page_users.pop(client, None)
        _wait_capable.discard(client)
    return _pages


def _target(project: str, user: str = "") -> tuple[str, str]:
    pages = _open_pages()
    if user:
        pages = {client: page for client, page in pages.items() if _page_users.get(client) == user}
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
    return _target(projects[0], user)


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
                         timeout: float = DEFAULT_TIMEOUT_S, chat: str = "") -> dict:
    client, project = _target(project)
    return await _send_command(action, payload, client, project, timeout, chat)


async def _send_command(action: str, payload: dict, client: str, project: str, timeout: float, chat: str) -> dict:
    command_id = uuid.uuid4().hex
    future: asyncio.Future = asyncio.get_running_loop().create_future()
    _pending[command_id] = future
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


def _wait_disconnected(project: str) -> BrowserReplyUncertain:
    return BrowserReplyUncertain(f"the ComfyArt tab of project {project} closed before 'wait_generation' finished")


async def _wait_while_active(futures: tuple[asyncio.Future, ...], deadline: float, active: Callable[[], bool]) -> None:
    loop = asyncio.get_running_loop()
    while active() and not any(future.done() for future in futures):
        remaining = deadline - loop.time()
        if remaining <= 0:
            break
        await asyncio.wait(futures, timeout=min(remaining, 0.25), return_when=asyncio.FIRST_COMPLETED)


def _matching_wait_rows(result: dict, ids: list[str], *, allow_unknown: bool = False) -> bool:
    rows = result.get("results")
    statuses = ("running", "done", "declined", "error") + (("unknown id",) if allow_unknown else ())
    return isinstance(rows, list) and len(rows) == len(ids) and all(
        isinstance(row, dict) and row.get("id") == holder and row.get("status") in statuses
        for row, holder in zip(rows, ids)
    )


async def submit_wait(payload: dict, project: str, *, chat: str, user: str, active: Callable[[], bool]) -> dict:
    """Wait on existing holder IDs, with one authenticated replacement browser attempt."""
    action = "wait_generation"
    if not active():
        raise _wait_disconnected(project)
    client, project = _target(project, user)
    timeout = payload["timeout_s"] + WAIT_REPLY_GRACE_S
    if client not in _wait_capable:
        return await _send_command(action, payload, client, project, timeout, chat)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    resume = _WaitContinuation(secrets.token_urlsafe(32), client, project, user, deadline, active, loop.create_future())
    original = attempt = uuid.uuid4().hex
    reply = loop.create_future()
    _wait_continuations[original] = resume
    _wait_origins[original] = _WaitOrigin(client, project, user, deadline, active)
    _pending[original] = reply
    try:
        message = {"id": original, "action": action, "project": project, "chat": chat, "args": payload,
                   "wait_continuation": resume.token}
        PromptServer.instance.send_sync(COMMAND_EVENT, message, client)
        await _wait_while_active((reply, resume.successor), deadline, active)
        if not active():
            raise _wait_disconnected(project)
        if reply.done():
            result = reply.result()
            if not _matching_wait_rows(result, payload["ids"], allow_unknown=True):
                raise ValueError("the ComfyArt page returned a different wait result")
            return result
        if not resume.successor.done():
            if not _socket_open(client):
                raise _wait_disconnected(project)
            raise BrowserReplyUncertain(
                f"the ComfyArt page did not finish {action!r} within {timeout:.0f}s; it may still complete — "
                "check get_canvas before retrying")

        successor = resume.successor.result()
        remaining = deadline - loop.time()
        if (remaining < 1 or not active() or _socket_open(client) or successor not in _wait_capable
                or _open_pages().get(successor) != project or _page_users.get(successor) != user):
            raise _wait_disconnected(project)
        _pending.pop(original, None)
        _wait_origins.pop(original, None)
        _wait_continuations.pop(original, None)
        reply.cancel()
        attempt = uuid.uuid4().hex
        reply = loop.create_future()
        _pending[attempt] = reply
        _wait_origins[attempt] = _WaitOrigin(successor, project, user, deadline, active)
        browser_timeout = max(1, min(payload["timeout_s"], int(remaining) - 1))
        replacement = {"id": attempt, "action": action, "project": project, "chat": chat,
                       "args": {**payload, "timeout_s": browser_timeout}}
        PromptServer.instance.send_sync(COMMAND_EVENT, replacement, successor)
        await _wait_while_active((reply,), deadline, active)
        if not reply.done():
            raise _wait_disconnected(project)
        result = reply.result()
        if not active() or loop.time() >= deadline or not _matching_wait_rows(result, payload["ids"]):
            raise _wait_disconnected(project)
        return result
    finally:
        _wait_continuations.pop(original, None)
        _wait_origins.pop(attempt, None)
        _pending.pop(attempt, None)
        resume.successor.cancel()
        reply.cancel()


def _claim_wait(body: dict, client: str, project: str, user: str) -> bool:
    """Return whether the reload should retry registering while its old socket closes."""
    command_id, token = body.get("command_id"), body.get("token")
    if not isinstance(command_id, str) or not isinstance(token, str) or not token.isascii():
        return False
    resume = _wait_continuations.get(command_id)
    if (resume is None or resume.successor.done() or client == resume.client
            or (project, user) != (resume.project, resume.user)
            or not hmac.compare_digest(token, resume.token) or not resume.active()
            or asyncio.get_running_loop().time() >= resume.deadline
            or client not in _wait_capable or not _socket_open(client)):
        return False
    if _socket_open(resume.client):
        return True
    resume.successor.set_result(client)
    return False


@routes.post("/comfyart/mcp_page")
async def register_page(request: web.Request) -> web.Response:
    body = await json_body(request)
    client, project = str(body.get("client_id") or ""), str(body.get("project") or "")
    if not client or not project:
        return web.json_response({"error": "client_id and project are required"}, status=400)
    user = request_user(request)
    _pages.pop(client, None)
    _pages[client] = project
    _page_users[client] = user
    if body.get("wait_reattach") is True:
        _wait_capable.add(client)
    else:
        _wait_capable.discard(client)
    claims = body.get("continue_waits")
    if isinstance(claims, list):
        waiting = [claim["command_id"] for claim in claims[:32]
                   if isinstance(claim, dict) and _claim_wait(claim, client, project, user)]
        return web.json_response({"ok": True, "waiting_for_disconnect": waiting})
    return web.json_response({"ok": True})


@routes.post("/comfyart/mcp_command_result")
async def post_command_result(request: web.Request) -> web.Response:
    body = await json_body(request)
    command_id = str(body.get("command_id") or "")
    future = _pending.get(command_id)
    if future is None or future.done():
        return web.json_response({"ok": False, "reason": "unknown or expired command"})
    origin = _wait_origins.get(command_id)
    if origin:
        if asyncio.get_running_loop().time() >= origin.deadline:
            return web.json_response({"ok": False, "reason": "unknown or expired command"})
        if ((body.get("client_id"), body.get("project"), body.get("action"))
                != (origin.client, origin.project, "wait_generation")
                or request_user(request) != origin.user or _open_pages().get(origin.client) != origin.project
                or _page_users.get(origin.client) != origin.user or origin.client not in _wait_capable
                or not origin.active()):
            return web.json_response({"ok": False, "reason": "command page or turn changed"}, status=403)
    if body.get("ok"):
        result = body.get("result")
        future.set_result(result if isinstance(result, dict) else {"result": result})
    else:
        future.set_exception(ValueError(str(body.get("error") or "command failed in the ComfyArt page")))
    return web.json_response({"ok": True})
