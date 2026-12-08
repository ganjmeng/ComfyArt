"""#1125 (#911 #34 motion-poster-generator) offline unit tests ($0).

1. Plaza Try is composer-default; #806 cover, featured, hover video and both template clips stay.
2. Text-only Turn 1 is a $0 zero-preselection ask_user (allow_other, no default). No quote or
   image/video call before the answer. The old "no source_image, do not proceed" rule is gone.
3. Stage 1 is one static key visual via quote_plan. Before any video, a motion-boundary
   ask_user explains flattened-image occlusion, tearing and typography warping, then confirms
   title/subject occlusion, subject motion amplitude, and background atmosphere/grain.
4. agent_plan contract: no PROVISIONAL 3:4 lock, USER_RATIOS, Stage 2 refs content, no model pin.
"""
from __future__ import annotations

import re
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    PROVISIONAL_982,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    VIDEO_SKILLS,
    accepted_image_counts,
    apply_generate,
    run_hint,
    strip_ask_preselect,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "motion-poster-generator"
FORBIDDEN = (
    "uploaded file",
    "lovart",
    "wavespeed",
    "seedance",
    "gemini",
    "gpt image",
    "kling",
    "runway",
    "nano banana",
)


def _skill_entry() -> str:
    text = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
    m = re.search(r"\{ id: 'motion-poster-generator'.*?\n  \{ id:", text, re.S)
    assert m, "motion-poster-generator entry not found"
    return m.group(0)


def _instructions(entry: str) -> str:
    m = re.search(r"instructions:\s*'((?:\\'|[^'])*)'", entry)
    assert m, "instructions not found"
    return m.group(1).replace("\\'", "'").replace("\\n", "\n")


def test_plaza_entry_keeps_806_cover_featured_and_template_videos():
    entry = _skill_entry()
    assert "plazaComposerDefault: true" in entry
    assert "plazaTemplateEntry: true" in entry
    assert entry.index("plazaComposerDefault: true") < entry.index("inputs:")
    assert "cover: cover('motion-poster-generator')" in entry
    assert "featured: feedCovers('motion-poster-generator')" in entry
    assert "video: video('motion-poster-generator')" in entry
    assert "01-poster-animation.mp4" in entry
    assert "02-first-to-last-frame-animation.mp4" in entry
    assert "MOTION_POSTER_PROMPT" in entry and "MOTION_START_END_PROMPT" in entry
    assert entry.count("P('t1'") == 1 and entry.count("P('t2'") == 1


def test_turn1_text_only_gate_and_motion_boundary_before_video():
    instr = _instructions(_skill_entry())
    low = instr.lower()

    assert "turn 1" in low and "$0" in low
    assert "ask_user" in low
    assert "allow_other: true" in low
    assert "no defaults" in low and "no recommended" in low
    assert "do not call quote_plan, generate_image, generate_video or animate_image" in low
    assert "generate one first" in low
    assert "aspect ratio and duration" in low
    assert "audio or stays muted" in low

    assert "stage 1" in low and "exactly 1 still" in low
    assert "quote_plan" in low
    assert "motion-boundary" in low
    assert "occlusion, tearing and typography warping" in low
    assert "title and subject occlusion" in low
    assert "motion amplitude" in low
    assert "atmosphere or grain" in low
    assert "never jump from the still to video" in low

    assert 'ref_modes: ["content"]' in instr
    assert "animate_image or generate_video" in low
    assert "shape id" in low

    assert "require source_image" not in low
    assert "never invent motion when source_image is missing" not in low
    assert "source_image" in low and "start_frame" in low and "motion_brief" in low

    for forbidden in FORBIDDEN:
        assert forbidden not in low, forbidden
    assert "do not hardcode a fixed question list" in low


def test_agent_plan_contract_drops_provisional_3_4_lock():
    assert SID not in TYPE_OUTPUTS_982
    assert SID not in PROVISIONAL_982
    assert SID in VIDEO_SKILLS
    assert SID in USER_RATIOS
    assert USER_RATIOS[SID]["9:16"] == (1152, 2048)

    row = OUTPUTS[SID]
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ask_allow_other"] is True
    assert row["media"] == "video"
    assert row["ratio_pixels"] is AGENT_PLAN_RATIO_PIXELS
    assert "provisional" not in row
    assert accepted_image_counts(SID) is None
    assert "动态海报" in row["names"] and "Motion Poster" in row["names"]

    still = apply_generate(
        {"skill": SID, "prompt": "PULSE 09 static key visual", "ratio": "9:16", "refs": ["shape:kv"]},
        SID,
    )
    assert (still["width"], still["height"], still["ratio"], still["count"]) == (1152, 2048, "9:16", 1)
    assert still["refs"] == ["shape:kv"]
    assert still["size_lock"] is True

    bare = apply_generate({"skill": SID, "prompt": "motion poster", "refs": ["shape:kv"]}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare
    assert bare["refs"] == ["shape:kv"]

    hint = run_hint("动态海报", user_text="PULSE 09 原创纯文")
    assert "no template selected" in hint
    assert "quote_plan" in hint
    assert "9:16" in hint and "3:4" in hint
    assert "PROVISIONAL" not in hint
    assert "width=1536" not in hint
    assert "PULSE 09" not in hint

    auto_models = (ROOT / "api" / "auto_models.json").read_text(encoding="utf-8")
    assert SID not in auto_models

    skills_ts = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
    m_out = re.search(r"'motion-poster-generator':\s*\{.*?media: 'video' \},", skills_ts, re.S)
    assert m_out, "SKILL_OUTPUT['motion-poster-generator'] not found"
    row_ts = m_out.group(0)
    for flag in (
        "agent_plan: true",
        "no_template_default: true",
        "no_placeholder_quote: true",
        "always_confirm: true",
        "confirm_ttl_s: 600",
        "ask_allow_other: true",
        "ratio_pixels: AGENT_PLAN_RATIO_PIXELS",
        "media: 'video'",
    ):
        assert flag in row_ts, flag
    assert "provisional:" not in row_ts


def test_strip_ask_preselect_forces_allow_other_and_drops_recommended():
    raw = {
        "defaults": ["gen"],
        "questions": [
            {
                "id": "source",
                "prompt": "静态主视觉从哪来？",
                "defaults": ["gen"],
                "options": [
                    {"id": "gen", "label": "先出静态主视觉（推荐）", "recommended": True},
                    {"id": "upload", "label": "使用已有图片"},
                ],
            },
            {
                "id": "audio",
                "prompt": "声音",
                "options": [
                    {"id": "mute", "label": "静音 (Recommended)", "recommended": True},
                    {"id": "sound", "label": "需要声音"},
                ],
            },
        ],
    }
    cleaned = strip_ask_preselect(raw, SID)
    assert "defaults" not in cleaned
    for q in cleaned["questions"]:
        assert q["allow_other"] is True
        assert "defaults" not in q
        assert "preselect" not in q
        for opt in q["options"]:
            assert "recommended" not in opt
            assert "推荐" not in opt["label"]
            assert "Recommended" not in opt["label"]
    assert [o["id"] for o in cleaned["questions"][0]["options"]] == ["gen", "upload"]

    legacy = strip_ask_preselect(raw, "youtube-channel-banner")
    assert legacy is raw
