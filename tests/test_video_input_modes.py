import json
from copy import deepcopy
from unittest.mock import AsyncMock, Mock

import pytest

from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
from ComfyArt.bot.plan_quote import build_quote
from ComfyArt.bot.providers import TurnHandle, TurnRequest


ACTION = "generate_video"
FIRST = "shape:first"
LAST = "shape:last"
MOTION = "shape:motion"
SPEECH = "shape:speech"
REFERENCES = {
    "reference_images": ["shape:product"],
    "reference_videos": ["shape:camera"],
    "reference_audios": ["shape:voice"],
}

INVALID_INPUTS = [
    pytest.param({"first_frame": FIRST, "last_frame": LAST, "reference_images": ["shape:product"]},
                 id="frames-with-references"),
    pytest.param({"last_frame": LAST}, id="last-frame-alone"),
    pytest.param({"first_frame": FIRST, "motion_video": MOTION, "speech_audio": SPEECH},
                 id="motion-with-speech"),
    pytest.param({"first_frame": FIRST, "last_frame": LAST, "speech_audio": SPEECH},
                 id="frames-with-speech"),
    pytest.param({"first_frame": FIRST, "motion_video": MOTION, "reference_videos": ["shape:camera"]},
                 id="motion-with-references"),
    pytest.param({"reference_images": [f"shape:ref-{i}" for i in range(10)]}, id="too-many-images"),
    pytest.param({"speech_audio": SPEECH}, id="speech-without-first-frame"),
    pytest.param({"reference_images": "shape:product"}, id="reference-array-as-string"),
    pytest.param({"first_frame": " "}, id="blank-frame"),
]

VALID_INPUTS = [
    pytest.param({"first_frame": FIRST, "last_frame": FIRST, "duration": 5}, id="same-frame-loop"),
    pytest.param({"first_frame": FIRST, "last_frame": LAST}, id="distinct-frames"),
    pytest.param({"first_frame": FIRST, "speech_audio": SPEECH}, id="speech"),
    pytest.param({"first_frame": FIRST, "motion_video": MOTION}, id="motion"),
    pytest.param(REFERENCES, id="mixed-reference-types"),
    pytest.param({"reference_audios": REFERENCES["reference_audios"]}, id="audio-reference-only"),
    pytest.param({"first_frame": FIRST}, id="first-frame-only"),
    pytest.param({key: [] for key in REFERENCES}, id="empty-references"),
    pytest.param({}, id="plain"),
]


def assert_blocked(error):
    assert error["kind"] == "invalidVideoInputs"
    assert error["submitted"] is False
    assert error["fallback_blocked"] is True


@pytest.fixture
def downstream(monkeypatch):
    select = Mock(return_value={"model": "test-video-model"})
    approval = AsyncMock(return_value=None)
    relay = AsyncMock(return_value={"ids": ["shape:generated"]})
    monkeypatch.setattr(canvas, "select_model", select)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approval)
    monkeypatch.setattr(canvas, "_relay_run", relay)
    return select, approval, relay


@pytest.mark.parametrize("inputs", INVALID_INPUTS)
async def test_invalid_video_inputs_block_quote_and_run(inputs, downstream):
    select, approval, relay = downstream
    args = {"prompt": "Make a video", **inputs}
    model, quote = canvas.quote_route(ACTION, args, catalog={})
    assert model == ""
    assert quote.keys() == {"param_blocked"}
    assert_blocked(quote["param_blocked"])
    pricer = AsyncMock()
    plan = await build_quote([{"tool": ACTION, "arguments": args}], "en", threshold=1,
                             pricer=pricer, models_for=Mock())
    pricer.assert_not_called()
    assert plan is not None
    (line,) = plan.lines
    assert line.reason == "param_blocked"
    assert line.units == 0
    assert plan.ask is False

    error = await canvas.TOOLS[ACTION]["handler"](args)
    select.assert_not_called()
    approval.assert_not_called()
    relay.assert_not_called()
    assert_blocked(error)


@pytest.mark.parametrize("inputs", VALID_INPUTS)
async def test_valid_video_inputs_reach_quote_and_relay_unchanged(inputs, downstream):
    _, approval, relay = downstream
    args = {"prompt": "Make a video", **inputs}
    expected = deepcopy(args)

    model, quote = canvas.quote_route(ACTION, args, catalog={})
    assert model == "test-video-model"
    assert {key: value for key, value in quote.items() if key != "_model_choice"} == expected

    result = await canvas.TOOLS[ACTION]["handler"](args)
    assert result == relay.return_value
    approval.assert_awaited_once()
    relay.assert_awaited_once()
    action, relayed_args, fallback, _ = relay.await_args.args
    assert action == ACTION
    assert relayed_args == expected
    assert fallback == ""
    assert args == expected


@pytest.mark.parametrize("mode", ["explicit-plan", "implicit-call", "strict-gate"])
async def test_invalid_video_inputs_stop_local_dispatch(mode, monkeypatch):
    provider = LocalLlmProvider(base_url=lambda: "http://offline.invalid/v1")
    turn = TurnRequest(chat_id="video-input-test", user_text="Make a video", lang="en",
                       mcp_endpoint="http://offline.invalid/mcp", model="test")
    args = {"prompt": "Make a video", "last_frame": LAST}
    siblings = [(ACTION, {"prompt": prompt}) for prompt in ("Pan left", "Pan right")]
    fault = (ACTION, args)
    if mode == "explicit-plan":
        steps = [{"tool": name, "arguments": params} for name, params in [fault, *siblings]]
        fault = ("quote_plan", {"steps": steps})
    calls = [siblings[0], fault, siblings[1]]
    tools = [{"id": str(i), "function": {"name": name, "arguments": json.dumps(params)}}
             for i, (name, params) in enumerate(calls)]
    confirm, price, dispatch = AsyncMock(), AsyncMock(), AsyncMock()
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_emit_mcp", dispatch)
    strict = mode == "strict-gate"
    gate = _PlanGate(turn.chat_id, scope={} if strict else None)
    if strict:
        monkeypatch.setattr(gate, "blocks", Mock(side_effect=lambda name, args, raw: "last_frame" in args))
    allow = Mock()
    monkeypatch.setattr(gate, "allow", allow)
    messages, done = [], []
    emit = AsyncMock()

    result = await provider._dispatch_tools(
        tools, session=None, turn=turn, emit=emit, handle=TurnHandle(),
        messages=messages, done=done, lang="en", skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0}, gate=gate, usage=None, llm_model="test",
    )

    confirm.assert_not_called()
    price.assert_not_called()
    dispatch.assert_not_called()
    allow.assert_not_called()
    assert result is None
    assert not done
    assert [message["tool_call_id"] for message in messages] == [tool["id"] for tool in tools]
    for message in messages:
        assert message["role"] == "tool"
        packet = json.loads(message["content"])
        if message["tool_call_id"] == "1":
            assert_blocked(packet)
        else:
            assert packet["kind"] == "batchSkipped"
            assert packet["status"] == "skipped"
            assert packet["submitted"] is False
            assert packet["charged"] is False
    events = [call.args[0] for call in emit.await_args_list]
    assert all(event.t != "delta" for event in events)
    assert {event.id: event.is_error for event in events if event.t == "tool_result"} == {
        "0": False, "1": True, "2": False,
    }
