"""Generic agent_plan ratio scope.

A ratio the user names for one frame is not a ratio for every frame.
Direction words only narrow the brief; a card answer or an explicit number
is what counts as picked, and only a scope word (全部 / 每张 / 所有 / all /
every) applies that ratio to every frame.

The skill list is discovered from OUTPUTS. Nothing here hardcodes a question,
an option list, an image count, or a pixel pair that the row does not declare.
"""
from __future__ import annotations

import pytest

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    PRESET_PLAN_SKILLS,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    apply_generate,
    is_generic_agent_plan,
    run_hint,
)

# Locked KuroBrew brief: brand name stays, no numeric ratio, no direction word, no scope word.
KUROBREW_BRIEF = (
    "KuroBrew 精品冷萃。品牌名锁定为 KuroBrew，不要改写。"
    "气质安静、深色、克制。首屏讲冷萃工艺，菜单和关于页分开做。"
    "保留杯身上的品牌字标。"
)
VERTICAL_BRIEF = KUROBREW_BRIEF + "适配竖版社媒宣发。"
CARD_ANSWER = "4:5 · 约8秒"

# These six were the U2 failures on main. Discovery must keep covering them.
MUST_COVER = frozenset({
    "restaurant-website",
    "web-product-visual-design",
    "mobile-app-visual-design",
    "interior-architectural-visualization",
    "logo-animation",
    "poster-differentiated-compiler",
})
SINGLE_IMAGE = ("style-transfer", "cover-design-director")


def _generic_ids() -> list[str]:
    return sorted(sid for sid in OUTPUTS if is_generic_agent_plan(sid))


GENERIC = _generic_ids()


def test_discovery_finds_every_generic_agent_plan_skill():
    assert GENERIC, "no generic agent_plan skills discovered"
    assert MUST_COVER <= set(GENERIC)
    for sid in GENERIC:
        row = OUTPUTS[sid]
        assert row.get("agent_plan") is True
        assert sid not in PRESET_PLAN_SKILLS
        assert sid not in TYPE_OUTPUTS_982
        assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS


@pytest.mark.parametrize("sid", GENERIC)
def test_u1_kurobrew_brief_does_not_say_every_image(sid):
    hint = run_hint(sid, KUROBREW_BRIEF)
    assert "every image" not in hint
    assert "The user named ratio" not in hint
    assert KUROBREW_BRIEF not in hint


@pytest.mark.parametrize("sid", GENERIC)
def test_u2_named_frame_keeps_each_frame_ratio(sid):
    text = KUROBREW_BRIEF + " 首屏 16:9"
    hint = run_hint(sid, text)
    assert "every image" not in hint
    assert "ratio=16:9" in hint

    portrait = apply_generate(
        {"skill": sid, "prompt": "menu page", "ratio": "4:5"}, sid, user_text=text,
    )
    assert (portrait["width"], portrait["height"], portrait["ratio"]) == (1638, 2048, "4:5")
    assert portrait["width"], portrait["height"] == AGENT_PLAN_RATIO_PIXELS["4:5"]

    wide = apply_generate(
        {"skill": sid, "prompt": "hero", "ratio": "16:9"}, sid, user_text=text,
    )
    assert (wide["width"], wide["height"], wide["ratio"]) == (2048, 1152, "16:9")
    assert wide["width"], wide["height"] == AGENT_PLAN_RATIO_PIXELS["16:9"]


@pytest.mark.parametrize("sid", GENERIC)
@pytest.mark.parametrize("model_ratio", ["4:5", "1:1", "9:16", "3:4"])
def test_u3_scope_word_unifies_every_frame(sid, model_ratio):
    text = KUROBREW_BRIEF + " 全部 16:9"
    hint = run_hint(sid, text)
    assert "every image" in hint
    assert "ratio=16:9" in hint
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": model_ratio}, sid, user_text=text,
    )
    assert (out["width"], out["height"], out["ratio"]) == (2048, 1152, "16:9")


@pytest.mark.parametrize("sid", SINGLE_IMAGE)
def test_u4_single_image_agent_plan_matches_main_contracts(sid):
    """Cases main already locked for these two skills stay on those results.

    An explicit number with no model ratio still fills that ratio. A model
    ratio with no user ratio still fills the row table. style-transfer still
    follows image 1 when the user names no ratio, and a named 16:9 still
    overrides that reference.
    """
    assert sid in GENERIC
    bare = apply_generate({"skill": sid, "prompt": "one image"}, sid)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare

    for ratio in ("16:9", "3:4", "9:16", "4:5"):
        out = apply_generate({"skill": sid, "prompt": "one image", "ratio": ratio}, sid)
        assert (out["width"], out["height"], out["ratio"]) == AGENT_PLAN_RATIO_PIXELS[ratio] + (ratio,)

    named = apply_generate(
        {"skill": sid, "prompt": "one image"}, sid, user_text="我要 16:9",
    )
    assert (named["width"], named["height"], named["ratio"]) == (2048, 1152, "16:9")
    assert apply_generate(named, sid)["ratio"] == "16:9"

    hint = run_hint(sid, "我要 B站 16:9 横版封面" if sid == "cover-design-director" else "Use 16:9 widescreen")
    assert "ratio=16:9" in hint

    if sid == "style-transfer":
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (864, 1152)).save(buf, format="PNG")
        ref = buf.getvalue()
        followed = apply_generate(
            {"skill": sid, "prompt": "transfer", "refs": ["shape:style1"]},
            sid, user_text="Apply the style", ref_image=ref,
        )
        assert (followed["width"], followed["height"], followed["ratio"]) == (1536, 2048, "3:4")
        override = apply_generate(
            {"skill": sid, "prompt": "transfer", "refs": ["shape:style1"]},
            sid, user_text="Use 16:9 widescreen", ref_image=ref,
        )
        assert (override["width"], override["height"], override["ratio"]) == (2048, 1152, "16:9")
        square = apply_generate(
            {"skill": sid, "prompt": "transfer"}, sid, user_text="Use 1:1",
        )
        assert (square["width"], square["height"], square["ratio"]) == USER_RATIOS[sid]["1:1"] + ("1:1",)


@pytest.mark.parametrize("sid", GENERIC)
@pytest.mark.parametrize("model_ratio", ["4:5", "16:9", "1:1"])
def test_u5_out_of_table_ratio_does_not_rewrite_model_frames(sid, model_ratio):
    text = KUROBREW_BRIEF + " 请用 7:3"
    hint = run_hint(sid, text)
    assert "every image" not in hint
    assert "ratio=21:9" not in hint
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": model_ratio}, sid, user_text=text,
    )
    assert (out["width"], out["height"], out["ratio"]) == AGENT_PLAN_RATIO_PIXELS[model_ratio] + (model_ratio,)
    assert out["ratio"] != "21:9"


@pytest.mark.parametrize("sid", GENERIC)
def test_u6_direction_word_does_not_lock_before_the_card(sid):
    hint = run_hint(sid, VERTICAL_BRIEF)
    assert "use ratio=9:16" not in hint
    assert "every image" not in hint
    # The direction word is still not a pick after the card is answered.
    # The card answer is, and it outranks a number written in the brief.
    answered = VERTICAL_BRIEF + "\n" + CARD_ANSWER
    echoed = apply_generate(
        {"skill": sid, "prompt": "social frame", "ratio": "4:5"}, sid, user_text=answered,
    )
    assert (echoed["width"], echoed["height"], echoed["ratio"]) == (1638, 2048, "4:5")
    omitted = apply_generate(
        {"skill": sid, "prompt": "social frame"}, sid, user_text=answered,
    )
    assert (omitted["width"], omitted["height"], omitted["ratio"]) == (1638, 2048, "4:5")

    both = VERTICAL_BRIEF + " 首屏 16:9\n" + CARD_ANSWER
    card_wins = apply_generate(
        {"skill": sid, "prompt": "social frame"}, sid, user_text=both,
    )
    assert (card_wins["width"], card_wins["height"], card_wins["ratio"]) == (1638, 2048, "4:5")


def test_u6_direction_word_does_not_preselect_the_first_card():
    from ComfyArt.bot.skill_output import strip_ask_preselect
    raw = {
        "defaults": ["9:16"],
        "questions": [{
            "id": "ratio",
            "prompt": "这条要什么比例？",
            "defaults": ["9:16"],
            "preselect": True,
            "options": [
                {"id": "a", "label": "9:16", "recommended": True},
                {"id": "b", "label": CARD_ANSWER},
            ],
        }],
    }
    for sid in GENERIC:
        cleaned = strip_ask_preselect(raw, sid)
        assert cleaned is not raw
        assert "defaults" not in cleaned
        question = cleaned["questions"][0]
        assert "defaults" not in question
        assert "recommended" not in question["options"][0]
