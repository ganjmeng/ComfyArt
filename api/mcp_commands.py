import asyncio
import math
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from urllib.parse import parse_qsl, urlsplit

from aiohttp import web
from server import PromptServer

from ._common import json_body, request_user, routes

COMMAND_EVENT = "comfyart-mcp-command"
DEFAULT_TIMEOUT_S = 20.0

_pending: dict[str, asyncio.Future] = {}
_pages: dict[str, str] = {}
_page_users: dict[str, str] = {}


@dataclass(frozen=True)
class ImagePlacement:
    shape_id: str
    asset_id: str
    src: str
    digest: str
    client: str = ""
    sole_reference: bool = False
    ref_id: str = ""


@dataclass(frozen=True)
class ImageAdmission:
    model: str
    max_usd: float
    active: Callable[[], bool]
    placement: ImagePlacement | None = None
    reference_free: bool = False


@dataclass(frozen=True)
class ApprovedImageReceipt:
    client: str
    task_id: str
    placement: ImagePlacement | None = None
    active: Callable[[], bool] | None = None


ImageReceipts = dict[tuple[str, str], ApprovedImageReceipt]  # (project, holder)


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
    chat: str = ""
    receipts: ImageReceipts | None = None
    user: str | None = None
    placement: ImagePlacement | None = None
    reference_free: bool = False

    def active(self) -> bool:
        page_current = (_open_pages().get(self.client) == self.project if self.user is None
                        else _registered_page(self.client, self.project, self.user))
        return (not self.future.done() and page_current
                and (self.stopped is None or not self.stopped()))


_image_submissions: dict[str, ImageSubmission] = {}


@dataclass(frozen=True)
class _ReceiptOrigin:
    client: str
    project: str
    action: str
    holders: tuple[str, ...] | None = None
    chat: str = ""
    receipts: ImageReceipts | None = None
    user: str | None = None
    active: Callable[[], bool] | None = None


_receipt_origins: dict[str, _ReceiptOrigin] = {}


class BrowserReplyUncertain(ValueError):
    """A command was sent to the browser, but no completion reply arrived."""


def _open_pages() -> dict[str, str]:
    live = PromptServer.instance.sockets
    for client in [c for c in _pages if c not in live]:
        del _pages[client]
        _page_users.pop(client, None)
    return _pages


def _target(project: str, user: str | None = None) -> tuple[str, str]:
    pages = _open_pages()
    if user is not None:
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


def _live_image_receipts(chat: str) -> ImageReceipts | None:
    from .bot_turns import ACTIVE_TURNS

    turn = ACTIVE_TURNS.get(chat)
    receipts = getattr(turn, "approved_image_receipts", None)
    return receipts if receipts is not None and not turn.handle.stop_requested else None


def _image_receipt_user(chat: str, project: str) -> str | None:
    from .chat_store import get_chat

    entry = get_chat(chat)
    return entry["user"] if entry is not None and entry["project"] == project else None


def issue_image_admission(chat_id: str, project_id: str, model: str, max_usd: float, *,
                          active: Callable[[], bool], placement: ImagePlacement | None = None,
                          reference_free: bool = False) -> str:
    """Issue a single-use Local relay ticket after the run has reserved the approved row."""
    from .bot_turns import ACTIVE_TURNS

    turn = ACTIVE_TURNS.get(chat_id)
    user = _image_receipt_user(chat_id, project_id)
    if (_live_image_receipts(chat_id) is None or user is None
            or (reference_free and placement is not None)
            or (placement and placement.client and not _registered_page(placement.client, project_id, user))
            or not active() or not isinstance(model, str) or not model
            or type(max_usd) not in (float, int) or not math.isfinite(max_usd) or max_usd < 0):
        raise ValueError("The approved image row is no longer available.")

    def same_turn() -> bool:
        return ACTIVE_TURNS.get(chat_id) is turn and not turn.handle.stop_requested and active()

    ticket = uuid.uuid4().hex
    turn.approved_image_admissions[ticket] = (project_id, ImageAdmission(model, max_usd, same_turn,
                                                                          placement, reference_free))
    return ticket


def discard_image_admission(chat_id: str, ticket: str) -> None:
    from .bot_turns import ACTIVE_TURNS

    turn = ACTIVE_TURNS.get(chat_id)
    if turn is not None:
        turn.approved_image_admissions.pop(ticket, None)


def take_image_admission(chat_id: str, project_id: str, ticket: object) -> ImageAdmission | None:
    from .bot_turns import ACTIVE_TURNS

    turn = ACTIVE_TURNS.get(chat_id)
    if turn is None or not isinstance(ticket, str):
        return None
    entry = turn.approved_image_admissions.get(ticket)
    if entry is None or entry[0] != project_id:
        return None
    turn.approved_image_admissions.pop(ticket)
    return entry[1] if entry[1].active() else None


def accepted_image_receipt(chat: str, project: str, holder: str, *, user: str) -> ApprovedImageReceipt | None:
    """Look up a verified submission in the active turn, without reading the tool transcript."""
    receipts = _live_image_receipts(chat)
    if receipts is None or _image_receipt_user(chat, project) != user:
        return None
    return receipts.get((project, holder))


def placed_image_receipt(chat: str, project: str, holder: str, *, user: str) -> ApprovedImageReceipt | None:
    receipt = accepted_image_receipt(chat, project, holder, user=user)
    return receipt if receipt is not None and receipt.placement is not None else None


def _socket_open(client: str) -> bool:
    socket = PromptServer.instance.sockets.get(client)
    return socket is not None and not getattr(socket, "closed", False)


def _registered_page(client: str, project: str, user: str) -> bool:
    return _open_pages().get(client) == project and _page_users.get(client) == user and _socket_open(client)


def image_placement_client(chat: str, project: str, *, user: str, preferred: str = "") -> str | None:
    if _live_image_receipts(chat) is None or _image_receipt_user(chat, project) != user:
        return None
    if isinstance(preferred, str) and preferred and _registered_page(preferred, project, user):
        return preferred
    return next((client for client, registered_project in reversed(_open_pages().items())
                 if registered_project == project and _page_users.get(client) == user and _socket_open(client)), None)


def restore_accepted_image_receipts(chat: str, project: str, proofs: dict[str, ApprovedImageReceipt], *,
                                    user: str, active: Callable[[], bool]) -> bool:
    """Restore trusted paid producer receipts for a leased Continue in their original page."""
    receipts = _live_image_receipts(chat)
    clients = {proof.client for proof in proofs.values()}
    if (receipts is None or _image_receipt_user(chat, project) != user or not active()
            or len(clients) != 1 or not _registered_page(next(iter(clients)), project, user)):
        return False
    for holder, proof in proofs.items():
        current = receipts.get((project, holder))
        if current is not None and (current.client, current.task_id) != (proof.client, proof.task_id):
            return False
        if any(key != (project, holder) and existing.task_id == proof.task_id for key, existing in receipts.items()):
            return False
    if len({proof.task_id for proof in proofs.values()}) != len(proofs):
        return False

    def same_turn() -> bool:
        return _live_image_receipts(chat) is receipts and active()

    for holder, proof in proofs.items():
        receipts.setdefault((project, holder), replace(proof, active=same_turn))
    return True


async def verify_image_placement(chat_id: str, project_id: str, placement: ImagePlacement, *,
                                 user: str, active: Callable[[], bool]) -> bool:
    from .wavespeed import image_source_matches_digest

    receipts = _live_image_receipts(chat_id)

    def same_turn() -> bool:
        return (receipts is not None and _live_image_receipts(chat_id) is receipts and active()
                and (not placement.client or _registered_page(placement.client, project_id, user)))

    if not same_turn() or _image_receipt_user(chat_id, project_id) != user:
        return False
    if not await image_source_matches_digest(placement):
        return False
    if placement.sole_reference and placement.ref_id.startswith("loose:") and not placement.shape_id:
        return same_turn()
    try:
        result = await submit_command("verify_approved_image_source", {
            "shape_id": placement.shape_id, "asset_id": placement.asset_id, "src": placement.src,
        }, project_id, chat=chat_id, active=same_turn, expected_client=placement.client)
    except ValueError:
        return False
    return same_turn() and result.get("current") is True


async def audit_placed_images(chat: str, project: str, receipts: ImageReceipts, shape_ids: set[str], *,
                              active: Callable[[], bool]) -> tuple[bool, set[str] | None]:
    """Read the proven canvas for an internal run audit. The flag distinguishes unavailable proof from no proof."""
    proofs = {key: receipt for key, receipt in receipts.items()
              if key[0] == project and receipt.placement is not None and receipt.placement.shape_id in shape_ids}
    if not proofs:
        return False, None
    clients = {proof.client for proof in proofs.values()}
    user = _image_receipt_user(chat, project)
    if user is None or len(clients) != 1:
        return True, None
    client = next(iter(clients))

    def same_canvas() -> bool:
        return (receipts is _live_image_receipts(chat) and active() and _image_receipt_user(chat, project) == user
                and _registered_page(client, project, user)
                and all(receipts.get(key) == proof and (proof.active is None or proof.active())
                        for key, proof in proofs.items()))

    if not same_canvas():
        return True, None
    try:
        result = await submit_command("get_canvas", {}, project, chat=chat, active=same_canvas, expected_client=client)
    except ValueError:
        return True, None
    shapes = result.get("shapes")
    if (not same_canvas() or not isinstance(shapes, list)
            or any(not isinstance(shape, dict) or not isinstance(shape.get("id"), str) or not shape["id"]
                   for shape in shapes)):
        return True, None
    proven_sources = {proof.placement.shape_id: _view_source_fields(proof.placement.src) for proof in proofs.values()}
    # Replace Image keeps the shape ID. A previously verified delivery must still point to its task output.
    return True, {shape["id"] for shape in shapes
                  if shape["id"] not in proven_sources
                  or (shape.get("type") == "image" and proven_sources[shape["id"]] is not None
                      and _view_source_fields(shape.get("url")) == proven_sources[shape["id"]])}


def _view_source_fields(src: object) -> dict[str, str] | None:
    if not isinstance(src, str):
        return None
    try:
        url = urlsplit(src)
        fields = parse_qsl(url.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return None
    if url.scheme or url.netloc or url.fragment or url.path != "/api/view" or not fields:
        return None
    ref = dict(fields)
    return ref if len(ref) == len(fields) else None


async def _record_placements(origin: _ReceiptOrigin, rows: list[dict]) -> None:
    from .wavespeed import completed_image_ref, image_source_matches_digest

    receipts = origin.receipts
    for row in rows:
        task_id = row.pop("placed_task_id", None)
        placed = row.get("placed_output")
        if not (row.get("placed") or row.get("shapes") or row.get("urls") or placed or row.get("delivered")):
            continue
        key = (origin.project, row["id"])
        accepted = receipts.get(key) if receipts is not None else None
        source = completed_image_ref(accepted.task_id) if accepted is not None else None
        proof = None
        if (accepted is not None and accepted.client == origin.client and accepted.task_id == task_id
                and source is not None and row.get("status") == "done" and row.get("placed") is True
                and row.get("generation_succeeded") is True and type(row.get("delivered")) is int
                and row["delivered"] == 1 and isinstance(placed, dict) and placed.get("kind") == "image"):
            shape, asset, src = (placed.get(field) for field in ("shape_id", "asset_id", "src"))
            if (isinstance(shape, str) and shape.startswith("shape:") and shape != row["id"]
                    and isinstance(asset, str) and asset.startswith("asset:") and isinstance(src, str)
                    and row.get("shapes") == [shape] and row.get("urls") == [src] and _view_source_fields(src) == source[0]):
                proof = ImagePlacement(shape, asset, src, source[1])
        if (proof is not None and accepted.placement in (None, proof) and await image_source_matches_digest(proof)
                and receipts is _live_image_receipts(origin.chat) and receipts.get(key) is accepted
                and (origin.active is None or origin.active())):
            if accepted.placement is None:
                receipts[key] = replace(accepted, placement=proof)
            continue
        # A browser completion can report a physical shape before we verify its task and bytes.
        # Preserve supplier accounting, but never present the unverified shape as a delivery.
        row.update(placed=False, delivered=0, shapes=[], urls=[], placement_verified=False)
        row.pop("placed_output", None)
        if source is None and row.get("status") == "done":
            row.update(status="unknown", generation_succeeded=None)


def claim_image_submission(command_id: object, holder: object, *, user: str | None = None) -> ImageSubmission | None:
    """Claim a pending browser command once, before any await or supplier request."""
    approval = _image_submissions.get(command_id) if isinstance(command_id, str) else None
    if (approval is None or approval.phase != "ready" or approval.future.done()
            or (approval.user is not None and approval.user != user)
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


def _settle_image_receipt(approval: ImageSubmission, body: dict) -> bool:
    from .mcp_tools.canvas import approved_image_refusal

    if approval.phase in ("checking", "submitting"):
        return False
    result = body.get("result")
    if approval.refusal:
        approval.future.set_result(approved_image_refusal(approval.refusal))
    elif approval.phase == "ready":
        # Closing an unused command prevents a later claim, so this request did not submit.
        kind = result.get("kind") if isinstance(result, dict) else None
        if kind not in ("approved_model_changed", "approved_source_changed"):
            kind = "approved_image_unsubmitted"
        approval.future.set_result(approved_image_refusal(kind))
    elif body.get("ok") and isinstance(result, dict):
        ids = result.get("ids")
        if (approval.phase == "accepted" and ids == [approval.holder] and result.get("task_id") == approval.task_id
                and result.get("submitted") is not False and result.get("charged") is not False
                and not result.get("error") and not result.get("cancelled")):
            receipts = approval.receipts
            if (receipts is not None and receipts is _live_image_receipts(approval.chat) and approval.active()
                    and all(receipt.task_id != approval.task_id for receipt in receipts.values())):
                key = (approval.project, approval.holder)
                stopped = approval.stopped
                receipts.setdefault(key, ApprovedImageReceipt(approval.client, approval.task_id,
                                                              active=(lambda: not stopped()) if stopped else None))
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
                         timeout: float = DEFAULT_TIMEOUT_S, chat: str = "", *,
                         active: Callable[[], bool] | None = None, expected_client: str = "") -> dict:
    from .mcp_tools._context import APPROVED_IMAGE_ADMISSION, BOT_CHAT_ID

    holders = None
    receipt_chat = ""
    if action == "wait_generation" and payload.get("_approved_receipt") is True:
        ids = payload.get("ids")
        if (not isinstance(ids, list) or not ids or not all(isinstance(holder, str) and holder for holder in ids)
                or len(ids) != len(set(ids))):
            raise ValueError("Approved wait requires a list of holder IDs.")
        holders = tuple(ids)
        receipt_chat = BOT_CHAT_ID.get()
    admission = APPROVED_IMAGE_ADMISSION.get() if action == "generate_image" else None
    if admission is not None or action == "verify_approved_image_source" or (action == "get_canvas" and active is not None):
        receipt_chat = chat
    if admission is not None and admission.placement is not None:
        expected_client = admission.placement.client
    receipts = _live_image_receipts(receipt_chat) if receipt_chat else None
    user = _image_receipt_user(receipt_chat, project) if receipts is not None else None
    if user is None:
        receipts = None
    if (admission is not None or active is not None) and (receipts is None or (active is not None and not active())):
        raise ValueError("The approved image command is no longer available.")
    if holders is not None:
        accepted = {holder: receipts[(project, holder)] for holder in holders if receipts is not None
                    and (project, holder) in receipts}
        clients = {proof.client for proof in accepted.values()}
        if user is None or len(accepted) != len(holders) or len(clients) != 1:
            raise ValueError("Waiting for the approved images requires the original open browser page.")
        client = next(iter(clients))
        if not _registered_page(client, project, user):
            raise ValueError("Waiting for the approved images requires the original open browser page.")
        caller_active = active

        def wait_active() -> bool:
            return (receipts is _live_image_receipts(receipt_chat) and _registered_page(client, project, user)
                    and (caller_active is None or caller_active())
                    and all((current := receipts.get((project, holder))) is not None
                            and (current.client, current.task_id) == (proof.client, proof.task_id)
                            and (proof.active is None or proof.active()) for holder, proof in accepted.items()))

        active = wait_active
        if not active():
            raise ValueError("The approved image wait is no longer active.")
    elif expected_client:
        if user is None or not _registered_page(expected_client, project, user):
            if admission is not None:
                from .mcp_tools.canvas import approved_image_refusal
                return approved_image_refusal("approved_source_changed")
            raise ValueError("The verified browser page for this image is no longer available.")
        client = expected_client
    else:
        client, project = _target(project, user)
    command_id = uuid.uuid4().hex
    future: asyncio.Future = asyncio.get_running_loop().create_future()
    approval = None
    if admission is not None:
        approval = ImageSubmission(client, project, admission.model, admission.max_usd, future,
                                   lambda: not admission.active(), chat=receipt_chat, receipts=receipts, user=user,
                                   placement=admission.placement, reference_free=admission.reference_free)
        _image_submissions[command_id] = approval
    _pending[command_id] = future
    if approval is not None or holders is not None or active is not None:
        _receipt_origins[command_id] = _ReceiptOrigin(client, project, action, holders, receipt_chat, receipts, user, active)
    try:
        PromptServer.instance.send_sync(COMMAND_EVENT, {"id": command_id, "action": action, "project": project, "chat": chat, "args": payload}, client)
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
        _receipt_origins.pop(command_id, None)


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
    return web.json_response({"ok": True})


@routes.post("/comfyart/mcp_command_result")
async def post_command_result(request: web.Request) -> web.Response:
    body = await json_body(request)
    command_id = str(body.get("command_id") or "")
    future = _pending.get(command_id)
    if future is None or future.done():
        return web.json_response({"ok": False, "reason": "unknown or expired command"})
    origin = _receipt_origins.get(command_id)
    if origin and ((body.get("client_id"), body.get("project"), body.get("action"))
                   != (origin.client, origin.project, origin.action)
                   or _open_pages().get(origin.client) != origin.project):
        return web.json_response({"ok": False, "reason": "command page changed"}, status=403)
    if origin and origin.user is not None and (request_user(request) != origin.user
                                               or _page_users.get(origin.client) != origin.user):
        return web.json_response({"ok": False, "reason": "command owner changed"}, status=403)
    if origin and origin.active is not None and not origin.active():
        if origin.holders is not None:
            future.set_exception(ValueError("The approved image wait is no longer active."))
        else:
            future.set_result({"current": False})
        return web.json_response({"ok": False, "reason": "command owner changed"}, status=409)
    approval = _image_submissions.get(command_id)
    result = body.get("result")
    if approval is not None:
        if not _settle_image_receipt(approval, body):
            return web.json_response({"ok": False, "reason": "image submission in progress"}, status=409)
    elif body.get("ok"):
        if origin and origin.holders is not None:
            rows = result.get("results") if isinstance(result, dict) else None
            if (not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
                    or tuple(row.get("id") for row in rows) != origin.holders):
                return web.json_response({"ok": False, "reason": "command holders changed"}, status=403)
            await _record_placements(origin, rows)
            if future.done() or (origin.active is not None and not origin.active()):
                if not future.done():
                    future.set_exception(ValueError("The approved image wait is no longer active."))
                return web.json_response({"ok": False, "reason": "command owner changed"}, status=409)
        future.set_result(result if isinstance(result, dict) else {"result": result})
    else:
        future.set_exception(ValueError(str(body.get("error") or "command failed in the ComfyArt page")))
    return web.json_response({"ok": True})
