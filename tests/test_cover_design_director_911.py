"""#1064 / #911: #9 cover-design-director — cross-platform cover/thumbnail alignment,
plaza direct composer, and two-turn 0-cost spec + composition direction agent_plan."""
from __future__ import annotations

import json
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "cover-design-director"


def test_cover_locales_and_plaza_composer_default():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.youtubeThumbnail"] == "封面设计"
    assert en["skills.youtubeThumbnail"] == "Cover Design Director"
    assert en["skills.desc.cover-design-director"] == "Create covers and thumbnails"
    assert "YouTube" not in zh["skills.desc.cover-design-director"]

    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    start = ts.index("id: 'cover-design-director'")
    end = ts.index("id: 'banner-design-director'", start)
    block = ts[start:end]
    assert "plazaComposerDefault: true" in block
    assert "uploaded file" not in block.lower()
    assert "three-word" not in block.lower()
    assert "oversized expressive face" not in block.lower()


def test_cover_agent_plan_contract_and_ratios():
    row = OUTPUTS[SID]
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS
    assert "16:9" in USER_RATIOS[SID] and "3:4" in USER_RATIOS[SID] and "9:16" in USER_RATIOS[SID]
    assert "YouTube 缩略图" in row["names"] and "封面设计" in row["names"]

    out = agent_visible_output(row)
    assert out is not None and out.get("agent_plan") is True
    assert "ratio" not in out


def test_cover_run_hint_is_agent_plan_without_user_text_pollution():
    user_text = "为我的一期原创视频设计高点击率封面图，预算3000元改造18㎡出租屋，无现成人像"
    hint = run_hint(SID, user_text=user_text)
    assert "ratio=" not in hint
    assert "no template selected" in hint

    hint_169 = run_hint(SID, user_text="我要 B站 16:9 横版封面")
    assert "ratio=16:9" in hint_169


def test_cover_apply_generate_multi_platform_ratios():
    g169 = apply_generate({"skill": SID, "prompt": "split before-after room cover", "ratio": "16:9"}, SID)
    assert (g169["width"], g169["height"], g169["ratio"]) == (2048, 1152, "16:9")

    g34 = apply_generate({"skill": SID, "prompt": "vertical social cover", "ratio": "3:4"}, SID)
    assert (g34["width"], g34["height"], g34["ratio"]) == (1536, 2048, "3:4")

    g916 = apply_generate({"skill": SID, "prompt": "short video vertical cover", "ratio": "9:16"}, SID)
    assert (g916["width"], g916["height"], g916["ratio"]) == (1152, 2048, "9:16")


def test_cover_has_no_per_skill_model_pin():
    auto = json.loads((ROOT / "api/auto_models.json").read_text(encoding="utf-8"))
    assert SID not in (auto.get("skills") or {})
