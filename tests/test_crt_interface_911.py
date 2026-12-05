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
    assert "call generate_image per the confirmed count" in low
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
    assert palette_placeholder == ["粉黛", "极客02", "复古02", "游戏01", "游戏02", "自定义 2–5 色"]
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


@pytest.mark.parametrize("n", [1, 3, 5])
async def test_confirmed_count_is_one_quote_and_n_frames(n):
    """Quote count N is not squashed. N generate_image calls are each count=1 at 4:3."""
    from ComfyArt.bot.local_llm import LocalLlmProvider

    raw = [{
        "tool": "generate_image",
        "arguments": {"skill": SID, "prompt": "crt hero", "ratio": "4:3", "count": n},
    }]
    steps = LocalLlmProvider._prepared_plan_steps(object(), raw, _QuoteTurn(), _QuoteRun())
    assert len(steps) == 1
    quoted = steps[0]["arguments"]
    assert quoted["count"] == n
    assert (quoted["width"], quoted["height"], quoted["ratio"]) == (2048, 1536, "4:3")

    async def _pricer(_model: str, _params: dict):
        return 0.04

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/edit", 0.04)]

    q = await pq.build_quote(
        [{"tool": "generate_image", "arguments": dict(quoted)}],
        "zh",
        threshold=100.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert q is not None and q.ask is True
    assert len(q.lines) == 1
    # The plan argument stays N. units_of caps one generate_image line at 4,
    # which is not this skill rewriting 3 or 5 down to the row's images=1.
    assert quoted["count"] == n
    assert q.lines[0].units == n
    assert q.total == round(0.04 * n, 4)

    frames = []
    for i in range(n):
        frame = apply_generate(
            {"skill": SID, "prompt": f"frame {i}", "ratio": "4:3", "count": n},
            SID,
            confirmed_images=n,
        )
        frames.append(frame)
    assert len(frames) == n
    for frame in frames:
        assert frame["count"] == 1
        assert (frame["width"], frame["height"], frame["ratio"]) == (2048, 1536, "4:3")


async def test_count_above_ceiling_is_not_quoted():
    """A typed 8 is above the COUNT_TABLE max of 5, so it is not billed."""
    async def _pricer(_model: str, _params: dict):
        return 0.04

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/edit", 0.04)]

    q = await pq.build_quote(
        [{
            "tool": "generate_image",
            "arguments": {"skill": SID, "prompt": "crt hero", "ratio": "4:3", "count": 8},
        }],
        "zh",
        threshold=100.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert q is not None
    assert len(q.lines) == 1
    assert q.lines[0].units == 0
    assert q.lines[0].units <= 5
    assert q.total == 0
    assert "ceiling" in q.lines[0].text.lower()


def test_other_skill_keeps_the_global_unit_cap():
    assert pq.units_of("generate_image", {"skill": "banner-design-director", "count": 5}) == 4
    assert pq.units_of("generate_image", {"skill": SID, "count": 5}) == 5
    assert pq.units_of("generate_image", {"skill": SID, "count": 8}) == 0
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
