"""Exercise shared _tools_call in-memory. Only its image handler is synthetic."""
import asyncio
import json
import socket
from types import SimpleNamespace


def deny_network(*_args, **_kwargs):
    raise AssertionError("The in-memory probe does not permit network access.")


socket.socket.connect = deny_network
socket.socket.connect_ex = deny_network

import conftest
from ComfyArt.api import bot_turns, mcp, paid_guard
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID


async def main():
    chat = "fixture-late-approved-image"
    old_guard = paid_guard.begin_turn(chat, text="One image", provider_text="One image", lang="en")
    bot_turns.ACTIVE_TURNS[chat] = SimpleNamespace(handle=SimpleNamespace(stop_requested=False))
    entered, release = asyncio.Event(), asyncio.Event()
    stops = []

    async def late_handler(_args, *, approval_checked=False):
        from ComfyArt.api.mcp_tools import _context

        assert approval_checked
        stop_context = getattr(_context, "APPROVED_IMAGE_STOPPED", None)
        if stop_context is not None and (stopped := stop_context.get()) is not None:
            stops.append(stopped())
        else:
            stopped = None
        entered.set()
        await release.wait()
        if stopped:
            stops.append(stopped())
        return {"submitted": True, "ids": ["shape:fixture"]}

    mcp._multi_angle_preflight = lambda _name, args, _chat: (args, None)
    mcp.TOOLS["generate_image"] = {**mcp.TOOLS["generate_image"], "handler": late_handler}
    token = BOT_CHAT_ID.set(chat)
    try:
        task = asyncio.create_task(mcp._tools_call({"name": "generate_image", "arguments": {
            "prompt": "Blue square", "count": 1, "_approved_image": {"model": "fixture/image", "max_usd": 0.04},
        }}, external=False))
        await asyncio.wait_for(entered.wait(), timeout=2)
        paid_guard.end_turn(chat)
        replacement = paid_guard.begin_turn(chat, text="One image", provider_text="One image", lang="en")
        bot_turns.ACTIVE_TURNS[chat] = SimpleNamespace(handle=SimpleNamespace(stop_requested=False))
        release.set()
        result = await asyncio.wait_for(task, timeout=2)
        print(json.dumps({"original_done": old_guard.done, "replacement_done": replacement.done,
                          "replacement_used": replacement.used, "stop_before_after": stops,
                          "result_is_error": result["isError"]}))
    finally:
        BOT_CHAT_ID.reset(token)
        paid_guard.end_turn(chat)
        bot_turns.ACTIVE_TURNS.pop(chat)


asyncio.run(main())
