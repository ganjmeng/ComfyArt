"""A planner failure can still deliver an independently verified native PNG."""

import json
import re
from urllib.parse import parse_qs, urlsplit

import aiohttp
import pytest

from ComfyArt.bot import agent_loop, local_llm
from ComfyArt.bot.llm_call_guard import ENV_MAX_ATTEMPTS
from test_agent_budget_391 import Rig, calls, card, stop_of
from test_native_artboard_self_check import (
    FRAME, GOAL, LIVE, REQUEST, TOOL, check, export_blocks, live_artboard, saved_export_png,
)


@pytest.mark.parametrize("failure,state", [
    ("timeout", "current"), ("http-503", "current"), ("truncated", "current"), ("network", "current"),
    ("timeout", "stale-frame"), ("http-503", "changed-file"), ("network", "no-canvas"),
])
async def test_planner_failure_delivers_only_a_verified_native_png(monkeypatch, saved_export_png, failure, state):
    filename = "final (approved).png"
    _, receipt = saved_export_png(filename)
    canvas = live_artboard()

    def mcp(name, args, _index):
        if name == TOOL:
            assert args == REQUEST
            return json.dumps(receipt)
        assert name == "get_canvas"
        assert args == {"export_revisions_for": [FRAME]}
        return json.dumps({} if state == "no-canvas" else canvas)

    def script(_messages, index):
        if index == 0:
            return calls((TOOL, REQUEST))
        assert 1 <= index <= 3
        assert rig.mcp[0] == (TOOL, REQUEST)
        if index == 1:
            # Change state after the export tool has returned success.
            if state == "stale-frame":
                canvas["export_revisions"][FRAME]["content_revision"] = "c" * 64
            elif state == "changed-file":
                saved_export_png(filename, color="white")
        if failure == "timeout":
            return TimeoutError("planner timed out")
        if failure == "network":
            return aiohttp.ServerDisconnectedError()
        if failure == "truncated":
            return {"choices": [{"finish_reason": "length", "message": {"content": "partial"}}]}
        return local_llm.LlmHttpError(503, "planner unavailable")

    monkeypatch.setenv(ENV_MAX_ATTEMPTS, "3")
    rig = Rig(monkeypatch, script, mcp=mcp)
    monkeypatch.setattr(local_llm, "_KNOWN_TOOLS", local_llm._KNOWN_TOOLS | {TOOL})
    result, events = await rig.send(GOAL)

    stop = stop_of(result)
    assert result.run["status"] == "paused"
    expected = {"network": "network", "truncated": "output_truncated"}.get(failure, "llm_retry_exhausted")
    assert stop["code"] == "error:" + expected
    assert result.error and result.error == stop["detail"]
    assert card(events)["stop"] == stop and card(events)["can_continue"]
    assert rig.n == (4 if expected == "llm_retry_exhausted" else 2)
    assert result.run["log"]["paid_calls"] == 0 and not rig.paid_mcp()
    assert [args for name, args in rig.mcp if name == TOOL] == [REQUEST]

    deltas = [event.text for event in events if event.t == "delta"]
    passed = state == "current"
    assert result.run["self_check"]["self_check"] == ("pass" if passed else "fail")
    if passed:
        [delta] = deltas
        [destination] = re.findall(r"\[[^\]]+\]\(([^\s()<>]+)\)", delta)
        url = urlsplit(destination)
        assert (url.scheme, url.netloc, url.path, url.fragment) == ("", "", "/api/view", "")
        assert parse_qs(url.query) == {"filename": [filename], "subfolder": ["comfyart"], "type": ["input"]}
    else:
        assert deltas == []


def test_resumed_turn_cannot_reissue_an_earlier_export():
    earlier = export_blocks()
    verified = check(GOAL, earlier, canvas_export_revisions=LIVE)
    assert verified.passed and verified.canvas_checked
    assert not agent_loop._interrupted_export_links(verified, [], "en")
    assert not agent_loop._interrupted_export_links(verified, earlier[1:], "en")
