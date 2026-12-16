"""#905/#1091 before-after: two-state comparison craft, serial anchors, 2K agent_plan table.

The #905 layout and copy principles stay (complete panels, no face split, no invented
efficacy). #1091 moves the skill off the one-shot 1920x1080 lock onto agent_plan +
AGENT_PLAN_RATIO_PIXELS. Static, $0.
"""
from __future__ import annotations

from pathlib import Path

from ComfyArt.bot.guide import AGENT_GUIDE
from ComfyArt.bot.skill_output import AGENT_PLAN_RATIO_PIXELS, OUTPUTS, apply_generate, run_hint
from tests.test_skill_output_707 import SKILLS, _instr

ROOT = Path(__file__).resolve().parents[1]


def test_905_layout_two_separate_panels_never_split_face():
    ba = _instr("before-after")
    assert "two-state comparison" in ba
    assert "each side a complete photograph of the same subject" in ba
    assert "Never split one face or object down the middle" in ba
    assert "never mirror one photo into two halves" in ba
    assert "fixed split" not in ba


def test_905_camera_and_refs_lock_for_derived_state():
    ba = _instr("before-after")
    assert "camera, lighting, props, and background stay locked" in ba
    assert "refs (ref_modes content)" in ba
    assert "90 degree profile" not in ba
    assert "head-and-shoulders" not in ba


def test_905_verbatim_copy_no_invented_claims_and_language_follows_user():
    ba = _instr("before-after")
    assert "Use the user\\'s own words for what changes" in ba
    assert "never invent efficacy numbers, percentages, arrows, badges, or CTAs" in ba
    assert "Labels follow the user\\'s language" in ba
    assert "do not force English capitals" in ba
    # Hardcoded English label typography from the #905 one-shot card is gone
    assert 'capitals \\"BEFORE\\" and \\"AFTER\\"' not in ba
    assert "surrounding skin tone" not in ba
    assert "under the eyes" not in ba.lower()
    assert "forbidden words" not in ba


def test_1091_size_is_2k_agent_plan_everywhere():
    row = OUTPUTS["before-after"]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1152, "16:9", 1)
    assert row["agent_plan"] is True
    assert row["no_placeholder_quote"] is True
    assert row["ratio_pixels"] == AGENT_PLAN_RATIO_PIXELS
    assert "'before-after': { width: 2048, height: 1152, ratio: '16:9', images: 1, agent_plan: true, no_placeholder_quote: true, ratio_pixels: AGENT_PLAN_RATIO_PIXELS }" in SKILLS
    assert "1920x1080" not in _instr("before-after")
    assert "16:9 comparison card (1920x1080)" not in AGENT_GUIDE
    assert "before-after 1920x1080" not in (ROOT / "api/mcp_tools/canvas.py").read_text(encoding="utf-8")
    # A named table ratio fills 2K pixels; a model-invented off-table size is not a user lock
    args = apply_generate({"skill": "before-after", "ratio": "16:9", "width": 1920, "height": 1080})
    assert (args["width"], args["height"], args["ratio"], args["size_lock"]) == (2048, 1152, "16:9", True)
    args45 = apply_generate({"skill": "before-after", "ratio": "4:5", "width": 1024, "height": 1280})
    assert (args45["width"], args45["height"], args45["ratio"], args45["size_lock"]) == (1638, 2048, "4:5", True)


def _ba(user_text, **extra):
    return apply_generate({"skill": "before-after", "prompt": "card", **extra}, user_text=user_text)


def _px(a):
    return a.get("width"), a.get("height"), a.get("ratio")


def test_1091_named_ratio_uses_agent_plan_table():
    # Agent-planned path: each call names its ratio; the server fills the 2K table.
    assert _px(apply_generate({"skill": "before-after", "prompt": "final", "ratio": "16:9"})) == (2048, 1152, "16:9")
    assert _px(apply_generate({"skill": "before-after", "prompt": "anchor", "ratio": "1:1"})) == (2048, 2048, "1:1")
    assert _px(apply_generate({"skill": "before-after", "prompt": "plate", "ratio": "4:5"})) == (1638, 2048, "4:5")
    assert _px(apply_generate({"skill": "before-after", "prompt": "story", "ratio": "9:16"})) == (1152, 2048, "9:16")


def test_1091_no_placeholder_when_ratio_is_omitted():
    # #1047: with no ratio from the user or model, the row placeholder stays unset.
    bare = apply_generate({"skill": "before-after", "prompt": "card"})
    assert "width" not in bare and "height" not in bare
    # #1141: an unscoped user ratio fills in a missing ratio, while a frame can name its own.
    brief = "帮我做一张前后对比图，比例 4:5"
    assert _px(_ba(brief)) == (1638, 2048, "4:5")
    assert _px(_ba(brief, ratio="1:1")) == (2048, 2048, "1:1")


def test_905_other_exact_skills_ignore_user_ratio():
    g = apply_generate({"skill": "game-art", "ratio": "16:9"}, user_text="横版 16:9")
    assert (g["width"], g["height"], g["ratio"]) == (1024, 1824, "9:16") and "_user_ratio" not in g
    lb = apply_generate({"skill": "linkedin-banner", "_user_ratio": "1:1"}, user_text="1:1")
    assert (lb["width"], lb["height"]) == (1584, 396) and "ratio" not in lb and "_user_ratio" not in lb
    p = apply_generate({"skill": "pose-fission"}, user_text="4:5")
    assert (p["width"], p["height"], p["ratio"]) == (1536, 2048, "3:4")


def test_run_hint_is_agent_plan_not_one_shot_pixels():
    hint = run_hint("before-after")
    assert "no template selected" in hint
    assert "before-after" in hint
    assert "width=1920 height=1080 ratio=16:9" not in hint
    assert "exactly once" not in hint
    named = run_hint("before-after", "做一张前后对比图，比例 4:5")
    assert "no template selected" in named
    assert "4:5" not in run_hint("game-art", "比例 4:5")


def test_toast_layer_lifts_above_generator_panel():
    css = (Path(__file__).resolve().parent.parent / "src/styles/canvas.css").read_text(encoding="utf-8")
    assert ".tlui-layout:has(.tlui-toast__viewport > *) { z-index: 302; }" in css
    assert "z-index: 301;" in css  # the panel layer itself is unchanged


def test_rule_close_and_honest_disclosure():
    text = _instr("before-after")
    assert "Do not automatically pop another ask_user card" in text
    assert "remind the user to check typography" in text
    assert "honest disclosure" in text
    assert "low-clutter, stable-tone area" in text or "restrained contrast protection" in text
    assert "Path: one generate_image, then wait_generation, then done" not in text


def test_approved_pair_uses_editable_artboard_without_a_paid_redraw():
    text = _instr("before-after")
    assert "explicitly approved both separate states" in text
    assert all(tool in text for tool in ("get_canvas", "create_frame", "place_image", "view_canvas", "export_artboard"))
    assert "no model call and needs no quote" in text
