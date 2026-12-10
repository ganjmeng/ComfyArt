"""#383 goal self-check before reporting done (unit level; the e2e cases live in agent_regression)."""
from __future__ import annotations

import json

import pytest

from ComfyArt.bot.self_check import apply_to_blocks, check, parse_goal, scrub_done_claims

DONE_WORDS = ("完成", "已完成", "Done")


def gen_blocks(n_jobs: int, shapes_per_job: int = 1, fail: bool = False):
    blocks = []
    for j in range(n_jobs):
        blocks += [{"type": "tool_use", "name": "generate_image", "input": {"prompt": f"cat {j}", "model": "m"}},
                   {"type": "tool_result", "name": "generate_image", "text": json.dumps({"ids": [f"j{j}"]})}]
    results = []
    for j in range(n_jobs):
        if fail:
            results.append({"id": f"j{j}", "status": "error", "error": "content filter"})
        else:
            results.append({"id": f"j{j}", "status": "done",
                            "shapes": [{"id": f"shape:{j}-{k}"} for k in range(shapes_per_job)]})
    blocks += [{"type": "tool_use", "name": "wait_generation", "input": {"ids": [f"j{j}" for j in range(n_jobs)]}},
               {"type": "tool_result", "name": "wait_generation", "status": "error" if fail else "ok",
                "text": json.dumps({"results": results})}]
    return blocks


def ids(n):
    return {f"shape:{j}-0" for j in range(n)}


@pytest.mark.parametrize("text,kind,count", [("画 4 张猫", "image", 4), ("Make 4 cat images", "image", 4),
                                             ("生成两段视频", "video", 2), ("让选中的图动起来做成视频", "video", 1),
                                             ("画板上生成两张商品图，保留原图层", "image", 2),
                                             ("在画布里画两幅插画", "image", 2)])
def test_parse_goal(text, kind, count):
    g = parse_goal(text)
    assert (g.kind, g.count) == (kind, count)


@pytest.mark.parametrize(
    "text",
    [
        "在当前换装画板试用导入的细节层，保留原照和旧图层以便对照。",
        "把画布中的旧图隐藏。",
        "保留画面和图层。",
        "制作一组图层供排版使用。",
    ],
)
def test_local_canvas_edit_does_not_request_paid_generation(text):
    assert parse_goal(text) is None
    assert check(text, []).to_dict() == {"self_check": "skip"}


@pytest.mark.parametrize("text", ["什么是 LoRA？", "What is a seed?"])
def test_pure_qa_is_not_checked(text):
    sc = check(text, [{"type": "text", "text": "A seed is ..."}])
    assert not sc.applies and sc.to_dict()["self_check"] == "skip"


@pytest.mark.parametrize(
    ("goal", "message"),
    [
        ("把实拍视频转换成动画视频", "请上传源视频"),
        ("把实拍视频转换成动画视频", "原始视频可以发我吗？"),
        ("Create a cartoon video from my footage", "Please upload the original video."),
        ("Create a cartoon video from my footage", "I need the source video before I can convert it."),
    ],
)
def test_explicit_source_video_request_is_waiting_for_input(goal, message):
    result = check(goal, [{"type": "text", "text": message}])
    assert result.to_dict() == {"self_check": "skip", "reason": "awaiting_input"}


@pytest.mark.parametrize(
    ("goal", "reply"),
    [
        ("把实拍视频转换成动画视频", "我需要生成一段卡通视频。"),
        ("Create a cartoon video from my footage", "I need to generate a video."),
    ],
)
def test_a_video_deliverable_is_still_missing_when_no_input_was_requested(goal, reply):
    result = check(goal, [{"type": "text", "text": reply}])
    assert result.to_dict()["self_check"] == "fail"
    assert result.missing == 1


@pytest.mark.parametrize("lang,text", [("zh", "画 4 张猫"), ("en", "Make 4 cat images")])
def test_four_on_canvas_passes(lang, text):
    sc = check(text, gen_blocks(4), canvas_ids=ids(4))
    assert sc.passed and sc.to_dict()["self_check"] == "pass"


def test_one_job_with_four_outputs_counts_four():
    sc = check("画 4 张猫", gen_blocks(1, shapes_per_job=4))
    assert sc.generated == 4 and sc.placed == 4 and sc.passed


@pytest.mark.parametrize("lang,text,claim", [("zh", "画 4 张猫", "已完成 4 张！完成。"),
                                             ("en", "Make 4 cat images", "Done! All done, 4 images completed.")])
def test_four_generated_two_on_canvas_fails(lang, text, claim):
    blocks = gen_blocks(4) + [{"type": "text", "text": claim}]
    out, sc = apply_to_blocks(text, blocks, lang, canvas_ids=ids(2))
    assert sc["self_check"] == "fail" and sc["missing"] == 2 and sc["placed"] == 2 and sc["generated"] == 4
    reply = " ".join(b["text"] for b in out if b["type"] == "text")
    assert not any(w in reply for w in DONE_WORDS)
    note = out[-1]["text"]
    assert ("缺 2 张" in note) if lang == "zh" else ("2 missing" in note)
    assert not any(w in note for w in ("已完成", "Done"))


def test_placed_must_reach_expected_not_just_positive():
    sc = check("画 4 张猫", gen_blocks(4), canvas_ids=ids(1))
    assert sc.placed == 1 and not sc.passed


def test_tool_success_alone_is_not_enough():
    sc = check("画 4 张猫", gen_blocks(4), canvas_ids=set())
    assert sc.generated == 4 and sc.placed == 0 and not sc.passed


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_all_failed_reports_reason_no_done(lang):
    blocks = gen_blocks(4, fail=True) + [{"type": "text", "text": "已完成！" if lang == "zh" else "Done!"}]
    out, sc = apply_to_blocks("画 4 张猫", blocks, lang)
    assert sc["self_check"] == "fail" and sc["missing"] == 4
    assert not any(w in " ".join(b.get("text", "") for b in out if b["type"] == "text") for w in DONE_WORDS)


@pytest.mark.parametrize("lang,text,claim", [("zh", "画 4 张猫", "已完成 4 张"),
                                             ("en", "Make 4 cat images", "Done, 4 images are on the canvas.")])
def test_claim_without_any_tool_call_is_rewritten(lang, text, claim):
    out, sc = apply_to_blocks(text, [{"type": "text", "text": claim}], lang)
    assert sc["self_check"] == "fail" and sc["missing"] == 4
    assert out[0]["text"] != claim and not any(w in out[0]["text"] for w in DONE_WORDS)


def test_scrub_keeps_negations_and_words():
    assert "未完成" in scrub_done_claims("仍未完成")
    assert scrub_done_claims("not done yet") == "not done yet"
    assert "Done" not in scrub_done_claims("4 imagesDone")


def test_user_cancel_is_skip():
    blocks = [{"type": "tool_use", "name": "generate_image", "input": {"prompt": "x"}},
              {"type": "tool_result", "name": "generate_image", "text": json.dumps({"cancelled": True})}]
    d = check("画 4 张猫", blocks).to_dict()
    assert d["self_check"] == "skip" and d["reason"] == "user_cancelled"


EXTERNAL_PLANNING = (
    "为 SONA Mini 2 设计一张 1280×720 的中英双语桌面首屏。已确认参数为 360° 全向声场和 24 小时续航。"
    "原商品照片在后续组稿使用。请按外部技能先读取指令，再使用单题选择卡给我两个明显不同的方向。"
    "使用 ask_user 顶层 prompt 和 options 字段。此轮仅讨论方向，保留同一商品和文案，不得生成图片。"
)


@pytest.mark.parametrize("prompt", [
    EXTERNAL_PLANNING,
    "Make one poster for the launch. For now, only compare the two directions.",
    "这轮仅讨论方向，下轮才做画板，并导出 1280×720 PNG。",
])
def test_explicit_planning_has_no_delivery_requirement(prompt):
    blocks = [
        {"type": "tool_use", "name": "skill", "input": {"ref": "two-direction-creative-qa"}},
        {"type": "tool_use", "name": "ask_user", "input": {"prompt": "请选择一个设计方向"}},
        {"type": "tool_result", "name": "ask_user", "status": "success",
         "text": json.dumps({"status": "answered", "selected": ["B"]})},
        {"type": "text", "text": "已记录方向 B。"},
    ]
    out, summary = apply_to_blocks(prompt, blocks, "zh")
    assert out == blocks
    assert summary == {"self_check": "skip", "reason": "planning_only"}


@pytest.mark.parametrize("prompt", [
    "请做一张海报。等我确认后再制作。",
    "Create one poster. Please wait for my confirmation before exporting.",
])
@pytest.mark.parametrize("answer", [None, "expired", "skipped", "answered"])
def test_wait_for_confirmation_waives_delivery_only_until_answered(prompt, answer):
    blocks = [{"type": "tool_use", "id": "choice", "name": "ask_user"}]
    if answer:
        outcome = {"status": "answered" if answer == "skipped" else answer}
        if answer == "answered":
            outcome["selected"] = ["B"]
        elif answer == "skipped":
            outcome["skipped"] = True
        blocks.append({"type": "tool_result", "id": "choice", "name": "ask_user", "status": "success",
                       "text": json.dumps(outcome)})
    summary = check(prompt, blocks).to_dict()
    if answer == "answered":
        assert summary["self_check"] == "fail" and summary["missing"] == 1
    else:
        assert summary == {"self_check": "skip", "reason": "awaiting_input"}


def test_a_late_earlier_answer_does_not_resolve_the_current_question():
    blocks = [
        {"type": "tool_use", "id": "first", "name": "ask_user"},
        {"type": "tool_use", "id": "latest", "name": "ask_user"},
        {"type": "tool_result", "id": "first", "name": "ask_user", "status": "success",
         "text": json.dumps({"status": "answered", "selected": ["B"]})},
    ]
    summary = check("请做一张海报。等我确认后再制作。", blocks).to_dict()
    assert summary == {"self_check": "skip", "reason": "awaiting_input"}


def test_ask_answer_does_not_waive_delivery_when_the_turn_requests_it():
    blocks = [
        {"type": "tool_result", "name": "ask_user", "status": "success",
         "text": json.dumps({"status": "answered", "selected": ["B"]})},
        {"type": "text", "text": "已记录方向 B。"},
    ]
    for prompt in ("请先讨论两个方向，选定后做一张海报。", "Compare two directions and make one poster now."):
        assert check(prompt, blocks).to_dict()["self_check"] == "fail"


def test_planning_cannot_override_an_existing_quote_or_generation():
    prompt = "请做一张海报。本轮只规划。"
    assert check(prompt, [{"type": "tool_use", "name": "quote_plan"}]).to_dict()["self_check"] == "fail"
    assert check(prompt, gen_blocks(1), canvas_ids=ids(1)).to_dict()["self_check"] == "pass"
