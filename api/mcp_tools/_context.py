import contextvars
from collections.abc import Callable

BOT_CHAT_ID: contextvars.ContextVar[str] = contextvars.ContextVar("comfyart_bot_chat", default="")
PROJECT: contextvars.ContextVar[str] = contextvars.ContextVar("comfyart_project", default="")
# #730: paid-guard bucket (real bot_chat, or __noturn__:<session/ip> when the call has no turn)
GUARD_CHAT_ID: contextvars.ContextVar[str] = contextvars.ContextVar("comfyart_guard_chat", default="")
MCP_EXTERNAL: contextvars.ContextVar[bool] = contextvars.ContextVar("comfyart_mcp_external", default=False)
APPROVED_IMAGE_MODEL: contextvars.ContextVar[str] = contextvars.ContextVar("comfyart_approved_image_model", default="")
APPROVED_IMAGE_MAX_USD: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "comfyart_approved_image_max_usd", default=None)
APPROVED_IMAGE_STOPPED: contextvars.ContextVar[Callable[[], bool] | None] = contextvars.ContextVar(
    "comfyart_approved_image_stopped", default=None)
APPROVED_IMAGE_USAGE: contextvars.ContextVar[tuple[str, int] | None] = contextvars.ContextVar(
    "comfyart_approved_image_usage", default=None)
APPROVED_LOCAL_USAGE: contextvars.ContextVar[tuple[str, int] | None] = contextvars.ContextVar(
    "comfyart_approved_local_usage", default=None)
