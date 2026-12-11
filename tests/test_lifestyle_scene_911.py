"""Tests for #1084 (#18 lifestyle-scene): plaza direct flow, two-stage analysis + ask_user, 3:4 agent_plan."""
import re
from pathlib import Path

import pytest

from ComfyArt.api import bot_asks
from bot import skill_output as so

ROOT = Path(__file__).resolve().parent.parent
SKILLS_TS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")


def _entry(sid: str) -> str:
    m = re.search(rf"\{{ id: '{re.escape(sid)}'.*?inputs:[^\n]+\}},", SKILLS_TS, re.S)
    assert m, f"skill entry not found: {sid}"
    return m.group(0)


def test_backend_agent_plan_contract():
    row = so.OUTPUTS["lifestyle-scene"]
    assert row["width"] == 1536 and row["height"] == 2048 and row["ratio"] == "3:4"
    assert row["images"] == 1
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["ratio_pixels"] is so.AGENT_PLAN_RATIO_PIXELS
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert "lifestyle-scene" not in so.TYPE_OUTPUTS_982


def test_frontend_plaza_entry_and_two_stage_instructions():
    e = _entry("lifestyle-scene")
    assert "plazaComposerDefault: true" in e
    assert "inputs: REF_CARD_INPUTS_687" in e
    assert "presets:" not in e
    assert "P('home'" not in e and "P('wear'" not in e and "P('table'" not in e
    assert "'lifestyle-scene': { width: 1536, height: 2048, ratio: '3:4', images: 1, agent_plan: true, no_placeholder_quote: true, ratio_pixels: AGENT_PLAN_RATIO_PIXELS, refs: 'product image (when provided)' }" in SKILLS_TS
    low = e.lower()
    assert "never call quote_plan or generate_image yet" in low
    assert "ask_user" in low and "defaults" in low and "recommended" in low
    assert "refs (ref_modes content)" in low
    assert "textless" in low and "watermarks" in low
    assert "without auto-chaining extra generations" in low


def test_no_hardcoded_fixture_model_or_competitor():
    e = _entry("lifestyle-scene").lower()
    for bad in ("lovart", "kairo", "gpt image", "sunburst", "seedream", "flux", "nano banana"):
        assert bad not in e, bad


def test_compatible_lifestyle_cues_can_all_pass_the_shared_question_card():
    instructions = _entry("lifestyle-scene")
    assert "enable multi_select: true for the cue question" in instructions
    assert "Keep the moment and delivery questions single-choice." in instructions
    assert "Carry every selected cue into the quote and generation prompt" in instructions

    def choices(*labels):
        return [{"id": str(index), "label": label} for index, label in enumerate(labels)]

    card = bot_asks.validate_spec({"questions": [
        {"id": "moment", "prompt": "Which scene?", "options": choices("Morning bedside", "Afternoon table")},
        {"id": "cue", "prompt": "Which compatible details?",
         "options": choices("Matte finish", "Visible mist", "Warm bottom light"),
         "multi_select": True, "allow_other": True},
        {"id": "pace", "prompt": "Which delivery?", "options": choices("One finished image", "Explore first")},
    ]})
    assert [question["max_selections"] for question in card["questions"]] == [1, 3, 1]
    assert all(not question.get("defaults") for question in card["questions"])
    answers = {"moment": {"selected": ["0"]}, "cue": {"selected": ["0", "1", "2"]}, "pace": {"selected": ["0"]}}
    bot_asks.validate_answer(card, [], "", answers=answers)
    with pytest.raises(ValueError, match="at most 1"):
        bot_asks.validate_answer(card, [], "", answers={**answers, "moment": {"selected": ["0", "1"]}})


def test_output_of_and_run_hint():
    spec = so.output_of("lifestyle-scene")
    assert spec is not None and spec["agent_plan"] is True
    assert (spec["width"], spec["height"], spec["ratio"], spec["images"]) == (1536, 2048, "3:4", 1)
    assert "lifestyle-scene" in so.run_hint("lifestyle-scene")
