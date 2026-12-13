"""Animated poster uses the shared intake, ratio choice and staged plan."""

from pathlib import Path

from ComfyArt.api.bot_asks import validate_spec
from ComfyArt.bot.skill_output import OUTPUTS, agent_visible_output, apply_generate, strip_ask_preselect

SID = "animated-poster"


def test_plaza_starts_with_a_brief_and_an_unselected_motion_card():
    source = (Path(__file__).resolve().parents[1] / "src/skills.ts").read_text()
    entry = source.split(f"{{ id: '{SID}', name:", 1)[1].split("\n  { id:", 1)[0]
    assert "plazaComposerDefault: true" in entry and "inputs: REF_CARD_INPUTS_687" in entry
    assert "presets:" not in entry
    assert "ask_user" in entry and "loop duration" in entry
    assert all(key in entry for key in ("generate_video", "duration", "first_frame", "last_frame"))
    assert "loop=true" not in entry
    questions = [
        {"id": key, "prompt": prompt, "defaults": ["a"], "multi_select": key == "motion",
         "options": [{"id": "a", "label": a, "recommended": True}, {"id": "b", "label": b}]}
        for key, prompt, a, b in [
            ("layout", "构图", "中轴", "偏移"),
            ("motion", "动效", "暖雾", "反光"),
            ("ratio", "画幅", "3:4", "9:16"),
        ]
    ]
    questions[0]["allow_other"] = False
    card = validate_spec(strip_ask_preselect({"questions": questions}, SID))["questions"]
    assert all(q["allow_other"] and not q.get("defaults") for q in card)
    assert [q["max_selections"] > 1 for q in card] == [False, True, False]


def test_still_size_comes_from_the_answer_and_preserves_the_reference():
    visible = agent_visible_output(OUTPUTS[SID])
    assert visible["media"] == "video" and "3:4" in visible["ratio_pixels"]
    assert not {"width", "height", "ratio", "images"}.intersection(visible)
    args = {"skill": SID, "prompt": "poster", "refs": ["shape:ref"]}
    assert "width" not in apply_generate(args.copy(), SID, user_text="竖版")
    sized = apply_generate({**args, "ratio": "9:16"}, SID, user_text="3:4 竖版")
    assert (sized["width"], sized["height"], sized["ratio"], sized["count"]) == (1536, 2048, "3:4", 1)
    assert sized["size_lock"] and sized["refs"] == args["refs"]
