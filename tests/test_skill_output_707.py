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
from ComfyArt.bot.skill_output import OUTPUTS, apply_generate, run_hint, single_image_skip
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
    assert (OUTPUTS["linkedin-banner"]["width"], OUTPUTS["linkedin-banner"]["height"], OUTPUTS["linkedin-banner"]["ratio"]) == (1584, 396, "4:1")
    assert OUTPUTS["linkedin-banner"]["images"] == 1 and OUTPUTS["pose-fission"]["images"] == 4
    assert OUTPUTS["linkedin-banner"].get("agent_plan") is True  # #1116: canvas follows the plan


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
    # #1116: a named 16:9 is a direction-board canvas, not forced back to 1584×396.
    assert (banner["width"], banner["height"], banner["ratio"], banner["count"]) == (2048, 1152, "16:9", 1)
    assert banner["size_lock"] is True
    banner41 = apply_generate({"prompt": "final banner", "ratio": "4:1"}, "LinkedIn Banner")
    assert (banner41["width"], banner41["height"], banner41["ratio"]) == (1584, 396, "4:1")
    bare_banner = apply_generate({"prompt": "banner"}, "LinkedIn Banner")
    assert bare_banner["skill"] == "linkedin-banner" and bare_banner["count"] == 1
    assert "width" not in bare_banner and "height" not in bare_banner and "size_lock" not in bare_banner


def test_single_image_skip_does_not_touch_pose_or_the_first_generate():
    assert single_image_skip("list_models", "pose-fission", "zh", 0) is None
    assert single_image_skip("generate_image", "LinkedIn Banner", "zh", 0) is None
    assert single_image_skip("generate_image", "linkedin-banner", "en", 0) is None
    # #1116: agent_plan (board + final) is not a single-image skill, so a second
    # generate_image and list_models are not auto-skipped.
    assert single_image_skip("generate_image", "LinkedIn横幅", "zh", 1) is None
    assert single_image_skip("list_models", "linkedin-banner", "zh", 0) is None
    assert "expand_image" in (single_image_skip("expand_image", "game-art", "en", 0) or "")
    assert "create_frame" in (single_image_skip("create_frame", "before-after", "zh", 0) or "")


def test_templates_lock_layout_and_pixels():
    ba, pose, game, banner = (_instr(s) for s in ("before-after", "pose-fission", "game-art", "linkedin-banner"))
    assert "ONE comparison card" in ba and "1920" in ba and "1080" in ba and "16:9" in ba and "4:5" not in ba
    assert "separate images" in ba and "list_models" in ba
    assert "1536" in pose and "2048" in pose and "3:4" in pose and "different pose and angle" in pose
    assert "white backdrop" in pose and "one generate_image call per plan line" in pose
    assert "title bar" in game and "bottom navigation" in game and "1024" in game and "1824" in game
    assert "not key art" in game.lower() or "not key art" in game
    assert "standalone illustration" in game and "9:16" in game
    # #1116: no hardcoded 1584×396; the ratio table maps 4:1 (and 4:3/16:9 boards).
    assert "1584" not in banner and "396" not in banner and "4:1" in banner and "ratio table" in banner
    assert "right two thirds" in banner
    assert "list_models" not in banner
    for text in (ba, pose, game, banner):
        assert "you are a production" in text.lower()
        assert "lovart" not in text.lower() and "demo" not in text.lower()
    assert "Style: one 9:16 mobile game UI" in SKILLS
    assert "Style: one 16:9 comparison card 1920x1080" in SKILLS and "1024x1280" not in SKILLS
    assert "1024x1824" in AGENT_GUIDE
    hint = run_hint("LinkedIn Banner")
    assert "width=1584" not in hint and "height=396" not in hint
    assert "no template selected" in hint or "quote_plan" in hint
    assert "4:1" in hint
    sent = compose_provider_text("Banner for a data engineer", skill_name="LinkedIn Banner")
    assert "action='read'" in sent and hint in sent
    from ComfyArt.bot.self_check import parse_goal
    # #1116: the shared agent_plan lock line is the same as cover/poster/brand plaza
    # skills; parse_goal may see it as an image goal (same as those rows).
    assert parse_goal(compose_provider_text("hello", skill_name="cover-design-director")) is not None
    assert parse_goal(sent) == parse_goal(compose_provider_text("Banner for a data engineer", skill_name="cover-design-director"))


def test_shared_guide_uses_skill_workflow_scope():
    assert "For a fixed single-image workflow" in AGENT_GUIDE
    assert "create_frame for that fixed-image path" in AGENT_GUIDE
    assert "For an agent-planned workflow, follow the active skill's stages and allowed ratios" in AGENT_GUIDE
    assert "wait for any required decision before proceeding" in AGENT_GUIDE
    assert "linkedin-banner" not in AGENT_GUIDE and "1584x396" not in AGENT_GUIDE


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
    if name == "wait_generation":
        return json.dumps({"status": "done", "results": [
            {"id": job, "status": "done", "placed": True, "generation_succeeded": True, "shapes": [f"shape:{job}"]}
            for job in args["ids"]
        ]})
    return json.dumps({"id": f"shape:{i}"})


def _approve_quotes(monkeypatch, rig):
    """Let the scripted test inspect the separately quoted generate stages."""
    cards = []

    async def yes(spec, turn, handle, **_kw):
        cards.append(spec)
        return "start"

    monkeypatch.setattr(rig.p, "_confirm_plan", yes)
    return cards


def _quote_step(text, generate):
    return calls(("quote_plan", {"steps": [{"tool": "generate_image", "text": text, "arguments": generate}]}))


async def test_linkedin_final_uses_one_confirmed_generate_at_banner_size(monkeypatch, store):
    final = {"prompt": "data engineer banner", "ratio": "4:1"}
    script = [calls(("skill", {"action": "read", "name": "LinkedIn Banner"})),
              _quote_step("Final banner", final), calls(("generate_image", final)),
              calls(("wait_generation", {"ids": ["job2"]})), reply("完成")]
    r = Rig(monkeypatch, script, store=store, mcp=_mcp)
    cards = _approve_quotes(monkeypatch, r)
    res, events = await r.send(compose_provider_text("Banner for a data engineer", skill_name="LinkedIn Banner"))
    assert not res.error, res.error
    assert stop_of(res)["reason"] == "done", stop_of(res)
    assert len(cards) == 1
    assert [name for name, _ in r.mcp if name != "get_canvas"] == ["skill", "generate_image", "wait_generation"]
    [(_, gen)] = r.paid_mcp()
    assert (gen["width"], gen["height"], gen["ratio"], gen["skill"], gen["count"]) == (1584, 396, "4:1", "linkedin-banner", 1)
    assert r.n <= 10
    assert len([e for e in events if e.t == "tool_use"]) <= 10


async def test_linkedin_quotes_board_and_final_as_separate_sizes(monkeypatch, store):
    board = {"prompt": "wide", "ratio": "16:9", "width": 1820, "height": 1024}
    final = {"prompt": "final", "ratio": "4:1"}
    script = [_quote_step("Direction board", board), calls(("generate_image", board)),
              calls(("wait_generation", {"ids": ["job1"]})),
              _quote_step("Final banner", final), calls(("generate_image", final)),
              calls(("wait_generation", {"ids": ["job3"]})), reply("完成")]
    r = Rig(monkeypatch, script, store=store, mcp=_mcp)
    cards = _approve_quotes(monkeypatch, r)
    res, _events = await r.send(compose_provider_text("Banner", skill_name="LinkedIn Banner"))
    assert not res.error, res.error
    assert stop_of(res)["reason"] == "done", stop_of(res)
    assert len(cards) == 2
    names = [name for name, _ in r.mcp if name != "get_canvas"]
    assert names == ["generate_image", "wait_generation", "generate_image", "wait_generation"], names
    [(_, board_args), (_, final_args)] = r.paid_mcp()
    assert (board_args["width"], board_args["height"], board_args["ratio"]) == (2048, 1152, "16:9")
    assert (final_args["width"], final_args["height"], final_args["ratio"]) == (1584, 396, "4:1")
    assert r.n <= 10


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
