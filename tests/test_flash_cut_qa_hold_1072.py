"""#1072 QA HOLD regressions for flash-cut-video (paid run cb8bda28 frozen; no paid calls here).

1. P0: follow-up turn without a re-attached skill chip still forces always_confirm
   quote_plan confirmation (never auto start: true). Session lookup is context_from_chat.
2. P0: STEP 0 $0 waiting reply that asks for a 16:9 screenshot (0 quote_plan,
   0 generate_image) must not emit 「要 1 张图，已生成 0 张」 or scrub the reply.
3. P1: wait_generation results expose (job_id, shape_id, prompt, label) bound to
   the generating style, not completion / positional order; skill instructions
   require the same binding on the 4-choose-1 ask_user card.
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from types import SimpleNamespace

from ComfyArt.api import chat_store
from ComfyArt.bot.generation_bind import annotate_wait_generation_results, job_descriptors_from_blocks
from ComfyArt.bot.local_llm import _resolve_active_skill
from ComfyArt.bot.plan_quote import build_quote
from ComfyArt.bot.self_check import apply_to_blocks, check
from ComfyArt.bot.agent_loop import current_skill_from_chat, current_skill_from_messages
from ComfyArt.bot.skill_output import OUTPUTS

ROOT = Path(__file__).resolve().parents[1]
SID = "flash-cut-video"
STEP0_GOAL = "我想把一张横屏实景截图做成闪剪视频，请介绍一下流程并告诉我需要提供什么。"
STEP0_REPLY = (
    "这个技能是「截图闪剪视频」，分两个阶段，现在画布是空的，所以先说明流程和需要你提供的东西。\n"
    "**需要你提供**\n"
    "- 一张 16:9 横屏截图（直接拖进对话或放到画布上都可以）；\n"
    "把截图发我，我就先出阶段一的报价卡，你点开始后再生成。"
)
STEP0_FOLLOW = (
    "画布上确实还没有任何图片，但这一步我不能直接生成：这个技能的第 0 步是硬性门槛，"
    "必须有一张横屏 16:9 的实景截图作为参考帧。请把那张 16:9 横屏截图直接拖进对话发我。"
)

# Frozen QA Stage 1 generate_image order (quote_plan A neon, B film, C ink, D collage).
NEON_PROMPT = (
    "Cinematic 16:9 still, same composition as the reference: a lone skateboarder. "
    "Restyle into a bold high-contrast cyberpunk neon language: saturated cyan and magenta."
)
FILM_PROMPT = (
    "Cinematic 16:9 still, same composition as the reference: a lone skateboarder. "
    "Restyle into gritty black-and-white 35mm analog film: heavy silver-halide grain."
)
INK_PROMPT = (
    "Cinematic 16:9 still, same composition as the reference: a lone skateboarder. "
    "Restyle into a hand-drawn 2D animation cel look: confident ink outlines."
)
COLLAGE_PROMPT = (
    "Cinematic 16:9 still, same composition as the reference: a lone skateboarder. "
    "Restyle into a torn-paper collage and screen-print poster language."
)
JOBS = [
    {"job": "shape:5msLu-rDJuzcWRG111A3n", "placed": "shape:K9zavlHnBe6i_RSg8N7rE",
     "url": "/api/view?filename=ws_2fe47e3b211f_0.png&subfolder=wavespeed&type=output",
     "prompt": NEON_PROMPT, "label": "风格 A：高对比霓虹赛博（青蓝/品红霓虹强化，湿地面反光拉满）"},
    {"job": "shape:X8DolV3SZnjFdxEyUvw9V", "placed": "shape:OThaq0BUxi_np3xmB_vvg",
     "url": "/api/view?filename=ws_b6dddbd345b8_0.png&subfolder=wavespeed&type=output",
     "prompt": FILM_PROMPT, "label": "风格 B：粗颗粒黑白胶片（银盐颗粒、硬光、纪实感）"},
    {"job": "shape:4GKfz6FBoh5z4QVaBDLtd", "placed": "shape:gLpyzg3dfIq5ew9_l9_6-",
     "url": "/api/view?filename=ws_b778fe87fb57_0.png&subfolder=wavespeed&type=output",
     "prompt": INK_PROMPT, "label": "风格 C：手绘描线动画（墨线+平涂色块，动画分镜感）"},
    {"job": "shape:Ibi1zC39ZQRCE_IAVxxwb", "placed": "shape:7IOZEIZ6cb1hg6hHvnlyb",
     "url": "/api/view?filename=ws_b6d07b95f4b9_0.png&subfolder=wavespeed&type=output",
     "prompt": COLLAGE_PROMPT, "label": "风格 D：拼贴印刷感（撕纸拼贴+丝网印网点+错版套色）"},
]


def _skill_entry() -> str:
    text = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
    m = re.search(r"\{\s*id:\s*'flash-cut-video'.*?inputs:[^\n]+\},", text, re.S)
    assert m, "flash-cut-video entry not found in src/skills.ts"
    return m.group(0)


def _instructions() -> str:
    m = re.search(r"instructions:\s*'((?:\\'|[^'])*)'", _skill_entry())
    assert m, "instructions not found"
    return m.group(1).replace("\\'", "'").replace("\\n", "\n")


def _quote_steps():
    return [
        {"text": job["label"], "tool": "generate_image",
         "arguments": {"prompt": job["prompt"], "ratio": "16:9", "count": 1,
                       "refs": ["shape:bNT521UphF-YliHakvCAK"], "ref_modes": ["content"]}}
        for job in JOBS
    ]


async def _pricer(model, inputs):
    return 0.1035


async def _models_for(feature):
    return [("openai/gpt-image-2.6-flare/edit", 0.1035)]


def test_always_confirm_is_on_for_flash_cut():
    assert OUTPUTS[SID]["always_confirm"] is True
    assert OUTPUTS[SID]["confirm_ttl_s"] == 600


def test_followup_without_chip_history_does_not_name_the_skill():
    # Replayed history is display text, same as api/bot_turns._replay_history.
    messages = [
        {"role": "user", "content": STEP0_GOAL},
        {"role": "assistant", "content": STEP0_REPLY},
        {"role": "user", "content": "这是我的 16:9 横屏原图，请按流程先生成 4 种风格静帧候选让我挑选。"},
    ]
    assert current_skill_from_messages(messages) == ""


def test_session_chip_lookup_survives_followup_without_reattached_chip():
    chat = chat_store.create_chat(user="default", project="p1072-flash", provider="local-llm")
    chat_store.create_message(
        chat_id=chat["id"], role="user",
        blocks=[
            {"type": "skill", "name": "截图闪剪视频"},
            {"type": "text", "text": STEP0_GOAL},
        ],
    )
    chat_store.create_message(
        chat_id=chat["id"], role="assistant",
        blocks=[{"type": "text", "text": STEP0_REPLY}],
    )
    chat_store.create_message(
        chat_id=chat["id"], role="user",
        blocks=[
            {"type": "image", "url": "/api/view?filename=input.png", "shape": "shape:bNT521UphF-YliHakvCAK"},
            {"type": "text", "text": "这是我的 16:9 横屏原图，请按流程先生成 4 种风格静帧候选让我挑选。"},
        ],
    )
    assert current_skill_from_chat(chat["id"]) == SID
    # Run has no current_skill; replayed messages have no "Use the ComfyArt skill" line.
    messages = [
        {"role": "user", "content": STEP0_GOAL},
        {"role": "assistant", "content": STEP0_REPLY},
        {"role": "user", "content": "这是我的 16:9 横屏原图，请按流程先生成 4 种风格静帧候选让我挑选。"},
    ]
    run = SimpleNamespace(current_skill=None)
    assert _resolve_active_skill(run, messages, chat["id"]) == SID
    assert _resolve_active_skill(run, messages, "") == ""


def test_quote_plan_without_active_skill_would_autostart_under_threshold():
    """Documents the QA failure: 4 × $0.1035 < default threshold, no always_confirm → start:true."""
    quote = asyncio.run(build_quote(
        _quote_steps(), "zh", threshold=2.0, pricer=_pricer, models_for=_models_for,
    ))
    assert quote is not None
    assert quote.ask is False
    assert json.loads(quote.started_result()) == {"ok": True, "start": True}


def test_quote_plan_forces_confirm_when_session_skill_is_flash_cut():
    quote = asyncio.run(build_quote(
        _quote_steps(), "zh", threshold=2.0, pricer=_pricer, models_for=_models_for,
        active_skill=SID,
    ))
    assert quote is not None
    assert quote.ask is True
    assert quote.confirm_ttl_s == 600
    # started_result is only used after the user confirms; ask=True means the card is shown.


def test_non_always_confirm_skill_still_autostarts_under_threshold():
    # packaging-design-director is agent_plan but this test uses a skill without always_confirm
    # if one exists; fall back to no skill (already covered) and a named skill with the flag off.
    from ComfyArt.bot.skill_output import output_of
    plain = next(sid for sid, row in OUTPUTS.items() if not row.get("always_confirm") and sid != SID)
    assert not output_of(plain).get("always_confirm")
    quote = asyncio.run(build_quote(
        _quote_steps(), "zh", threshold=2.0, pricer=_pricer, models_for=_models_for,
        active_skill=plain,
    ))
    assert quote is not None and quote.ask is False


def _step0_blocks():
    return [
        {"type": "text", "text": "我先读一下这个技能的说明。"},
        {"type": "tool_use", "name": "skill", "input": {"action": "read", "name": "截图闪剪视频"}, "id": "s1"},
        {"type": "tool_result", "name": "skill", "id": "s1", "status": "success",
         "text": json.dumps({"id": SID, "name": "截图闪剪视频", "instructions": "STEP 0 ..."})},
        {"type": "tool_use", "name": "get_canvas", "input": {}, "id": "c1"},
        {"type": "tool_result", "name": "get_canvas", "id": "c1", "status": "success",
         "text": json.dumps({"shapes": [], "selection": []})},
        {"type": "text", "text": STEP0_REPLY},
        {"type": "tool_use", "name": "get_canvas", "input": {}, "id": "c2"},
        {"type": "tool_result", "name": "get_canvas", "id": "c2", "status": "success",
         "text": json.dumps({"shapes": [], "selection": []})},
        {"type": "text", "text": STEP0_FOLLOW},
    ]


def test_step0_waiting_reply_skips_missing_image_self_check():
    goal = check(STEP0_GOAL, [])
    assert goal.goal is not None and (goal.goal.kind, goal.goal.count) == ("image", 1)
    blocks = _step0_blocks()
    sc = check(STEP0_GOAL, blocks)
    assert sc.awaiting_input is True
    assert sc.applies is False
    assert sc.to_dict() == {"self_check": "skip", "reason": "awaiting_input"}
    out, info = apply_to_blocks(STEP0_GOAL, blocks, "zh")
    assert info == {"self_check": "skip", "reason": "awaiting_input"}
    assert all(b.get("type") != "notice" for b in out)
    joined = "\n".join(str(b.get("text") or "") for b in out if b.get("type") == "text")
    assert "要 1 张图" not in joined and "已生成 0 张" not in joined
    assert "把那张 16:9 横屏截图直接拖进对话发我" in joined  # reply was not scrubbed


def test_real_missing_image_still_fails_when_model_does_not_ask_for_input():
    blocks = [{"type": "text", "text": "好的，我马上生成这张猫的图片。"}]
    sc = check("请生成 1 张猫的图片", blocks)
    assert sc.awaiting_input is False
    assert sc.applies and not sc.passed
    out, info = apply_to_blocks("请生成 1 张猫的图片", blocks, "zh")
    assert info["self_check"] == "fail"
    assert info["expected"] == 1 and info["generated"] == 0
    assert any(b.get("type") == "notice" and "要 1 张图，已生成 0 张" in str(b.get("text") or "") for b in out)


def test_needs_input_tool_and_pending_inflight_are_unchanged():
    # needs_input still skips (pre-existing portrait-style wait).
    blocks = [{"type": "tool_result", "name": "portrait_studio", "status": "success",
               "text": json.dumps({"status": "needs_input", "submitted": False})}]
    sc = check("生成 1 张人像", blocks)
    assert sc.awaiting_input is True and sc.to_dict()["reason"] == "awaiting_input"

    # #1067 in-flight pending: three submitted generate_image, no wait yet, not a skip.
    ids = ["shape:a", "shape:b", "shape:c"]
    pending = []
    for i, sid in enumerate(ids):
        pending += [
            {"type": "tool_use", "name": "generate_image", "input": {"prompt": f"board {i}"}, "id": f"g{i}"},
            {"type": "tool_result", "name": "generate_image", "id": f"g{i}", "status": "success",
             "text": json.dumps({"ids": [sid]})},
        ]
    sc = check("请生成 3 张方向板", pending)
    assert sc.awaiting_input is False
    assert sc.in_flight and sc.pending == 3 and sc.missing == 0
    assert sc.to_dict()["self_check"] == "pending"


def _stage1_blocks():
    blocks = [
        {"type": "tool_use", "name": "quote_plan", "id": "q1",
         "input": {"steps": _quote_steps()}},
        {"type": "tool_result", "name": "quote_plan", "id": "q1", "status": "success",
         "text": json.dumps({"ok": True, "start": True})},
    ]
    for i, job in enumerate(JOBS):
        blocks += [
            {"type": "tool_use", "name": "generate_image", "id": f"g{i}",
             "input": {"prompt": job["prompt"], "ratio": "16:9", "count": 1,
                       "refs": ["shape:bNT521UphF-YliHakvCAK"]}},
            {"type": "tool_result", "name": "generate_image", "id": f"g{i}", "status": "success",
             "text": json.dumps({"ids": [job["job"]]})},
        ]
    return blocks


def test_unmatched_generation_result_does_not_consume_another_call():
    named, result = _stage1_blocks()[2:4]
    legacy = {"type": "tool_use", "name": "generate_image", "input": {"prompt": "legacy"}}
    rows = job_descriptors_from_blocks([
        named, legacy,
        {**result, "id": "unknown", "text": '{"ids":["other"]}'},
        {"type": "tool_result", "name": "generate_image", "text": '{"ids":["old"]}'},
        result,
    ])
    assert rows["other"]["prompt"] == ""
    assert rows["old"]["prompt"] == "legacy"
    assert rows[JOBS[0]["job"]]["prompt"] == JOBS[0]["prompt"]


def test_wait_generation_results_carry_job_shape_prompt_label_by_id_not_order():
    blocks = _stage1_blocks()
    # Calls start in quote order. Their tool results and the later wait rows
    # can each arrive in a different order.
    blocks = blocks[:2] + blocks[2::2] + blocks[3::2][::-1]
    descriptors = job_descriptors_from_blocks(blocks)
    assert set(descriptors) == {job["job"] for job in JOBS}
    for job in JOBS:
        meta = descriptors[job["job"]]
        assert meta["prompt"] == job["prompt"]
        assert meta["label"] == job["label"]

    # Return results in the QA completion order (film finished first, then neon, …)
    # which is NOT quote / label order — binding must still follow job id.
    finish_order = [1, 0, 2, 3]
    payload = {
        "status": "done",
        "results": [
            {"id": JOBS[i]["job"], "status": "done", "placed": True,
             "generation_succeeded": True, "delivered": 1,
             "urls": [JOBS[i]["url"]], "shapes": [JOBS[i]["placed"]]}
            for i in finish_order
        ],
    }
    annotated = annotate_wait_generation_results(payload, blocks)
    by_job = {item["job_id"]: item for item in annotated["results"]}
    for job in JOBS:
        item = by_job[job["job"]]
        assert item["id"] == item["job_id"] == job["job"]
        assert item["shape_id"] == job["placed"]
        assert item["prompt"] == job["prompt"]
        assert item["label"] == job["label"]
        assert item["urls"] == [job["url"]]
    # The first result in completion order is the B&W film job, labelled 风格 B, not A.
    assert annotated["results"][0]["label"].startswith("风格 B")
    assert "black-and-white" in annotated["results"][0]["prompt"]
    assert annotated["results"][1]["label"].startswith("风格 A")
    assert "cyberpunk neon" in annotated["results"][1]["prompt"]


def _wait_for_quoted_images(steps, inputs):
    blocks = [
        {"type": "tool_use", "name": "quote_plan", "id": "q1", "input": {"steps": steps}},
        {"type": "tool_result", "name": "quote_plan", "id": "q1", "status": "success",
         "text": '{"ok":true,"start":true}'},
    ]
    blocks += [
        {"type": "tool_use", "name": "generate_image", "id": f"g{i}", "input": inputs[i]}
        for i in reversed(range(len(inputs)))
    ]
    blocks += [
        {"type": "tool_result", "name": "generate_image", "id": f"g{i}", "status": "success",
         "text": json.dumps({"ids": [f"shape:job-{i}"]})}
        for i in range(len(inputs))
    ]
    payload = {"status": "done", "results": [
        {"id": f"shape:job-{i}", "status": "done", "shapes": [f"shape:placed-{i}"]}
        for i in reversed(range(len(inputs)))
    ]}
    return annotate_wait_generation_results(payload, blocks)["results"]


def test_same_prompt_wait_results_keep_labels_for_their_quoted_references():
    prompt = "Restyle the still using the reference."
    steps = _quote_steps()[:3]
    for i, step in enumerate(steps):
        step["arguments"].update(prompt=prompt, refs=[f"shape:ref-{i}"])
    results = _wait_for_quoted_images(steps, [step["arguments"] for step in steps])
    assert [(row["job_id"], row["shape_id"], row["prompt"], row["label"]) for row in results] == [
        (f"shape:job-{i}", f"shape:placed-{i}", prompt, steps[i]["text"])
        for i in (2, 1, 0)
    ]


def test_same_prompt_wait_results_omit_conflicting_labels_for_identical_inputs():
    steps = _quote_steps()[:2]
    steps[1]["arguments"] = dict(steps[0]["arguments"])
    results = _wait_for_quoted_images(steps, [step["arguments"] for step in steps])
    assert [row["prompt"] for row in results] == [NEON_PROMPT, NEON_PROMPT]
    assert all("label" not in row for row in results)


def test_legacy_quote_step_without_tool_keeps_exact_prompt_label():
    step = _quote_steps()[0]
    legacy_step = {"text": step["text"], "arguments": {"prompt": NEON_PROMPT}}
    result, = _wait_for_quoted_images([legacy_step], [step["arguments"]])
    assert result["prompt"] == NEON_PROMPT
    assert result["label"] == step["text"]


def test_job_labels_cannot_come_from_a_later_or_declined_plan():
    plan, approval, call, result = _stage1_blocks()[:4]
    declined = {**approval, "text": '{"ok":true,"start":false}'}
    for blocks in ([call, plan, approval, result], [plan, declined, call, result]):
        assert job_descriptors_from_blocks(blocks)[JOBS[0]["job"]]["label"] == ""


def test_wait_infers_a_shape_only_for_one_distinct_placement():
    job = JOBS[0]
    original, copy = job["placed"], "shape:copy"
    for shapes, expected in [
        ([original, copy], None),
        ([copy, original], None),
        ([original, {"id": original}], original),
    ]:
        row = {"id": job["job"], "urls": [job["url"]], "shapes": shapes.copy()}
        annotate_wait_generation_results({"results": [row]}, _stage1_blocks())
        assert row.get("shape_id") == expected
        assert row["shapes"] == shapes and row["urls"] == [job["url"]]
        assert (row["job_id"], row["label"]) == (job["job"], job["label"])


def test_instructions_require_shape_id_style_binding_on_the_pick_card():
    instr = _instructions().lower()
    assert "shape_id" in instr
    assert "job_id" in instr
    assert "wait_generation" in instr
    assert "never map thumbnails by concurrent completion order or positional index" in instr
    assert "verify each style label matches its job_id/shape_id" in instr
    assert "bind each option's image / shape_id strictly" in instr
