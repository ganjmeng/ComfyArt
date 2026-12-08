"""A single provider submit authorized by an active agent turn."""
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
import math
import os
import re
import secrets
import time
from typing import Callable

KEY = "_paid_handoff"
PROVIDER_KEY: ContextVar[str | None] = ContextVar("comfyart_paid_handoff", default=None)
WINDOW_S = 180
IMAGE_INPUTS = ("image", "images", "base", "mask", "mask_image", "video", "audio", "last_image",
                "reference_images", "reference_videos", "reference_audios", "control_image", "input_image", "input_images")
REFERENCE_MODES = {"", "content", "style", "composition"}
ERROR = ("已确认的备用型号或价格已失效，未提交、未扣费。请重新报价。 / "
         "The approved fallback model or price is no longer valid. Nothing was submitted or charged. Request a new quote.")
PRIMARY_ERROR = ("已确认的生成报价已失效，未提交、未扣费。请重新报价。 / "
                 "The approved generation quote is no longer valid. Nothing was submitted or charged. Request a new quote.")


class HandoffRefused(ValueError):
    def __init__(self, *, primary: bool = False):
        super().__init__(PRIMARY_ERROR if primary else ERROR)
        self.kind = "approvedQuoteChanged" if primary else "fallbackQuoteChanged"


class UndeliveredReference(HandoffRefused):
    """The source is outside the set delivered to this chat."""


@dataclass(frozen=True)
class ReferenceSeal:
    path: Path
    size: int
    digest: str

    def read(self) -> bytes:
        try:
            with self.path.open("rb") as source:
                data = source.read(self.size + 1)
        except OSError as exc:
            raise HandoffRefused() from exc
        if len(data) != self.size or hashlib.sha256(data).hexdigest() != self.digest:
            raise HandoffRefused()
        return data


@dataclass(frozen=True)
class RegionEdit:
    shape: str
    prompt: str
    rect: tuple[int, int, int, int]
    crop: tuple[int, int, int, int]

    @property
    def box(self) -> dict:
        return dict(zip(("x", "y", "w", "h"), self.crop))


def _identity(value: dict) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class NativeImageFrame:
    prompt: str
    ratio: str
    resolution: str

    def matches_payload(self, payload: dict) -> bool:
        return payload.get("aspect_ratio") == self.ratio and payload.get("resolution") == self.resolution


PrimaryFrame = tuple[str, int, int] | NativeImageFrame


@dataclass(frozen=True)
class PrimaryReprice:
    amount: float
    model: str
    frame: PrimaryFrame
    ref_modes: tuple[str, ...]
    references: tuple[ReferenceSeal, ...]
    route_inputs: str
    route: str
    payload: str

    def require_route(self, route: dict | None = None):
        from .provider_admin import _snapshot

        current = _snapshot(json.loads(self.route_inputs))
        if _identity(current) != self.route or (route is not None and _identity(route) != self.route):
            raise HandoffRefused(primary=True)

    def require_payload(self, payload: dict):
        if _primary_payload(payload, self.references) != self.payload:
            raise HandoffRefused(primary=True)


def _primary_payload(payload: dict, refs: tuple[ReferenceSeal, ...]) -> str:
    # The upload URL may change. The transport has already checked that this
    # field contains exactly the URLs of the approved bytes in approved order.
    bound = dict(payload)
    if refs:
        bound["images"] = [ref.digest for ref in refs]
    return _identity(bound)


@dataclass
class BrowserApproval:
    pricing: bool = False
    inputs: str = ""
    route: str = ""
    quoted_usd: float | None = None


@dataclass
class Handoff:
    expires_at: float
    chat_id: str
    user: str
    guard: object
    handle: object
    turn: object
    failed: str
    model: str
    amount: float
    references: tuple[ReferenceSeal, ...]
    region: RegionEdit | None = None
    forwarded: bool = False
    claimed: bool = False
    revoked: bool = False
    ratio: str = ""
    size: tuple[int, int] | None = None
    primary_frame: PrimaryFrame | None = None
    primary_ref_modes: tuple[str, ...] = ()
    repriced_usd: float | None = None
    increased_quote: PrimaryReprice | None = None
    approved_reprice: PrimaryReprice | None = None
    browser_approval: BrowserApproval | None = None
    scope_current: Callable[[], bool] | None = None

    def offer_reprice(self, amount: float, route_inputs: dict, route: dict, payload: dict):
        if (self.primary_frame is not None and self.approved_reprice is None and self.browser_approval is None
                and self.amount < amount < math.inf):
            self.increased_quote = PrimaryReprice(
                amount, self.model, self.primary_frame, self.primary_ref_modes, self.references,
                _identity(route_inputs), _identity(route), _primary_payload(payload, self.references),
            )

    def refusal(self) -> HandoffRefused:
        return HandoffRefused(primary=self.primary_frame is not None)

    @property
    def feature(self) -> str:
        return "image_edit" if self.references else "text_to_image"

    def require_active(self, user: str | None = None):
        from .bot_turns import ACTIVE_TURNS
        from .paid_guard import TURNS

        if (self.revoked or time.monotonic() >= self.expires_at or TURNS.get(self.chat_id) is not self.guard
                or self.guard.stopped or self.handle.stop_requested
                or ACTIVE_TURNS.get(self.chat_id) is not self.turn
                or (user is not None and self.user != user)
                or (self.scope_current is not None and not self.scope_current())):
            raise self.refusal()
        if self.turn is not None and self.turn.run_lease_check is not None and not self.turn.run_lease_check():
            raise self.refusal()


_pending: dict[str, Handoff] = {}


def applies(tool: str, args: dict) -> bool:
    return tool == "edit_region" or (tool == "generate_image" and args.get("count", 1) == 1
            and not any(args.get(key) for key in ("images", "image", "mask", "composition_plan", "multi_angle_stage"))
            and str(args.get("output_format", "")).lower() not in ("svg", "gif"))


def primary_supported(args: dict) -> bool:
    refs, modes = args.get("refs") or [], args.get("ref_modes") or []
    return (applies("generate_image", args)
            and all(args.get(key, 1) == 1 for key in ("n", "num_images"))
            and not any(args.get(key) for key in ("base", "region", "crop", "paste", "controls", "control", "prep"))
            and isinstance(refs, list) and isinstance(modes, list) and len(modes) <= len(refs)
            and all(mode in ("", "content") for mode in modes))


def native_image_frame(args: dict) -> NativeImageFrame | None:
    """Native aspect and tier are a provider contract even without exact pixel dimensions."""
    if not primary_supported(args) or args.get("width") is not None or args.get("height") is not None:
        return None
    prompt, ratio, resolution = (args.get(key) for key in ("prompt", "ratio", "resolution"))
    if not isinstance(prompt, str) or not prompt.strip() or not isinstance(ratio, str) or not isinstance(resolution, str):
        return None
    resolution = resolution.strip().lower()
    if not re.fullmatch(r"[1-9][0-9]?:[1-9][0-9]?", ratio) or resolution not in ("1k", "2k", "4k"):
        return None
    if str(args.get("edit_resolution", resolution)).strip().lower() != resolution:
        return None
    return NativeImageFrame(prompt, ratio, resolution)


def primary_frame(args: dict) -> PrimaryFrame:
    if not isinstance(args, dict) or not primary_supported(args):
        raise HandoffRefused(primary=True)
    native = native_image_frame(args)
    if native is not None:
        return native
    prompt, width, height = (args.get(key) for key in ("prompt", "width", "height"))
    if (not isinstance(prompt, str) or not prompt.strip()
            or any(type(value) is not int or value <= 0 for value in (width, height))):
        raise HandoffRefused(primary=True)
    return prompt, width, height


def reference_paths(chat_id: str, args: dict, action: str = "generate_image") -> tuple[Path, ...]:
    from .bot_turns import delivered_user_reference_map

    if action == "edit_region":
        shape = args.get("id")
        if not isinstance(shape, str) or not shape.startswith("shape:"):
            raise HandoffRefused()
        ref = delivered_user_reference_map(chat_id).get(shape) or {}
        if ref.get("kind") != "image":
            raise HandoffRefused()
        return (_reference_path(ref.get("src")),)
    refs = args.get("refs", [])
    if not isinstance(refs, list):
        raise HandoffRefused()
    values = ([args["base"]] if args.get("base") else []) + refs
    if not values:
        return ()
    if any(not isinstance(ref, str) or not ref for ref in values):
        raise HandoffRefused()
    modes = args.get("ref_modes") or []
    if not isinstance(modes, list) or any(not isinstance(mode, str) or mode not in REFERENCE_MODES for mode in modes):
        raise HandoffRefused()
    if args.get("base") and (any(mode not in ("", "content") for mode in modes)
                             or args.get("base_strength", 60) != 60):
        raise HandoffRefused()
    delivered = {key: ref["src"] for key, ref in delivered_user_reference_map(chat_id).items()
                 if ref["kind"] == "image"}
    owned = set(delivered.values())
    sources = [delivered.get(value, value) for value in values]
    if any(src not in owned for src in sources):
        raise UndeliveredReference()
    return tuple(_reference_path(src) for src in sources)


def _reference_path(value: object) -> Path:
    from .wavespeed import _local_path

    try:
        path = _local_path(value) if isinstance(value, str) else None
    except (OSError, ValueError) as exc:
        raise HandoffRefused() from exc
    if not path:
        raise HandoffRefused()
    # A delivered URL must still point to its file in the selected storage root.
    file = Path(path)
    try:
        if file.resolve(strict=True) != file or not file.is_file():
            raise HandoffRefused()
    except (OSError, RuntimeError) as exc:
        raise HandoffRefused() from exc
    return file


def seal_references(paths: tuple[Path, ...]) -> tuple[ReferenceSeal, ...]:
    seals = []
    try:
        for path in paths:
            with path.open("rb") as source:
                size = os.fstat(source.fileno()).st_size
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            seals.append(ReferenceSeal(path, size, digest))
    except OSError as exc:
        raise HandoffRefused() from exc
    return tuple(seals)


def reference_proof(references: tuple[ReferenceSeal, ...]) -> list[dict]:
    """Serialize source identity and byte digests in their original order for the saved approval."""
    return [{"source": hashlib.sha256(os.fsencode(ref.path)).hexdigest(),
             "size": ref.size, "sha256": ref.digest} for ref in references]


def _rect(args: dict, keys=("x", "y", "width", "height")) -> tuple[int, int, int, int]:
    values = tuple(args.get(key) for key in keys)
    if any(type(value) not in (int, float) or not -2**31 < value < 2**31 or int(value) != value for value in values):
        raise HandoffRefused()
    return tuple(map(int, values))


def plan_region(args: dict, seal: ReferenceSeal) -> RegionEdit:
    from PIL import Image
    from .wavespeed import crop_around

    rect = _rect(args)
    prompt = args.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise HandoffRefused()
    x, y, width, height = rect
    try:
        with Image.open(io.BytesIO(seal.read())) as img:
            if (img.format not in ("PNG", "JPEG") or "transparency" in img.info
                    or getattr(img, "is_animated", False) or img.getexif().get(274, 1) != 1):
                raise HandoffRefused()
            w, h = img.size
            img.load()
            if "A" in img.getbands() and img.getchannel("A").getextrema() != (255, 255):
                raise HandoffRefused()
    except (OSError, Image.DecompressionBombError) as exc:
        raise HandoffRefused() from exc
    if x < 0 or y < 0 or width <= 0 or height <= 0 or x + width > w or y + height > h:
        raise HandoffRefused()
    crop = crop_around(dict(zip(("x", "y", "w", "h"), rect)), w, h)
    # A full-size dimension can round down at an eight-pixel boundary. Keep the entire selection in the crop.
    crop["w"], crop["h"] = max(crop["w"], width), max(crop["h"], height)
    crop["x"] = max(x + width - crop["w"], min(crop["x"], x))
    crop["y"] = max(y + height - crop["h"], min(crop["y"], y))
    return RegionEdit(args["id"], prompt, rect, tuple(crop[key] for key in ("x", "y", "w", "h")))


def issue(chat_id: str, handle, failed: str, model: str, amount: float,
          references: tuple[ReferenceSeal, ...] = (), region: RegionEdit | None = None,
          *, frame: PrimaryFrame | None = None, ref_modes: tuple[str, ...] = (),
          reprice: PrimaryReprice | None = None, browser_scope: Callable[[], bool] | None = None,
          scope_current: Callable[[], bool] | None = None) -> str:
    from .bot_turns import ACTIVE_TURNS
    from .chat_store import get_chat
    from .paid_guard import TURNS

    if reprice is not None:
        if (model, amount, frame, ref_modes, references) != (
                reprice.model, reprice.amount, reprice.frame, reprice.ref_modes, reprice.references):
            raise HandoffRefused(primary=True)
        reprice.require_route()
    now = time.monotonic()
    for key in tuple(_pending):
        if _pending[key].expires_at <= now:
            _pending.pop(key)
    guard, turn = TURNS.get(chat_id), ACTIVE_TURNS.get(chat_id)
    if (not guard or not model or model == failed or not 0 <= amount < math.inf
            or (frame is not None and (failed or region or turn is None))
            or (browser_scope is not None and (frame is None or not references or reprice is not None))
            or (scope_current is not None and (frame is None or browser_scope is not None))
            or (guard.message_id and turn is None)
            or (turn is not None and (turn.handle is not handle or guard.message_id != turn.message_id))):
        raise HandoffRefused(primary=frame is not None)
    chat = get_chat(chat_id)
    handoff = Handoff(now + WINDOW_S, chat_id, (chat or {}).get("user") or "", guard, handle, turn,
                      failed, model, amount, references, region, primary_frame=frame, primary_ref_modes=ref_modes,
                      approved_reprice=reprice,
                      browser_approval=BrowserApproval() if browser_scope is not None else None,
                      scope_current=scope_current if scope_current is not None else browser_scope)
    handoff.require_active()
    key = secrets.token_urlsafe(32)
    _pending[key] = handoff
    return key


def forward(key: object, chat_id: str, action: str, failed: str, model: str, args: dict) -> dict:
    handoff = _lookup(key)
    if (handoff.forwarded or handoff.chat_id != chat_id or handoff.failed != failed or handoff.model != model
            or not applies(action, args)
            or (action == "edit_region") != (handoff.region is not None)
            or reference_paths(chat_id, args, action) != tuple(ref.path for ref in handoff.references)
            or (handoff.region is not None and (args.get("id"), args.get("prompt"), _rect(args))
                != (handoff.region.shape, handoff.region.prompt, handoff.region.rect))):
        raise handoff.refusal()
    if handoff.primary_frame is not None and (
            action != "generate_image" or primary_frame(args) != handoff.primary_frame
            or tuple(args.get("ref_modes") or ()) != handoff.primary_ref_modes):
        raise handoff.refusal()
    handoff.forwarded = True
    frame = handoff.primary_frame
    handoff.ratio = (frame.ratio if isinstance(frame, NativeImageFrame)
                     else str(args.get("_strict_user_ratio_994") or args.get("ratio") or ""))
    if args.get("width") and args.get("height"):
        handoff.size = (args["width"], args["height"])
    return {"token": key, "model": model, "feature": handoff.feature,
            **({"region": True} if handoff.region else {}),
            **({"primary": True} if handoff.primary_frame is not None else {}),
            **({"resolution": frame.resolution} if isinstance(frame, NativeImageFrame) else {}),
            **({"browser_approval": True} if handoff.browser_approval is not None else {})}


def _lookup(key: object, user: str | None = None) -> Handoff:
    handoff = _pending.get(key) if isinstance(key, str) else None
    if handoff is None:
        raise HandoffRefused()
    if handoff.claimed:
        raise handoff.refusal()
    handoff.require_active(user)
    return handoff


def _browser_inputs(inputs: dict) -> str:
    return _identity({key: value for key, value in inputs.items() if key != "confirmed"})


def preview_browser(key: object, user: str, inputs: dict, route: dict) -> Handoff | None:
    handoff = _pending.get(key) if isinstance(key, str) else None
    if handoff is None or handoff.browser_approval is None or inputs.get("confirmed") is True:
        return None
    handoff = _lookup(key, user)
    approval = handoff.browser_approval
    if not handoff.forwarded or approval.pricing:
        raise handoff.refusal()
    _validate_inputs(handoff, inputs)
    approval.inputs = _browser_inputs(inputs)
    approval.route = _identity(route)
    approval.pricing = True
    return handoff


def take(key: object, user: str | None, inputs: dict, *,
         browser_amount: float | None = None, route: dict | None = None) -> Handoff:
    handoff = _lookup(key, user)
    if not handoff.forwarded:
        raise handoff.refusal()
    handoff.claimed = True
    if handoff.browser_approval is not None:
        approval = handoff.browser_approval
        if (inputs.get("confirmed") is not True or approval.quoted_usd is None
                or browser_amount != approval.quoted_usd or route is None
                or approval.inputs != _browser_inputs(inputs) or approval.route != _identity(route)):
            raise handoff.refusal()
        handoff.amount = approval.quoted_usd
    _validate_inputs(handoff, inputs)
    return handoff


def _validate_inputs(handoff: Handoff, inputs: dict):
    from . import gif_image, svg_image

    if handoff.region is not None:
        rect = inputs.get("region")
        if (set(inputs) - {"feature", "model", "image", "region", "prompt", "confirmed"}
                or inputs.get("feature") != handoff.feature or inputs.get("model") != handoff.model
                or not isinstance(rect, dict) or _rect(rect, ("x", "y", "w", "h")) != handoff.region.rect
                or _reference_path(inputs.get("image")) != handoff.references[0].path
                or inputs.get("prompt") != handoff.region.prompt):
            raise HandoffRefused()
        return
    params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
    frame = handoff.primary_frame
    if frame is not None:
        if isinstance(frame, NativeImageFrame):
            frame_ok = inputs.get("prompt") == frame.prompt and inputs.get("resolution") == frame.resolution
        else:
            frame_ok = primary_frame({k: v for k, v in inputs.items() if k != "images"}) == frame
        if not frame_ok or inputs.get("refs") or set(params) - {"quality"}:
            raise handoff.refusal()
    images = inputs.get("images", [])
    other_media = tuple(key for key in IMAGE_INPUTS if key != "images")
    if (inputs.get("feature") != handoff.feature or inputs.get("model") != handoff.model
            or inputs.get("tool") not in (None, "generate_image")
            or gif_image.requests_gif(inputs) or svg_image.requests_svg(inputs)
            or any(source.get(field, 1) != 1 for source in (inputs, params) for field in ("count", "n", "num_images"))
            or any(inputs.get(field) for field in (*other_media, "custom", "prep", "control", "controls", "paste",
                                                   "scenes", "_reference_video"))
            or any(key in params for key in IMAGE_INPUTS)
            or not isinstance(images, list)
            or (handoff.size is not None and (inputs.get("width"), inputs.get("height")) != handoff.size)):
        raise handoff.refusal()
    try:
        paths = tuple(_reference_path(value) for value in images)
    except HandoffRefused as exc:
        raise handoff.refusal() from exc
    if paths != tuple(ref.path for ref in handoff.references):
        raise handoff.refusal()
    if handoff.ratio:
        try:
            rw, rh = (int(part) for part in handoff.ratio.split(":"))
            w, h = inputs["width"], inputs["height"]
            if abs(w * rh / (h * rw) - 1) > 0.01:
                raise handoff.refusal()
        except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
            raise handoff.refusal() from exc


def receipt(key: object) -> float | None:
    handoff = _pending.get(key) if isinstance(key, str) else None
    return handoff.repriced_usd if handoff is not None and handoff.primary_frame is not None else None


def reprice_offer(key: str) -> PrimaryReprice | None:
    handoff = _pending.get(key)
    return handoff.increased_quote if handoff is not None else None


def diagnostic_attempt_id(key: str) -> str:
    """Identify a protected attempt without persisting its actionable approval token."""
    return hashlib.sha256(b"comfyart.generation.diagnostic\0" + key.encode("ascii")).hexdigest()


def finish(key: str):
    handoff = _pending.pop(key, None)
    if handoff is not None:
        handoff.revoked = True
