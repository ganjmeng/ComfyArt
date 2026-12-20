"""A stop during either live canvas read must outlast a late success response."""
import json

import pytest

from ComfyArt.bot.providers import TurnHandle
from test_agent_budget_391 import Rig, calls, card, reply, stop_of, store  # noqa: F401


@pytest.mark.parametrize(("stop_at", "legacy"), [(1, False), (2, False), (2, True), (None, False)],
                         ids=["initial", "final", "legacy-final", "complete"])
async def test_stop_during_delivery_check(monkeypatch, store, stop_at, legacy):
    handle = TurnHandle()
    checks = 0
    image = {"id": "shape:cover", "url": "http://x/cover.png"}
    closing = "封面已交付。"

    def mcp(name, args, index):
        nonlocal checks
        if name == "generate_image":
            return json.dumps({"ids": ["job"], "note": "call wait_generation"})
        if name == "wait_generation":
            return json.dumps({"status": "done", "results": [
                {"id": "job", "status": "done", **({} if legacy else {"delivered": 1}), "placed": True,
                 "shapes": [image["id"]], "urls": [image["url"]]},
            ]})
        assert name == "get_canvas"
        checks += 1
        if checks == stop_at:
            handle.stop_requested = True
        return json.dumps({"shapes": [image]})

    rig = Rig(monkeypatch, [
        calls(("generate_image", {"prompt": "cover", "model": "m"})),
        calls(("wait_generation", {"ids": ["job"]})),
        reply(closing),
    ], store=store, mcp=mcp, prices={"generate_image": 0.09})
    result, events = await rig.send("画一张封面", handle=handle)
    saved = store.get_run(result.run["run_id"])
    replies = [e.text for e in events if e.t == "delta"]
    assert len(rig.paid_mcp()) == 1
    assert any(b.get("name") == "wait_generation" and b["type"] == "tool_result"
               for b in saved["state"]["blocks"])
    if stop_at:
        assert result.run["self_check"]["placed_ids"] == [image["id"]]
        assert result.aborted and stop_of(result)["code"] == "user_stop"
        assert saved["status"] == "paused" and saved["stop"]["code"] == "user_stop"
        assert card(events)["submitted"] == 1 and checks == stop_at
        assert not replies and closing not in json.dumps(saved["state"], ensure_ascii=False)
    else:
        assert saved["status"] == "done" and checks == 2 and replies == [closing]
