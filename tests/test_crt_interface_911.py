"""#1135 (#911 #43 crt-interface): plaza direct entry, one-round zero-preselect ask_user,
and a single confirmed 4:3 CRT hero. $0 — no paid API calls."""
from __future__ import annotations

import json
import re
from pathlib import Path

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
    assert "quote_plan" in low and "count=1" in low and "4:3" in low
    assert "one price" in low
    assert "output lock ratio table" in low
    assert "wait for explicit confirmation" in low
    assert "does not become extra quotes" in low
    assert "generate_image once" in low and "wait_generation" in low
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


def test_turn1_card_template_is_four_structural_questions():
    """The skill text states the card shape. It does not freeze stems or the brief's modules."""
    instr = _instructions()
    low = instr.lower()
    assert "exactly 4 questions" in low
    assert "questions[]" in low
    assert "allow_other true on every question" in low
    assert "nothing is preselected" in low
    assert "recommended" in low
    assert "do not write the option labels into the question prompt text" in low
    assert low.count("multi_select false") == 3
    assert low.count("multi_select true") == 1
    assert "question 2 is interface information modules, multi-select, the only multi-select" in low
    assert "question 1 is phosphor color, single-select" in low
    assert "question 3 is image count, single-select" in low
    assert "question 4 is aspect ratio, single-select" in low

    color = re.search(r"lists only these 3 built-in names: ([^.]+)\.", instr).group(1)
    for name in ("经典", "极客01", "复古01"):
        assert name in color, name
    for name in ("粉黛", "极客02", "复古02", "游戏01", "游戏02"):
        assert name not in color, name
        assert name in instr, name
    assert "自定义 2–5 色" in instr
    assert "do not list 5 palettes as options" in low

    options = re.findall(r"Its options are exactly ([^.]+)\.", instr)
    assert len(options) == 2
    count, ratio = options
    for label in ("1 张主视觉", "3 张一套", "5 张一套"):
        assert label in count, label
    for label in ("3:4", "4:3", "9:16", "16:9"):
        assert label in ratio, label
    assert "1:1" not in ratio and "21:9" not in ratio
    assert "do not add 1:1 or 21:9 as their own options" in low
    assert "1:1 and 21:9 appear only as examples" in low

    for banned in (
        "PULSE-84", "PULSE", "波形", "音序器", "示波", "振荡", "ADSR",
        "waveform", "sequencer", "oscilloscope",
    ):
        assert banned not in instr, banned
        assert banned.lower() not in low, banned


def test_apply_generate_quotes_one_4_3_and_skips_placeholder():
    explicit = apply_generate(
        {"skill": SID, "prompt": "PULSE-84 crt hero", "ratio": "4:3", "count": 3},
        SID,
    )
    assert (explicit["width"], explicit["height"], explicit["ratio"], explicit["count"]) == (2048, 1536, "4:3", 1)
    assert explicit["size_lock"] is True
    assert explicit["skill"] == SID
    five = apply_generate(
        {"skill": SID, "prompt": "PULSE-84 crt hero", "ratio": "4:3", "count": 5},
        SID,
    )
    assert five["count"] == 1 and five["ratio"] == "4:3"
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
    assert q.total == 0.04
