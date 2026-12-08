"""A single provider submit authorized by an active agent turn."""
from contextvars import ContextVar
from dataclasses import dataclass
import math
import secrets
import time

KEY = "_paid_handoff"
PROVIDER_KEY: ContextVar[str | None] = ContextVar("comfyart_paid_handoff", default=None)
WINDOW_S = 180
FEATURE = "text_to_image"
ERROR = ("已确认的备用型号或价格已失效，未提交、未扣费。请重新报价。 / "
         "The approved fallback model or price is no longer valid. Nothing was submitted or charged. Request a new quote.")


class HandoffRefused(ValueError):
    def __init__(self):
        super().__init__(ERROR)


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
    forwarded: bool = False
    claimed: bool = False
    revoked: bool = False
    ratio: str = ""
    size: tuple[int, int] | None = None

    def require_active(self, user: str | None = None):
        from .bot_turns import ACTIVE_TURNS
        from .paid_guard import TURNS

        if (self.revoked or time.monotonic() >= self.expires_at or TURNS.get(self.chat_id) is not self.guard
                or self.guard.stopped or self.handle.stop_requested
                or ACTIVE_TURNS.get(self.chat_id) is not self.turn
                or (user is not None and self.user != user)):
            raise HandoffRefused()
        if self.turn is not None and self.turn.run_lease_check is not None and not self.turn.run_lease_check():
            raise HandoffRefused()


_pending: dict[str, Handoff] = {}


def applies(tool: str, args: dict) -> bool:
    return (tool == "generate_image" and args.get("count", 1) == 1
            and not any(args.get(key) for key in ("base", "refs", "images", "image", "mask", "ref_modes",
                                                  "composition_plan", "multi_angle_stage"))
            and str(args.get("output_format", "")).lower() not in ("svg", "gif"))


def issue(chat_id: str, handle, failed: str, model: str, amount: float) -> str:
    from .bot_turns import ACTIVE_TURNS
    from .chat_store import get_chat
    from .paid_guard import TURNS

    now = time.monotonic()
    for key in tuple(_pending):
        if _pending[key].expires_at <= now:
            _pending.pop(key)
    guard, turn = TURNS.get(chat_id), ACTIVE_TURNS.get(chat_id)
    if (not guard or not model or model == failed or not 0 <= amount < math.inf
            or (guard.message_id and turn is None)
            or (turn is not None and (turn.handle is not handle or guard.message_id != turn.message_id))):
        raise HandoffRefused()
    chat = get_chat(chat_id)
    handoff = Handoff(now + WINDOW_S, chat_id, (chat or {}).get("user") or "", guard, handle, turn,
                      failed, model, amount)
    handoff.require_active()
    key = secrets.token_urlsafe(32)
    _pending[key] = handoff
    return key


def forward(key: object, chat_id: str, action: str, failed: str, model: str, args: dict) -> dict:
    handoff = _lookup(key)
    if (handoff.forwarded or handoff.chat_id != chat_id or handoff.failed != failed or handoff.model != model
            or not applies(action, args)):
        raise HandoffRefused()
    handoff.forwarded = True
    handoff.ratio = str(args.get("_strict_user_ratio_994") or args.get("ratio") or "")
    if args.get("width") and args.get("height"):
        handoff.size = (args["width"], args["height"])
    return {"token": key, "model": model}


def _lookup(key: object, user: str | None = None) -> Handoff:
    handoff = _pending.get(key) if isinstance(key, str) else None
    if handoff is None or handoff.claimed:
        raise HandoffRefused()
    handoff.require_active(user)
    return handoff


def take(key: object, user: str | None, inputs: dict) -> Handoff:
    from . import gif_image, svg_image

    handoff = _lookup(key, user)
    if not handoff.forwarded:
        raise HandoffRefused()
    handoff.claimed = True
    params = inputs.get("params") if isinstance(inputs.get("params"), dict) else {}
    if (inputs.get("feature") != FEATURE or inputs.get("model") != handoff.model
            or inputs.get("tool") not in (None, "generate_image")
            or gif_image.requests_gif(inputs) or svg_image.requests_svg(inputs)
            or any(source.get(field, 1) != 1 for source in (inputs, params) for field in ("count", "n", "num_images"))
            or any(inputs.get(field) for field in ("custom", "image", "images", "video", "base", "mask", "prep",
                                                   "control", "controls", "paste", "scenes", "_reference_video"))
            or (handoff.size is not None and (inputs.get("width"), inputs.get("height")) != handoff.size)):
        raise HandoffRefused()
    if handoff.ratio:
        try:
            rw, rh = (int(part) for part in handoff.ratio.split(":"))
            w, h = inputs["width"], inputs["height"]
            if abs(w * rh / (h * rw) - 1) > 0.01:
                raise HandoffRefused()
        except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
            raise HandoffRefused() from exc
    return handoff


def finish(key: str):
    handoff = _pending.pop(key, None)
    if handoff is not None:
        handoff.revoked = True
