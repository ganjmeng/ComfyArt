"""#1102 / #911 #28 ai-model: plaza direct composer, agent_plan 3:4 output contract,
zero forbidden model names, and a zero-hardcode single-turn ask_user gate.

No WaveSpeed call. $0 static. #805 featured/examples pins and api/auto_models.json
are unchanged.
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
SID = "ai-model"
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")

FORBIDDEN_MODELS = (
    "GPT Image 2.6 Sunburst",
    "GPT Image",
    "Sunburst",
    "Seedream",
    "Midjourney",
    "Stable Diffusion",
    "DALL·E",
    "DALL-E",
    "Imagen",
)

HARDCODED_CARD = (
    "模特长相方向（性别 / 气质 / 人种 / 肤色）选哪一档？",
    "头肩底图的背景用哪个？",
    "出图方式要哪种？",
    "女 · 清冷东方 · 中国 · 象牙白",
    "女 · 甜美少女 · 中国 · 瓷白",
    "男 · 干净少年感 · 东亚 · 自然肤色",
    "直接出 1 张 3:4 成品",
    "先出 4 张面孔候选让我挑",
    "page_count 3",
    "header 1 of 3",
)

AI_MODEL_EXAMPLES = "examples: ex643('ai-model', [1, 2, 3, 4, 5, 6], '604e9be57c96010fc6183f89d02c971f612d10e7')"
AI_MODEL_FEATURED = "featured: [pinned('805/reuse/ai-model', '7fbb71bdce30a57f35c367bc949981c00fb2fc10', 'featured.png')]"


def _instructions() -> str:
    m = re.search(
        r"\{ id: 'ai-model', name: t\('skills.aiModel'\), instructions: '((?:\\.|[^'\\])*)'",
        SKILLS,
    )
    assert m, "ai-model instructions string did not parse"
    return (
        m.group(1)
        .replace("\\\\", "\0")
        .replace("\\n", "\n")
        .replace("\\'", "'")
        .replace('\\"', '"')
        .replace("\\t", "\t")
        .replace("\0", "\\")
    )


def _entry() -> str:
    start = SKILLS.index("id: 'ai-model'")
    end = SKILLS.index("id: 'product-to-packaging'", start)
    return SKILLS[start:end]


def test_plaza_composer_default_and_805_assets_kept():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.aiModel"] == "AI模特定制生成"
    assert en["skills.aiModel"] == "AI Model Custom Generator"

    block = _entry()
    assert "plazaComposerDefault: true" in block
    assert AI_MODEL_EXAMPLES in block
    assert AI_MODEL_FEATURED in block
    assert "cover: cover643('ai-model')" in block
    assert "inputs: NEARMISS_INPUTS" in block
    assert "P('lock'" in block and "P('outfit'" in block and "P('scene'" in block


def test_output_contract_and_user_ratios():
    row = OUTPUTS[SID]
    assert row["width"] == 1536 and row["height"] == 2048
    assert row["ratio"] == "3:4" and row["images"] == 1
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS
    assert "ai-model" in row["names"]
    assert "AI模特定制生成" in row["names"]
    assert "AI Model Custom Generator" in row["names"]
    assert "3:4" in USER_RATIOS[SID] and USER_RATIOS[SID]["3:4"] == (1536, 2048)
    assert "1:1" in USER_RATIOS[SID] and "16:9" in USER_RATIOS[SID] and "9:16" in USER_RATIOS[SID]

    vis = agent_visible_output(row)
    assert vis is not None and vis.get("agent_plan") is True
    assert "ratio" not in vis
    assert "width" not in vis and "height" not in vis


def test_frontend_skill_output_syncs_with_backend():
    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", SKILLS).group(0)
    assert "'ai-model'" in block
    # Narrow to this skill's object (next key or end).
    start = block.index("'ai-model':")
    rest = block[start + len("'ai-model':"):]
    # object starts at first '{', ends at matching brace
    i = rest.index("{")
    depth = 0
    end = None
    for j, ch in enumerate(rest[i:], i):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = j + 1
                break
    obj = rest[i:end]
    row = OUTPUTS[SID]
    assert f"width: {row['width']}" in obj
    assert f"height: {row['height']}" in obj
    assert f"ratio: '{row['ratio']}'" in obj
    assert f"images: {row['images']}" in obj
    assert "agent_plan: true" in obj
    assert "no_template_default: true" in obj
    assert "no_placeholder_quote: true" in obj
    assert "always_confirm: true" in obj
    assert "confirm_ttl_s: 600" in obj
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in obj


def test_auto_models_json_is_unchanged_for_this_card():
    auto = json.loads((ROOT / "api/auto_models.json").read_text(encoding="utf-8"))
    pin = auto["skills"][SID]
    assert pin["model"] == "openai/gpt-image-2.6-sunburst/text-to-image"
    assert pin["edit_model"] == "openai/gpt-image-2.6-sunburst/edit"
    # The file itself must not have been edited by this card.
    # Presence of the existing pin is required; a hash pin lives in test_ai_model_ask_911.


def test_instructions_have_no_forbidden_model_names_or_hardcoded_card():
    instr = _instructions()
    entry = _entry()
    for needle in FORBIDDEN_MODELS:
        assert needle not in instr, needle
        assert needle not in entry, needle
    for needle in HARDCODED_CARD:
        assert needle not in instr, needle
    assert "1536" not in instr and "2048" not in instr
    assert "width" not in instr.lower() or "do not hardcode width" in instr.lower()


def test_turn1_zero_cost_ask_user_and_plain_text_close():
    instr = _instructions()
    assert "ask_user" in instr
    assert "allow_other: true" in instr or "allow_other: true" in instr.replace(" ", "")
    assert "zero-preselection" in instr
    assert "Do not re-ask" in instr
    assert "model identity direction" in instr
    assert "background tone" in instr
    assert "output mode" in instr
    assert "quote_plan" in instr
    assert "skill ratio table" in instr or "ratio table" in instr
    assert 'skill: "ai-model"' in instr
    assert "ample clean whitespace" in instr
    assert "brand names" in instr
    assert "plain text" in instr
    assert "Do not send another ask_user card" in instr
    assert "outfit or background swaps can follow" in instr


def test_followup_refs_pass_locked_base_shape_id():
    instr = _instructions()
    assert "shape id" in instr
    assert 'ref_modes: ["content"]' in instr
    assert "same persona" in instr or "same face, body" in instr


def test_apply_generate_maps_ratio_table_and_skips_placeholder():
    bare = apply_generate({"prompt": "head-and-shoulders base"}, SID)
    assert bare["skill"] == SID
    assert "width" not in bare and "height" not in bare
    assert "size_lock" not in bare
    assert bare.get("count") == 1

    g34 = apply_generate({"skill": SID, "prompt": "base portrait", "ratio": "3:4"}, SID)
    assert (g34["width"], g34["height"], g34["ratio"]) == (1536, 2048, "3:4")
    assert g34["size_lock"] is True

    g169 = apply_generate({"skill": SID, "prompt": "wide base", "ratio": "16:9"}, SID)
    assert (g169["width"], g169["height"], g169["ratio"]) == (2048, 1152, "16:9")

    g916 = apply_generate({"skill": SID, "prompt": "story base", "ratio": "9:16"}, SID)
    assert (g916["width"], g916["height"], g916["ratio"]) == (1152, 2048, "9:16")

    # Follow-up swap keeps refs.
    swap = apply_generate(
        {
            "skill": SID,
            "prompt": "same model, new outfit",
            "ratio": "3:4",
            "refs": ["shape:base-model"],
        },
        SID,
    )
    assert swap["refs"] == ["shape:base-model"]
    assert (swap["width"], swap["height"], swap["ratio"]) == (1536, 2048, "3:4")


def test_run_hint_is_agent_plan_without_placeholder_pixels():
    hint = run_hint(SID, user_text="帮我做一张电商详情页用的模特头肩底图，不要编品牌名、价格和数字。")
    assert "ratio=" not in hint
    assert "width=1536" not in hint and "height=2048" not in hint
    assert "no template selected" in hint or "quote_plan" in hint

    hint_34 = run_hint(SID, user_text="帮我做一张电商详情页用的模特头肩底图，3:4竖版。")
    assert "ratio=3:4" in hint_34


def test_portrait_copy_space_uses_shared_guidance_once_and_preserves_user_position():
    guidance = OUTPUTS[SID]["visual_guidance"]
    assert "honor any subject placement or copy area specified by the user" in guidance
    assert "When placement is open" in guidance
    assert "lower-left" in guidance and "full head" in guidance and "across the top and right" in guidance

    chosen_position = "让模特站在画面右侧，左边留白。"
    hint = run_hint(SID, chosen_position)
    assert hint.count(guidance) == 1

    first = apply_generate({"skill": SID, "prompt": chosen_position, "ratio": "3:4"}, SID, chosen_position)
    assert first["prompt"] == f"{chosen_position}\n{guidance}"
    assert apply_generate(first, SID) == first

    other = apply_generate({"skill": "premium-website", "prompt": "One hero photo", "ratio": "3:4"})
    assert other["prompt"] == "One hero photo"
