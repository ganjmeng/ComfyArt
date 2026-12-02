"""#1064 / #911: #9 cover-design-director — cross-platform cover/thumbnail alignment,
plaza direct composer, and two-turn 0-cost spec + composition direction agent_plan."""
from __future__ import annotations

import json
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
SID = "cover-design-director"


def test_cover_locales_and_plaza_composer_default():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.youtubeThumbnail"] == "封面设计"
    assert en["skills.youtubeThumbnail"] == "Cover Design Director"
    assert en["skills.desc.cover-design-director"] == "Create covers and thumbnails"
    assert "YouTube" not in zh["skills.desc.cover-design-director"]

    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    start = ts.index("id: 'cover-design-director'")
    end = ts.index("id: 'banner-design-director'", start)
    block = ts[start:end]
    assert "plazaComposerDefault: true" in block
    assert "uploaded file" not in block.lower()
    assert "three-word" not in block.lower()
    assert "oversized expressive face" not in block.lower()


def test_cover_agent_plan_contract_and_ratios():
    row = OUTPUTS[SID]
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS
    assert "16:9" in USER_RATIOS[SID] and "3:4" in USER_RATIOS[SID] and "9:16" in USER_RATIOS[SID]
    assert "YouTube 缩略图" in row["names"] and "封面设计" in row["names"]

    out = agent_visible_output(row)
    assert out is not None and out.get("agent_plan") is True
    assert "ratio" not in out


def test_cover_run_hint_is_agent_plan_without_user_text_pollution():
    user_text = "为我的一期原创视频设计高点击率封面图，预算3000元改造18㎡出租屋，无现成人像"
    hint = run_hint(SID, user_text=user_text)
    assert "ratio=" not in hint
    assert "no template selected" in hint

    hint_169 = run_hint(SID, user_text="我要 B站 16:9 横版封面")
    assert "ratio=16:9" in hint_169


def test_cover_apply_generate_multi_platform_ratios():
    g169 = apply_generate({"skill": SID, "prompt": "split before-after room cover", "ratio": "16:9"}, SID)
    assert (g169["width"], g169["height"], g169["ratio"]) == (2048, 1152, "16:9")

    g34 = apply_generate({"skill": SID, "prompt": "vertical social cover", "ratio": "3:4"}, SID)
    assert (g34["width"], g34["height"], g34["ratio"]) == (1536, 2048, "3:4")

    g916 = apply_generate({"skill": SID, "prompt": "short video vertical cover", "ratio": "9:16"}, SID)
    assert (g916["width"], g916["height"], g916["ratio"]) == (1152, 2048, "9:16")


def test_cover_has_no_per_skill_model_pin():
    auto = json.loads((ROOT / "api/auto_models.json").read_text(encoding="utf-8"))
    assert SID not in (auto.get("skills") or {})


def test_cover_for_video_self_check_resolves_to_image():
    from ComfyArt.bot.self_check import parse_goal
    g_zh = parse_goal("为一期原创视频《3000元爆改18㎡老破小》做封面图，主标题3000元爆改18㎡")
    assert g_zh is not None and (g_zh.kind, g_zh.count) == ("image", 1)
    g_zh_num = parse_goal("为一段视频做封面图")
    assert g_zh_num is not None and (g_zh_num.kind, g_zh_num.count) == ("image", 1)
    g_en = parse_goal("Design a YouTube thumbnail for one video about tiny room makeover")
    assert g_en is not None and (g_en.kind, g_en.count) == ("image", 1)
    # Real video creation prompts still resolve to video
    g_vid = parse_goal("让选中的图动起来做成视频")
    assert g_vid is not None and (g_vid.kind, g_vid.count) == ("video", 1)


def test_always_confirm_skill_forces_quote_card_for_generate_video():
    import asyncio
    from ComfyArt.bot.plan_quote import build_quote

    async def pricer(model, inputs):
        return 0.10

    async def models_for(feature):
        return [("bytedance/seedance-2.0/image-to-video", 0.10)]

    # Active always_confirm skill covers generate_video even when step args omit skill
    q_active = asyncio.run(build_quote(
        [{"text": "生成视频", "tool": "generate_video", "model": "bytedance/seedance-2.0/image-to-video",
          "arguments": {"prompt": "v", "duration": 5}}],
        "zh", threshold=2.0, pricer=pricer, models_for=models_for, active_skill="cover-design-director",
    ))
    assert q_active is not None and q_active.ask is True

    # Step-level skill on generate_video also forces confirm card
    q_step = asyncio.run(build_quote(
        [{"text": "生成视频", "tool": "generate_video", "model": "bytedance/seedance-2.0/image-to-video",
          "arguments": {"prompt": "v", "duration": 5, "skill": "cover-design-director"}}],
        "zh", threshold=2.0, pricer=pricer, models_for=models_for,
    ))
    assert q_step is not None and q_step.ask is True


def test_ask_user_auto_enables_allow_other_when_option_invites_input():
    from ComfyArt.api.bot_asks import validate_spec
    spec = validate_spec({
        "questions": [{
            "id": "copy",
            "prompt": "封面上要出现的文字（越短越好），可多选或自己写",
            "options": [
                {"id": "A", "label": "3000元爆改18㎡"},
                {"id": "D", "label": "我自己写文案", "description": "在下方输入框填写"},
            ],
            "allow_other": False,
        }]
    })
    assert spec["questions"][0]["allow_other"] is True


def test_quote_path_resolves_skill_from_messages_when_run_skill_is_empty():
    """#1065: _dispatch_tools must resolve the skill from messages when run.current_skill is
    None, so current_skill_from_messages actually runs (no NameError) and always_confirm
    still forces a generate_video / generate_image quote card.
    """
    import asyncio

    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    messages = [{
        "role": "user",
        "content": "Use the ComfyArt skill 'cover-design-director' for this task\nDesign a cover",
    }]
    turn = TurnRequest(chat_id="c-cover-quote-1065", user_text="Design a cover",
                       lang="zh", mcp_endpoint="http://x/mcp", model="m")
    provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
    run = provider._paid_run_context(turn, window=270_000, lang="zh", policy=provider._run_policy())
    run.current_skill = None
    seen = {}

    async def pricer(model, inputs):
        return 0.10

    async def models_for(feature):
        return [("bytedance/seedance-2.0/image-to-video", 0.10)]

    async def confirm(spec, turn, handle, **_kw):
        seen["spec"] = spec
        return "cancel"

    async def emit(ev):
        return None

    provider._price_one = pricer
    provider._models_for = models_for
    provider._confirm_plan = confirm

    async def run_tool(name):
        loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run}
        tool_calls = [{
            "id": "t1",
            "function": {"name": name, "arguments": '{"prompt": "cover", "duration": 5}'},
        }]
        seen.clear()
        result = await provider._dispatch_tools(
            tool_calls, session=None, turn=turn, emit=emit, handle=TurnHandle(),
            messages=messages, done=[], lang="zh", skill_cache={}, loop=loop,
            gate=_PlanGate(turn.chat_id), usage=None, llm_model="m")
        err = getattr(result, "error", "") or ""
        assert "NameError" not in err, err
        spec = seen.get("spec") or {}
        assert spec.get("kind") == "plan_quote", (spec, err)
        return spec

    asyncio.run(run_tool("generate_video"))
    asyncio.run(run_tool("generate_image"))
