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

from ComfyArt.bot import skill_output
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    PRESET_PLAN_SKILLS,
    TYPE_OUTPUTS_982,
    USER_RATIOS,
    agent_plan_user_ratio_ids,
    LOCKED_BRIEF_END,
    LOCKED_BRIEF_START,
    TEMPLATE_BLOCK_END,
    TEMPLATE_BLOCK_START,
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


def _u2_u6_ids() -> list[str]:
    """agent_plan skills in USER_RATIOS, plus every other generic agent_plan row.

    The USER_RATIOS half is not a written-down roster. animated-poster and
    crt-interface are already in USER_RATIOS; they enter this list when a
    branch also marks them agent_plan.
    """
    return sorted(set(agent_plan_user_ratio_ids()) | set(_generic_ids()))


GENERIC = _generic_ids()
U2_U6 = _u2_u6_ids()


def test_discovery_finds_every_generic_agent_plan_skill():
    assert GENERIC, "no generic agent_plan skills discovered"
    assert MUST_COVER <= set(GENERIC)
    for sid in GENERIC:
        row = OUTPUTS[sid]
        assert row.get("agent_plan") is True
        assert sid not in PRESET_PLAN_SKILLS
        assert sid not in TYPE_OUTPUTS_982
        assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS


def test_u2_u6_roster_is_agent_plan_skills_in_user_ratios():
    derived = agent_plan_user_ratio_ids()
    assert derived == sorted(
        sid for sid, row in OUTPUTS.items()
        if row.get("agent_plan") and sid in USER_RATIOS
    )
    assert MUST_COVER <= set(derived)
    assert set(derived) <= set(U2_U6)
    for sid in ("animated-poster", "crt-interface"):
        assert sid in USER_RATIOS and sid in OUTPUTS
        # Not agent_plan on this branch, so the live roster does not name them.
        # The predicate is the same one the parametrize calls.
        assert (sid in derived) is bool(OUTPUTS[sid].get("agent_plan"))


@pytest.mark.parametrize("sid", GENERIC)
def test_u1_kurobrew_brief_does_not_say_every_image(sid):
    hint = run_hint(sid, KUROBREW_BRIEF)
    assert "every image" not in hint
    assert "The user named ratio" not in hint
    assert KUROBREW_BRIEF not in hint


@pytest.mark.parametrize("sid", U2_U6)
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


# A scope word on a product noun, in another clause, must not flatten a frame-bound ratio.
_SCOPE_ON_A_NOUN = (
    "把所有产品放在一起，首屏 16:9",
    "show all my products, hero 16:9",
    "全部产品都要出现，第一张 16:9",
    "Put all of the user's main products together, hero 16:9",
)


@pytest.mark.parametrize("sid", GENERIC)
@pytest.mark.parametrize("text", _SCOPE_ON_A_NOUN)
def test_scope_word_on_a_noun_keeps_the_frame_bound_ratio(sid, text):
    hint = run_hint(sid, text)
    assert "only for that frame" in hint
    assert "ratio=16:9" in hint
    assert "every image" not in hint
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "1:1"}, sid, user_text=text,
    )
    assert (out["width"], out["height"], out["ratio"]) == AGENT_PLAN_RATIO_PIXELS["1:1"] + ("1:1",)


_FIRST_FRAME_EN = (
    "The first frame is a 3:2 brand product group still: all of the user's main products "
    "together in one shot, no page layout. It is the content reference for every later frame."
)


@pytest.mark.parametrize("sid", U2_U6)
@pytest.mark.parametrize("text", (_FIRST_FRAME_EN, "第一帧用 3:2", "首帧用 3:2", "首图 3:2"))
def test_first_frame_binding_keeps_the_model_ratio(sid, text):
    hint = run_hint(sid, text)
    assert "only for that frame" in hint
    assert "on every image" not in hint
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "1:1"}, sid, user_text=text,
    )
    assert (out["width"], out["height"], out["ratio"]) == (
        (OUTPUTS[sid].get("ratio_pixels") or AGENT_PLAN_RATIO_PIXELS)["1:1"] + ("1:1",)
    )


_WHOLE_LINE_LABELS = ("3:4 竖版", "3:4｜竖版", "画幅：3:4 竖版")


@pytest.mark.parametrize("sid", GENERIC)
@pytest.mark.parametrize("text", _WHOLE_LINE_LABELS)
def test_whole_line_card_label_portrait_overrides_model(sid, text):
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "9:16"}, sid, user_text=text,
    )
    assert (out["width"], out["height"], out["ratio"]) == (1536, 2048, "3:4")
    assert (out["width"], out["height"]) == (OUTPUTS[sid].get("ratio_pixels") or AGENT_PLAN_RATIO_PIXELS)["3:4"]


_IN_SENTENCE = "做一张 3:4 竖版的图"


@pytest.mark.parametrize("sid", GENERIC)
def test_ratio_inside_a_sentence_is_not_a_first_card_label(sid):
    """Not a card label. A one-image USER_RATIOS row still uses the number the user wrote."""
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "9:16"},
        sid, user_text=_IN_SENTENCE,
    )
    single = sid in USER_RATIOS and int(OUTPUTS[sid].get("images") or 0) == 1
    if single:
        assert (out["width"], out["height"], out["ratio"]) == (1536, 2048, "3:4")
    else:
        assert (out["width"], out["height"], out["ratio"]) == (
            (OUTPUTS[sid].get("ratio_pixels") or AGENT_PLAN_RATIO_PIXELS)["9:16"] + ("9:16",)
        )


@pytest.mark.parametrize("sid", agent_plan_user_ratio_ids())
def test_u4b_single_image_forces_a_ratio_next_to_a_direction_word(sid):
    assert int(OUTPUTS[sid]["images"]) == 1
    out = apply_generate(
        {"skill": sid, "prompt": "one", "ratio": "9:16"},
        sid, user_text=_IN_SENTENCE,
    )
    assert (out["width"], out["height"], out["ratio"]) == (1536, 2048, "3:4")


def test_u4b_multi_frame_sentence_keeps_the_model_ratio(monkeypatch):
    sid = "style-transfer"
    outputs = dict(OUTPUTS)
    row = dict(outputs[sid])
    row["images"] = 4
    outputs[sid] = row
    monkeypatch.setattr(skill_output, "OUTPUTS", outputs)
    out = apply_generate(
        {"skill": sid, "prompt": "boards", "ratio": "9:16"},
        sid, user_text=_IN_SENTENCE,
    )
    assert (out["width"], out["height"], out["ratio"]) == (1152, 2048, "9:16")


def test_u4b_quote_of_three_is_not_single_even_when_the_row_says_one():
    """Row images=1 and a confirmed quote of 3 images: the quote is the round."""
    sid = "style-transfer"
    assert int(OUTPUTS[sid]["images"]) == 1
    out = apply_generate(
        {"skill": sid, "prompt": "boards", "ratio": "9:16"},
        sid, user_text=_IN_SENTENCE, confirmed_images=3,
    )
    assert (out["width"], out["height"], out["ratio"]) == (1152, 2048, "9:16")


@pytest.mark.parametrize("sid", GENERIC)
def test_duration_card_label_is_enforced(sid):
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "9:16"},
        sid, user_text="4:5 · 约8秒",
    )
    assert (out["width"], out["height"], out["ratio"]) == (
        (OUTPUTS[sid].get("ratio_pixels") or AGENT_PLAN_RATIO_PIXELS)["4:5"] + ("4:5",)
    )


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
    # U4a: the row declares images=1, so the user's own 16:9 replaces the model's 4:5.
    asked = "请按 16:9 出图"
    asked_hint = run_hint(sid, asked)
    assert "every image" in asked_hint
    assert "one specific image only" not in asked_hint
    kept = apply_generate(
        {"skill": sid, "prompt": "one image", "ratio": "4:5"}, sid, user_text=asked,
    )
    assert (kept["width"], kept["height"], kept["ratio"]) == (2048, 1152, "16:9")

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


_U4_TEXT = "请按 16:9 出图"


@pytest.mark.parametrize("sid", agent_plan_user_ratio_ids())
def test_u4a_row_images_1_forces_the_users_ratio(sid):
    """No quote is passed. images=1 on the row is enough structure to force."""
    assert int(OUTPUTS[sid]["images"]) == 1
    out = apply_generate(
        {"skill": sid, "prompt": "one", "ratio": "4:5"},
        sid, user_text=_U4_TEXT,
    )
    assert (out["width"], out["height"], out["ratio"]) == _fallback_pixels(sid, "16:9") + ("16:9",)


@pytest.mark.parametrize("sid", agent_plan_user_ratio_ids())
def test_u4_single_round_forces_the_users_ratio(sid):
    out = apply_generate(
        {"skill": sid, "prompt": "one", "ratio": "4:5"},
        sid, user_text=_U4_TEXT, confirmed_images=1,
    )
    assert (out["width"], out["height"], out["ratio"]) == _fallback_pixels(sid, "16:9") + ("16:9",)


def test_u4a_row_images_above_1_does_not_force(monkeypatch):
    sid = "style-transfer"
    outputs = dict(OUTPUTS)
    row = dict(outputs[sid])
    row["images"] = 4
    outputs[sid] = row
    monkeypatch.setattr(skill_output, "OUTPUTS", outputs)
    out = apply_generate(
        {"skill": sid, "prompt": "boards", "ratio": "4:5"}, sid, user_text=_U4_TEXT,
    )
    assert (out["width"], out["height"], out["ratio"]) == (1638, 2048, "4:5")


@pytest.mark.parametrize("sid", agent_plan_user_ratio_ids())
def test_u4_multi_round_keeps_the_model_ratio(sid):
    hint = run_hint(sid, _U4_TEXT)
    assert "every image" in hint
    assert "one specific image only" not in hint
    out = apply_generate(
        {"skill": sid, "prompt": "boards", "ratio": "4:5"},
        sid, user_text=_U4_TEXT, confirmed_images=3,
    )
    assert (out["width"], out["height"], out["ratio"]) == _frame_pixels(sid, "4:5") + ("4:5",)


def test_u7_ppt_visual_locked_brief_does_not_force(monkeypatch):
    """#1134 ppt-visual is not in USER_RATIOS. A 16:9 only in the locked brief or template stays off the frame."""
    sid = "ppt-visual"
    outputs = dict(OUTPUTS)
    names = outputs[sid]["names"]
    outputs[sid] = {
        "width": 1536, "height": 2048, "ratio": "3:4", "images": 1,
        "media": "image", "agent_plan": True, "no_template_default": True,
        "no_placeholder_quote": True, "ratio_pixels": {"3:4": (1536, 2048)},
        "names": names,
    }
    monkeypatch.setattr(skill_output, "OUTPUTS", outputs)
    monkeypatch.setattr(skill_output, "USER_RATIOS", {k: v for k, v in USER_RATIOS.items() if k != sid})
    monkeypatch.setattr(
        skill_output, "CALL_PLAN_SKILLS",
        frozenset(s for s in skill_output.CALL_PLAN_SKILLS if s != sid),
    )
    brief = f"{LOCKED_BRIEF_START}\n这套页面里有一屏 16:9。\n{LOCKED_BRIEF_END}"
    plain = "这套页面用 16:9"
    templ = f"{TEMPLATE_BLOCK_START}\nuse 16:9 for the hero\n{TEMPLATE_BLOCK_END}"
    for text in (brief, plain, templ):
        hint = run_hint(sid, text)
        assert "16:9" not in hint
        assert "every image" not in hint
        out = apply_generate(
            {"skill": sid, "prompt": "hero", "ratio": "3:4"},
            sid, user_text=text, confirmed_images=1,
        )
        assert (out["width"], out["height"], out["ratio"]) == (1536, 2048, "3:4")


def test_u4_neither_structured_count_does_not_force(monkeypatch):
    """No images on the row and no confirmed quote: do not force."""
    sid = "style-transfer"
    outputs = dict(OUTPUTS)
    row = dict(outputs[sid])
    row["images"] = None
    outputs[sid] = row
    monkeypatch.setattr(skill_output, "OUTPUTS", outputs)
    monkeypatch.setattr(skill_output, "confirmed_quote_image_count", lambda: None)
    out = apply_generate(
        {"skill": sid, "prompt": "one", "ratio": "4:5"}, sid, user_text=_U4_TEXT,
    )
    assert (out["width"], out["height"], out["ratio"]) == (1638, 2048, "4:5")


@pytest.mark.parametrize("sid", agent_plan_user_ratio_ids())
@pytest.mark.parametrize("wrapped", [
    f"{LOCKED_BRIEF_START}\n这套页面里有一屏 16:9。\n{LOCKED_BRIEF_END}",
    f"{TEMPLATE_BLOCK_START}\nuse 16:9 for the hero\n{TEMPLATE_BLOCK_END}",
])
def test_u4_ratio_only_in_brief_or_template_is_not_forced(sid, wrapped):
    """A 16:9 that the user did not write this turn is not their ratio."""
    out = apply_generate(
        {"skill": sid, "prompt": "one", "ratio": "4:5"},
        sid, user_text=wrapped, confirmed_images=1,
    )
    assert (out["width"], out["height"], out["ratio"]) == _frame_pixels(sid, "4:5") + ("4:5",)


def _quote_blocks(image_count: int) -> list[dict]:
    return [
        {"type": "tool_use", "name": "quote_plan", "id": "q1", "input": {
            "steps": [{"tool": "generate_image", "arguments": {"count": image_count}}],
        }},
        {"type": "tool_result", "name": "quote_plan", "id": "q1",
         "status": "success", "text": '{"start": true}'},
    ]


def test_u4_confirmed_quote_count_is_the_round(monkeypatch):
    """The chat loop does not pass a count. The confirmed quote_plan is the count."""
    sid = "style-transfer"
    monkeypatch.setattr(
        "ComfyArt.bot.generation_bind.current_turn_blocks",
        lambda: _quote_blocks(1),
    )
    one = apply_generate(
        {"skill": sid, "prompt": "one", "ratio": "4:5"}, sid, user_text=_U4_TEXT,
    )
    assert (one["width"], one["height"], one["ratio"]) == (2048, 1152, "16:9")
    monkeypatch.setattr(
        "ComfyArt.bot.generation_bind.current_turn_blocks",
        lambda: _quote_blocks(3),
    )
    many = apply_generate(
        {"skill": sid, "prompt": "boards", "ratio": "4:5"}, sid, user_text=_U4_TEXT,
    )
    assert (many["width"], many["height"], many["ratio"]) == (1638, 2048, "4:5")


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


def _fallback_pixels(sid: str, ratio: str) -> tuple[int, int]:
    """Pixels apply_generate uses when the model did not pass a ratio."""
    table = USER_RATIOS.get(sid) or {}
    if ratio in table:
        return table[ratio]
    return (OUTPUTS[sid].get("ratio_pixels") or AGENT_PLAN_RATIO_PIXELS)[ratio]


@pytest.mark.parametrize("sid", U2_U6)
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
    assert (echoed["width"], echoed["height"], echoed["ratio"]) == _fallback_pixels(sid, "4:5") + ("4:5",)
    if sid in MUST_COVER:
        assert (echoed["width"], echoed["height"]) == (1638, 2048)
    omitted = apply_generate(
        {"skill": sid, "prompt": "social frame"}, sid, user_text=answered,
    )
    assert (omitted["width"], omitted["height"], omitted["ratio"]) == _fallback_pixels(sid, "4:5") + ("4:5",)
    if sid in MUST_COVER:
        assert (omitted["width"], omitted["height"]) == (1638, 2048)

    both = VERTICAL_BRIEF + " 首屏 16:9\n" + CARD_ANSWER
    card_wins = apply_generate(
        {"skill": sid, "prompt": "social frame"}, sid, user_text=both,
    )
    assert (card_wins["width"], card_wins["height"], card_wins["ratio"]) == _fallback_pixels(sid, "4:5") + ("4:5",)


@pytest.mark.parametrize("sid", GENERIC)
def test_u8_first_card_label_overrides_an_in_table_model_ratio(sid):
    text = "画幅：16:9 · 横版"
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "1:1"}, sid, user_text=text,
    )
    assert (out["width"], out["height"], out["ratio"]) == (2048, 1152, "16:9")


@pytest.mark.parametrize("sid", SINGLE_IMAGE)
def test_u9_unbound_16_9_hint_says_every_image_without_forcing_output(sid):
    """The hint is written before a quote exists, so an unbound number still says every image.

    A later one-image round forces that ratio in apply_generate. This test does not assert that output.
    """
    hint = run_hint(sid, "我要 16:9")
    assert "one specific image only" not in hint
    assert "other images" not in hint
    assert "ratio=16:9" in hint
    assert "every image" in hint


@pytest.mark.parametrize("sid", GENERIC)
def test_u6_vertical_then_card_3_4_overrides_model_9_16(sid):
    text = "这条只要竖版\n3:4 · 选定"
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "9:16"}, sid, user_text=text,
    )
    assert (out["width"], out["height"], out["ratio"]) == (1536, 2048, "3:4")


def _model_ratio_for_hold(sid: str) -> str:
    return "3:4" if sid == "packaging-design-director" else "1:1"


@pytest.mark.parametrize("sid", agent_plan_user_ratio_ids())
def test_u8_card_label_beats_the_model_ratio_for_user_ratio_skills(sid):
    """A labeled card answer is enforced. A bare 16:9 on a one-image row is too."""
    other = _model_ratio_for_hold(sid)
    card = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": other},
        sid, user_text="画幅：16:9 · 横版",
    )
    assert card["ratio"] == "16:9"
    assert (card["width"], card["height"]) == _fallback_pixels(sid, "16:9")
    plain = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": other},
        sid, user_text="做一张图，16:9",
    )
    assert (plain["width"], plain["height"], plain["ratio"]) == _fallback_pixels(sid, "16:9") + ("16:9",)


def _frame_pixels(sid: str, ratio: str) -> tuple[int, int]:
    table = OUTPUTS[sid].get("ratio_pixels") or AGENT_PLAN_RATIO_PIXELS
    return table[ratio]


@pytest.mark.parametrize("sid", U2_U6)
def test_u6_vertical_word_alone_then_card_selects_three_by_four(sid):
    """原文只含「竖版」、没有比例数字。首卡之前不锁 9:16；首卡选 3:4 后出 1536×2048。"""
    brief = "这条只要竖版"
    assert "竖版" in brief
    assert ":" not in brief and "：" not in brief
    hint = run_hint(sid, brief)
    assert "ratio=9:16" not in hint
    answered = brief + "\n3:4"
    chosen = apply_generate({"skill": sid, "prompt": "frame"}, sid, user_text=answered)
    assert (chosen["width"], chosen["height"], chosen["ratio"]) == (1536, 2048, "3:4")
    echoed = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "3:4"}, sid, user_text=answered,
    )
    assert (echoed["width"], echoed["height"], echoed["ratio"]) == (1536, 2048, "3:4")


def _as_agent_plan(sid: str) -> dict:
    """The row a PR branch would register: agent_plan, still in USER_RATIOS."""
    row = dict(OUTPUTS[sid])
    row["agent_plan"] = True
    row.setdefault("no_template_default", True)
    row.setdefault("no_placeholder_quote", True)
    row.setdefault("ratio_pixels", AGENT_PLAN_RATIO_PIXELS)
    return row


@pytest.mark.parametrize("sid", ["animated-poster", "crt-interface"])
def test_u2_u6_cover_skills_once_registered_as_agent_plan(sid, monkeypatch):
    assert sid in USER_RATIOS
    assert not OUTPUTS[sid].get("agent_plan")
    outputs = dict(OUTPUTS)
    outputs[sid] = _as_agent_plan(sid)
    monkeypatch.setattr(skill_output, "OUTPUTS", outputs)
    assert sid in agent_plan_user_ratio_ids()

    text = KUROBREW_BRIEF + " 首屏 16:9"
    hint = run_hint(sid, text)
    assert "every image" not in hint
    portrait = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "4:5"}, sid, user_text=text,
    )
    assert (portrait["width"], portrait["height"], portrait["ratio"]) == (1638, 2048, "4:5")
    wide = apply_generate(
        {"skill": sid, "prompt": "hero", "ratio": "16:9"}, sid, user_text=text,
    )
    assert (wide["width"], wide["height"], wide["ratio"]) == (2048, 1152, "16:9")

    vertical = "这条只要竖版"
    assert "ratio=9:16" not in run_hint(sid, vertical)
    chosen = apply_generate(
        {"skill": sid, "prompt": "frame"}, sid, user_text=vertical + "\n3:4",
    )
    assert (chosen["width"], chosen["height"], chosen["ratio"]) == (1536, 2048, "3:4")


@pytest.mark.parametrize("sid", ["animated-poster", "motion-poster-generator"])
@pytest.mark.parametrize("text", _WHOLE_LINE_LABELS)
def test_pr_skills_whole_line_label_is_3_4(sid, text, monkeypatch):
    """#1140 animated-poster and #1126 motion-poster, once registered as agent_plan."""
    outputs = dict(OUTPUTS)
    outputs[sid] = _as_agent_plan(sid)
    monkeypatch.setattr(skill_output, "OUTPUTS", outputs)
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "9:16"}, sid, user_text=text,
    )
    assert (out["width"], out["height"], out["ratio"]) == (1536, 2048, "3:4")


def test_motion_poster_duration_label_is_4_5(monkeypatch):
    """#1126: ``4:5 · 约8秒`` stays a label and is enforced."""
    sid = "motion-poster-generator"
    outputs = dict(OUTPUTS)
    outputs[sid] = _as_agent_plan(sid)
    monkeypatch.setattr(skill_output, "OUTPUTS", outputs)
    out = apply_generate(
        {"skill": sid, "prompt": "frame", "ratio": "9:16"},
        sid, user_text="4:5 · 约8秒",
    )
    assert (out["width"], out["height"], out["ratio"]) == (1638, 2048, "4:5")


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


_ORDERED_RATIOS = ("4:5", "1:1", "16:9", "9:16")
_ORDERED_BRIEFS = (
    "四张依次为 4:5 温控壶主图、1:1 磨豆机刀盘及滚花细节、16:9 手冲注水场景和 9:16 磨豆机竖图。",
    "四张的比例依次为 4:5、1:1、16:9、9:16。",
    "Make a hero, detail, pour-over scene and vertical packshot in 4:5, 1:1, 16:9 and 9:16, respectively.",
    "Use these aspect ratios in order: 4:5, 1:1, 16:9, and 9:16.",
)


@pytest.mark.parametrize("sid", ["premium-website", "restaurant-website"])
@pytest.mark.parametrize("text", _ORDERED_BRIEFS)
@pytest.mark.parametrize("confirmed_images", [None, 1, 4])
def test_ordered_ratios_do_not_collapse_to_the_first_image(sid, text, confirmed_images):
    hint = run_hint(sid, text)
    assert ", ".join(_ORDERED_RATIOS) in hint
    assert "on every image" not in hint
    for ratio in _ORDERED_RATIOS:
        args = {"skill": sid, "prompt": "planned frame", "ratio": ratio, "refs": ["shape:anchor"]}
        prepared = apply_generate(args, sid, user_text=text, confirmed_images=confirmed_images)
        assert (prepared["width"], prepared["height"], prepared["ratio"]) == _frame_pixels(sid, ratio) + (ratio,)
        assert prepared["refs"] == args["refs"]
        assert apply_generate(prepared, sid) == prepared


def test_ordered_ratios_keep_repeat_positions_without_filling_missing_ratio():
    sid = "premium-website"
    text = "三帧依次用 4:5、4:5、16:9。"
    hint = run_hint(sid, text)
    assert "4:5, 4:5, 16:9" in hint
    out = apply_generate({"skill": sid, "prompt": "unspecified frame"}, user_text=text)
    assert "ratio" not in out and "width" not in out and "height" not in out


@pytest.mark.parametrize("text", [
    "这三张都用 4:5 或 1:1，先商量。",
    "Use either 4:5 or 1:1 for every image.",
])
def test_ratio_alternatives_do_not_apply_the_first_to_every_image(text):
    sid = "premium-website"
    assert "on every image" not in run_hint(sid, text)
    out = apply_generate({"skill": sid, "ratio": "1:1"}, user_text=text, confirmed_images=1)
    assert out["ratio"] == "1:1"


def test_single_ratio_keeps_its_lock_with_pixels_and_negated_alternative():
    sid = "premium-website"
    text = "Use 4:5, not 16:9. A 1920x1080 source is already attached."
    out = apply_generate({"skill": sid, "ratio": "1:1"}, user_text=text)
    assert out["ratio"] == "4:5"
    assert "ratio=4:5 on every image" in run_hint(sid, text)


def test_ordered_ratios_keep_labels_distinct_from_selected_cards():
    sid = "premium-website"
    text = "四张依次为 4:5 · 主图、1:1 · 细节、16:9 · 场景、9:16 · 竖图。"
    hint = run_hint(sid, text)
    assert ", ".join(_ORDERED_RATIOS) in hint
    assert "on every image" not in hint
    out = apply_generate({"skill": sid, "ratio": "1:1"}, user_text=text, confirmed_images=1)
    assert out["ratio"] == "1:1"


def test_ordered_ratio_request_retains_values_outside_the_catalog_for_clarification():
    sid = "premium-website"
    text = "Set the three frame ratios in order: 4:5, 7:5, 1:1."
    hint = run_hint(sid, text)
    assert "4:5, 7:5, 1:1" in hint and "Ask if any ratio is unavailable" in hint
    out = apply_generate({"skill": sid, "prompt": "unresolved frame"}, user_text=text)
    assert "ratio" not in out


@pytest.mark.parametrize("text", [
    "原图参考比例为 1:1。全部用 4:5。",
    "Reference is 1:1. Use 4:5 for every image.",
    "第一张找参考图；每张 4:5。",
])
def test_explicit_global_ratio_stays_locked_after_a_source_description(text):
    sid = "premium-website"
    assert "ratio=4:5 on every image" in run_hint(sid, text)
    out = apply_generate({"skill": sid, "ratio": "1:1"}, user_text=text, confirmed_images=4)
    assert out["ratio"] == "4:5"


def test_standalone_card_selection_remains_authoritative_after_ordered_list():
    sid = "premium-website"
    text = "四张依次为 4:5、1:1、16:9、9:16。\n画幅：3:4 · 竖版"
    assert "ratio=3:4 on every image" in run_hint(sid, text)
    out = apply_generate({"skill": sid, "ratio": "1:1"}, user_text=text, confirmed_images=4)
    assert out["ratio"] == "3:4"


@pytest.mark.parametrize("text", [
    "全部用 4:5；所有图用 1:1。",
    "Use 4:5, or 7:5 for every image.",
])
def test_unresolved_global_ratios_do_not_fill_missing_frames(text):
    sid = "premium-website"
    assert "on every image" not in run_hint(sid, text)
    out = apply_generate({"skill": sid, "prompt": "unresolved frame"}, user_text=text)
    assert "ratio" not in out


def test_reference_ratio_after_an_ordered_list_does_not_add_a_frame():
    sid = "premium-website"
    text = "做主图、细节和场景，依次用 4:5、1:1 和 16:9，参考图为 3:2。"
    hint = run_hint(sid, text)
    assert "in order: 4:5, 1:1, 16:9." in hint


def test_english_purpose_clause_is_not_an_ordered_list():
    sid = "premium-website"
    text = "Use 4:5 to crop the 1:1 reference in order to sharpen the product."
    assert "specified the image ratios in order" not in run_hint(sid, text)


def test_negated_ordered_list_does_not_override_an_explicit_global_ratio():
    sid = "premium-website"
    text = "不要用 4:5、1:1 依次出图。全部用 16:9。"
    hint = run_hint(sid, text)
    assert "ratio=16:9 on every image" in hint
    out = apply_generate({"skill": sid, "ratio": "1:1"}, user_text=text, confirmed_images=2)
    assert out["ratio"] == "16:9"


def test_named_frames_with_inline_dots_are_not_ratio_card_selections():
    sid = "premium-website"
    text = "第一张 4:5 · 主图；第二张 1:1 · 细节。"
    assert "on every image" not in run_hint(sid, text)
    first = apply_generate({"skill": sid, "ratio": "4:5"}, user_text=text)
    second = apply_generate({"skill": sid, "ratio": "1:1"}, user_text=text)
    assert (first["ratio"], second["ratio"]) == ("4:5", "1:1")
