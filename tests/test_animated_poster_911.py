"""#1138 (#911 #45 animated-poster) offline unit tests ($0):
1. Locale, cover, featured examples, and hover pin stay. plazaComposerDefault sits before inputs.
2. loop/punch presets are gone; inputs are REF_CARD_INPUTS_687. The preset floor no longer counts them.
3. agent_plan + no_template_default + no_placeholder_quote + always_confirm + ask_allow_other
   + AGENT_PLAN_RATIO_PIXELS + USER_RATIOS typed table. Ratio locked at 3:4. Out of
   TYPE_OUTPUTS_982 and PROVISIONAL_982. media stays video.
4. One zero-preselect three-question ask (Q2 multi-select, Q3 aspect ratio), then one
   quote_plan for the still only. The silent loop is a later quote after the user
   submits the video continuation card. Duration is not hardcoded. No brand color,
   font, or model name.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.api import bot_asks
from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    PROVISIONAL_982,
    TYPE_OUTPUTS_982,
    TYPED_USER_RATIOS_994,
    USER_RATIOS,
    VIDEO_SKILLS,
    accepted_image_counts,
    agent_visible_output,
    apply_generate,
    resolve,
    run_hint,
    user_ratio,
    strip_ask_preselect,
)

ROOT = Path(__file__).resolve().parent.parent
SKILLS_TS = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
ZH = json.loads((ROOT / "src" / "locales" / "zh.json").read_text(encoding="utf-8"))
EN = json.loads((ROOT / "src" / "locales" / "en.json").read_text(encoding="utf-8"))
SID = "animated-poster"


def _entry() -> str:
    m = re.search(
        rf"\{{ id: '{SID}', name: t\('[^']+'\), instructions: [\s\S]*?inputs: [^\n]+\}},",
        SKILLS_TS,
    )
    assert m, "animated-poster skill entry missing"
    return m.group(0)


def _instructions() -> str:
    m = re.search(r"instructions:\s*'((?:\\'|[^'])*)'", _entry())
    assert m, "instructions missing"
    return m.group(1).replace("\\'", "'").replace("\\n", "\n")


def test_locales_cover_examples_and_hover_pin_stay():
    assert ZH["skills.animatedPoster"] == "动态海报生成器"
    assert EN["skills.animatedPoster"] == "Animated Poster Generator"
    assert ZH["skills.desc.animated-poster"] == "海报构图→短循环动态海报"
    assert EN["skills.desc.animated-poster"] == "Poster composition → short looping animated poster"
    assert ZH["skills.cat.animated-poster"] == "广告创意"
    assert EN["skills.cat.animated-poster"] == "Ads & Creative"
    for alias in (SID, "动态海报生成器", "Animated Poster Generator"):
        assert resolve(alias) == SID
    names = OUTPUTS[SID]["names"]
    assert names[0] == SID
    assert "动态海报生成器" in names and "Animated Poster Generator" in names

    e = _entry()
    assert "cover: pinned('805/reuse/animated-poster', 'a6beae7242511404f6f295265f64d6b7ef00f49b', 'cover.webp')" in e
    assert "examples: ex643('animated-poster', [1, 2], '54cc1199ee8eeaaee36c69d04cdbad21f345c8fd')" in e
    assert "featured: []" in e
    assert "video: pinned('805/reuse/animated-poster', '359b05ded3e5649acb69cf8aab33b13db454546b', 'cover.mp4')" in e
    assert "quickStartCoverFit: 'contain'" in e


def test_plaza_entry_drops_both_presets_and_uses_reference_card_inputs():
    e = _entry()
    assert "plazaComposerDefault: true" in e
    assert e.index("plazaComposerDefault: true") < e.index("inputs:")
    assert "inputs: REF_CARD_INPUTS_687" in e
    assert "NEARMISS_INPUTS" not in e
    assert "presets:" not in e
    assert "P('" not in e
    assert "P('loop'" not in e and "P('punch'" not in e


def test_backend_and_frontend_lock_3_4_agent_plan():
    assert SID not in TYPE_OUTPUTS_982
    assert SID not in PROVISIONAL_982
    assert SID in VIDEO_SKILLS
    assert SID in USER_RATIOS
    assert USER_RATIOS[SID] == dict(TYPED_USER_RATIOS_994)
    assert USER_RATIOS[SID]["3:4"] == AGENT_PLAN_RATIO_PIXELS["3:4"] == (1536, 2048)

    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (1536, 2048, "3:4", 1)
    assert row["media"] == "video"
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["ratio_pixels"] is AGENT_PLAN_RATIO_PIXELS
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ask_allow_other"] is True
    assert "provisional" not in row
    assert "calls" not in row
    assert accepted_image_counts(SID) is None

    m = re.search(rf"'{SID}':\s*\{{([^}}]+)\}}", SKILLS_TS)
    assert m, "SKILL_OUTPUT animated-poster missing"
    body = m.group(1)
    for needle in (
        "width: 1536", "height: 2048", "ratio: '3:4'", "images: 1",
        "media: 'video'", "agent_plan: true", "no_placeholder_quote: true",
        "ratio_pixels: AGENT_PLAN_RATIO_PIXELS",
    ):
        assert needle in body, needle
    assert "provisional:" not in body and "calls:" not in body

    vis = agent_visible_output(row, "")
    assert vis is not None
    for key in ("width", "height", "ratio", "images"):
        assert key not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)
    assert vis["media"] == "video"

    hint = run_hint(SID)
    assert "no template selected" in hint
    assert "quote_plan" in hint
    assert "3:4" in hint
    assert "PROVISIONAL" not in hint
    assert "1536" not in hint and "2048" not in hint


def test_one_ask_then_still_only_quote_and_no_hardcoded_copy():
    instr = _instructions()
    low = instr.lower()
    assert low.startswith("you are a production animated-poster designer")
    assert "ask_user exactly once" in low
    assert "exactly three questions" in low
    assert "nothing is preselected" in low
    assert "（推荐）" in instr and "(recommended)" in low
    assert "allow_other: true on every question" in low
    q1 = (
        "Q1 offers exactly three layouts in this order: a centered axial layout "
        "(title on top, subject in the middle, subtitle at the bottom), subject above with text below, "
        "and subject on the right with text on the left; name each in the user's language using the brief's own subject, "
        "with no preselect and no recommended mark."
    )
    assert q1 in instr
    bans = [s for s in re.split(r"(?<=\.)\s+", instr) if "fixed question stem" in s]
    assert len(bans) == 1
    assert "Q2" in bans[0] and "Q3" in bans[0] and "Q1" not in bans[0]
    assert "every question carries its own 其它 placeholder" in instr
    assert "q2 is multi-select" in low and "multi_select: true" in low
    assert "motion scope" in low
    assert "q3 is single-select" in low and "aspect ratio" in low
    assert "do not ask loop duration on this card" in low
    assert "zero quote and zero generation before that submit" in low
    assert "two ask_user rounds" in low
    assert "exactly one quote_plan" in low
    assert "only step is one generate_image" in low
    assert "do not quote the still and the loop together" in low
    assert "default 3:4" in low
    assert "do not generate video in this turn" in low
    assert "video continuation card" in low
    assert "leave that card unconfirmed" in low
    assert "separate quote_plan for the loop alone" in low
    assert "animate_image" in low and "loop true" in low
    assert "do not ask to export a gif" in low
    assert "second confirm card" in low
    assert "one primary motion and at most two secondary" in low
    atmosphere = (
        "Render any atmosphere the brief names (mist, haze, glow, smoke) as clearly visible volume "
        "around and behind the subject, lit from behind; keep the overall tone as light as the brief "
        "implies and do not switch to a dark or night background unless the user asks for one."
    )
    craft = instr.split("5) Craft:", 1)[1].split("\n6) Refs:", 1)[0]
    assert craft.rstrip().endswith(atmosphere)
    assert "camera push-in" in low
    assert "only words the user gave" in low
    assert "do not invent a brand color" in low
    assert "lock a specific font" in low
    assert "no watermarks" in low
    assert "model names" in low
    assert "ref_modes content" in low
    assert "when none was provided" in low
    assert "generate the still from the text description alone" in low
    for banned in (
        "lovart", "seedance", "gpt image", "gpt-image", "gemini", "nano banana",
        "wavespeed", "kling", "runway", "midjourney", "sunburst", "source han",
        "思源", "品牌蓝", "brand blue", "brand-blue", "桐灯", "一室暖光",
        "{id:", "page_count", "1536", "2048", "1024",
    ):
        assert banned not in low, banned
    assert not re.search(r"\b6\s*(?:s|sec|second|秒)", low)


def test_portrait_word_alone_does_not_become_nine_sixteen():
    """A brief that only says 竖版 names no ratio, so it must not lock 9:16."""
    brief = "这条只要竖版"
    assert ":" not in brief and "：" not in brief
    assert user_ratio(SID, brief) is None
    out = apply_generate({"skill": SID, "prompt": "poster still"}, SID, user_text=brief)
    assert out.get("ratio") != "9:16"
    assert (out.get("width"), out.get("height")) != (1152, 2048)
    hint = run_hint(SID, brief)
    assert "ratio=9:16" not in hint


def test_three_by_four_card_is_1536_and_hint_has_no_every_image_scope():
    """The card's 3:4 choice stays 1536×2048 and does not say it covers every image."""
    text = "3:4 竖版"
    out = apply_generate(
        {"skill": SID, "prompt": "poster still", "ratio": "9:16"},
        SID,
        user_text=text,
    )
    assert (out["width"], out["height"], out["ratio"]) == (1536, 2048, "3:4")
    hint = run_hint(SID, text)
    assert "on every image" not in hint
    assert "The user named ratio 3:4." in hint


def test_apply_generate_locks_3_4_and_passes_refs():
    sized = apply_generate(
        {"skill": SID, "prompt": "poster still", "ratio": "3:4", "refs": ["shape:ref"]},
        SID,
    )
    assert (sized["width"], sized["height"], sized["ratio"], sized["count"]) == (1536, 2048, "3:4", 1)
    assert sized["refs"] == ["shape:ref"]
    assert sized["size_lock"] is True

    named = apply_generate(
        {"skill": SID, "prompt": "poster still"},
        SID,
        user_text="画幅用 3:4",
    )
    assert (named["width"], named["height"], named["ratio"]) == (1536, 2048, "3:4")

    bare = apply_generate({"skill": SID, "prompt": "poster still"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare

    placeholder = apply_generate(
        {"skill": SID, "prompt": "poster still", "width": 1536, "height": 2048},
        SID,
    )
    assert "width" not in placeholder and "height" not in placeholder

    auto = (ROOT / "api" / "auto_models.json").read_text(encoding="utf-8")
    assert SID not in auto


def test_ask_allow_other_strips_preselect_on_every_question():
    raw = {
        "defaults": ["A"],
        "recommended": True,
        "questions": [
            {
                "id": "hierarchy",
                "prompt": "构图层级？",
                "allow_other": False,
                "defaults": ["axial"],
                "preselect": "axial",
                "options": [
                    {"id": "axial", "label": "中轴仪式（推荐）", "recommended": True},
                    {"id": "offset", "label": "偏移"},
                ],
            },
            {
                "id": "motion",
                "prompt": "动效范围？",
                "multi_select": True,
                "options": [
                    {"id": "fog", "label": "暖雾 (Recommended)", "description": "Recommended: drift"},
                    {"id": "shine", "label": "瓶身反光"},
                    {"id": "type", "label": "文字呼吸"},
                    {"id": "push", "label": "推镜"},
                ],
            },
            {
                "id": "ratio",
                "prompt": "画幅？",
                "allow_other": False,
                "options": [
                    {"id": "portrait", "label": "3:4"},
                    {"id": "story", "label": "9:16"},
                    {"id": "square", "label": "方图"},
                ],
            },
        ],
    }
    out = strip_ask_preselect(raw, SID)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob and "defaults" not in blob
    assert "preselect" not in blob and "recommended" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert len(spec["questions"]) == 3
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])
    assert spec["questions"][1]["max_selections"] > 1
    assert spec["questions"][0]["max_selections"] == 1
    assert spec["questions"][2]["max_selections"] == 1


def _require_other_placeholder(questions):
    """Flow check: every question needs allow_other and its own 其它 placeholder."""
    missing = [
        q.get("id") for q in questions
        if q.get("allow_other") is not True or "其它" not in str(q.get("placeholder") or "")
    ]
    if missing:
        raise ValueError(f"missing allow_other or 其它 placeholder: {missing}")


def _three_question_card(drop_other_on=None):
    questions = []
    for qid, prompt, multi in (
        ("layout", "构图", False),
        ("motion", "动效", True),
        ("ratio", "画幅", False),
    ):
        q = {
            "id": qid,
            "prompt": prompt,
            "allow_other": True,
            "placeholder": "其它",
            "options": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
        }
        if multi:
            q["multi_select"] = True
        if drop_other_on == qid:
            q.pop("placeholder")
            q["allow_other"] = False
        questions.append(q)
    return {"questions": questions}


def test_three_question_spec_missing_other_fails():
    """Template rule, and a 3-question spec: one question without 其它 fails the check."""
    instr = _instructions()
    assert "every question carries its own 其它 placeholder" in instr
    assert "allow_other: true on every question" in instr
    ok = bot_asks.validate_spec(strip_ask_preselect(_three_question_card(), SID))
    assert len(ok["questions"]) == 3
    _require_other_placeholder(ok["questions"])
    broken = bot_asks.validate_spec(
        strip_ask_preselect(_three_question_card(drop_other_on="motion"), SID)
    )
    assert len(broken["questions"]) == 3
    try:
        _require_other_placeholder(broken["questions"])
    except ValueError as exc:
        assert "motion" in str(exc) and "其它" in str(exc)
    else:
        raise AssertionError("a question missing 其它 must fail")


async def _quote(steps):
    async def _pricer(_model: str, _params: dict):
        return 0.04

    async def _models(_kind: str):
        return [("provider/image", 0.04)]

    return await pq.build_quote(steps, "zh", threshold=100.0, pricer=_pricer, models_for=_models)


async def test_still_quote_is_one_image_and_the_loop_is_a_later_quote():
    still = await _quote([
        {
            "tool": "generate_image",
            "arguments": {
                "prompt": "3:4 poster still",
                "count": 1,
                "skill": SID,
                "ratio": "3:4",
            },
        },
    ])
    assert still is not None and still.ask is True
    assert len(still.lines) == 1
    assert still.total == 0.04

    loop = await _quote([
        {
            "tool": "animate_image",
            "arguments": {
                "prompt": "silent seamless loop of the still",
                "loop": True,
                "id": "shape:still",
                "skill": SID,
            },
        },
    ])
    assert loop is not None and loop.ask is True
    assert len(loop.lines) == 1
    assert loop.total == 0.04
