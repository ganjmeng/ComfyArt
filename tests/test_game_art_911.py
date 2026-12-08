"""#1121 / #911 #32 game-art: realign from the old single Go/chess mobile-UI screenshot to
Lovart's "Game Art & Marketing Visual Design": plaza direct composer, agent_plan output
contract (TS + Python in sync), one zero-preselection ask_user with allow_other and no
invented promo fields, Style Bible -> character/subject anchor -> anchor-in-refs
cross-ratio promo visuals, and a plain-text close.

No WaveSpeed call. $0 static. #805 cover/examples/presets/NEARMISS_INPUTS and
api/auto_models.json are unchanged.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ComfyArt.api.mcp_tools.canvas import SPECS
from ComfyArt.bot.guide import AGENT_GUIDE
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    CALL_PLAN_SKILLS,
    OUTPUTS,
    PROVISIONAL_982,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    is_single,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "game-art"
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
AUTO_MODELS_SHA256 = "30d65b166118787ca918d090c7cd510e4baa7cf931dc58e414cb1564f231a944"

# The retired Go/chess mobile-UI lock (#707) and any hardcoded size/count.
OLD_UI_LOCK = (
    "1824", "1024", "Go/围棋", "围棋", "xiangqi", "象棋", "bottom navigation", "title bar",
    "not key art", "Not key art", "standalone illustration", "Never 1024x1024",
    "Deliverable lock", "playing cards",
)
HARDCODED = (
    "1:1", "16:9", "9:16", "2:3", "3:4", "4:5", "1152", "1366", "2048", "page_count",
    "#707", "#805", "#911", "#1121", "count 1", "exactly 3", "three images",
)
RECOMMENDED_MARKS = ("（推荐）", "(Recommended)", "(recommended)")
FABRICATED_PROMO = ("限时", "上线日期", "Coming Soon", "Limited Time", "全新限定", "星穹剑姬")


def _instructions() -> str:
    m = re.search(
        r"\{ id: 'game-art', name: t\('skills.gameArt'\), instructions: '((?:\\.|[^'\\])*)'",
        SKILLS,
    )
    assert m, "game-art instructions string did not parse"
    return (
        m.group(1)
        .replace("\\\\", "\0")
        .replace("\\n", "\n")
        .replace("\\'", "'")
        .replace('\\"', '"')
        .replace("\\u2014", "\u2014")
        .replace("\0", "\\")
    )


def _entry() -> str:
    start = SKILLS.index("{ id: 'game-art'")
    end = SKILLS.index("{ id: 'portrait-studio'", start)
    return SKILLS[start:end]


def _ts_row() -> str:
    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", SKILLS).group(0)
    rest = block[block.index("'game-art':") + len("'game-art':"):]
    i = rest.index("{")
    depth = 0
    for j, ch in enumerate(rest[i:], i):
        depth += ch == "{"
        depth -= ch == "}"
        if depth == 0:
            return rest[i:j + 1]
    raise AssertionError("unterminated game-art SKILL_OUTPUT row")


def test_positioning_and_names_follow_lovart():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.gameArt"] == "游戏美术与运营视觉设计"
    assert en["skills.gameArt"] == "Game Art & Marketing Visual Design"
    for loc in (zh, en):
        for key in ("skills.gameArt", "skills.desc.game-art"):
            assert "围棋" not in loc[key] and "Go " not in loc[key] and "UI" not in loc[key]
    names = OUTPUTS[SID]["names"]
    assert names[:3] == (SID, "游戏美术与运营视觉设计", "Game Art & Marketing Visual Design")
    instr = _instructions()
    assert instr.startswith("You are a production game art and marketing visual design director.")
    assert "character or subject anchor" in instr and "promo" in instr


def test_old_go_ui_single_screen_lock_is_gone():
    instr = _instructions()
    for needle in OLD_UI_LOCK:
        assert needle not in instr, needle
    assert "1024x1824" not in _entry()
    assert "1824" not in _ts_row()
    assert "1824" not in json.dumps(OUTPUTS[SID], ensure_ascii=False)
    assert "game-art is one 9:16 mobile UI screen" not in AGENT_GUIDE
    assert "before-after, game-art, linkedin-banner" not in AGENT_GUIDE
    assert "game-art (#1121) is agent-planned" in AGENT_GUIDE
    assert "game-art 1024x1824" not in SPECS["generate_image"]["description"]


def test_game_ui_only_on_explicit_request():
    instr = _instructions()
    assert "if the user clearly asks only for a game UI screen, deliver that UI" in instr


def test_plaza_composer_default_and_805_assets_kept():
    block = _entry()
    assert "plazaComposerDefault: true" in block
    assert "category: 'ads'" in block
    assert "cover: cover643('game-art')" in block
    assert ("examples: ex643('game-art', [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20], "
            "'d325f4a0f7ddedcef4c47052bc725c30c681856b')") in block
    assert "P('concept'" in block and "P('kv'" in block and "P('event'" in block
    assert "inputs: NEARMISS_INPUTS" in block


def test_output_contract_and_user_ratios():
    row = OUTPUTS[SID]
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") is AGENT_PLAN_RATIO_PIXELS
    assert row["images"] == 1
    assert (row["width"], row["height"]) == AGENT_PLAN_RATIO_PIXELS[row["ratio"]]
    assert "calls" not in row and "provisional" not in row and "presets" not in row
    assert SID not in CALL_PLAN_SKILLS and SID not in PROVISIONAL_982
    assert USER_RATIOS[SID] == AGENT_PLAN_RATIO_PIXELS
    assert USER_RATIOS[SID] is not AGENT_PLAN_RATIO_PIXELS  # a copy; the shared table is not mutated
    assert not is_single(SID)

    vis = agent_visible_output(row)
    assert vis is not None and vis.get("agent_plan") is True
    assert "ratio" not in vis and "width" not in vis and "height" not in vis


def test_shared_ratio_table_not_expanded():
    # #10 / #1067 added 9:21 for mobile-app; game-art must not add further keys.
    assert AGENT_PLAN_RATIO_PIXELS == {
        "1:1": (2048, 2048), "16:9": (2048, 1152), "9:16": (1152, 2048),
        "3:4": (1536, 2048), "4:3": (2048, 1536), "4:5": (1638, 2048), "9:21": (880, 2048),
        "2:3": (1366, 2048), "3:2": (2048, 1366),
    }


def test_frontend_skill_output_syncs_with_backend():
    obj = _ts_row()
    row = OUTPUTS[SID]
    assert f"width: {row['width']}" in obj
    assert f"height: {row['height']}" in obj
    assert f"ratio: '{row['ratio']}'" in obj
    assert f"images: {row['images']}" in obj
    for flag in ("agent_plan: true", "no_template_default: true", "no_placeholder_quote: true",
                 "always_confirm: true", "confirm_ttl_s: 600", "ratio_pixels: AGENT_PLAN_RATIO_PIXELS"):
        assert flag in obj, flag
    assert "provisional" not in obj and "calls" not in obj


def test_auto_models_json_is_untouched():
    raw = (ROOT / "api/auto_models.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == AUTO_MODELS_SHA256
    assert SID not in json.loads(raw).get("skills", {})


def test_instructions_are_zero_hardcoding():
    instr = _instructions()
    for needle in HARDCODED:
        assert needle not in instr, needle
    assert not re.search(r"\d{3,4}\s*[x×*]\s*\d{3,4}", instr)
    assert "Write the questions and options from the user's own brief." in instr
    assert "picking every ratio from ratio_pixels" in instr


def test_turn1_explains_chain_then_one_zero_preselect_ask_card():
    instr = _instructions()
    t1 = instr[instr.index("1) Turn 1"):instr.index("2) Stage 1")]
    assert "0-cost" in t1 and "before any paid call" in t1
    assert "three-step chain" in t1
    assert t1.index("Style Bible") < t1.index("anchor") < t1.index("extend that same anchor")
    assert "attach reference images" in t1 and "at any time" in t1
    assert "exactly one ask_user card" in t1
    assert "Every question sets allow_other true" in t1
    assert "preselect nothing, set no default, and mark no option as recommended" in t1
    for scope in ("visual tone", "deliverables they need (multi-select)", "typography hierarchy"):
        assert scope in t1, scope
    for mark in RECOMMENDED_MARKS:
        assert mark not in instr, mark


def test_no_fabricated_campaign_fields():
    instr = _instructions()
    assert "Never invent a campaign name, date, price, or slogan the user did not provide" in instr
    assert "on-art text uses only words the user gave or confirmed" in instr
    for needle in FABRICATED_PROMO:
        assert needle not in instr, needle  # QA's locked input stays out of the instructions


def test_anchor_then_refs_chain():
    instr = _instructions()
    s1 = instr.index("2) Stage 1")
    s2 = instr.index("3) Stage 2")
    assert s1 < s2
    stage1 = instr[s1:s2]
    stage2 = instr[s2:instr.index("4) Game UI")]
    assert stage1.index("Style Bible") < stage1.index("quote_plan") < stage1.index("anchor (generate_image")
    assert 'skill "game-art"' in stage1
    assert "full-body character standee" in stage1
    assert "quote_plan" in stage2
    assert "Pass the Stage 1 anchor shape id (or the user reference) in refs" in stage2
    assert 'ref_modes ["content"] on every call' in stage2
    assert "same character identity, costume, weapons or props, and palette" in stage2
    assert "pose and framing change naturally with each aspect ratio" in stage2
    assert "original glyphs" in stage2 and "zero garbled text" in stage2 and "stickers" in stage2


def test_plain_text_close_without_second_card():
    instr = _instructions()
    close = instr[instr.index("5) Closure"):]
    assert "plain text only" in close
    assert "without a second ask_user card" in close
    assert "without starting unconfirmed generations" in close


def test_apply_generate_maps_ratio_table_and_skips_placeholder():
    bare = apply_generate({"prompt": "character anchor"}, SID)
    assert bare["skill"] == SID
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare

    for ratio in ("2:3", "9:16", "16:9", "1:1"):
        g = apply_generate({"skill": SID, "prompt": "promo", "ratio": ratio,
                            "refs": ["shape:anchor"], "ref_modes": ["content"]}, SID)
        assert (g["width"], g["height"], g["ratio"]) == (*AGENT_PLAN_RATIO_PIXELS[ratio], ratio)
        assert g["refs"] == ["shape:anchor"]

    # The retired 1024x1824 lock is no longer forced onto a call.
    old = apply_generate({"skill": SID, "prompt": "key art", "ratio": "16:9", "count": 1}, SID)
    assert (old["width"], old["height"]) == (2048, 1152)


def test_run_hint_is_agent_plan_without_placeholder_pixels():
    hint = run_hint(SID, user_text="为一款手游的新角色做一组版本上线主视觉与宣传资产")
    assert "ratio=" not in hint
    assert "1824" not in hint and "width=1152" not in hint and "height=2048" not in hint
    assert "quote_plan" in hint
