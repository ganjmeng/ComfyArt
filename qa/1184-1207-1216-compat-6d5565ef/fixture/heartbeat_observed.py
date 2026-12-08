"""Count existing heartbeat entry calls without changing their behavior or timing."""

import json
import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def observe_heartbeat(monkeypatch, request):
    targets = {
        "test_s8_replay_claude_code_fifth_paid_submit_is_zero": False,
        "test_long_call_over_60s_keeps_the_lease": True,
    }
    name = request.node.originalname
    if name not in targets:
        yield
        return

    from ComfyArt.bot.agent_loop import RunContext

    original = RunContext.heartbeat_s
    observed = []

    def heartbeat(context):
        observed.append(True)
        return original(context)

    monkeypatch.setattr(RunContext, "heartbeat_s", heartbeat)
    yield
    with Path(os.environ["HEARTBEAT_TRACE"]).open("a", encoding="utf-8") as trace:
        trace.write(json.dumps({"test": request.node.name, "count": len(observed)}) + "\n")
    assert bool(observed) == targets[name]
