"""#1095 / #911: #23 banner-design-director — plaza direct composer, agent_plan two-stage
workflow (alignment card -> direction board -> final banner(s)), 21:9 + board ratios in the
2K table, and zero hardcoded stems / pixels / vendor tokens in the skill brief."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "banner-design-director"
FORBIDDEN = ("lovart", "gpt image", "sunburst", "seedream", "gemini", "seedance",
             "nano banana", "uploaded file")


def _entry() -> str:
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    start = ts.index(f"id: '{SID}'")
    end = ts.index("id: 'character-sheet-design'", start)
    return ts[start:end]


def _instructions() -> str:
    block = _entry()
    m = re.search(r"instructions: '((?:[^'\\]|\\.)*)'", block)
    assert m
    return m.group(1)


def test_banner_plaza_composer_default_and_locales():
    block = _entry()
    assert "plazaComposerDefault: true" in block
    assert "inputs: REF_CARD_INPUTS_687 }" in block
    assert "presets:" not in block and not re.search(r"\bP\('", block)
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.bannerDesign"] == "横幅设计"
    assert en["skills.bannerDesign"] == "Banner Design"


def test_banner_instructions_two_stage_flow_without_hardcoding():
    instr = _instructions()
    low = instr.lower()
    for token in FORBIDDEN:
        assert token not in low, token
    # No fixed pixel numbers in prose (the ratio table owns them).
    assert not re.search(r"\d{3,4}\s*[x×]\s*\d{3,4}", instr)
    # Turn 1: zero-paid alignment, one card, zero preselect, no re-asking.
    assert "Turn 1" in instr and "0 paid calls" in instr and "ask_user" in instr
    assert "no preselected options" in low and "free-text" in low
    assert "never re-ask" in low
    # Turn 2: one multi-direction board + direction card, then stop.
    assert "Turn 2" in instr and "ONE reference board" in instr and "single image" in low
    assert "crop-safe" in low and "then send one zero-preselect ask_user card" in low
    assert "Do not jump ahead to final art" in instr
    # Turn 3: final at confirmed ratio, board + uploaded shape ids in refs (content).
    assert "Turn 3" in instr and "ref_modes content" in instr
    assert "chosen direction board shape id" in instr and "user-uploaded asset shape id" in instr
    assert "21:9" in instr
    # Closure: plain text only, no extra ask_user card.
    assert "without issuing another ask_user card" in instr
    assert r"\n5)" in instr and r"\n6)" not in instr
    # Old square/static-contract wording is gone.
    assert "not square posts" not in low and "when a file is uploaded" not in low


def test_banner_agent_plan_contract_and_ratio_table():
    assert SID not in TYPE_OUTPUTS_982
    row = OUTPUTS[SID]
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") is AGENT_PLAN_RATIO_PIXELS
    assert AGENT_PLAN_RATIO_PIXELS["21:9"] == (2048, 878)
    assert AGENT_PLAN_RATIO_PIXELS["2:3"] == (1366, 2048)
    assert AGENT_PLAN_RATIO_PIXELS["3:2"] == (2048, 1366)
    assert AGENT_PLAN_RATIO_PIXELS["16:9"] == (2048, 1152)
    assert {"21:9", "2:3", "3:2"} <= set(USER_RATIOS[SID])
    out = agent_visible_output(row)
    assert out is not None and out.get("agent_plan") is True
    for key in ("width", "height", "ratio", "images", "presets"):
        assert key not in out, key
    assert "21:9" in out["ratio_pixels"]


def test_banner_front_and_back_skill_output_are_synced():
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(r"'banner-design-director': \{([^\n]*)\},\n", ts)
    assert m
    flat = m.group(1)
    assert "agent_plan: true" in flat and "no_placeholder_quote: true" in flat
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in flat
    assert "width: 2048, height: 1152, ratio: '16:9', images: 1" in flat
    table = re.search(r"AGENT_PLAN_RATIO_PIXELS: Record<string, \[number, number\]> = \{(.*?)\n\}", ts, re.S).group(1)
    ts_pairs = {k: (int(a), int(b)) for k, a, b in re.findall(r"'(\d+:\d+)': \[(\d+), (\d+)\]", table)}
    assert ts_pairs == dict(AGENT_PLAN_RATIO_PIXELS)
    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1152, "16:9", 1)


def test_banner_run_hint_is_agent_plan_and_follows_user_ratio():
    hint = run_hint(SID, user_text="为咖啡品牌做新品上线横幅")
    assert "no template selected" in hint and "quote_plan" in hint
    assert "width=" not in hint and "2048" not in hint
    assert "ratio=21:9" in run_hint(SID, user_text="请做21:9官网首页横幅")


def test_banner_board_final_and_adaptation_calls_hit_the_table():
    # Turn 2 direction board: portrait 2:3 sheet laying out several compositions.
    board = apply_generate({"skill": SID, "prompt": "direction board", "ratio": "2:3"}, SID)
    assert (board["width"], board["height"], board["ratio"]) == (1366, 2048, "2:3")
    # Turn 3 final: wide placement ratio with the board + user asset in refs.
    refs = ["shape:board", "shape:asset"]
    final = apply_generate({"skill": SID, "prompt": "final banner", "ratio": "21:9", "refs": refs}, SID)
    assert (final["width"], final["height"], final["ratio"]) == (2048, 878, "21:9")
    assert final["refs"] == refs and final["count"] == 1
    # Multi-device adaptations stay on the shared table.
    for ratio in ("16:9", "4:5"):
        adapted = apply_generate({"skill": SID, "prompt": "adapt", "ratio": ratio}, SID)
        assert (adapted["width"], adapted["height"]) == AGENT_PLAN_RATIO_PIXELS[ratio]
    # No ratio chosen yet: the row's placeholder canvas is never written into a quote.
    bare = apply_generate({"skill": SID, "prompt": "x"}, SID)
    assert "width" not in bare and "height" not in bare and "ratio" not in bare
