"""#383 goal self-check before reporting done (unit level; the e2e cases live in agent_regression)."""
from __future__ import annotations

import json

import pytest

from ComfyArt.bot.self_check import apply_to_blocks, check, parse_goal, scrub_done_claims

DONE_WORDS = ("完成", "已完成", "Done")


def test_missing_inputs_do_not_request_images():
    brief = "设计一套移动端界面，目前无现成线框图或品牌规范。只做交互网页。"
    assert parse_goal(brief) is None
    assert parse_goal("Design a site without reference images") is None
    assert parse_goal(brief + "另做两张海报") == parse_goal("做两张海报")
    assert parse_goal("设计一张线框图").count == 1


def test_explicit_html_delivery_requires_a_live_page():
    brief = "设计图评审平台，仅交付可离线操作的 HTML，包含两个视图。"
    placed = [{"type": "tool_result", "name": "place_html", "text": '{"id":"shape:h"}'}]
    assert check(brief, placed, {"shape:h"}).passed
    assert check(brief, placed, set()).missing == 1
    assert check(brief, gen_blocks(1)).missing == 1
    assert check("Deliver only HTML", [dict(placed[0], status="error")]).missing == 1
    assert parse_goal(brief + "另做两张海报") == parse_goal("做两张海报")
    assert parse_goal("只生成 HTML 截图").kind == "image"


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
                                             ("生成两段视频", "video", 2), ("让选中的图动起来做成视频", "video", 1)])
def test_parse_goal(text, kind, count):
    g = parse_goal(text)
    assert (g.kind, g.count) == (kind, count)


@pytest.mark.parametrize("text,count", [
    ("Generate 1920 x 1080 px images", 1),
    ("Generate 1920 by 1080 pixel images", 1),
    ("Generate 2 1920×1080px images", 2),
    ("Generate two 1920 × 1080 images", 2),
    ("Make 16:9 images", 1),
    ("Make two 16 : 9 images", 2),
    ("生成 1920×1080 海报", 1),
    ("生成 2 张 1920×1080 像素海报", 2),
    ("生成 16：9 海报", 1),
    ("Generate option 1: 3 posters", 3),
])
def test_generation_dimensions_do_not_set_delivery_count(text, count):
    delivered = check(text, gen_blocks(count), canvas_ids=ids(count))
    assert delivered.goal.count == count and delivered.passed

    short = check(text, gen_blocks(count), canvas_ids=ids(count - 1))
    assert not short.passed and short.missing == 1


@pytest.mark.parametrize("text", ["什么是 LoRA？", "What is a seed?"])
def test_pure_qa_is_not_checked(text):
    sc = check(text, [{"type": "text", "text": "A seed is ..."}])
    assert not sc.applies and sc.to_dict()["self_check"] == "skip"


@pytest.mark.parametrize("lang,text", [("zh", "画 4 张猫"), ("en", "Make 4 cat images")])
def test_four_on_canvas_passes(lang, text):
    sc = check(text, gen_blocks(4), canvas_ids=ids(4))
    assert sc.passed and sc.to_dict()["self_check"] == "pass"


def test_one_job_with_four_outputs_counts_four():
    sc = check("画 4 张猫", gen_blocks(1, shapes_per_job=4))
    assert sc.generated == 4 and sc.placed == 4 and sc.passed


def test_rechecking_completed_holder_counts_once_when_a_placed_shape_was_deleted():
    blocks = gen_blocks(3)
    results = json.loads(blocks[-1]["text"])["results"]
    blocks.append({**blocks[-1], "text": json.dumps({"results": [results[2]]})})
    canvas_ids = {"shape:0-0", "shape:2-0"}
    sc = check("画 3 张猫", blocks, canvas_ids=canvas_ids)
    assert (sc.generated, sc.placed, sc.missing) == (3, 2, 1)
    assert set(sc.placed_ids) == canvas_ids


@pytest.mark.parametrize("replayed_submit", [False, True])
def test_rechecking_completed_holder_keeps_another_job_pending(replayed_submit):
    blocks = gen_blocks(3)
    results = json.loads(blocks[-1]["text"])["results"]
    repeat = {**blocks[-1], "text": json.dumps({"results": [results[2]]})}
    blocks.append({"type": "tool_result", "name": "generate_image", "text": json.dumps({"ids": ["j3"]})})
    if replayed_submit:
        blocks.append({"type": "tool_result", "name": "generate_image", "text": json.dumps({"ids": ["j2"]})})
    blocks.append(repeat)
    sc = check("画 4 张猫", blocks)
    assert sc.pending_ids == ["j3"]
    assert (sc.generated, sc.placed) == (3, 3)


def test_repeated_holder_keeps_the_largest_reported_output_count():
    blocks = gen_blocks(1)
    later = gen_blocks(1, shapes_per_job=4)[-1]
    sc = check("画 4 张猫", [*blocks, later, later])
    assert (sc.generated, sc.placed) == (4, 4)


def test_anonymous_wait_rows_keep_matching_submissions_in_order():
    blocks = gen_blocks(3)
    blocks[-1]["text"] = json.dumps({"results": [{"status": "done"}, {"status": "done"}]})
    sc = check("画 3 张猫", blocks)
    assert sc.generated == 2
    assert sc.pending_ids == ["j2"]


@pytest.mark.parametrize("holder", ["unrelated", "j0"])
def test_unknown_wait_holder_does_not_generate_or_settle_and_can_report_later(holder):
    blocks = gen_blocks(2)
    known_later = json.loads(blocks[-1]["text"])["results"][0]
    blocks[-1]["text"] = json.dumps({"results": [{"id": holder, "status": "unknown id"}]})
    sc = check("画 2 张猫", blocks)
    assert (sc.generated, sc.pending_ids) == (0, ["j0", "j1"])
    later = {**blocks[-1], "text": json.dumps({"results": [known_later]})}
    sc = check("画 2 张猫", [*blocks, later])
    assert (sc.generated, sc.pending_ids) == (1, ["j1"])


@pytest.mark.parametrize("failure", [{"status": "error", "error": "content filter"}, {"status": "failed"},
                                      {"status": "done", "generation_succeeded": False, "delivered": 0}])
def test_unmatched_named_failure_does_not_settle_another_holder(failure):
    blocks = gen_blocks(2)
    blocks[-1]["text"] = json.dumps({"results": [{"id": "unrelated", **failure}]})
    sc = check("画 2 张猫", blocks)
    assert (sc.generated, sc.pending_ids) == (0, ["j0", "j1"])


@pytest.mark.parametrize("row,remaining", [({"id": "j1"}, ["j0"]),
                                           ({"id": "provider-alias", "shapes": ["j1"]}, ["j0"]),
                                           ({}, ["j1"])])
def test_failed_wait_still_settles_exact_holder_or_anonymous_legacy_row(row, remaining):
    blocks = gen_blocks(2)
    blocks[-1]["text"] = json.dumps({"results": [{"status": "error", "error": "content filter", **row}]})
    sc = check("画 2 张猫", blocks)
    assert (sc.generated, sc.pending_ids) == (0, remaining)


def test_successful_legacy_alias_can_still_settle_oldest_holder():
    blocks = gen_blocks(2)
    blocks[-1]["text"] = json.dumps({"results": [{"id": "provider-alias", "status": "done",
                                                   "shapes": ["shape:output"]}]})
    sc = check("画 2 张猫", blocks)
    assert (sc.generated, sc.placed, sc.pending_ids) == (1, 1, ["j1"])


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


@pytest.mark.parametrize("brief", [
    "做一张竖版动态海报。已确认：3:4，6 秒静音循环。请按以上确认内容交付静帧和动态视频。",
    "生成一张海报，再生成一段视频，两者均需交付。",
    "Generate an image and a video.",
])
def test_still_and_video_delivery(brief):
    image = gen_blocks(1)
    video = [{"type": "tool_use", "name": "generate_video", "input": {}},
             {"type": "tool_result", "name": "generate_video", "text": '{"ids":["v"]}'}]
    done = {"type": "tool_result", "name": "wait_generation",
            "text": '{"results":[{"id":"v","status":"done","shapes":["shape:v"]}]}'}
    failed = dict(done, text='{"results":[{"id":"v","status":"error","error":"failed"}]}')
    for blocks in (image, image + video + [failed], image + video + [done]):
        sc = check(brief, blocks, ids(1))
        assert sc.goal.kind == "video" and sc.missing == 1 and not sc.passed
    timeout = {"type": "tool_result", "name": "wait_generation", "status": "error"}
    pending = check(brief, video + image + [timeout], ids(1))
    assert pending.in_flight and pending.pending_ids == ["v"]
    both = image + video + [done]
    other = dict(done, text='{"results":[{"id":"x","status":"done","shapes":["shape:x"]}]}')
    assert not check(brief, both + [other], ids(1) | {"shape:x"}).passed
    assert check(brief, both, {"shape:v"}).goal.kind == "image"
    sc = check(brief, both, ids(1) | {"shape:v"})
    assert sc.passed and sc.generated == 1 and sc.to_dict()["by_kind"]["video"]["placed_ids"] == ["shape:v"]


def test_single_output_video_and_cover():
    assert check("让选中的图动起来做成视频", []).goal.kind == "video"
    assert check("为一段视频做一张封面图", gen_blocks(1)).passed
    for brief in ("无需生成图片和视频，只交付 HTML", "Create an image and a video script"):
        assert not check(brief, []).by_kind
