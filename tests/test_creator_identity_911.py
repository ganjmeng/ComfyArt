"""#1099 / #911: #25 creator-identity — plaza direct composer, agent_plan two-stage
workflow (alignment card -> 16:9 direction board(s) + selection card -> individual
platform assets with refs), and zero hardcoded stems / pixels / vendor tokens."""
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
SID = "creator-identity"
FORBIDDEN = ("lovart", "gpt image", "sunburst", "seedream", "gemini", "seedance",
             "nano banana", "uploaded file")


def _entry() -> str:
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    start = ts.index(f"id: '{SID}'")
    end = ts.index("id: 'product-website'", start)
    return ts[start:end]


def _instructions() -> str:
    block = _entry()
    m = re.search(r"instructions: '((?:[^'\\]|\\.)*)'", block)
    assert m
    return m.group(1)


def test_creator_identity_plaza_composer_default_and_locales():
    block = _entry()
    assert "plazaComposerDefault: true" in block
    # #805 cover / examples / featured / video pins and existing presets / inputs stay.
    assert "cover: cover643('creator-identity')" in block
    assert "examples: ex643('creator-identity', [1], '3e2df6b2192a6600f3b32d394f8fd5ab820ca98b')" in block
    assert "featured: [pinned('805/reuse/creator-identity', 'a9865d28d584068861020b7eda74ddd6e4daab75', 'featured.png')]" in block
    assert "video: pinned('805/reuse/creator-identity', 'b2ec2a5c7aeb294257087216057de4bb4105d944', 'cover.mp4')" in block
    assert "inputs: NEARMISS_INPUTS }" in block
    assert "presets:" in block
    assert "P('youtube'" in block and "P('xhs'" in block and "P('podcast'" in block
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.creatorIdentity"] == "创作者视觉识别系统"
    assert en["skills.creatorIdentity"] == "Creator Visual Identity System"


def test_creator_identity_instructions_two_stage_flow_without_hardcoding():
    instr = _instructions()
    low = instr.lower()
    for token in FORBIDDEN:
        assert token not in low, token
    # No fixed pixel numbers in prose (the ratio table owns them).
    assert not re.search(r"\d{3,4}\s*[x×]\s*\d{3,4}", instr)
    # No hardcoded option lists, question stems, or direction counts.
    assert not re.search(r"\b(A\)|B\)|C\)|option [ABC]|three directions|3 directions|两个方向|三个方向)\b", low)
    assert "never invent question stems or option lists" in low
    # Turn 1: zero-paid alignment, one card, zero preselect, allow_other, no re-asking.
    assert "Turn 1" in instr and "0 paid calls" in instr and "ask_user" in instr
    assert "no preselected options" in low and "allow_other" in low
    assert "never re-ask" in low
    # Turn 2: 16:9 direction board(s) + direction card, then stop. No direction count.
    assert "Turn 2" in instr and "16:9" in instr and "direction board" in low
    assert "zero-preselect ask_user" in low
    assert "Do not jump ahead to generate all individual final assets" in instr
    # Turn 3: platform assets at appropriate ratios, board + upload shape ids in refs (content).
    assert "Turn 3" in instr and "ref_modes content" in instr
    assert "chosen direction board shape id" in instr
    assert "user-uploaded photo or logo shape id" in instr
    assert "1:1" in instr and "3:4" in instr
    # Closure: plain text only, no extra ask_user card.
    assert "without issuing another ask_user card" in instr
    assert r"\n5)" in instr and r"\n6)" not in instr
    # Old fixed 3-call kit wording is gone.
    assert "creatorinfo" not in low
    assert "social templates that share one look" not in low


def test_creator_identity_agent_plan_contract_and_ratio_table():
    assert SID not in TYPE_OUTPUTS_982
    row = OUTPUTS[SID]
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") is AGENT_PLAN_RATIO_PIXELS
    assert "provisional" not in row and "calls" not in row
    assert AGENT_PLAN_RATIO_PIXELS["16:9"] == (2048, 1152)
    assert AGENT_PLAN_RATIO_PIXELS["1:1"] == (2048, 2048)
    assert AGENT_PLAN_RATIO_PIXELS["3:4"] == (1536, 2048)
    assert {"1:1", "16:9", "3:4"} <= set(USER_RATIOS[SID])
    out = agent_visible_output(row)
    assert out is not None and out.get("agent_plan") is True
    for key in ("width", "height", "ratio", "images", "presets"):
        assert key not in out, key
    assert "16:9" in out["ratio_pixels"] and "1:1" in out["ratio_pixels"]


def test_creator_identity_front_and_back_skill_output_are_synced():
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(r"'creator-identity': \{([^\n]*)\},\n", ts)
    assert m
    flat = m.group(1)
    assert "agent_plan: true" in flat and "no_placeholder_quote: true" in flat
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in flat
    assert "width: 2048, height: 2048, ratio: '1:1', images: 1" in flat
    assert "provisional" not in flat and "calls:" not in flat
    assert "Stage 1 direction board and any user-uploaded photo or logo" in flat
    table = re.search(
        r"AGENT_PLAN_RATIO_PIXELS: Record<string, \[number, number\]> = \{(.*?)\n\}",
        ts, re.S,
    ).group(1)
    ts_pairs = {k: (int(a), int(b)) for k, a, b in re.findall(r"'(\d+:\d+)': \[(\d+), (\d+)\]", table)}
    assert ts_pairs == dict(AGENT_PLAN_RATIO_PIXELS)
    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 2048, "1:1", 1)
    assert row.get("refs") == "Stage 1 direction board and any user-uploaded photo or logo"


def test_creator_identity_run_hint_is_agent_plan_and_follows_user_ratio():
    hint = run_hint(SID, user_text="为野白电台做创作者视觉识别系统")
    assert "no template selected" in hint and "quote_plan" in hint
    assert "width=" not in hint and "2048" not in hint
    assert "exactly 3 separate images" not in hint
    assert "ratio=16:9" in run_hint(SID, user_text="先出一张 16:9 方向板")


def test_creator_identity_board_and_asset_calls_hit_the_table():
    # Turn 2: 16:9 visual identity direction board.
    board = apply_generate({"skill": SID, "prompt": "creator identity direction board", "ratio": "16:9"}, SID)
    assert (board["width"], board["height"], board["ratio"]) == (2048, 1152, "16:9")
    # Turn 3: individual platform assets with the board + any upload in refs.
    refs = ["shape:board", "shape:photo"]
    avatar = apply_generate(
        {"skill": SID, "prompt": "1:1 avatar", "ratio": "1:1", "refs": refs}, SID,
    )
    assert (avatar["width"], avatar["height"], avatar["ratio"]) == (2048, 2048, "1:1")
    assert avatar["refs"] == refs and avatar["count"] == 1
    banner = apply_generate(
        {"skill": SID, "prompt": "16:9 channel banner", "ratio": "16:9", "refs": refs}, SID,
    )
    assert (banner["width"], banner["height"], banner["ratio"]) == (2048, 1152, "16:9")
    cover = apply_generate(
        {"skill": SID, "prompt": "3:4 cover", "ratio": "3:4", "refs": refs}, SID,
    )
    assert (cover["width"], cover["height"], cover["ratio"]) == (1536, 2048, "3:4")
    # No ratio chosen yet: the row's placeholder canvas is never written into a quote.
    bare = apply_generate({"skill": SID, "prompt": "x"}, SID)
    assert "width" not in bare and "height" not in bare and "ratio" not in bare
