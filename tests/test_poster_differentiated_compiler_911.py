"""#1062 / #911: #8 poster-differentiated-compiler — plaza direct composer,
no hardcoded 3:4 default, general multi-stage agent_plan with 2:3 & 16:9 support."""
from __future__ import annotations

import json
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    USER_RATIOS,
    apply_generate,
    run_hint,
    agent_visible_output,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "poster-differentiated-compiler"


def test_poster_locales_and_plaza_composer_default():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.posterDesign"] == "海报设计"
    assert en["skills.posterDesign"] == "Poster Design"
    assert en["skills.desc.poster-differentiated-compiler"] == "Create posters from concept to delivery"
    assert "双方向" not in zh["skills.desc.poster-differentiated-compiler"]

    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    start = ts.index("id: 'poster-differentiated-compiler'")
    # Bound to this skill only. The next catalog entry is rednote-cover-maker;
    # #1068's two-turn gate mentions a default 3:4 ratio and must not be in this slice.
    end = ts.index("\n  { id:", start)
    block = ts[start:end]
    assert "plazaComposerDefault: true" in block
    assert "default 3:4" not in block.lower()
    assert "uploaded file" not in block.lower()
    assert "2 distinct art directions" not in block.lower()
    assert "print-ready compositions" not in block.lower()


def test_poster_agent_plan_contract_and_ratios():
    row = OUTPUTS[SID]
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS
    assert AGENT_PLAN_RATIO_PIXELS["2:3"] == (1366, 2048)
    assert AGENT_PLAN_RATIO_PIXELS["16:9"] == (2048, 1152)
    assert "2:3" in USER_RATIOS[SID]

    # Prompt-facing output contract stays ratio-neutral without a template.
    out = agent_visible_output(row)
    assert out is not None and out.get("agent_plan") is True
    assert "ratio" not in out


def test_poster_run_hint_is_agent_plan_without_user_text_pollution():
    user_text = "为回声山谷独立音乐节设计一张主视觉海报，主题在群山与晚风里听见现场"
    hint = run_hint(SID, user_text=user_text)
    assert "ratio=" not in hint
    assert "width=1536 height=2048 ratio=3:4" not in hint
    assert "1 poster" not in hint and "2 distinct art directions" not in hint

    hint_23 = run_hint(SID, user_text="我要 2:3 竖版海报")
    assert "ratio=2:3" in hint_23


def test_poster_stage1_and_stage2_apply_generate():
    # Stage 1: wide 16:9 visual direction board
    s1 = apply_generate(
        {"skill": SID, "prompt": "four-dimension visual direction board", "ratio": "16:9"},
        SID,
    )
    assert (s1["width"], s1["height"], s1["ratio"]) == (2048, 1152, "16:9")

    # Stage 2: 2:3 final key visual referencing Stage 1 board
    s2 = apply_generate(
        {
            "skill": SID,
            "prompt": "final festival key visual poster",
            "ratio": "2:3",
            "refs": ["shape:stage1-board"],
        },
        SID,
    )
    assert (s2["width"], s2["height"], s2["ratio"]) == (1366, 2048, "2:3")
    assert s2["refs"] == ["shape:stage1-board"]
