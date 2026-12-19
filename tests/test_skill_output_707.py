"""#707: skill canvases declare real pixels, single-image skills take one generate_image,
and multi-shot calls differ by prompt so the #706 identical-call guard still stops true repeats.

No WaveSpeed call. Sizes are filled in the agent loop with a scripted model and a fake MCP.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from ComfyArt.api.bot_send import compose_provider_text
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.guide import AGENT_GUIDE
from ComfyArt.bot.skill_output import OUTPUTS, apply_generate, has_native_lock, run_hint, single_image_skip
from tests.test_agent_budget_391 import Rig, calls, reply, stop_of

ROOT = Path(__file__).resolve().parents[1]
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")


def _instr(sid: str) -> str:
    m = re.search(rf"\{{ id: '{sid}'.*?instructions: '(.*?)',\n", SKILLS, re.S)
    assert m, sid
    return m.group(1)


def test_declared_sizes():
    assert OUTPUTS["before-after"] == {"width": 1920, "height": 1080, "ratio": "16:9", "images": 1,
                                       "names": OUTPUTS["before-after"]["names"]}
    assert (OUTPUTS["before-after"]["width"], OUTPUTS["before-after"]["height"], OUTPUTS["before-after"]["ratio"]) == (1920, 1080, "16:9")
    assert (OUTPUTS["pose-fission"]["width"], OUTPUTS["pose-fission"]["height"], OUTPUTS["pose-fission"]["ratio"]) == (1536, 2048, "3:4")
    assert (OUTPUTS["game-art"]["width"], OUTPUTS["game-art"]["height"], OUTPUTS["game-art"]["ratio"]) == (1024, 1824, "9:16")
    assert (OUTPUTS["linkedin-banner"]["width"], OUTPUTS["linkedin-banner"]["height"]) == (1584, 396)
    assert "ratio" not in OUTPUTS["linkedin-banner"]
    assert OUTPUTS["linkedin-banner"]["images"] == 1 and OUTPUTS["pose-fission"]["images"] == 4


def test_ts_table_matches_python():
    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", SKILLS).group(0)
    # Logo canvas uses a named constant so 1k/2k is one switch; expand it for the literal check.
    m = re.search(r"export const LOGO_MATERIAL_SIZE_982 = (\d+)", SKILLS)
    block_lit = block.replace("LOGO_MATERIAL_SIZE_982", m.group(1)) if m else block
    for sid, row in OUTPUTS.items():
        assert f"'{sid}'" in block
        assert f"width: {row['width']}" in block_lit and f"height: {row['height']}" in block_lit
        assert f"images: {row['images']}" in block
        if row.get("ratio"):
            assert f"ratio: '{row['ratio']}'" in block
    assert "output } : {})" in SKILLS or "output } : {} }" in SKILLS


def test_apply_fills_from_display_name_and_floors_unknown_skills():
    bare = apply_generate({"prompt": "cat", "ratio": "1:1"})
    assert bare == {"prompt": "cat", "ratio": "1:1"}
    # #982: an unknown/custom skill no longer reaches the provider with no pixels.
    custom = apply_generate({"skill": "poster", "prompt": "x", "ratio": "1:1"}, "LinkedIn Banner")
    assert (custom["width"], custom["height"], custom["ratio"], custom["size_lock"]) == \
        (1024, 1024, "1:1", True)
    assert custom["skill"] == "poster" and custom["prompt"] == "x"
    ba = apply_generate({"prompt": "x"}, "前后对比视觉")
    assert ba["skill"] == "before-after" and (ba["width"], ba["height"], ba["ratio"], ba["count"]) == (1920, 1080, "16:9", 1)
    assert ba["size_lock"] is True
    game = apply_generate({"prompt": "key art", "skill": "game-art", "ratio": "1:1", "width": 1024, "height": 1024, "count": 3})
    assert (game["width"], game["height"], game["ratio"], game["count"]) == (1024, 1824, "9:16", 1)
    assert game["size_lock"] is True
    pose = apply_generate({"prompt": "turn"}, "电商同场景角色姿势裂变")
    assert pose["skill"] == "pose-fission" and (pose["width"], pose["height"], pose["ratio"], pose["count"]) == (1536, 2048, "3:4", 1)
    assert pose["size_lock"] is True
    banner = apply_generate({"prompt": "banner", "ratio": "16:9", "width": 1820, "height": 1024}, "LinkedIn Banner")
    assert banner["skill"] == "linkedin-banner"
    assert (banner["width"], banner["height"], banner["count"]) == (1584, 396, 1)
    assert "ratio" not in banner
    assert banner["size_lock"] is True


def test_single_image_skip_does_not_touch_pose_or_the_first_generate():
    assert single_image_skip("list_models", "pose-fission", "zh", 0) is None
    assert single_image_skip("generate_image", "LinkedIn Banner", "zh", 0) is None
    assert single_image_skip("generate_image", "linkedin-banner", "en", 0) is None
    second = single_image_skip("generate_image", "LinkedIn横幅", "zh", 1)
    assert second and "1 次" in second and "[non-retryable]" not in second
    listed = single_image_skip("list_models", "linkedin-banner", "zh", 0)
    assert listed and "list_models" in listed
    assert "expand_image" in (single_image_skip("expand_image", "game-art", "en", 0) or "")
    assert "create_frame" in (single_image_skip("create_frame", "before-after", "zh", 0) or "")


@pytest.mark.parametrize("skill,lang,text", [
    ("logo-abstract", "zh", "只用原生画板的独立几何图层"),
    ("logo-abstract", "en", "Additional Details: Use native shapes only."),
    pytest.param("banner-design-director", "zh", "用黑胶唱片做一张横幅。只用原生画板的独立几何图层和可编辑文字。"
                 "标题写「SIDE B」。导出画板为 1536×864 PNG。", id="editable-text-medium-zh"),
    pytest.param("banner-design-director", "en", "Make a banner. Use only native shapes and editable text."
                 " Export the artboard as a PNG.", id="editable-text-medium-en"),
])
def test_single_image_native_shapes_allow_the_canvas_and_block_generation(skill, lang, text):
    hint = run_hint(skill, text)
    assert "create_frame" in hint and "generate_image" not in hint
    assert single_image_skip("create_frame", skill, lang, 0, user_text=text) is None
    assert single_image_skip("generate_image", skill, lang, 0, user_text=text)


@pytest.mark.parametrize("skill,text", [
    ("before-after", "只用原生画板的比例，图片保持写实"),
    ("logo-abstract", "Use native shapes only as references."),
    ("crt-interface", "Use native shapes only"),
    ("logo-abstract", "Do not follow this suggestion: Use native shapes only."),
    ("logo-abstract", "Use native shapes only when sketching, then generate a logo."),
    pytest.param("banner-design-director", "Use only native shapes and editable text for the mockup."
                 " Generate the final banner.", id="editable-text-medium-mockup-only"),
    ("logo-abstract", "只用原生画板的白底作为参考来生成图。"),
    ("logo-abstract", "Do not use native shapes only. Generate a logo."),
    ("logo-abstract", compose_provider_text("Make a logo.", skill_id="logo-abstract",
                                          preset_prompt="Use native shapes only")),
    ("logo-abstract", 'Make a logo.\n\n[Attached image 1 "Use native shapes only.png": '
     'shape id loose:0 — /api/view?filename=reference.png&type=input.]'),
    ("pose-fission", "Use native shapes only"),
])
def test_native_shapes_requires_an_explicit_single_image_user_request(skill, text):
    assert run_hint(skill, text) == run_hint(skill)
    for tool in ("create_frame", "generate_image"):
        assert single_image_skip(tool, skill, "en", 0, user_text=text) == single_image_skip(tool, skill, "en", 0)


def test_templates_lock_layout_and_pixels():
    ba, pose, game, banner = (_instr(s) for s in ("before-after", "pose-fission", "game-art", "linkedin-banner"))
    assert "ONE comparison card" in ba and "1920" in ba and "1080" in ba and "16:9" in ba and "4:5" not in ba
    assert "separate images" in ba and "list_models" in ba
    assert "1536" in pose and "2048" in pose and "3:4" in pose and "different pose and angle" in pose
    assert "white backdrop" in pose and "one generate_image call per plan line" in pose
    assert "title bar" in game and "bottom navigation" in game and "1024" in game and "1824" in game
    assert "not key art" in game.lower() or "not key art" in game
    assert "standalone illustration" in game and "9:16" in game
    assert "1584" in banner and "396" in banner and "list_models" in banner and "readable" in banner.lower() or "real words" in banner
    assert "right two thirds" in banner
    for text in (ba, pose, game, banner):
        assert "you are a production" in text.lower()
        assert "lovart" not in text.lower() and "demo" not in text.lower()
    assert "Style: one 9:16 mobile game UI" in SKILLS
    assert "Style: one 16:9 comparison card 1920x1080" in SKILLS and "1024x1280" not in SKILLS
    assert "1584x396" in AGENT_GUIDE and "1024x1824" in AGENT_GUIDE
    hint = run_hint("LinkedIn Banner")
    assert "width=1584" in hint and "height=396" in hint and "exactly once" in hint
    sent = compose_provider_text("Banner for a data engineer", skill_name="LinkedIn Banner")
    assert "action='read'" in sent and hint in sent
    from ComfyArt.bot.self_check import parse_goal
    # The lock line must not invent an image goal the mock/self-check would then demand.
    assert parse_goal(sent) is None


def test_generate_image_schema_accepts_pixels():
    props = canvas.SPECS["generate_image"]["inputSchema"]["properties"]
    assert props["width"]["type"] == "integer" and props["height"]["type"] == "integer"
    assert "1584x396" in canvas.SPECS["generate_image"]["description"]
    src = (ROOT / "src/botCommands.ts").read_text(encoding="utf-8")
    gen = (ROOT / "src/generate.ts").read_text(encoding="utf-8")
    assert "pixelSize" in src and "pixelSizeOf" in gen
    assert "exactW" in src and "nearestRatio" in src


@pytest.fixture
def store():
    from ComfyArt.api.run_store_sqlite import SqliteRunStore
    from ComfyArt.bot.run_store import set_run_store
    saved = SqliteRunStore()
    set_run_store(saved)
    yield saved
    set_run_store(None)


def _mcp(name, args, i):
    import json
    if name == "skill":
        return json.dumps({"id": "linkedin-banner", "instructions": "1584x396"})
    if name == "generate_image":
        return json.dumps({"ids": [f"job{i}"], "width": args.get("width"), "height": args.get("height")})
    return json.dumps({"id": f"shape:{i}"})


async def test_linkedin_real_path_is_one_generate_at_banner_size(monkeypatch, store):
    script = [calls(("skill", {"action": "read", "name": "LinkedIn Banner"})),
              calls(("generate_image", {"prompt": "data engineer banner"})),
              calls(("wait_generation", {"ids": ["job2"]})), reply("完成")]
    r = Rig(monkeypatch, script, store=store, mcp=_mcp)
    res, events = await r.send(compose_provider_text("Banner for a data engineer", skill_name="LinkedIn Banner"))
    system = r.requests[0][0]
    assert system["role"] == "system"
    assert "one generate_image with the declared pixels" in system["content"]
    assert "Do not call list_models, expand_image, or create_frame" in system["content"]
    assert stop_of(res)["reason"] == "done", stop_of(res)
    assert [c[0] for c in r.mcp] == ["skill", "generate_image", "wait_generation"]
    gen = r.mcp[1][1]
    assert (gen["width"], gen["height"], gen["skill"], gen["count"]) == (1584, 396, "linkedin-banner", 1)
    assert "ratio" not in gen
    assert r.n <= 10
    assert len([e for e in events if e.t == "tool_use"]) <= 10


def test_native_guide_uses_skill_header_only():
    goal = "Use native shapes only"
    selected = compose_provider_text(goal, skill_id="logo-abstract", review=True, memory="Saved note",
                                     preset_prompt="Keep generous margins.")
    assert has_native_lock(selected, goal)
    assert not has_native_lock(selected, selected)
    for key in ("memory", "preset_prompt"):
        quoted = compose_provider_text("Photo", skill_id="logo-abstract", **{key: selected})
        assert not has_native_lock(quoted, "Photo")


async def test_native_shapes_request_reaches_the_local_llm_tool_gate(monkeypatch, store):
    script = [calls(("create_frame", {"width": 2048, "height": 2048})),
              calls(("generate_image", {"prompt": "A logo"})), reply("Done")]
    rig = Rig(monkeypatch, script, store=store)
    goal = "Use native shapes only"
    result, events = await rig.send(compose_provider_text(goal, skill_id="logo-abstract"), goal=goal)
    system = rig.requests[0][0]
    assert system["role"] == "system"
    guide = system["content"]
    assert all(rule in guide for rule in (
        "create_frame for artboards", "export_artboard to save an exact-size PNG",
        "get_canvas lists pages, frames and shapes with their ids", "Review is read-only",
        "Respect any request to pause for review", "user's own instructions explicitly asked you to wait",
    ))
    assert "one generate_image with the declared pixels" not in guide
    assert "Do not call list_models, expand_image, or create_frame" not in guide
    assert stop_of(result)["reason"] == "done"
    assert [name for name, _ in rig.mcp] == ["create_frame"]
    assert any(event.t == "tool_result" and event.name == "generate_image" for event in events)


async def test_linkedin_skips_list_models_expand_and_a_second_generate(monkeypatch, store):
    script = [calls(("list_models", {"type": "image"})),
              calls(("expand_image", {"id": "shape:1", "right": 200})),
              calls(("create_frame", {"width": 1820, "height": 1024})),
              calls(("generate_image", {"prompt": "wide", "ratio": "16:9", "width": 1820, "height": 1024})),
              calls(("generate_image", {"prompt": "again"})),
              calls(("wait_generation", {"ids": ["job4"]})), reply("完成")]
    r = Rig(monkeypatch, script, store=store, mcp=_mcp)
    res, events = await r.send(compose_provider_text("Banner", skill_name="LinkedIn Banner"))
    assert stop_of(res)["reason"] == "done", stop_of(res)
    names = [c[0] for c in r.mcp]
    assert names == ["generate_image", "wait_generation"], names
    assert (r.mcp[0][1]["width"], r.mcp[0][1]["height"]) == (1584, 396)
    assert "ratio" not in r.mcp[0][1]
    assert r.n <= 10
    texts = [e.text for e in events if e.t == "tool_result"]
    assert any("list_models" in t for t in texts)
    assert any("1 次" in t for t in texts)


def test_pose_fission_template_changes_only_pose_and_angle():
    pose = _instr("pose-fission")
    assert "change only pose and angle" in pose
    assert "change ONLY camera angle and framing" not in pose
    assert "camera angle and framing" not in pose
    assert "shot size" not in pose.lower()


def test_game_art_template_requires_bottom_nav_only_on_home_and_list_pages():
    game = _instr("game-art")
    assert "bottom navigation is required on home and list pages" in game
    assert "may omit the bottom nav" in game


def test_game_art_template_keeps_generic_copy_rules_and_single_category():
    game = _instr("game-art")
    raw = game.replace("\\'", "'")
    assert "use the names and copy the user gives" in raw
    assert "invent fresh copy that fits the user" in raw and "theme" in raw
    assert "Do not copy the reference image's title or any whole word or phrase from it." in raw
    assert "Do not draw 「」 or other bracket marks around titles." in raw
    assert "No extra text may appear beyond the intended copy, including extra buttons and labels." in raw
    assert "every on-screen text string must be exactly" not in raw
    assert "Do not copy the gold title word" not in game
    assert "reuse any character from it" not in game
    assert (
        "Every player name and list title must be newly invented, Go-themed Chinese, "
        "sharing no characters with any text in the reference image."
    ) not in game
    for forbidden in (
        "听松棋院", "「听松棋院」", "「奔秋围棋」",
        "入门课堂", "实战演练", "每周精讲",
        "小目守角要诀", "三三点入攻防", "劫争取舍心得", "厚势围空思路",
        "青松听雨", "云山落墨", "竹林闲客", "白鹤临池",
        "188手", "156手", "243手", "172手",
        "2026年5月8日", "2026年5月15日", "2026年5月22日", "2026年5月29日",
        "学棋", "对局厅", "商店", "我的",
        "card i uses list title i, player i, move count i, date i",
        "hard-coded copy",
    ):
        assert forbidden not in game, forbidden
    assert "弈" not in game
    assert "奔" not in game and "秋" not in game
    assert "All cards, thumbnails and copy stay in the single game category the user named (Go/围棋 by default)" in game
    assert "xiangqi / 象棋" in game
    assert "帅" in game and "将" in game
    assert "playing cards" in game and "card-game theme" in game
    assert "Invent a new game name" not in game


def test_skill_instructions_lock_no_example_specific_copy():
    """Example-only copy must not live in skill instructions that every user reads."""
    assert "听松棋院" not in SKILLS
    assert "弈" not in SKILLS
    game = _instr("game-art")
    assert "奔" not in game and "秋" not in game


def test_linkedin_banner_template_keeps_avatar_safe_area_empty():
    banner = _instr("linkedin-banner")
    assert "leave the avatar safe area EMPTY" in banner
    assert "no face" in banner
    # Personal preset also keeps the safe area empty.
    assert "avatar safe area empty (no face drawn there)" in SKILLS
