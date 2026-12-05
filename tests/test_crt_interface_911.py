"""#1135 (#911 #43 crt-interface): plaza direct entry, one-round zero-preselect ask_user,
and a single confirmed 4:3 CRT hero. $0 — no paid API calls."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ComfyArt.api import bot_asks
from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    CALL_PLAN_SKILLS,
    OUTPUTS,
    TYPE_OUTPUTS_982,
    TYPED_USER_RATIOS_994,
    USER_RATIOS,
    VIDEO_SKILLS,
    agent_visible_output,
    strip_ask_preselect,
    apply_generate,
    resolve,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "crt-interface"
SKILLS_TS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
ZH = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
EN = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))


def _entry() -> str:
    m = re.search(rf"\{{ id: '{SID}', name: t\('[^']+'\), instructions: [\s\S]*?inputs: [^\n]+\}},", SKILLS_TS)
    assert m, "crt-interface skill entry missing"
    return m.group(0)


def _instructions() -> str:
    m = re.search(r"instructions:\s*'((?:\\'|[^'])*)'", _entry())
    assert m, "instructions missing"
    return m.group(1).replace("\\'", "'").replace("\\n", "\n")


def test_locales_cover_featured_and_hover_pins_stay():
    assert ZH["skills.crtInterface"] == "CRT 复古界面"
    assert EN["skills.crtInterface"] == "CRT Retro Interface"
    assert ZH["skills.desc.crt-interface"] == "主题化 CRT 复古界面插画"
    assert EN["skills.desc.crt-interface"] == "Theme-driven CRT retro interface illustrations"
    assert ZH["skills.cat.crt-interface"] == "社媒"
    assert EN["skills.cat.crt-interface"] == "Social Media"
    e = _entry()
    assert "cover: cover812('crt-interface')" in e
    assert "examples: ex812('crt-interface', [1, 2])" in e
    assert "featured: feat812('crt-interface', [1, 2])" in e
    assert "video:" not in e  # #812 hover stays unset
    for alias in (SID, "CRT 复古界面", "CRT Retro Interface"):
        assert resolve(alias) == SID


def test_plaza_direct_entry_drops_presets_and_uses_reference_card_inputs():
    e = _entry()
    assert "plazaComposerDefault: true" in e
    assert e.index("plazaComposerDefault: true") < e.index("inputs:")
    assert "presets:" not in e
    assert "P('" not in e
    assert "inputs: REF_CARD_INPUTS_687" in e
    for gone in ("P('green'", "P('amber'", "P('blue'", "I('theme'", "VISUAL"):
        assert gone not in e, gone


def test_backend_and_frontend_single_4_3_agent_plan():
    assert SID not in TYPE_OUTPUTS_982
    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1536, "4:3", 1)
    assert row["media"] == "image"
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["ratio_pixels"] is AGENT_PLAN_RATIO_PIXELS
    assert row["ratio_pixels"]["4:3"] == (2048, 1536)
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ask_allow_other"] is True
    assert "calls" not in row and "provisional" not in row
    assert SID not in CALL_PLAN_SKILLS
    assert SID not in VIDEO_SKILLS
    assert USER_RATIOS[SID] == dict(TYPED_USER_RATIOS_994)
    assert USER_RATIOS[SID]["4:3"] == AGENT_PLAN_RATIO_PIXELS["4:3"]

    m = re.search(rf"'{SID}':\s*\{{([^}}]+)\}}", SKILLS_TS)
    assert m, "SKILL_OUTPUT crt-interface missing"
    body = m.group(1)
    for needle in (
        "width: 2048", "height: 1536", "ratio: '4:3'", "images: 1",
        "media: 'image'", "agent_plan: true", "no_placeholder_quote: true",
        "ratio_pixels: AGENT_PLAN_RATIO_PIXELS",
    ):
        assert needle in body, needle
    assert "calls:" not in body and "provisional:" not in body

    vis = agent_visible_output(row, "")
    assert vis is not None
    for key in ("width", "height", "ratio", "images"):
        assert key not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)


def test_instructions_are_one_round_zero_preselect_and_one_hero():
    instr = _instructions()
    low = instr.lower()
    assert low.startswith("you are a production crt retro-interface illustrator")
    assert "ask_user" in low
    assert "call ask_user once" in low
    assert "nothing is preselected" in low
    assert "allow_other true on every question" in low
    assert "zero quote and zero generation before that submit" in low
    assert "phosphor color" in low and "interface information modules" in low and "aspect ratio" in low
    assert "single hero" in low or "single card" in low
    assert "do not split phosphor color and aspect ratio into two rounds" in low
    assert "do not hardcode the question text or the module names" in low
    assert "fixed option list" in low and "pixel size" in low and "model name" in low
    assert "questions[]" in low and "exactly 4 questions" in low
    assert "quote_plan" in low and "4:3" in low
    quote_clause = re.search(r"call quote_plan once \([^)]*\)", instr)
    assert quote_clause, "quote_plan clause missing"
    assert "count=1" not in quote_clause.group(0)
    assert "confirmed image count" in quote_clause.group(0).lower()
    assert "1 when left open" in quote_clause.group(0).lower()
    assert "one price" in low
    assert "output lock ratio table" in low
    assert "wait for explicit confirmation" in low
    assert "image count follows the confirmed count_table answer: one quote_plan covering that many frames, all at the confirmed ratio, each generate_image with count=1. when count was left open, deliver one image." in low
    assert "a 3-set or a 5-set answer does not become extra quotes or extra images" not in low
    assert "after the user confirms, call generate_image once per confirmed frame, each with count=1, the same palette and ratio, and a different composition per frame." in low
    assert "different composition per frame" in low
    assert "still exactly one quote_plan" in low
    assert "wait_generation" in low
    assert "never auto-continue" in low and "never generate video" in low
    assert "hard-pixel" in low and "no gradients" in low and "no transparency" in low
    assert "scanlines" in low and "barrel distortion" in low
    assert "deep ink" in low and "classic green phosphor" in low
    assert "unframed foreground" in low
    assert "mascot identity anchor" in low and "invent an exaggerated terminal mascot" in low
    assert "ref_modes content" in low
    assert "in quotes" in low and "tait-crt-interface-skill" in low
    for banned in (
        "lovart", "uploaded file", "seedream", "nano-banana", "nano banana",
        "flux", "gpt-image", "gpt image", "taktflow", "mora atelier", "2048", "1536", "1024",
    ):
        assert banned not in low, banned


def _marked_table(instr: str, name: str) -> list[tuple[str, str]]:
    body = re.search(rf"{name}\n(.*?)\nEND_{name}", instr, re.S)
    assert body, name
    rows = []
    for line in body.group(1).splitlines():
        role, value = [part.strip() for part in line.split("|", 1)]
        rows.append((role, value))
    return rows


def _question_rules(instr: str) -> str:
    body = re.search(r"BEGIN_QUESTION_RULES\n(.*?)\nEND_QUESTION_RULES", instr, re.S)
    assert body, "question rules missing"
    return body.group(1)


def test_turn1_card_template_is_four_structural_questions():
    """Option constants live only in the structural tables. Question rules cite those tables."""
    instr = _instructions()
    low = instr.lower()
    rules = _question_rules(instr)
    rules_low = rules.lower()
    assert "exactly 4 questions" in low
    assert "questions[]" in low
    assert "allow_other true on every question" in low
    assert "nothing is preselected" in low
    assert "recommended" in low
    assert "do not write the option labels into the question prompt text" in low
    assert rules_low.count("multi_select false") == 3
    assert rules_low.count("multi_select true") == 1
    assert "question 2 is interface information modules, multi-select, the only multi-select" in rules_low
    assert "question 1 is phosphor color, single-select" in rules_low
    assert "question 3 is image count, single-select" in rules_low
    assert "question 4 is aspect ratio, single-select" in rules_low
    assert "PALETTE_TABLE" in rules and "COUNT_TABLE" in rules and "RATIO_TABLE" in rules
    assert "do not list 5 palettes as options" in rules_low
    assert "do not copy palette names into this question rule" in rules_low
    assert "do not copy those count labels into this question rule" in rules_low
    assert "do not copy those ratios into this question rule" in rules_low

    palette = _marked_table(instr, "PALETTE_TABLE")
    palette_options = [value for role, value in palette if role == "option"]
    palette_placeholder = [value for role, value in palette if role == "placeholder"]
    assert palette_options == ["经典", "极客01", "复古01"]
    assert palette[:3] == [("option", name) for name in palette_options]
    assert palette_placeholder == ["粉黛", "极客02", "复古02", "游戏01", "游戏02", "如图"]
    assert "Rows whose role is placeholder go only in the other placeholder" not in instr
    assert "The server fills the other placeholder of this question from the table; do not write it." in instr
    palette_names = palette_options + palette_placeholder
    outside_palette = re.sub(r"PALETTE_TABLE\n.*?\nEND_PALETTE_TABLE", "", instr, count=1, flags=re.S)
    for name in palette_names:
        assert instr.count(name) == 1, name
        assert name not in outside_palette, name
        assert name not in rules, name

    counts = _marked_table(instr, "COUNT_TABLE")
    assert [value for role, value in counts if role == "option"] == ["1 张主视觉", "3 张一套", "5 张一套"]
    outside_counts = re.sub(r"COUNT_TABLE\n.*?\nEND_COUNT_TABLE", "", instr, count=1, flags=re.S)
    for label in ("1 张主视觉", "3 张一套", "5 张一套"):
        assert instr.count(label) == 1, label
        assert label not in outside_counts, label
        assert label not in rules, label

    ratios = _marked_table(instr, "RATIO_TABLE")
    ratio_options = [value for role, value in ratios if role.startswith("option")]
    ratio_placeholder = [value for role, value in ratios if role == "placeholder"]
    assert ratio_options == ["3:4", "4:3", "9:16", "16:9"]
    assert [value for role, value in ratios if role == "option default"] == ["4:3"]
    assert ratio_placeholder == ["1:1", "21:9"]
    assert "1:1" not in ratio_options and "21:9" not in ratio_options
    outside_ratios = re.sub(r"RATIO_TABLE\n.*?\nEND_RATIO_TABLE", "", instr, count=1, flags=re.S)
    for token in ("3:4", "4:3", "9:16", "16:9", "1:1", "21:9"):
        assert instr.count(token) == 1, token
        assert token not in outside_ratios, token
        assert token not in rules, token

    for banned in (
        "PULSE-84", "PULSE", "波形", "音序器", "示波", "振荡", "ADSR",
        "waveform", "sequencer", "oscilloscope",
    ):
        assert banned not in instr, banned
        assert banned.lower() not in low, banned


def test_quote_plan_instruction_does_not_say_count_1():
    """Rule 2 quotes the confirmed count. count=1 stays only on each generate_image."""
    clause = re.search(r"call quote_plan once \([^)]*\)", _instructions())
    assert clause, "quote_plan clause missing"
    text = clause.group(0)
    assert "count=1" not in text
    assert 'skill="crt-interface"' in text
    assert "count = the confirmed image count, 1 when left open" in text


def test_apply_generate_quotes_one_4_3_and_skips_placeholder():
    """One generate_image call is one frame. The quote count is not squashed here."""
    frame = apply_generate(
        {"skill": SID, "prompt": "crt hero", "ratio": "4:3", "count": 1},
        SID,
    )
    assert (frame["width"], frame["height"], frame["ratio"], frame["count"]) == (2048, 1536, "4:3", 1)
    assert frame["size_lock"] is True
    assert frame["skill"] == SID
    bare = apply_generate({"skill": SID, "prompt": "hero"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare
    hint = run_hint(SID)
    assert "skill='crt-interface'" in hint
    assert "quote_plan" in hint
    assert "4:3" in hint
    assert "deliver exactly 3" not in hint and "deliver exactly 5" not in hint
    assert "PROVISIONAL" not in hint
    assert "2048" not in hint and "1536" not in hint


def test_ask_allow_other_strips_preselect_on_every_question():
    raw = {
        "questions": [
            {
                "id": "phosphor",
                "prompt": "磷光配色？",
                "allow_other": False,
                "defaults": ["green"],
                "options": [
                    {"id": "green", "label": "经典绿磷光（推荐）"},
                    {"id": "amber", "label": "琥珀"},
                ],
            },
            {
                "id": "modules",
                "prompt": "界面要哪些信息模块？",
                "allow_other": False,
                "options": [
                    {"id": "wave", "label": "波形示波器 (Recommended)"},
                    {"id": "seq", "label": "16 步音序器"},
                ],
            },
            {
                "id": "ratio",
                "prompt": "画幅？",
                "allow_other": False,
                "options": [
                    {"id": "43", "label": "4:3"},
                    {"id": "169", "label": "16:9"},
                ],
            },
        ]
    }
    out = strip_ask_preselect(raw, SID)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob and "defaults" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])


async def test_single_hero_quote_always_confirms_under_the_line():
    async def _pricer(_model: str, _params: dict):
        return 0.04

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/edit", 0.04)]

    q = await pq.build_quote(
        [{
            "tool": "generate_image",
            "arguments": {
                "prompt": "PULSE-84 4:3 CRT phosphor hero",
                "count": 1,
                "skill": SID,
                "ratio": "4:3",
            },
        }],
        "zh",
        threshold=100.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert q is not None and q.ask is True
    assert len(q.lines) == 1
    assert q.lines[0].units == 1
    assert q.total == 0.04
    one = apply_generate(
        {"skill": SID, "prompt": "crt hero", "ratio": "4:3", "count": 1},
        SID,
    )
    assert (one["width"], one["height"], one["ratio"], one["count"]) == (2048, 1536, "4:3", 1)


class _QuoteTurn:
    user_text = ""
    attachments = None


class _QuoteRun:
    current_skill = SID
    current_preset = ""


@pytest.mark.parametrize("asked,delivered", [(1, 1), (3, 3), (5, 5), (8, 5)])
async def test_dispatch_splits_crt_generate_into_count_1_calls(asked, delivered):
    """A fake model emits one generate_image(count=asked). Dispatch quotes and calls N times."""
    import json as _json

    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    calls: list[dict] = []
    notices: list[str] = []

    async def emit(ev):
        if getattr(ev, "t", "") == "delta" and getattr(ev, "text", ""):
            notices.append(str(ev.text))
        if getattr(ev, "t", "") == "tool_use" and getattr(ev, "name", "") == "generate_image":
            calls.append(dict(getattr(ev, "input", {}) or {}))

    async def mcp(self, session, endpoint, name, args):
        return _json.dumps({"id": f"job-{len(calls)}", "status": "submitted", "submitted": True}), []

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn = TurnRequest(
        chat_id=f"c-crt-split-{asked}", user_text="crt", lang="zh",
        mcp_endpoint="http://127.0.0.1/mcp", model="m",
    )
    run = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
    run.current_skill = SID

    async def pricer(model, inputs):
        return 0.04

    async def models_for(feature):
        return [("openai/gpt-image-2.6-flare/edit", 0.04)]

    quotes = []

    async def quote_steps(steps, lang, active_skill=None):
        q = await LocalLlmProvider._quote_steps(provider, steps, lang, active_skill=active_skill)
        quotes.append(q)
        return q

    async def confirm(spec, turn, handle, **_kw):
        return "start"

    provider._price_one = pricer
    provider._models_for = models_for
    provider._quote_steps = quote_steps
    provider._confirm_plan = confirm
    provider._mcp_call_tool = mcp.__get__(provider, LocalLlmProvider)
    from ComfyArt.api.bot_turns import ACTIVE_TURNS
    _install_confirmed_quote(turn.chat_id, SID, asked)

    tool_calls = [{
        "id": "t-crt",
        "function": {
            "name": "generate_image",
            "arguments": _json.dumps({
                "skill": SID, "prompt": "crt hero", "ratio": "4:3", "count": asked,
            }),
        },
    }]
    try:
        await provider._dispatch_tools(
            tool_calls, session=None, turn=turn, emit=emit, handle=TurnHandle(),
            messages=[], done=[], lang="zh", skill_cache={},
            loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
            gate=_PlanGate(turn.chat_id), usage=None, llm_model="m",
        )
    finally:
        ACTIVE_TURNS.pop(turn.chat_id, None)
    assert quotes and quotes[0] is not None
    assert quotes[0].units == delivered
    assert len(calls) == quotes[0].units == delivered
    for frame in calls:
        assert frame["count"] == 1
        assert frame["prompt"] == "crt hero"
        assert (frame["width"], frame["height"], frame["ratio"]) == (2048, 1536, "4:3")
    if asked > 5:
        assert "最多 5 张，本次按 5 张" in notices
    else:
        assert "最多 5 张" not in "".join(notices)


async def _dispatch_one(skill: str, count: int, chat: str):
    import json as _json

    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    calls: list[dict] = []
    notices: list[str] = []

    async def emit(ev):
        if getattr(ev, "t", "") == "delta" and getattr(ev, "text", ""):
            notices.append(str(ev.text))
        if getattr(ev, "t", "") == "tool_use" and getattr(ev, "name", "") == "generate_image":
            calls.append(dict(getattr(ev, "input", {}) or {}))

    async def mcp(self, session, endpoint, name, args):
        return _json.dumps({"id": f"job-{len(calls)}", "status": "submitted", "submitted": True}), []

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn = TurnRequest(
        chat_id=chat, user_text="draw", lang="zh",
        mcp_endpoint="http://127.0.0.1/mcp", model="m",
    )
    run = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
    run.current_skill = skill
    quotes = []

    async def pricer(model, inputs):
        return 0.04

    async def models_for(feature):
        return [("openai/gpt-image-2.6-flare/edit", 0.04)]

    async def quote_steps(steps, lang, active_skill=None):
        q = await LocalLlmProvider._quote_steps(provider, steps, lang, active_skill=active_skill)
        quotes.append(q)
        return q

    async def confirm(spec, turn, handle, **_kw):
        return "start"

    provider._price_one = pricer
    provider._models_for = models_for
    provider._quote_steps = quote_steps
    provider._confirm_plan = confirm
    provider._mcp_call_tool = mcp.__get__(provider, LocalLlmProvider)
    await provider._dispatch_tools(
        [{
            "id": "t-gen",
            "function": {
                "name": "generate_image",
                "arguments": _json.dumps({"skill": skill, "prompt": "frame", "count": count}),
            },
        }],
        session=None, turn=turn, emit=emit, handle=TurnHandle(),
        messages=[], done=[], lang="zh", skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=_PlanGate(turn.chat_id), usage=None, llm_model="m",
    )
    return calls, quotes, notices


async def test_other_user_ratio_skill_stays_one_call_on_a_single_image_round():
    """A USER_RATIOS skill with no multi quote still dispatches one call, same size as apply_generate."""
    sid = "banner-design-director"
    expected = apply_generate({"skill": sid, "prompt": "frame", "count": 1}, sid)
    calls, quotes, _notices = await _dispatch_one(sid, 1, "c-banner-one")
    assert len(calls) == 1
    assert calls[0]["count"] == expected["count"] == 1
    assert (calls[0]["width"], calls[0]["height"], calls[0]["ratio"]) == (
        expected["width"], expected["height"], expected["ratio"],
    )
    assert not quotes or quotes[0] is None or quotes[0].units == 1


async def test_no_quote_and_confirmed_one_match_a_single_call():
    """No confirmed quote, and a quote confirmed at 1, both stay one count=1 call."""
    sid = "yingzao"
    expected = apply_generate({"skill": sid, "prompt": "frame", "count": 5}, sid)
    calls, quotes, _notices = await _dispatch_one(sid, 5, "c-yingzao-none")
    assert len(calls) == 1
    assert calls[0]["count"] == 1
    assert (calls[0]["width"], calls[0]["height"]) == (expected["width"], expected["height"])
    assert not quotes or quotes[0] is None or quotes[0].units == 1

    from ComfyArt.api.bot_turns import ACTIVE_TURNS

    chat = "c-yingzao-one"
    ACTIVE_TURNS[chat] = type("S", (), {"blocks": [{
        "type": "tool_use", "id": "q1", "name": "quote_plan",
        "input": {"steps": [{"tool": "generate_image", "arguments": {"count": 1, "skill": sid}}]},
    }, {
        "type": "tool_result", "id": "q1", "name": "quote_plan", "status": "ok",
        "text": '{"ok": true, "start": true}',
    }]})()
    try:
        confirmed_calls, confirmed_quotes, _ = await _dispatch_one(sid, 5, chat)
    finally:
        ACTIVE_TURNS.pop(chat, None)
    assert len(confirmed_calls) == 1
    assert confirmed_calls[0]["count"] == 1
    assert (confirmed_calls[0]["width"], confirmed_calls[0]["height"]) == (
        expected["width"], expected["height"],
    )
    assert not confirmed_quotes or confirmed_quotes[0] is None or confirmed_quotes[0].units == 1


def _install_confirmed_quote(chat: str, skill: str, count: int):
    from ComfyArt.api.bot_turns import ACTIVE_TURNS

    ACTIVE_TURNS[chat] = type("S", (), {"blocks": [{
        "type": "tool_use", "id": "q-confirmed", "name": "quote_plan",
        "input": {"steps": [{
            "tool": "generate_image",
            "arguments": {"count": count, "skill": skill},
        }]},
    }, {
        "type": "tool_result", "id": "q-confirmed", "name": "quote_plan",
        "status": "ok", "text": '{"ok": true, "start": true}',
    }]})()


async def test_crt_open_count_is_one_call_even_if_model_says_five():
    """No confirmed quote: a COUNT_TABLE skill does not split on the model's count."""
    calls, quotes, notices = await _dispatch_one(SID, 5, "c-crt-open")
    assert len(calls) == 1
    assert calls[0]["count"] == 1
    assert quotes and quotes[0] is not None and quotes[0].units == 1
    assert "最多 5 张" not in "".join(notices)


async def test_confirmed_three_is_read_without_bot_chat_id(monkeypatch):
    """The quote is on the turn, not on BOT_CHAT_ID. Three confirmed frames stay three."""
    monkeypatch.delenv("BOT_CHAT_ID", raising=False)
    monkeypatch.delenv("GUARD_CHAT_ID", raising=False)
    from ComfyArt.api.bot_turns import ACTIVE_TURNS
    from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID

    bot = BOT_CHAT_ID.set("")
    guard = GUARD_CHAT_ID.set("")
    chat = "c-crt-no-ctx-3"
    _install_confirmed_quote(chat, SID, 3)
    try:
        calls, quotes, _notices = await _dispatch_one(SID, 3, chat)
    finally:
        BOT_CHAT_ID.reset(bot)
        GUARD_CHAT_ID.reset(guard)
        ACTIVE_TURNS.pop(chat, None)
    assert len(calls) == 3
    assert quotes and quotes[0] is not None and quotes[0].units == 3
    assert all(frame["count"] == 1 for frame in calls)


async def test_open_count_is_one_without_bot_chat_id(monkeypatch):
    """With no confirmed quote and no chat context var, a COUNT_TABLE skill sends one image."""
    monkeypatch.delenv("BOT_CHAT_ID", raising=False)
    monkeypatch.delenv("GUARD_CHAT_ID", raising=False)
    from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID

    bot = BOT_CHAT_ID.set("")
    guard = GUARD_CHAT_ID.set("")
    try:
        calls, quotes, _notices = await _dispatch_one(SID, 5, "c-crt-no-ctx-open")
    finally:
        BOT_CHAT_ID.reset(bot)
        GUARD_CHAT_ID.reset(guard)
    assert len(calls) == 1
    assert calls[0]["count"] == 1
    assert quotes and quotes[0] is not None and quotes[0].units == 1


_PALETTE_OTHER = "其它：粉黛 / 极客02 / 复古02 / 游戏01 / 游戏02 / 如图，或自定义 2-5 色..."
_RATIO_OTHER = "其他比例（直接输入，如 1:1、21:9）..."
_COUNT_OTHER = "其它张数..."


async def test_server_fills_table_placeholders_and_overwrites_the_model():
    """Palette, ratio and count other-lines come from the tables. The model text is replaced once."""
    import json as _json

    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    seen = {}

    async def emit(ev):
        if getattr(ev, "t", "") == "tool_use" and getattr(ev, "name", "") == "ask_user":
            seen.update(getattr(ev, "input", {}) or {})

    async def mcp(self, session, endpoint, name, args):
        return _json.dumps({"ok": True}), []

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn = TurnRequest(
        chat_id="c-crt-card", user_text="crt", lang="zh",
        mcp_endpoint="http://127.0.0.1/mcp", model="m",
    )
    run = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
    run.current_skill = SID
    provider._mcp_call_tool = mcp.__get__(provider, LocalLlmProvider)
    card = {
        "questions": [
            {
                "id": "color", "prompt": "磷光配色？", "placeholder": "模型写的配色",
                "options": [{"id": "a", "label": "经典"}, {"id": "b", "label": "极客01"}, {"id": "c", "label": "复古01"}],
            },
            {
                "id": "mods", "prompt": "界面模块？", "placeholder": "其它：波形 / 音序等...",
                "options": [{"id": "m1", "label": "波形"}, {"id": "m2", "label": "音序"}, {"id": "m3", "label": "示波"}],
            },
            {
                "id": "count", "prompt": "几张？", "placeholder": "模型写的张数",
                "options": [
                    {"id": "n1", "label": "1 张主视觉"},
                    {"id": "n3", "label": "3 张一套"},
                    {"id": "n5", "label": "5 张一套"},
                ],
            },
            {
                "id": "ratio", "prompt": "画幅？", "placeholder": "模型写的比例",
                "options": [
                    {"id": "r1", "label": "3:4"}, {"id": "r2", "label": "4:3"},
                    {"id": "r3", "label": "9:16"}, {"id": "r4", "label": "16:9"},
                ],
            },
        ],
    }
    await provider._dispatch_tools(
        [{
            "id": "ask-1",
            "function": {"name": "ask_user", "arguments": _json.dumps(card, ensure_ascii=False)},
        }],
        session=None, turn=turn, emit=emit, handle=TurnHandle(),
        messages=[], done=[], lang="zh", skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=_PlanGate(turn.chat_id), usage=None, llm_model="m",
    )
    by_id = {q["id"]: q for q in seen["questions"]}
    assert by_id["color"]["placeholder"] == _PALETTE_OTHER
    assert by_id["ratio"]["placeholder"] == _RATIO_OTHER
    assert by_id["count"]["placeholder"] == _COUNT_OTHER
    assert by_id["mods"]["placeholder"] == "其它：波形 / 音序等..."
    blob = _json.dumps(seen, ensure_ascii=False)
    assert blob.count(_PALETTE_OTHER) == 1
    assert blob.count(_RATIO_OTHER) == 1
    assert blob.count(_COUNT_OTHER) == 1
    assert "模型写的" not in blob


def test_messy_option_labels_still_get_the_server_line():
    """A stray space, a recommend mark, or a different order still matches the table."""
    from ComfyArt.bot.skill_output import fill_table_other_lines

    raw = {"questions": [{
        "id": "color",
        "prompt": "磷光配色？",
        "placeholder": "模型写的配色",
        "options": [
            {"id": "b", "label": "极客01（推荐）"},
            {"id": "c", "label": " 复古01 "},
            {"id": "a", "label": "经　典"},
        ],
    }, {
        "id": "ratio",
        "prompt": "画幅？",
        "placeholder": "模型写的比例",
        "options": [
            {"id": "r4", "label": "16:9(Recommended)"},
            {"id": "r1", "label": "3:4"},
            {"id": "r3", "label": "9:16"},
            {"id": "r2", "label": "4:3 "},
        ],
    }, {
        "id": "count",
        "prompt": "几张？",
        "placeholder": "模型写的张数",
        "options": [
            {"id": "n5", "label": "5 张一套"},
            {"id": "n1", "label": "1 张主视觉"},
            {"id": "n3", "label": "(推荐)3 张一套"},
        ],
    }]}
    out = fill_table_other_lines(raw, SID)
    by_id = {q["id"]: q for q in out["questions"]}
    assert by_id["color"]["placeholder"] == _PALETTE_OTHER
    assert by_id["ratio"]["placeholder"] == _RATIO_OTHER
    assert by_id["count"]["placeholder"] == _COUNT_OTHER
    assert [opt["label"] for opt in by_id["color"]["options"]] == ["极客01", "复古01", "经典"]
    assert [opt["label"] for opt in by_id["ratio"]["options"]] == ["16:9", "3:4", "9:16", "4:3"]
    assert [opt["label"] for opt in by_id["count"]["options"]] == ["5 张一套", "1 张主视觉", "3 张一套"]
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob


def test_model_placeholder_hint_is_fully_replaced():
    """A model line like 占位提示：…请选择 does not survive a table match."""
    from ComfyArt.bot.skill_output import fill_table_other_lines

    seeded = "占位提示：粉黛 / 极客02请选择"
    raw = {"questions": [{
        "id": "color",
        "prompt": "磷光配色？",
        "placeholder": seeded,
        "options": [
            {"id": "c", "label": "复古01"},
            {"id": "a", "label": "经典"},
            {"id": "b", "label": "极客01"},
        ],
    }]}
    out = fill_table_other_lines(raw, SID)
    placeholder = out["questions"][0]["placeholder"]
    assert placeholder == _PALETTE_OTHER
    assert "占位提示" not in placeholder and "请选择" not in placeholder


async def test_skill_without_count_table_confirmed_three_matches_main():
    """No COUNT_TABLE: a confirmed count of 3 does not split the model's count=3."""
    sid = "yingzao"
    expected = apply_generate({"skill": sid, "prompt": "frame", "count": 3}, sid)
    chat = "c-yingzao-confirmed-3"
    from ComfyArt.api.bot_turns import ACTIVE_TURNS

    _install_confirmed_quote(chat, sid, 3)
    try:
        calls, _quotes, _notices = await _dispatch_one(sid, 3, chat)
    finally:
        ACTIVE_TURNS.pop(chat, None)
    assert len(calls) == 1
    assert calls[0]["count"] == expected["count"] == 1
    assert (calls[0]["width"], calls[0]["height"], calls[0].get("ratio")) == (
        expected["width"], expected["height"], expected.get("ratio"),
    )


async def _dispatch_many(skill: str, counts: list[int], chat: str, *, ratio: str = "4:3",
                         id_prefix: str = "t", prompt_from: int = 1, turn_blocks: list | None = None,
                         run=None, fail_at: int | None = None):
    import json as _json

    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    invocations: list[dict] = []
    results: dict[str, str] = {}
    quotes = []

    async def emit(ev):
        if turn_blocks is not None and getattr(ev, "t", "") == "tool_use":
            block = {"type": "tool_use", "name": ev.name, "input": ev.input or {}}
            if ev.id:
                block["id"] = ev.id
            turn_blocks.append(block)
        if getattr(ev, "t", "") == "tool_result" and getattr(ev, "name", "") == "generate_image":
            results[str(getattr(ev, "id", ""))] = str(getattr(ev, "text", "") or "")
            if turn_blocks is not None:
                turn_blocks.append({
                    "type": "tool_result", "name": ev.name, "id": ev.id,
                    "text": str(ev.text or ""),
                    "status": "error" if getattr(ev, "is_error", False) else "success",
                })

    async def mcp(self, session, endpoint, name, args):
        invocations.append(dict(args))
        if fail_at is not None and len(invocations) == fail_at:
            raise RuntimeError("noTaskId")
        return _json.dumps({"id": f"job-{len(invocations)}", "status": "submitted", "submitted": True}), []

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn = TurnRequest(
        chat_id=chat, user_text="draw", lang="zh",
        mcp_endpoint="http://127.0.0.1/mcp", model="m",
    )
    if run is None:
        run = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
    run.current_skill = skill

    async def pricer(model, inputs):
        return 0.04

    async def models_for(feature):
        return [("openai/gpt-image-2.6-flare/edit", 0.04)]

    async def quote_steps(steps, lang, active_skill=None):
        q = await LocalLlmProvider._quote_steps(provider, steps, lang, active_skill=active_skill)
        quotes.append(q)
        return q

    async def confirm(spec, turn, handle, **_kw):
        return "start"

    provider._price_one = pricer
    provider._models_for = models_for
    provider._quote_steps = quote_steps
    provider._confirm_plan = confirm
    provider._mcp_call_tool = mcp.__get__(provider, LocalLlmProvider)
    tool_calls = [{
        "id": f"{id_prefix}{i + 1}",
        "function": {
            "name": "generate_image",
            "arguments": _json.dumps({
                "skill": skill, "prompt": f"crt hero {prompt_from + i}", "ratio": ratio, "count": n,
            }),
        },
    } for i, n in enumerate(counts)]
    await provider._dispatch_tools(
        tool_calls, session=None, turn=turn, emit=emit, handle=TurnHandle(),
        messages=[], done=[], lang="zh", skill_cache={},
        loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=_PlanGate(turn.chat_id), usage=None, llm_model="m",
    )
    return invocations, quotes, results, run


async def test_crt_confirmed_three_skips_extra_count_1_calls():
    """Five count=1 calls with a confirmed 3: three run, two return the fixed skip."""
    from ComfyArt.api.bot_turns import ACTIVE_TURNS
    from ComfyArt.bot.skill_output import COUNT_TABLE_EXTRA_SKIP

    chat = "c-crt-five-singles"
    _install_confirmed_quote(chat, SID, 3)
    try:
        invocations, quotes, results, _run = await _dispatch_many(SID, [1, 1, 1, 1, 1], chat)
    finally:
        ACTIVE_TURNS.pop(chat, None)
    assert len(invocations) == 3
    assert quotes and quotes[0] is not None and quotes[0].units == 3
    assert [call["prompt"] for call in invocations] == ["crt hero 1", "crt hero 2", "crt hero 3"]
    assert all(call["count"] == 1 for call in invocations)
    assert results["t4"] == COUNT_TABLE_EXTRA_SKIP["zh"]
    assert results["t5"] == COUNT_TABLE_EXTRA_SKIP["zh"]


async def test_crt_open_count_runs_one_of_three_count_1_calls():
    """An open count caps a COUNT_TABLE skill at one generate_image call."""
    from ComfyArt.bot.skill_output import COUNT_TABLE_EXTRA_SKIP

    invocations, quotes, results, _run = await _dispatch_many(SID, [1, 1, 1], "c-crt-open-three")
    assert len(invocations) == 1
    assert invocations[0]["count"] == 1 and invocations[0]["prompt"] == "crt hero 1"
    assert quotes and quotes[0] is not None and quotes[0].units == 1
    assert results["t2"] == COUNT_TABLE_EXTRA_SKIP["zh"]
    assert results["t3"] == COUNT_TABLE_EXTRA_SKIP["zh"]


async def test_crt_confirmed_three_caps_a_later_iteration():
    """Three calls, then two more after wait_generation, still total three submits."""
    from ComfyArt.api.bot_turns import ACTIVE_TURNS
    from ComfyArt.bot.skill_output import COUNT_TABLE_EXTRA_SKIP

    chat = "c-crt-later-iteration"
    _install_confirmed_quote(chat, SID, 3)
    state = ACTIVE_TURNS[chat]
    try:
        first, quotes, _, run = await _dispatch_many(
            SID, [1, 1, 1], chat, id_prefix="a", prompt_from=1, turn_blocks=state.blocks)
        state.blocks.append({
            "type": "tool_result", "name": "wait_generation", "id": "w1",
            "status": "success", "text": '{"results": []}',
        })
        second, _later_quotes, later, _run = await _dispatch_many(
            SID, [1, 1], chat, id_prefix="b", prompt_from=4, turn_blocks=state.blocks, run=run)
    finally:
        ACTIVE_TURNS.pop(chat, None)
    assert len(first) == 3 and len(second) == 0
    assert quotes and quotes[0] is not None and quotes[0].units == 3
    assert later["b1"] == COUNT_TABLE_EXTRA_SKIP["zh"]
    assert later["b2"] == COUNT_TABLE_EXTRA_SKIP["zh"]


async def test_crt_open_count_caps_a_later_iteration():
    """An open count stays one image across two model iterations."""
    from ComfyArt.api.bot_turns import ACTIVE_TURNS
    from ComfyArt.bot.skill_output import COUNT_TABLE_EXTRA_SKIP

    chat = "c-crt-open-later"
    state = type("S", (), {"blocks": []})()
    ACTIVE_TURNS[chat] = state
    try:
        first, _q1, _r1, run = await _dispatch_many(
            SID, [1], chat, id_prefix="a", prompt_from=1, turn_blocks=state.blocks)
        second, _q2, later, _run = await _dispatch_many(
            SID, [1], chat, id_prefix="b", prompt_from=2, turn_blocks=state.blocks, run=run)
    finally:
        ACTIVE_TURNS.pop(chat, None)
    assert len(first) == 1 and len(second) == 0
    assert later["b1"] == COUNT_TABLE_EXTRA_SKIP["zh"]


async def test_new_confirmed_quote_resets_the_generate_count():
    """A later confirmed quote starts the allowance over."""
    from ComfyArt.api.bot_turns import ACTIVE_TURNS

    chat = "c-crt-requote"
    _install_confirmed_quote(chat, SID, 3)
    state = ACTIVE_TURNS[chat]
    try:
        first, _q1, _r1, run = await _dispatch_many(
            SID, [1, 1, 1], chat, id_prefix="a", prompt_from=1, turn_blocks=state.blocks)
        state.blocks.extend([{
            "type": "tool_use", "id": "q-new", "name": "quote_plan",
            "input": {"steps": [{
                "tool": "generate_image",
                "arguments": {"count": 2, "skill": SID},
            }]},
        }, {
            "type": "tool_result", "id": "q-new", "name": "quote_plan",
            "status": "ok", "text": '{"ok": true, "start": true}',
        }])
        second, quotes, results, _run = await _dispatch_many(
            SID, [1, 1], chat, id_prefix="b", prompt_from=4, turn_blocks=state.blocks, run=run)
    finally:
        ACTIVE_TURNS.pop(chat, None)
    assert len(first) == 3
    assert len(second) == 2
    assert quotes and quotes[0] is not None and quotes[0].units == 2
    assert "没有提交" not in results["b1"] and "没有提交" not in results["b2"]
    assert [call["prompt"] for call in second] == ["crt hero 4", "crt hero 5"]


async def test_failed_submit_still_counts_against_the_quote():
    """A noTaskId submit counts. The model's resend is stopped at the same quote."""
    from ComfyArt.api.bot_turns import ACTIVE_TURNS
    from ComfyArt.bot.skill_output import COUNT_TABLE_EXTRA_SKIP

    chat = "c-crt-notask"
    _install_confirmed_quote(chat, SID, 3)
    try:
        first, _q1, _r1, run = await _dispatch_many(
            SID, [1, 1, 1], chat, id_prefix="a", prompt_from=1, fail_at=2)
        second, _q2, later, _run = await _dispatch_many(
            SID, [1, 1], chat, id_prefix="b", prompt_from=4, run=run)
    finally:
        ACTIVE_TURNS.pop(chat, None)
    assert len(first) == 3 and len(second) == 0
    assert later["b1"] == COUNT_TABLE_EXTRA_SKIP["zh"]
    assert later["b2"] == COUNT_TABLE_EXTRA_SKIP["zh"]
    assert run.count_table_sent.get("q-confirmed") == 3


async def test_crt_confirmed_three_splits_model_five_into_three_calls():
    from ComfyArt.api.bot_turns import ACTIVE_TURNS

    chat = "c-crt-confirmed-3"
    _install_confirmed_quote(chat, SID, 3)
    try:
        calls, quotes, notices = await _dispatch_one(SID, 5, chat)
    finally:
        ACTIVE_TURNS.pop(chat, None)
    assert len(calls) == 3
    assert quotes and quotes[0] is not None and quotes[0].units == 3
    assert all(frame["count"] == 1 for frame in calls)
    assert "最多 5 张" not in "".join(notices)


def test_other_skill_keeps_the_global_unit_cap():
    assert pq.units_of("generate_image", {"skill": "banner-design-director", "count": 5}) == 4
    assert pq.units_of("generate_image", {"skill": SID, "count": 5}) == 5
    assert pq.units_of("generate_image", {"skill": SID, "count": 8}) == 5
    assert pq.units_of("generate_image", {"skill": SID, "count": 3}) == 3


def test_template_multi_counts_are_not_hardcoded_to_one_image():
    """3 and 5 are not a hardcoded one-image ship. Choosing 1 is still one 4:3 frame."""
    instr = _instructions()
    assert "Ship one 1980s hard-pixel CRT hero:" not in instr
    assert (
        "Ship 1980s hard-pixel CRT hero frames, as many as the confirmed COUNT_TABLE answer "
        "(one when count was left open): deep ink background, phosphor glow, scanlines, "
        "and barrel distortion at the edges — not a flat modern dashboard and not a video."
    ) in instr
    assert "3 张一套" in instr and "5 张一套" in instr
    assert "Ship one " not in instr
    one = apply_generate(
        {"skill": SID, "prompt": "crt hero", "ratio": "4:3", "count": 1},
        SID,
    )
    assert (one["width"], one["height"], one["ratio"], one["count"]) == (2048, 1536, "4:3", 1)


def test_unanswered_count_delivers_one_frame():
    from ComfyArt.bot.local_llm import LocalLlmProvider

    raw = [{
        "tool": "generate_image",
        "arguments": {"skill": SID, "prompt": "crt hero", "ratio": "4:3"},
    }]
    steps = LocalLlmProvider._prepared_plan_steps(object(), raw, _QuoteTurn(), _QuoteRun())
    quoted = steps[0]["arguments"]
    assert quoted["count"] == 1
    assert (quoted["width"], quoted["height"], quoted["ratio"]) == (2048, 1536, "4:3")
