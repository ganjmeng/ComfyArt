"""#1113 / #911 #35 pose-fission: plaza direct composer, agent_plan 3:4 output contract,
zero hardcoding / internal hashes / forbidden model names, upload-first + single
zero-preselection ask_user, same-model-photo refs identity lock, and a plain-text close.

No WaveSpeed call. $0 static. #805 cover/examples pins and api/auto_models.json
are unchanged.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "pose-fission"
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")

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

HARDCODED_CARD = (
    "是否生成这 4 张？",
    "是否生成这 4 张",
    "A 开始生成",
    "B 换一组",
    "C 其他",
    "Plan first, then confirm",
    "画面下边缘切在腰线/肚脐处",
    "正侧面 90°，看不到对侧眼睛",
    "头转向肩后 90°，下巴越过肩线",
    "保留金标的硬光方向和斑驳投影，落在脸部和衣服上",
    "head and body at 0°",
    "head turned 45° from camera",
    "strict 90° side profile",
    "body and head at 180°",
    "bottom edge of the frame cuts exactly at the navel",
    "full-length framing:",
    "Keep the reference's hard directional light",
    "35mm f/2.8",
    "50mm f/2",
    "85mm f/1.8",
    "gold ex-01",
    "f699d4a6",
    "c16b4c56",
)

POSE_EXAMPLES = "examples: ex643('pose-fission', [1, 2, 3, 4], 'f699d4a67dc167f0cc11b736ac9fdbf34bb1ee32')"


def _instructions() -> str:
    m = re.search(
        r"\{ id: 'pose-fission', name: t\('skills.poseFission'\), instructions: '((?:\\.|[^'\\])*)'",
        SKILLS,
    )
    assert m, "pose-fission instructions string did not parse"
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
    start = SKILLS.index("id: 'pose-fission'")
    end = SKILLS.index("id: 'live-promo-decor'", start)
    return SKILLS[start:end]


def test_plaza_composer_default_and_805_assets_kept():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.poseFission"] == "电商同场景角色姿势裂变"
    assert en["skills.poseFission"] == "Same-Scene Pose Fission"

    block = _entry()
    assert "plazaComposerDefault: true" in block
    assert POSE_EXAMPLES in block
    assert "featured: []" in block
    assert "cover: cover643('pose-fission')" in block
    assert "inputs: NEARMISS_INPUTS" in block
    assert "P('stand'" in block and "P('sit'" in block and "P('gesture'" in block


def test_output_contract_and_user_ratios():
    row = OUTPUTS[SID]
    assert row["width"] == 1536 and row["height"] == 2048
    assert row["ratio"] == "3:4" and row["images"] == 1
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS
    assert "pose-fission" in row["names"]
    assert "电商同场景角色姿势裂变" in row["names"]
    assert "Same-Scene Pose Fission" in row["names"]
    assert "3:4" in USER_RATIOS[SID] and USER_RATIOS[SID]["3:4"] == (1536, 2048)
    assert "1:1" in USER_RATIOS[SID] and "16:9" in USER_RATIOS[SID] and "9:16" in USER_RATIOS[SID]

    vis = agent_visible_output(row)
    assert vis is not None and vis.get("agent_plan") is True
    assert "ratio" not in vis
    assert "width" not in vis and "height" not in vis


def test_frontend_skill_output_syncs_with_backend():
    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", SKILLS).group(0)
    assert "'pose-fission'" in block
    start = block.index("'pose-fission':")
    rest = block[start + len("'pose-fission':"):]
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
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in obj


def test_auto_models_json_is_unchanged_for_this_card():
    auto = json.loads((ROOT / "api/auto_models.json").read_text(encoding="utf-8"))
    pin = auto["skills"][SID]
    assert pin["model"] == "google/nano-banana-pro/edit"
    assert pin["feature"] == "image_edit"
    assert pin["resolution"] == "2k"
    assert pin["ratio"] == "3:4"
    assert pin["fallback"] == "google/nano-banana-2.1/edit"
    assert "text-to-image" not in pin["model"]


def test_instructions_have_no_forbidden_model_names_or_hardcoded_card():
    instr = _instructions()
    entry = _entry()
    for needle in FORBIDDEN_MODELS:
        assert needle not in instr, needle
        assert needle not in entry, needle
    for needle in HARDCODED_CARD:
        assert needle not in instr, needle
    assert "1536" not in instr and "2048" not in instr and "1024" not in instr
    assert "width" not in instr.lower() or "do not hardcode width" in instr.lower()
    assert len(instr.encode("utf-8")) < 3000  # was ~4.7KB of literal template
    # the repo-wide cover guard forbids these words in skills.ts
    assert "hash" not in instr.lower().replace("commit ids", "") and "pool" not in instr.lower()


def test_upload_first_then_plan_and_one_zero_preselection_card_then_plain_text_close():
    instr = _instructions()
    assert "0-cost upload prompt" in instr
    assert "upload a model photo first" in instr
    assert "do not call generate_image or quote_plan" in instr
    assert "Do not send an ask_user card until a model photo is on the canvas" in instr
    assert "default 4 shots" in instr and "count the user named" in instr
    assert "No two shots repeat" in instr and "at most one is near-frontal" in instr
    assert "exactly one zero-preselection ask_user card (allow_other: true)" in instr
    assert "Do not set defaults or recommended" in instr
    assert "quote_plan" in instr
    assert "default 3:4" in instr and "ratio table" in instr
    assert "do not hardcode width, height, or pixels" in instr
    assert 'skill: "pose-fission"' in instr
    assert "plain text" in instr
    assert "Do not send another ask_user card" in instr
    # ask card is asked once, after the plan, never before a photo exists
    assert instr.index("0-cost upload prompt") < instr.index("zero-preselection") < instr.index("generate via quote_plan")


def test_generate_refs_lock_identity_and_vary_only_pose_angle_composition():
    instr = _instructions()
    assert "shape id" in instr
    assert 'ref_modes: ["content"]' in instr
    assert "same original model photo" in instr
    assert "the same person, outfit and accessories, scene architecture and light direction stay locked" in instr
    assert "only pose, camera angle and composition vary" in instr
    assert "change only pose, camera angle and composition" in instr
    assert "never a grid, collage or contact sheet" in instr
    assert "one generate_image call each" in instr
    assert "exactly the confirmed number of separate images" in instr
    assert "≤ confirmed + 2" in instr
    assert "authentic skin texture" in instr
    assert "Honor requested shot boundaries" in instr
    assert "avoid cutting through knees" in instr
    assert "Verify camera elevation and viewpoint" in instr
    assert "garment cut, seams, prints, color and fit" in instr
    assert "shadow direction and light quality" in instr


def test_agent_plan_bypasses_shot_plan_bind_generate_when_unconfirmed():
    """#1117: pose-fission is on the agent_plan path, so the #710 server card must
    not intercept. bind_generate must not refuse (and must not rewrite the prompt)
    when run.shot_confirmed is False.
    """
    from ComfyArt.bot import shot_plan
    assert OUTPUTS[SID]["agent_plan"] is True
    assert shot_plan.is_agent_plan_skill(SID)
    assert shot_plan.is_agent_plan_skill("电商同场景角色姿势裂变")
    assert shot_plan.is_agent_plan_skill("Same-Scene Pose Fission")
    assert not shot_plan.is_plan_skill(SID)
    assert not shot_plan.is_plan_skill("电商同场景角色姿势裂变")
    assert not shot_plan.is_plan_skill("Same-Scene Pose Fission")
    assert shot_plan.SKILL_ID == SID

    run = type("R", (), {})()
    run.plan_gate_active = True
    run.shot_confirmed = False
    run.current_skill = SID
    run.shots = []
    run.shot_cursor = 0
    args = {"prompt": "a new pose for this model", "skill": SID}
    bound, refuse = shot_plan.bind_generate(run, args, consume=True)
    assert refuse is None
    assert bound["prompt"] == "a new pose for this model"
    assert bound.get("skill") == SID
    assert run.shot_cursor == 0

    # Skill only on the run (args omit skill) still bypasses.
    bound2, refuse2 = shot_plan.bind_generate(run, {"prompt": "another pose"}, consume=True)
    assert refuse2 is None
    assert bound2["prompt"] == "another pose"
    assert run.shot_cursor == 0


def test_tool_skill_cannot_override_active_confirmation_gate():
    from types import SimpleNamespace
    from ComfyArt.bot import shot_plan

    run = SimpleNamespace(current_skill="legacy", plan_gate_active=True, shot_confirmed=False)
    args = {"skill": SID, "prompt": "try another angle"}
    assert shot_plan.bind_generate(run, args, consume=True) == (args, shot_plan.REFUSE)


def test_run_plan_card_skips_agent_plan_pose_fission():
    """#1117: run_plan_card must not open the #710 card or arm the generate gate."""
    import asyncio
    from types import SimpleNamespace
    from ComfyArt.bot import shot_plan

    async def _run():
        ctx = SimpleNamespace(
            current_skill=SID,
            plan_gate_active=False,
            shot_confirmed=False,
        )
        turn = SimpleNamespace(
            goal_text="帮我做 4 张同场景姿势裂变",
            user_text="帮我做 4 张同场景姿势裂变",
            run_mode="",
            chat_id="c-1117",
        )
        handle = SimpleNamespace(stop_requested=False)
        messages = []
        result = await shot_plan.run_plan_card(ctx, turn, handle, messages)
        assert result is None
        assert ctx.plan_gate_active is False
        assert ctx.shot_confirmed is False
        assert messages == []

    asyncio.run(_run())


def test_apply_generate_maps_ratio_table_and_skips_placeholder():
    bare = apply_generate({"prompt": "a new pose for this model"}, SID)
    assert bare["skill"] == SID
    assert "width" not in bare and "height" not in bare
    assert "size_lock" not in bare
    assert bare.get("count") == 1

    g34 = apply_generate({"skill": SID, "prompt": "seated pose, three-quarter view", "ratio": "3:4"}, SID)
    assert (g34["width"], g34["height"], g34["ratio"]) == (1536, 2048, "3:4")
    assert g34["size_lock"] is True

    g169 = apply_generate({"skill": SID, "prompt": "wide landscape shot", "ratio": "16:9"}, SID)
    assert (g169["width"], g169["height"], g169["ratio"]) == (2048, 1152, "16:9")

    g916 = apply_generate({"skill": SID, "prompt": "story crop pose", "ratio": "9:16"}, SID)
    assert (g916["width"], g916["height"], g916["ratio"]) == (1152, 2048, "9:16")

    locked = apply_generate(
        {
            "skill": SID,
            "prompt": "same person, same scene, new pose",
            "ratio": "3:4",
            "refs": ["shape:person"],
        },
        SID,
    )
    assert locked["refs"] == ["shape:person"]
    assert (locked["width"], locked["height"], locked["ratio"]) == (1536, 2048, "3:4")


def test_run_hint_is_agent_plan_without_placeholder_pixels():
    hint = run_hint(SID, user_text="用这张模特图，同一场景做一组不同姿势的电商图。")
    assert "ratio=" not in hint
    assert "width=1536" not in hint and "height=2048" not in hint
    assert "no template selected" in hint or "quote_plan" in hint

    hint_34 = run_hint(SID, user_text="用这张模特图，同一场景做一组不同姿势的电商图，3:4竖版。")
    assert "ratio=3:4" in hint_34
