"""#1108 / #911 #31 portrait-studio: plaza direct composer, agent_plan 3:4 output contract,
zero hardcoding / internal hashes / forbidden model names, upload-first + single
zero-preselection ask_user, refs identity lock, and a plain-text close.

No WaveSpeed call. $0 static. #805 featured/examples/cover pins and api/auto_models.json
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
SID = "portrait-studio"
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
    "这组专业形象照想要几张、什么景别组合？",
    "服装方向怎么定？（人物长相、发型与身材比例都会锁定参考图不变）",
    "场景与背景用哪种？",
    "3 张：面部特写 + 半身 + 七分身",
    "4 张：特写 + 半身 + 七分身 + 全身",
    "只要 1 张半身标准照",
    "保留原有休闲造型",
    "换成商务正装",
    "简约轻正装",
    "纯色棚拍背景",
    "现代办公空间",
    "沿用参考图的建筑空间",
    "其它张数或景别，我来写...",
    "其它服装，我来描述...",
    "其它场景，我来描述...",
    "page_count 3",
    "header 1 of 3",
    "7fc60c86",
    "review-assets 7fc60c86",
)

PORTRAIT_EXAMPLES = "examples: ex643('portrait-studio', [1, 2, 3, 4, 5, 6], 'd182b5cc030a87cc1911108b735df2cb2c3863fc')"
PORTRAIT_FEATURED = "featured: [pinned('805/reuse/portrait-studio', '9af921cda0daa221b75250e5d4c96e39c261a481', 'featured.png')]"


def _instructions() -> str:
    m = re.search(
        r"\{ id: 'portrait-studio', name: t\('skills.portraitStudio'\), instructions: '((?:\\.|[^'\\])*)'",
        SKILLS,
    )
    assert m, "portrait-studio instructions string did not parse"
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
    start = SKILLS.index("id: 'portrait-studio'")
    end = SKILLS.index("id: 'premium-website'", start)
    return SKILLS[start:end]


def test_plaza_composer_default_and_805_assets_kept():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.portraitStudio"] == "摄影级人像生图工具"
    assert en["skills.portraitStudio"] == "Portrait Studio Generator"

    block = _entry()
    assert "plazaComposerDefault: true" in block
    assert PORTRAIT_EXAMPLES in block
    assert PORTRAIT_FEATURED in block
    assert "cover: cover643('portrait-studio')" in block
    assert "inputs: NEARMISS_INPUTS" in block
    assert "P('studio'" in block and "P('env'" in block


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
    assert "portrait-studio" in row["names"]
    assert "摄影级人像生图工具" in row["names"]
    assert "Portrait Studio Generator" in row["names"]
    assert "3:4" in USER_RATIOS[SID] and USER_RATIOS[SID]["3:4"] == (1536, 2048)
    assert "1:1" in USER_RATIOS[SID] and "16:9" in USER_RATIOS[SID] and "9:16" in USER_RATIOS[SID]

    vis = agent_visible_output(row)
    assert vis is not None and vis.get("agent_plan") is True
    assert "ratio" not in vis
    assert "width" not in vis and "height" not in vis


def test_frontend_skill_output_syncs_with_backend():
    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", SKILLS).group(0)
    assert "'portrait-studio'" in block
    start = block.index("'portrait-studio':")
    rest = block[start + len("'portrait-studio':"):]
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
    assert pin["model"] == "openai/gpt-image-2.6-sunburst/edit"
    assert pin["feature"] == "image_edit"
    assert pin["resolution"] == "2k"
    assert pin["ratio"] == "3:4"
    assert "edit_model" not in pin
    assert "text-to-image" not in pin["model"]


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


def test_upload_first_then_zero_cost_ask_user_and_plain_text_close():
    instr = _instructions()
    assert "0 cost to upload a portrait photo first" in instr
    assert "do not call generate_image or quote_plan" in instr
    assert "Do not send an ask_user card until a reference photo is on the canvas" in instr
    assert "ask_user" in instr
    assert "allow_other: true" in instr
    assert "zero-preselection" in instr
    assert "Do not re-ask" in instr
    assert "shot count and framing/crop" in instr
    assert "outfit handling" in instr
    assert "studio backdrop or setting" in instr
    assert all(role in instr for role in ("ps_shots", "ps_outfit", "ps_scene"))
    assert "set page_count to the number asked" in instr
    assert "quote_plan" in instr
    assert "skill ratio table" in instr or "ratio table" in instr
    assert 'skill: "portrait-studio"' in instr
    assert "plain text" in instr
    assert "Do not send another ask_user card" in instr
    assert "single-shot redo" in instr
    assert "backdrop swap" in instr
    assert "landscape variant" in instr


def test_generate_and_followup_refs_lock_identity():
    instr = _instructions()
    generation, followups = instr.split("4) Follow-ups:", 1)
    assert "shape id" in generation
    assert 'ref_modes: ["content"]' in generation
    assert "facial features" in generation and "hairstyle" in generation
    assert "authentic skin texture" in generation
    assert "soft studio lighting" in generation
    assert "portrait_studio_redo" in followups and "portrait_studio_followup" in followups
    assert "The tool uses the saved original photo" in followups


def test_apply_generate_maps_ratio_table_and_skips_placeholder():
    bare = apply_generate({"prompt": "studio portraits from this photo"}, SID)
    assert bare["skill"] == SID
    assert "width" not in bare and "height" not in bare
    assert "size_lock" not in bare
    assert bare.get("count") == 1

    g34 = apply_generate({"skill": SID, "prompt": "half-body studio portrait", "ratio": "3:4"}, SID)
    assert (g34["width"], g34["height"], g34["ratio"]) == (1536, 2048, "3:4")
    assert g34["size_lock"] is True

    g169 = apply_generate({"skill": SID, "prompt": "landscape variant", "ratio": "16:9"}, SID)
    assert (g169["width"], g169["height"], g169["ratio"]) == (2048, 1152, "16:9")

    g916 = apply_generate({"skill": SID, "prompt": "story portrait", "ratio": "9:16"}, SID)
    assert (g916["width"], g916["height"], g916["ratio"]) == (1152, 2048, "9:16")

    locked = apply_generate(
        {
            "skill": SID,
            "prompt": "same person, new backdrop",
            "ratio": "3:4",
            "refs": ["shape:person"],
        },
        SID,
    )
    assert locked["refs"] == ["shape:person"]
    assert (locked["width"], locked["height"], locked["ratio"]) == (1536, 2048, "3:4")


def test_run_hint_is_agent_plan_without_placeholder_pixels():
    hint = run_hint(SID, user_text="帮我用这张照片做一组专业形象照")
    assert "ratio=" not in hint
    assert "width=1536" not in hint and "height=2048" not in hint
    assert "no template selected" in hint or "quote_plan" in hint

    hint_34 = run_hint(SID, user_text="帮我用这张照片做一组专业形象照，3:4竖版。")
    assert "ratio=3:4" in hint_34
