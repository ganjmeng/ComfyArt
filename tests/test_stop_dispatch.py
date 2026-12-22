"""A stopped batch is not an interrupted batch that should be replayed."""
import json

import pytest

from ComfyArt.bot.providers import TurnHandle
from test_agent_budget_391 import Rig, calls, card, reply, stop_of, store  # noqa: F401


@pytest.mark.parametrize("stop_at", ["write", "confirm", "decline", "submitted"])
async def test_stop_keeps_completed_calls_without_replaying_siblings(monkeypatch, store, stop_at):
    handle = TurnHandle()
    write = ("add_text", {"text": "Exhibition"})
    image = ("generate_image", {"prompt": "New exhibition poster"})
    # Paid first on purpose. Free canvas actions are dispatched before the quote.
    batch = calls(image, write, ("update_shapes", {"updates": []}))
    seen = []

    def mcp(name, args, index):
        if (name, stop_at) in {("add_text", "write"), ("generate_image", "submitted")}:
            handle.stop_requested = True
        return json.dumps({"ids": ["shape:poster"]} if name == "generate_image" else {"id": f"shape:{index}"})

    rig = Rig(monkeypatch, [batch], store=store, mcp=mcp)

    async def price(*args):
        seen.append("priced")
        return 2.0, "quote", "offline"

    async def confirm(*args, **kwargs):
        if stop_at == "confirm":
            handle.stop_requested = True
            return "cancel"
        return "cancel" if stop_at == "decline" else "start"

    monkeypatch.setattr(rig.p, "_price_one", price)
    monkeypatch.setattr(rig.p, "_confirm_plan", confirm)
    result, events = await rig.send("Set up an exhibition board", handle=handle)
    if stop_at == "decline":
        assert stop_of(result)["code"] == "user_stop:quote_declined"
    else:
        assert result.aborted and stop_of(result)["code"] == "user_stop"
        assert card(events)["submitted"] == int(stop_at == "submitted")
    expected = ["add_text"] if stop_at == "write" else ["add_text", "update_shapes"]
    if stop_at == "submitted":
        expected.append("generate_image")
    assert [name for name, _ in rig.mcp] == expected
    assert [e.name for e in events if e.t == "tool_result"] == expected
    assert bool(seen) == (stop_at != "write")

    resumed = Rig(monkeypatch, [reply("Ready")], store=store)
    await resumed.send("Continue", resume=result.run["run_id"])
    assert not resumed.mcp
    history = resumed.requests[0]
    ids = [tc["id"] for m in history for tc in m.get("tool_calls", [])]
    assert ids == [m["tool_call_id"] for m in history if m["role"] == "tool"]
    assert len(ids) == len(expected)
