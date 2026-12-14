"""#1105 / #911 #29 youtube-channel-banner — plaza direct composer, agent_plan
output contract, zero-hardcode two-stage direction board + compose_banner_text.

The auto_models.json Sunburst pin is unchanged (#948 / #912). No WaveSpeed call. $0 static.
"""
from __future__ import annotations

import json
import re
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
SID = "youtube-channel-banner"
AUTO_MODELS = ROOT / "api/auto_models.json"
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")

SUNBURST_T2I = "openai/gpt-image-2.6-sunburst/text-to-image"
SUNBURST_EDIT = "openai/gpt-image-2.6-sunburst/edit"

EXPECTED_YOUTUBE_CHANNEL_BANNER_PIN = {
    "feature": "text_to_image",
    "model": SUNBURST_T2I,
    "edit_model": SUNBURST_EDIT,
    "zh": "youtube-channel-banner 技能固定用 GPT Image 2.6 Sunburst（无参考文生，有参考编辑）",
    "en": "the youtube-channel-banner skill is pinned to GPT Image 2.6 Sunburst (text-to-image with no reference, edit when a reference is given)",
}

FORBIDDEN_INSTRUCTION = (
    "GPT Image 2.6 Sunburst",
    "GPT Image",
    "d7672d03",
    "2048×1152",
    "2048x1152",
    "page_count 3",
    "page_count 2",
    "page 2",
    "这次横幅想怎么交付",
    "横幅上实际要出现哪些文字",
    "有需要放进去的品牌资产吗",
    "选哪个方向做 2560×1440 终稿",
    "终稿的文字怎么上",
)


def _instructions() -> str:
    m = re.search(
        r"\{ id: 'youtube-channel-banner', name: t\('skills.youtubeChannelBanner'\), instructions: '((?:\\.|[^'\\])*)'",
        SKILLS,
    )
    assert m, "youtube-channel-banner instructions did not parse"
    return m.group(1).replace("\\n", "\n").replace("\\'", "'").replace('\\"', '"').replace("\\\\", "\\")


def _skill_block() -> str:
    start = SKILLS.index("id: 'youtube-channel-banner'")
    end = SKILLS.index("inputs: NEARMISS_INPUTS }", start) + len("inputs: NEARMISS_INPUTS }")
    return SKILLS[start:end]


def _skill_output_row() -> str:
    start = SKILLS.index("'youtube-channel-banner': {")
    end = SKILLS.index("\n  },", start)
    return SKILLS[start:end + 5]


def test_youtube_channel_banner_routes_sunburst_t2i_or_edit():
    """No ref → text-to-image; a reference or base → edit. Not in _PIN_KEEPS_SIZE.

    auto_models.json is unchanged; this is the existing #912 pin contract.
    """
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.api.skill_size import EXACT_SKILLS

    skills = json.loads(AUTO_MODELS.read_text(encoding="utf-8")).get("skills") or {}
    assert skills["youtube-channel-banner"] == EXPECTED_YOUTUBE_CHANNEL_BANNER_PIN
    assert skills["youtube-channel-banner"]["model"] == SUNBURST_T2I
    assert skills["youtube-channel-banner"]["edit_model"] == SUNBURST_EDIT
    assert "youtube-channel-banner" not in EXACT_SKILLS
    assert "youtube-channel-banner" not in canvas._PIN_KEEPS_SIZE

    no_ref = {"prompt": "YouTube channel banner, 16:9", "skill": "youtube-channel-banner", "ratio": "16:9"}
    c = canvas._auto_choice("generate_image", dict(no_ref))
    assert c["model"] == SUNBURST_T2I
    assert c["category"] == "skill"
    assert "edit_model" not in c
    pinned = canvas._pin_args(dict(no_ref), c)
    assert pinned["model"] == SUNBURST_T2I
    assert pinned.get("auto_model") is True
    assert "edit_model" not in pinned
    assert pinned["edit_resolution"] == "2k"
    assert pinned["ratio"] == "16:9"
    assert "width" not in pinned and "height" not in pinned

    with_ref = {**no_ref, "refs": ["shape:banner-ref"]}
    c = canvas._auto_choice("generate_image", dict(with_ref))
    assert c["model"] == c["edit_model"] == SUNBURST_EDIT
    assert c["category"] == "skill"
    pinned = canvas._pin_args(dict(with_ref), c)
    assert pinned["edit_model"] == SUNBURST_EDIT
    assert pinned.get("model") != SUNBURST_T2I
    assert pinned["edit_resolution"] == "2k"
    assert pinned["ratio"] == "16:9"
    assert "width" not in pinned and "height" not in pinned

    with_base = {
        "prompt": "YouTube channel banner, 16:9",
        "skill": "youtube-channel-banner",
        "base": "shape:base",
        "ratio": "16:9",
    }
    c = canvas._auto_choice("generate_image", dict(with_base))
    assert c["model"] == c["edit_model"] == SUNBURST_EDIT
    pinned = canvas._pin_args(dict(with_base), c)
    assert pinned["edit_model"] == SUNBURST_EDIT
    assert pinned.get("model") != SUNBURST_T2I
    assert pinned["edit_resolution"] == "2k"
    assert pinned["ratio"] == "16:9"
    assert "width" not in pinned and "height" not in pinned


def test_plaza_entry_and_805_assets_preserved():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.youtubeChannelBanner"] == "YouTube频道横幅"
    assert en["skills.youtubeChannelBanner"] == "YouTube Channel Banner"

    block = _skill_block()
    assert "plazaComposerDefault: true" in block
    assert "cover: cover643('youtube-channel-banner')" in block
    assert "examples: ex643('youtube-channel-banner', [1, 2, 3, 4, 5, 6, 7, 8, 9], '5ff0d28d04a9447c649bd775430e990b2690184e')" in block
    assert "featured: [pinned('805/reuse/youtube-channel-banner', '9af921cda0daa221b75250e5d4c96e39c261a481', 'featured.png')]" in block
    assert "video: pinned('805/reuse/youtube-channel-banner', 'b2ec2a5c7aeb294257087216057de4bb4105d944', 'cover.mp4')" in block
    assert "P('series'" in block and "P('face'" in block
    assert "inputs: NEARMISS_INPUTS" in block
    assert "presets:" in block


def test_output_contract_backend_frontend_sync():
    row = OUTPUTS[SID]
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1152, "16:9", 1)
    assert "16:9" in USER_RATIOS[SID] and "3:4" in USER_RATIOS[SID] and "9:16" in USER_RATIOS[SID]
    assert USER_RATIOS[SID]["16:9"] == (2048, 1152)
    assert "YouTube频道横幅" in row["names"] and "YouTube Channel Banner" in row["names"]

    out = agent_visible_output(row)
    assert out is not None and out.get("agent_plan") is True
    assert "ratio" not in out and "width" not in out and "height" not in out
    assert "ratio_pixels" in out

    fe = _skill_output_row()
    assert "width: 2048" in fe and "height: 1152" in fe
    assert "ratio: '16:9'" in fe and "images: 1" in fe
    assert "agent_plan: true" in fe
    assert "no_placeholder_quote: true" in fe
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in fe
    assert "direction board and any user-uploaded brand assets" in fe


def test_apply_generate_uses_ratio_table_not_hardcoded_only():
    g169 = apply_generate({"skill": SID, "prompt": "channel banner board", "ratio": "16:9"}, SID)
    assert (g169["width"], g169["height"], g169["ratio"]) == (2048, 1152, "16:9")

    g43 = apply_generate({"skill": SID, "prompt": "unused other ratio", "ratio": "4:3"}, SID)
    assert (g43["width"], g43["height"], g43["ratio"]) == (2048, 1536, "4:3")


def test_run_hint_is_agent_plan_without_pixel_pollution():
    hint = run_hint(SID, user_text="帮我做一张 YouTube 频道横幅。频道名 Loomi Studio")
    assert "ratio=" not in hint
    assert "no template selected" in hint
    assert "2048x1152" not in hint and "2048×1152" not in hint
    hint_169 = run_hint(SID, user_text="请按 16:9 出 YouTube 频道横幅")
    assert "ratio=16:9" in hint_169


def test_instructions_are_zero_hardcode_two_stage_and_compose():
    instr = _instructions()
    for needle in FORBIDDEN_INSTRUCTION:
        assert needle not in instr, needle
    assert "ask_user" in instr and "allow_other: true" in instr
    assert "zero-preselection" in instr
    for role in ("yt_delivery", "yt_banner_text", "yt_brand_assets", "yt_direction", "yt_text_mode"):
        assert role in instr
    assert "quote_plan" in instr
    assert "compose_banner_text" in instr
    assert 'ref_modes: ["content"]' in instr
    for term in ("mobile crop", "lettering", "breathing room", "1546×423"):
        assert term in instr
    assert "16:9" in instr
    assert "2560×1440" in instr
    assert "banner_stage \"board\"" in instr
    assert "banner_stage \"base\"" in instr
    assert "banner_stage \"direct\"" in instr
    assert "STOP and wait" in instr
    assert "Close in plain text" in instr
    assert "no extra ask_user card" in instr
    assert "Never invent dates" in instr
    # Flow order: Turn 1 -> board -> text mode card -> base -> compose -> direct
    assert instr.index("0-cost alignment") < instr.index("Direction board")
    assert instr.index("Direction board") < instr.index("Final and safe zone")
    assert instr.index('banner_stage "board"') < instr.index('banner_stage "base"')
    assert instr.index("compose_banner_text") < instr.index('banner_stage "direct"')
    assert instr.index("never put the banner copy or any quoted text in this prompt") < instr.index("compose_banner_text")
    assert "no compositing and no fallback" in instr


def test_auto_models_json_unchanged_by_this_skill_row():
    auto = json.loads(AUTO_MODELS.read_text(encoding="utf-8"))
    assert auto["skills"][SID] == EXPECTED_YOUTUBE_CHANNEL_BANNER_PIN


def test_always_confirm_forces_quote_card_for_generate_image():
    import asyncio
    from ComfyArt.bot.plan_quote import build_quote

    async def pricer(model, inputs):
        return 0.10

    async def models_for(feature):
        return [("openai/gpt-image-2.6-sunburst/text-to-image", 0.10)]

    q_active = asyncio.run(build_quote(
        [{"text": "生成图片", "tool": "generate_image", "model": SUNBURST_T2I,
          "arguments": {"prompt": "direction board", "ratio": "16:9"}}],
        "zh", threshold=2.0, pricer=pricer, models_for=models_for, active_skill=SID,
    ))
    assert q_active is not None and q_active.ask is True

    q_step = asyncio.run(build_quote(
        [{"text": "生成图片", "tool": "generate_image", "model": SUNBURST_T2I,
          "arguments": {"prompt": "direction board", "ratio": "16:9", "skill": SID}}],
        "zh", threshold=2.0, pricer=pricer, models_for=models_for,
    ))
    assert q_step is not None and q_step.ask is True


def test_compose_banner_text_tool_still_registered():
    from ComfyArt.api.mcp_tools import TOOLS
    from ComfyArt.api.mcp_tools.banner import compose_banner_text
    from ComfyArt.bot.guide import CORE_MCP_TOOLS, PAID_TOOLS

    assert callable(compose_banner_text)
    assert "compose_banner_text" in TOOLS and "compose_banner_text" in CORE_MCP_TOOLS
    assert "compose_banner_text" not in PAID_TOOLS
