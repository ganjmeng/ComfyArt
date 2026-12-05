"""ask_user schema stays a plain object; choice questions cannot hide options.

Text questions (placeholder + allow_other, no options) still render a card.
A choice question, or a prompt that enumerates A./B. or 1./2. choices, is
rejected with a repairable error even after an ask_allow_other skill forces
allow_other. No paid API calls.
"""
from __future__ import annotations

import copy

import pytest

from ComfyArt.api import bot_asks, provider_admin
from ComfyArt.api.mcp_tools import TOOLS
from ComfyArt.api.mcp_tools.bot_tools import ASK_USER_SCHEMA
from ComfyArt.bot.llm_input_envelope import validate_envelope
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.skill_output import strip_ask_preselect

_OPEN_SKILL = "commerce-strategist"  # agent_plan + ask_allow_other
_TOP_COMBINATORS = ("anyOf", "oneOf", "allOf")
_OPTS = [{"id": "A", "label": "Soft"}, {"id": "B", "label": "Bold"}]


def _catalog() -> list[dict]:
    return [
        {"name": name, "description": spec["description"], "inputSchema": spec["inputSchema"]}
        for name, spec in TOOLS.items()
    ]


def _ask_parameters(tools: list[dict]) -> dict:
    tool = next(t for t in tools if t["function"]["name"] == "ask_user")
    return tool["function"]["parameters"]


def _assert_plain_object(params: dict) -> None:
    assert params["type"] == "object"
    assert not any(key in params for key in _TOP_COMBINATORS)
    assert "properties" in params
    item = params["properties"]["questions"]["items"]
    assert "anyOf" in item
    text, choice = item["anyOf"]
    assert "placeholder" in text["required"]
    assert "options" not in text["required"]
    assert "not" not in text and "not" not in choice
    assert choice["properties"]["options"]["minItems"] == 2
    assert "options" in choice["required"]
    # options is not blanket-required on every question
    assert item["required"] == ["id", "prompt"]
    blob = " ".join(
        params["properties"][name].get("description", "")
        for name in ("prompt", "options", "questions")
    )
    assert "questions" in blob and "prompt" in blob and "options" in blob


def _chat_body(tools: list[dict]) -> dict:
    return {
        "model": "deepseek-flash",
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 32,
        "temperature": 0.2,
        "stream": False,
        "tools": tools,
        "tool_choice": "auto",
    }


def test_deepseek_and_wavespeed_keep_a_plain_object_and_nested_anyof():
    """Both providers send the same ask_user parameters: type object, anyOf only per question."""
    built = LocalLlmProvider._build_tools(_catalog())
    params = _ask_parameters(built)
    assert params is ASK_USER_SCHEMA
    _assert_plain_object(params)

    body = _chat_body(built)
    # WaveSpeed / settings: no official lock, adapt_llm_body does not rewrite tools.
    assert provider_admin._llm_lock.get() is None
    wavespeed = provider_admin.adapt_llm_body(
        copy.deepcopy(body), "https://llm.wavespeed.ai/v1/chat/completions")
    ws_params = _ask_parameters(wavespeed["tools"])
    _assert_plain_object(ws_params)

    route = provider_admin.llm_route({"provider": "deepseek", "model": "deepseek-flash"})
    assert route["adapter"] == "deepseek_official"
    token = provider_admin._llm_lock.set(route)
    try:
        official = provider_admin.adapt_llm_body(
            copy.deepcopy(body), "https://api.deepseek.com/chat/completions")
    finally:
        provider_admin._llm_lock.reset(token)
    ds_params = _ask_parameters(official["tools"])
    _assert_plain_object(ds_params)
    assert ds_params == ws_params
    # Official function-calling check: parameters stay type object, nested anyOf included.
    ask_only = [t for t in official["tools"] if t["function"]["name"] == "ask_user"]
    envelope_body = {**official, "tools": ask_only, "max_tokens": 32}
    checked = validate_envelope(envelope_body)
    assert checked.tool_schema_bytes > 0
    sent = _ask_parameters(envelope_body["tools"])
    assert sent["type"] == "object"
    assert not any(key in sent for key in _TOP_COMBINATORS)
    assert "anyOf" in sent["properties"]["questions"]["items"]


def test_legacy_call_must_send_prompt_and_options_or_questions(monkeypatch):
    monkeypatch.setattr(bot_asks, "card_lang", lambda: "zh")
    with pytest.raises(ValueError) as missing:
        bot_asks.validate_spec({"allow_skip": True})
    text = str(missing.value)
    assert "prompt is required" in text
    assert "questions" in text and "options" in text
    assert "没有渲染卡片" in text and "重新调用 ask_user" in text

    with pytest.raises(ValueError) as bare_prompt:
        bot_asks.validate_spec({"prompt": "Which way?"})
    assert "options must be a list of 2..12 items" in str(bare_prompt.value)
    assert "没有渲染卡片" in str(bare_prompt.value)

    spec = bot_asks.validate_spec({"prompt": "Which way?", "options": _OPTS})
    assert [o["id"] for o in spec["options"]] == ["A", "B"]


@pytest.mark.parametrize("prompt", [
    "Which direction?\nA. Soft light\nB. Hard light",
    "Which direction?\nA) Soft\nB) Hard",
    "Which framing?\n1. Wide\n2. Tight",
    "Which direction? A. Soft light B. Hard light",
])
def test_options_embedded_in_the_prompt_are_rejected_even_when_allow_other_is_forced(monkeypatch, prompt):
    monkeypatch.setattr(bot_asks, "card_lang", lambda: "zh")
    raw = {"questions": [{
        "id": "direction",
        "prompt": prompt,
        "allow_other": False,
    }]}
    forced = strip_ask_preselect(raw, _OPEN_SKILL)
    assert forced["questions"][0]["allow_other"] is True
    with pytest.raises(ValueError) as err:
        bot_asks.validate_spec(forced)
    text = str(err.value)
    assert "pass them as options" in text
    assert "没有渲染卡片" in text and "重新调用 ask_user" in text


def test_choice_question_without_options_is_rejected_even_when_allow_other_is_forced(monkeypatch):
    monkeypatch.setattr(bot_asks, "card_lang", lambda: "zh")
    for extra in (
        {"multi_select": False},
        {"min_selections": 1},
        {"max_selections": 1},
        {"preselect": False},
    ):
        raw = {"questions": [{"id": "pick", "prompt": "Which one?", "allow_other": False, **extra}]}
        forced = strip_ask_preselect(copy.deepcopy(raw), _OPEN_SKILL)
        # preselect is cleared by the open-card pass; the other choice controls stay.
        if "preselect" not in extra:
            assert forced["questions"][0]["allow_other"] is True
            with pytest.raises(ValueError) as err:
                bot_asks.validate_spec(forced)
            text = str(err.value)
            assert "needs options" in text or "pass the choices as options" in text
            assert "没有渲染卡片" in text
        else:
            assert "preselect" not in forced["questions"][0]
            # The marker was stripped, so validate the original choice shape directly.
            with pytest.raises(ValueError) as err:
                bot_asks.validate_spec(raw)
            assert "choice question" in str(err.value) and "pass the choices as options" in str(err.value)


async def test_ask_allow_other_skill_still_rejects_a_choice_question_and_a_hidden_list(monkeypatch):
    from ComfyArt.api.mcp_tools import bot_tools

    monkeypatch.setattr(bot_asks, "card_lang", lambda: "zh")
    monkeypatch.setattr(bot_tools, "bot_turn_state", lambda: ("c-open", object()))
    monkeypatch.setattr(bot_tools, "_active_skill", lambda _chat: _OPEN_SKILL)

    async def must_not_render(*_a, **_k):
        raise AssertionError("a rejected ask_user must not render a card")

    monkeypatch.setattr(bot_tools, "_await_ask", must_not_render)
    with pytest.raises(ValueError) as choice:
        await bot_tools.ask_user({"questions": [{
            "id": "pick", "prompt": "Which one?", "multi_select": True,
        }]})
    assert "multi-select" in str(choice.value) and "没有渲染卡片" in str(choice.value)

    with pytest.raises(ValueError) as hidden:
        await bot_tools.ask_user({"questions": [{
            "id": "pick",
            "prompt": "Pick one:\nA. Soft\nB. Bold",
        }]})
    assert "pass them as options" in str(hidden.value)
    assert "把每道题拆进 questions[]，每道题自带 options（2..12 个）" in str(hidden.value)
    assert "没有渲染卡片" in str(hidden.value)

    # preselect is stripped before validate_spec; the pre-strip check still rejects it.
    with pytest.raises(ValueError) as pre:
        await bot_tools.ask_user({"questions": [{
            "id": "pick", "prompt": "Which one?", "preselect": False,
        }]})
    assert "choice question" in str(pre.value) and "pass the choices as options" in str(pre.value)
    assert "没有渲染卡片" in str(pre.value)


async def test_text_question_with_allow_other_still_renders_a_card(monkeypatch):
    from ComfyArt.api.mcp_tools import bot_tools

    monkeypatch.setattr(bot_tools, "bot_turn_state", lambda: ("c-open", object()))
    monkeypatch.setattr(bot_tools, "_active_skill", lambda _chat: _OPEN_SKILL)
    seen: dict = {}

    async def render(_chat, _state, spec, **_kwargs):
        seen["spec"] = spec
        return {"status": "answered", "selected": [], "other_text": "navy",
                "answers": {"note": {"selected": [], "other_text": "navy"}}}

    monkeypatch.setattr(bot_tools, "_await_ask", render)
    out = await bot_tools.ask_user({"questions": [{
        "id": "note",
        "prompt": "Anything else to add?",
        "placeholder": "Type it here",
    }]})
    q = seen["spec"]["questions"][0]
    assert q["options"] == [] and q["allow_other"] is True
    assert q["placeholder"] == "Type it here"
    assert out["status"] == "answered" and out["other_text"] == "navy"

    # A choice question that actually sends options still renders, allow_other included.
    out2 = await bot_tools.ask_user({"questions": [{
        "id": "look",
        "prompt": "Which direction?",
        "options": _OPTS,
        "allow_other": True,
        "placeholder": "Something else",
    }]})
    assert out2["status"] == "answered"
    assert [o["id"] for o in seen["spec"]["questions"][0]["options"]] == ["A", "B"]
