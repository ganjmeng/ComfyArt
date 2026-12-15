"""#1116 / #911 #37 linkedin-banner: plaza direct composer, agent_plan 4:1 output
contract (1584×396 finals + 4:3/16:9 direction boards), zero hardcoding of
1584×396 / #708 / gold-copy bans in instructions, two-step ask_user + direction
board + 4:1 final, and a plain-text close.

No WaveSpeed call. $0 static. #805 cover/examples/featured/video pins,
NEARMISS_INPUTS, and api/auto_models.json are unchanged.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    LINKEDIN_BANNER_RATIO_PIXELS,
    OUTPUTS,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    is_single,
    run_hint,
    single_image_skip,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "linkedin-banner"
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
AUTO_MODELS_SHA256 = "30d65b166118787ca918d090c7cd510e4baa7cf931dc58e414cb1564f231a944"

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

HARDCODED = (
    "width 1584",
    "height 396",
    "width=1584",
    "height=396",
    "1584x396",
    "1584×396",
    "1584 * 396",
    "#708",
    "Turning Data Into Decisions",
    "Signals to Strategy",
    "Where Capital Meets Conviction",
    "Investing in a Brighter Tomorrow",
)

FEATURED = "featured: [pinned('805/reuse/linkedin-banner', 'b6e408ace4835f14282a32d4e19c79e143cb4f53', 'featured.png')]"
VIDEO = "video: pinned('805/reuse/linkedin-banner', 'b2ec2a5c7aeb294257087216057de4bb4105d944', 'cover.mp4')"
EXAMPLES = "examples: ex643('linkedin-banner', [1])"


def _instructions() -> str:
    m = re.search(
        r"\{ id: 'linkedin-banner', name: t\('skills.linkedinBanner'\), instructions: '((?:\\.|[^'\\])*)'",
        SKILLS,
    )
    assert m, "linkedin-banner instructions string did not parse"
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
    start = SKILLS.index("id: 'linkedin-banner'")
    end = SKILLS.index("id: 'logo-animation'", start)
    return SKILLS[start:end]


def test_plaza_composer_default_and_805_assets_kept():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.linkedinBanner"] == "LinkedIn横幅"
    assert en["skills.linkedinBanner"] == "LinkedIn Banner"

    block = _entry()
    assert "plazaComposerDefault: true" in block
    assert EXAMPLES in block
    assert FEATURED in block
    assert VIDEO in block
    assert "cover: cover643('linkedin-banner')" in block
    assert "inputs: NEARMISS_INPUTS" in block
    assert "P('personal'" in block and "P('company'" in block


def test_output_contract_and_user_ratios():
    row = OUTPUTS[SID]
    assert row["width"] == 1584 and row["height"] == 396
    assert row["ratio"] == "4:1" and row["images"] == 1
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == LINKEDIN_BANNER_RATIO_PIXELS
    assert LINKEDIN_BANNER_RATIO_PIXELS["4:1"] == (1584, 396)
    assert LINKEDIN_BANNER_RATIO_PIXELS["16:9"] == AGENT_PLAN_RATIO_PIXELS["16:9"]
    assert LINKEDIN_BANNER_RATIO_PIXELS["4:3"] == AGENT_PLAN_RATIO_PIXELS["4:3"]
    assert "linkedin-banner" in row["names"]
    assert "LinkedIn横幅" in row["names"]
    assert "LinkedIn Banner" in row["names"]
    assert "4:1" in USER_RATIOS[SID] and USER_RATIOS[SID]["4:1"] == (1584, 396)
    assert "16:9" in USER_RATIOS[SID] and "4:3" in USER_RATIOS[SID] and "1:1" in USER_RATIOS[SID]

    vis = agent_visible_output(row)
    assert vis is not None and vis.get("agent_plan") is True
    assert "ratio" not in vis
    assert "width" not in vis and "height" not in vis
    assert vis.get("ratio_pixels") == list(LINKEDIN_BANNER_RATIO_PIXELS)


def test_frontend_skill_output_syncs_with_backend():
    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", SKILLS).group(0)
    assert "'linkedin-banner'" in block
    start = block.index("'linkedin-banner':")
    rest = block[start + len("'linkedin-banner':"):]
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
    assert "ratio_pixels: LINKEDIN_BANNER_RATIO_PIXELS" in obj
    assert "export const LINKEDIN_BANNER_RATIO_PIXELS" in SKILLS
    assert "'4:1': [1584, 396]" in SKILLS


def test_auto_models_json_is_untouched():
    path = ROOT / "api/auto_models.json"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == AUTO_MODELS_SHA256
    auto = json.loads(path.read_text(encoding="utf-8"))
    assert SID not in auto["skills"]


def test_instructions_have_no_forbidden_model_names_or_hardcoded_pixels():
    instr = _instructions()
    entry = _entry()
    for needle in FORBIDDEN_MODELS:
        assert needle not in instr, needle
        assert needle not in entry, needle
    for needle in HARDCODED:
        assert needle not in instr, needle
    assert len(instr.encode("utf-8")) < 3000
    assert "hash" not in instr.lower() and "pool" not in instr.lower()


def test_two_step_zero_preselection_cards_then_plain_text_close():
    instr = _instructions()
    assert "0-cost alignment" in instr
    assert "zero-preselection ask_user card" in instr
    assert "allow_other: true" in instr
    assert "missing text hierarchy" in instr
    assert "personal portrait" in instr
    assert "core goal" in instr
    assert "Do not hardcode question stems" in instr
    assert "multi-direction selection board" in instr
    assert "A/B/C three 4:1 previews" in instr
    assert "avatar clearance to every preview" in instr.split("Stage 2")[0]
    assert "quote_plan" in instr
    assert "distinct active rows for the board and the final with the shared update_plan tool" in instr
    assert "ratio table" in instr
    assert "do not hardcode width, height, or pixels" in instr
    assert "STOP and wait" in instr
    assert "Do not auto-generate the final" in instr
    assert "one 4:1 final banner" in instr
    assert 'skill="linkedin-banner"' in instr
    assert "plain text" in instr
    assert "Do not send another ask_user card" in instr
    assert instr.index("0-cost alignment") < instr.index("Direction board") < instr.index("one 4:1 final banner")


def test_final_keeps_avatar_safe_area_empty_and_no_fake_ui():
    instr = _instructions()
    assert "leave the avatar safe area EMPTY" in instr
    assert "no face" in instr
    assert "right two thirds" in instr
    assert "high-contrast" in instr and "typo-free" in instr
    assert "do not draw LinkedIn page chrome" in instr
    assert 'ref_modes: ["content"]' in instr
    assert "avatar safe area empty (no face drawn there)" in SKILLS


def test_apply_generate_maps_ratio_table_and_skips_placeholder():
    bare = apply_generate({"prompt": "a professional banner"}, SID)
    assert bare["skill"] == SID
    assert "width" not in bare and "height" not in bare
    assert "size_lock" not in bare
    assert bare.get("count") == 1

    g41 = apply_generate({"skill": SID, "prompt": "final banner", "ratio": "4:1"}, SID)
    assert (g41["width"], g41["height"], g41["ratio"]) == (1584, 396, "4:1")
    assert g41["size_lock"] is True

    g169 = apply_generate({"skill": SID, "prompt": "direction board", "ratio": "16:9", "width": 1820, "height": 1024}, SID)
    assert (g169["width"], g169["height"], g169["ratio"]) == (2048, 1152, "16:9")

    g43 = apply_generate({"skill": SID, "prompt": "direction board 4:3", "ratio": "4:3"}, SID)
    assert (g43["width"], g43["height"], g43["ratio"]) == (2048, 1536, "4:3")

    locked = apply_generate(
        {
            "skill": SID,
            "prompt": "final with portrait",
            "ratio": "4:1",
            "refs": ["shape:portrait"],
        },
        SID,
    )
    assert locked["refs"] == ["shape:portrait"]
    assert (locked["width"], locked["height"], locked["ratio"]) == (1584, 396, "4:1")


def test_run_hint_is_agent_plan_without_placeholder_pixels():
    hint = run_hint(SID, user_text="帮我做一张 LinkedIn 个人主页横幅。姓名 Alex Chen。")
    assert "width=1584" not in hint and "height=396" not in hint
    assert "no template selected" in hint or "quote_plan" in hint
    assert "4:1" in hint

    hint_41 = run_hint(SID, user_text="帮我做一张 LinkedIn 个人主页横幅，4:1。")
    assert "ratio=4:1" in hint_41


def test_agent_plan_is_not_a_single_image_skip():
    # Board + final is two generate_image calls; agent_plan count follows the plan.
    assert is_single(SID) is False
    assert single_image_skip("generate_image", SID, "zh", 1) is None
    assert single_image_skip("list_models", SID, "zh", 0) is None
