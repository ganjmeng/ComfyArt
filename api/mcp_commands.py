import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from aiohttp import web
from server import PromptServer

from ..bot.run_budget import WAVESPEED_USAGE_FEATURES
from ._common import json_body, request_user, routes

COMMAND_EVENT = "comfyart-mcp-command"
DEFAULT_TIMEOUT_S = 20.0

_pending: dict[str, asyncio.Future] = {}
_pages: dict[str, str] = {}


@dataclass
class ImageSubmission:
    client: str
    project: str
    model: str
    max_usd: float
    future: asyncio.Future
    stopped: Callable[[], bool] | None = None
    phase: str = "ready"
    refusal: str = ""
    holder: str = ""
    task_id: str = ""
    usage_admission: tuple[str, int] | None = None

    def active(self) -> bool:
        return (not self.future.done() and _open_pages().get(self.client) == self.project
                and (self.stopped is None or not self.stopped()))


_image_submissions: dict[str, ImageSubmission] = {}


@dataclass
class LocalUsageSubmission:
    client: str
    project: str
    action: str
    user: str
    future: asyncio.Future
    admission: tuple[str, int]
    stopped: Callable[[], bool]
    phase: str = "ready"
    holder: str = ""
    feature: str = ""

    def active(self) -> bool:
        return (not self.future.done() and _open_pages().get(self.client) == self.project
                and not self.stopped())


_local_usage_submissions: dict[str, LocalUsageSubmission] = {}


class BrowserReplyUncertain(ValueError):
    """A command was sent to the browser, but no completion reply arrived."""


def _open_pages() -> dict[str, str]:
    live = PromptServer.instance.sockets
    for client in [c for c in _pages if c not in live]:
        del _pages[client]
    return _pages


def _target(project: str) -> tuple[str, str]:
    pages = _open_pages()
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


def claim_image_submission(command_id: object, holder: object) -> ImageSubmission | None:
    """Claim a pending browser command once, before any await or supplier request."""
    approval = _image_submissions.get(command_id) if isinstance(command_id, str) else None
    if (approval is None or approval.phase != "ready" or approval.future.done()
            or not isinstance(holder, str) or len(holder) <= len("shape:") or not holder.startswith("shape:")):
        return None
    approval.holder = holder
    if approval.active():
        approval.phase = "checking"
    else:
        approval.phase = "refused"
        approval.refusal = "approved_image_cancelled"
    return approval


def handoff_image_submission(approval: ImageSubmission) -> bool:
    """The last synchronous check before handing off the billable POST."""
    if approval.phase != "checking" or not approval.active():
        return False
    approval.phase = "submitting"
    return True


def claim_local_usage_submission(command_id: object, holder: object, user: str,
                                 inputs: dict) -> LocalUsageSubmission | None:
    """Bind one WaveSpeed submission to the reservation on a live Local command."""
    submission = _local_usage_submissions.get(command_id) if isinstance(command_id, str) else None
    feature = inputs.get("feature")
    if (submission is None or submission.user != user or not submission.active()
            or not isinstance(feature, str) or feature not in WAVESPEED_USAGE_FEATURES[submission.action]
            or not isinstance(holder, str) or not holder.startswith("shape:") or holder == "shape:"
            or inputs.get("paste") is not None or isinstance(inputs.get("scenes"), list)):
        return None
    retry = (submission.phase == "awaiting_confirmation" and inputs.get("confirmed") is True
             and (submission.holder, submission.feature) == (holder, feature))
    if submission.phase != "ready" and not retry:
        return None
    submission.holder, submission.feature = holder, feature
    submission.phase = "checking"
    return submission


def handoff_local_usage_submission(submission: LocalUsageSubmission, feature: str) -> bool:
    if (submission.phase != "checking" or feature not in WAVESPEED_USAGE_FEATURES[submission.action]
            or not submission.active()):
        return False
    submission.phase = "submitting"
    return True


def _settle_image_receipt(approval: ImageSubmission, body: dict) -> bool:
    from .mcp_tools.canvas import approved_image_refusal

    if approval.phase in ("checking", "submitting"):
        return False
    result = body.get("result")
    if approval.refusal:
        approval.future.set_result(approved_image_refusal(approval.refusal))
    elif approval.phase == "ready":
        # Closing an unused command prevents a later claim, so this request did not submit.
        kind = ("approved_model_changed" if isinstance(result, dict)
                and result.get("kind") == "approved_model_changed" else "approved_image_unsubmitted")
        approval.future.set_result(approved_image_refusal(kind))
    elif body.get("ok") and isinstance(result, dict):
        ids = result.get("ids")
        if (approval.phase == "accepted" and ids == [approval.holder] and result.get("task_id") == approval.task_id
                and result.get("submitted") is not False and result.get("charged") is not False
                and not result.get("error") and not result.get("cancelled")):
            dimensions = {key: result[key] for key in ("width", "height") if type(result.get(key)) is int}
            approval.future.set_result({"ids": ids, "model": approval.model, "submitted": True,
                                        "note": "call wait_generation with these ids", **dimensions})
        else:
            approval.future.set_exception(BrowserReplyUncertain("The browser receipt did not match the image submission."))
    else:
        approval.future.set_exception(BrowserReplyUncertain("The browser did not confirm the image receipt."))
    return True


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
    from .mcp_tools._context import (
        APPROVED_IMAGE_MAX_USD, APPROVED_IMAGE_MODEL, APPROVED_IMAGE_STOPPED, APPROVED_IMAGE_USAGE,
        APPROVED_LOCAL_USAGE,
    )

    client, project = _target(project)
    command_id = uuid.uuid4().hex
    future: asyncio.Future = asyncio.get_running_loop().create_future()
    max_usd = APPROVED_IMAGE_MAX_USD.get()
    approval = None
    command = {"id": command_id, "action": action, "project": project, "chat": chat, "args": payload}
    local_usage = APPROVED_LOCAL_USAGE.get()
    if action == "generate_image" and max_usd is not None:
        approval = ImageSubmission(client, project, APPROVED_IMAGE_MODEL.get(), max_usd, future,
                                   APPROVED_IMAGE_STOPPED.get(), usage_admission=APPROVED_IMAGE_USAGE.get())
        _image_submissions[command_id] = approval
    elif local_usage is not None and action in WAVESPEED_USAGE_FEATURES:
        from . import chat_store
        from .bot_turns import ACTIVE_TURNS

        origin = chat_store.get_chat(chat)
        state = ACTIVE_TURNS.get(chat)
        if origin is None or origin["project"] != project or state is None or state.handle.stop_requested:
            raise ValueError("The Local media command has no active turn in this project.")

        def stopped() -> bool:
            return ACTIVE_TURNS.get(chat) is not state or state.handle.stop_requested

        _local_usage_submissions[command_id] = LocalUsageSubmission(
            client, project, action, origin["user"], future, local_usage, stopped)
        command["usage_linked"] = True
    _pending[command_id] = future
    try:
        PromptServer.instance.send_sync(COMMAND_EVENT, command, client)
        try:
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError as exc:
            if approval is not None and (approval.refusal or approval.phase in ("ready", "checking")):
                from .mcp_tools.canvas import approved_image_refusal
                return approved_image_refusal(approval.refusal or "approved_image_cancelled")
            if client not in _open_pages():
                raise BrowserReplyUncertain(f"the ComfyArt tab of project {project} closed before {action!r} finished") from exc
            raise BrowserReplyUncertain(
                f"the ComfyArt page did not finish {action!r} within {timeout:.0f}s; it may still complete — "
                "check get_canvas before retrying") from exc
    finally:
        _pending.pop(command_id, None)
        _image_submissions.pop(command_id, None)
        _local_usage_submissions.pop(command_id, None)


@routes.post("/comfyart/mcp_page")
async def register_page(request: web.Request) -> web.Response:
    body = await json_body(request)
    client, project = str(body.get("client_id") or ""), str(body.get("project") or "")
    if not client or not project:
        return web.json_response({"error": "client_id and project are required"}, status=400)
    _pages.pop(client, None)
    _pages[client] = project
    return web.json_response({"ok": True})


@routes.post("/comfyart/mcp_command_result")
async def post_command_result(request: web.Request) -> web.Response:
    body = await json_body(request)
    command_id = str(body.get("command_id") or "")
    future = _pending.get(command_id)
    if future is None or future.done():
        return web.json_response({"ok": False, "reason": "unknown or expired command"})
    approval = _image_submissions.get(command_id)
    submission = _local_usage_submissions.get(command_id)
    if submission is not None:
        origin = (submission.client, submission.project, submission.action)
        if ((body.get("client_id"), body.get("project"), body.get("action")) != origin
                or request_user(request) != submission.user or _open_pages().get(origin[0]) != origin[1]):
            return web.json_response({"ok": False, "reason": "command page changed"}, status=403)
        if submission.phase in ("checking", "submitting"):
            return web.json_response({"ok": False, "reason": "media submission in progress"}, status=409)
        result = body.get("result")
        receipt_missing = (submission.phase == "accepted"
                           and (body.get("ok") is not True or not isinstance(result, dict)
                                or result.get("ids") != [submission.holder]))
        if submission.phase == "unknown" or receipt_missing:
            future.set_exception(BrowserReplyUncertain("The browser did not confirm the Local media submission."))
            return web.json_response({"ok": True})
    result = body.get("result")
    if approval is not None:
        if not _settle_image_receipt(approval, body):
            return web.json_response({"ok": False, "reason": "image submission in progress"}, status=409)
    elif body.get("ok"):
        future.set_result(result if isinstance(result, dict) else {"result": result})
    else:
        future.set_exception(ValueError(str(body.get("error") or "command failed in the ComfyArt page")))
    return web.json_response({"ok": True})
