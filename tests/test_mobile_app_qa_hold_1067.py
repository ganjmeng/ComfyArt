"""#1067 QA HOLD regressions for mobile-app-visual-design (paid run 28ad7df7, frozen; no paid calls here).

1. Turn 2 IA + 5-state card: the ask_user receipt for a staged skill must not say "Immediately continue".
2. Direction board C (multi-screen UI board) was auto-routed to Recraft V3 as a logo/vector task.
3. Turn 1 cards: allow_other on every question, no preselect, no （推荐）/(Recommended).
4. self_check reported 「要 1 张图，已生成 0 张，画布上 0 张」 when budget:exhausted hit after three
   generate_image submits and before wait_generation.
5. Plaza English subtitle (copy-748.json) out of sync with en.json.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.api import bot_asks
from ComfyArt.api.auto_models import choose
from ComfyArt.bot.self_check import apply_to_blocks, check, confirmed_plan_count, missing_note
from ComfyArt.bot.skill_output import OUTPUTS, staged_ask, strip_ask_preselect, strip_recommended_marks

ROOT = Path(__file__).resolve().parents[1]
SID = "mobile-app-visual-design"
GOAL = ("为我们的原创轻量化个人咖啡冲煮记录 App「BrewNote 萃记」设计一套移动端界面视觉：面向精品手冲咖啡爱好者，"
        "核心功能包括豆单管理、手冲计时与注水曲线记录、风味评分与冲煮笔记；目前无现成线框图或品牌规范。")
# Direction board C prompt, verbatim from the frozen paid run (task 0d11f8cc, routed to recraft-v3).
BOARD_C = (
    'A widescreen 16:9 mobile app visual direction board for an iOS specialty pour-over coffee brewing journal '
    'app called "BrewNote 萃记". Direction C: warm-toned data instrument, precise and technical but cozy. '
    'Presentation board on a deep espresso-charcoal background with warm cream panels and thin amber accent '
    'lines. Title top-left in a geometric sans-serif: "BrewNote 萃记 — 方向 C / 暖调数据仪表", small subtitle '
    '"iOS · 精品手冲记录". Center: three iPhone mockups with dark UI screens and warm cream cards: (1) bean list '
    'screen with compact data-dense rows showing bean name, roast level bar, remaining grams progress bar and '
    'freshness days; (2) pour-over timer screen with a large segmented pour curve chart with grid lines, '
    'pour-step markers, live timer and flow-rate readouts; (3) brewing history screen with small sparkline '
    'charts, flavor score bars and a note card. Right: a color palette block of espresso charcoal, warm cream, '
    'amber, muted copper and sage swatches with small labels; a typography block with tabular numerals '
    'emphasized for data, headline and caption sizes; a components block with data chips, toggle, slider, '
    'progress bar and a four-icon tab bar. Bottom: five small state thumbnails labeled 默认 / 加载 / 空 / 错误 / '
    '成功 showing chart skeleton loading, empty chart state, error retry and success save toast. Cohesive '
    'instrument-panel design system presentation, crisp flat vector UI, no photographic background, no '
    'marketing copy, no gibberish text.'
)


def _catalog():
    from ComfyArt.api.wavespeed import load_config
    return load_config()


def _skill_entry() -> str:
    text = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(rf"\{{\s*id:\s*'{SID}'.*?inputs:\s*\w+\s*\}},", text, re.S)
    assert m
    return m.group(0)


# --- 1. Turn 2 zero-cost confirmation -------------------------------------------------------------

def test_staged_skill_receipt_does_not_push_quote_plan():
    assert staged_ask(SID) and staged_ask("移动应用视觉设计") and staged_ask("Mobile APP Visual Design")
    for note in (bot_asks.answer_note(SID), bot_asks.skip_note(SID)):
        assert "Immediately continue" not in note
        assert "generation is expected" not in note
        assert "call ask_user" in note and "5-state" in note
        assert "do NOT call quote_plan, generate_image or any other paid tool in this turn" in note
        assert "allow_other true" in note
    # Generic skills / no skill keep the #766 copy unchanged.
    assert bot_asks.answer_note() == bot_asks._ANSWER_NOTE
    assert bot_asks.answer_note("youtube-channel-banner") == bot_asks._ANSWER_NOTE
    assert bot_asks.skip_note(None) == bot_asks._SKIP_NOTE


def test_skill_instructions_make_turn2_its_own_ask_user_card():
    entry = _skill_entry()
    assert "Turn 2 content skeleton and 5-state confirmation (zero generation, its own card)" in entry
    assert "In Turn 2 you MUST call ask_user and MUST NOT call quote_plan, generate_image or any paid tool" in entry
    assert "allow_other: true on every question" in entry
    assert "never mark an option （推荐） or (Recommended)" in entry
    assert "not a product photo or lifestyle scene" in entry


def test_agent_guide_names_the_staged_exception():
    from ComfyArt.bot.guide import AGENT_GUIDE
    assert "zero-cost ask_user confirmation before the paid quote" in AGENT_GUIDE
    assert "quote_plan" not in AGENT_GUIDE  # #235: quote_plan stays off the external guide
    assert "Immediately continue the original task" in AGENT_GUIDE  # #766 default kept


# --- 2. auto router: UI boards never go to the logo/vector row ------------------------------------

def test_direction_board_c_is_not_a_logo_task():
    got = choose("text_to_image", BOARD_C, None, _catalog())
    assert got["category"] != "logo"
    assert got["model"] != "recraft-ai/recraft-v3"


def test_ui_prompts_with_icon_words_skip_recraft():
    cat = _catalog()
    for prompt in (
        "A mobile app UI kit board with icon buttons, tab bar icons and flat vector UI components",
        "手机界面视觉方向板：多屏、组件、图标、五态",
        "Web product dashboard UI with an icon sidebar and vector illustrations",
        "iPhone mockups of a meditation app home screen, empty state and loading state, line icons",
    ):
        got = choose("text_to_image", prompt, None, cat)
        assert got["model"] != "recraft-ai/recraft-v3", prompt


def test_real_logo_and_app_icon_briefs_still_use_recraft():
    cat = _catalog()
    for prompt in ("Design a logo for a coffee shop called Moka", "设计一个咖啡 App 的应用图标",
                   "app icon design for a fitness app, flat vector", "flat vector icon set of fruits"):
        assert choose("text_to_image", prompt, None, cat)["category"] == "logo", prompt


def test_auto_models_table_untouched_by_this_fix():
    table = json.loads((ROOT / "api/auto_models.json").read_text(encoding="utf-8"))
    assert SID not in (table.get("skills") or {})


# --- 3. Turn 1 card: allow_other, zero preselect, no recommended markers --------------------------

def _turn1_card():
    return {"questions": [
        {"id": "platform", "prompt": "目标平台与尺寸基准？", "options": [
            {"id": "ios", "label": "iOS 优先"}, {"id": "android", "label": "Android 优先"}]},
        {"id": "depth", "prompt": "本轮交付深度？", "defaults": ["boards"], "options": [
            {"id": "boards", "label": "先出 2–3 张视觉方向板", "recommended": True,
             "description": "每张含多屏手机稿 + 色板 + 字体 + 组件（推荐）"},
            {"id": "screens", "label": "直接出高保真核心屏 (Recommended)"}]},
        {"id": "screens", "prompt": "核心屏优先覆盖哪些？（可多选）", "multi_select": True, "allow_other": False,
         "options": [{"id": "beans", "label": "豆单管理"}, {"id": "timer", "label": "手冲计时"}]},
    ]}


def test_turn1_card_is_open_and_unsteered():
    assert OUTPUTS[SID]["ask_allow_other"] is True
    out = strip_ask_preselect(_turn1_card(), SID)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob and "defaults" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])
    assert spec["questions"][1]["options"][0]["description"] == "每张含多屏手机稿 + 色板 + 字体 + 组件"


def test_other_agent_plan_skills_keep_their_allow_other():
    raw = {"questions": [{"id": "q", "prompt": "p", "allow_other": False,
                          "options": [{"id": "A", "label": "a（推荐）"}, {"id": "B", "label": "b"}]}]}
    out = strip_ask_preselect(raw, "product-tvc-advertisement-generator")
    assert out["questions"][0]["allow_other"] is False
    assert out["questions"][0]["options"][0]["label"] == "a（推荐）"


def test_strip_recommended_marks():
    assert strip_recommended_marks("每张含多屏手机稿（推荐）") == "每张含多屏手机稿"
    assert strip_recommended_marks("Boards first (Recommended)") == "Boards first"
    assert strip_recommended_marks("推荐：先出方向板") == "先出方向板"


# --- 4. self_check: submitted but not yet awaited -------------------------------------------------

def _qa_blocks():
    return json.loads((ROOT / "tests/fixtures/qa1067_stage1_blocks.json").read_text(encoding="utf-8"))


QA_IDS = ["shape:XlrKcCAENvPvSdtv_bJY6", "shape:HJ38oFpncHS15mmzHNHWp", "shape:SK6_sPZevHqEcsgbzbe6T"]


def test_budget_stop_between_submit_and_wait_reports_three_in_flight():
    blocks = _qa_blocks()
    assert confirmed_plan_count(blocks, "image") == 3
    sc = check(GOAL, blocks)
    assert sc.goal.count == 3          # the confirmed quote_plan, not the 1 parsed from 「设计一套」
    assert sc.generated == 0 and sc.placed == 0
    assert sc.pending == 3 and sc.pending_ids == QA_IDS
    assert sc.missing == 0 and sc.in_flight and not sc.passed
    d = sc.to_dict()
    assert d["self_check"] == "pending" and d["expected"] == 3 and d["pending"] == 3
    zh = missing_note(sc, "zh")
    assert zh == "目标核对：要 3 张图，已提交 3 张，其中 3 张仍在生成，生成好后会自动出现在画布上，不会重复扣费。"
    assert "已生成 0 张" not in zh and "缺" not in zh
    assert "3 still generating" in missing_note(sc, "en")
    out, info = apply_to_blocks(GOAL, blocks + [{"type": "text", "text": "已完成方向板"}], "zh")
    assert info["self_check"] == "pending"
    assert out[-1]["level"] == "info" and "仍在生成" in out[-1]["text"]
    assert out[-2]["text"] == "已完成方向板"  # in flight is not a failure: no done-claim scrub


def _wait(results):
    return [{"type": "tool_use", "name": "wait_generation", "input": {"ids": QA_IDS}, "id": "w"},
            {"type": "tool_result", "name": "wait_generation", "id": "w", "status": "success",
             "text": json.dumps({"results": results})}]


def test_submitted_plan_needs_distinct_jobs_and_an_active_creation_request():
    blocks = _qa_blocks()
    assert not check(GOAL, blocks[:2]).applies  # quote alone
    assert not check(GOAL, blocks[:-1] + [blocks[-3]]).applies  # duplicate submission
    assert not check(GOAL, blocks + blocks[:1]).applies  # a newer plan is still open
    assert not check("只审图，不生成。原简报：" + GOAL, blocks).applies
    assert not check(GOAL, [*blocks[:1], dict(blocks[1], id="stale"), *blocks[2:]]).applies
    assert not check("Do not generate anything.", blocks).applies
    mixed = _qa_blocks()
    mixed[0]["input"]["steps"].append({"tool": "generate_video"})
    assert not check(GOAL, mixed).applies
    other = check("Design a brand system without reference images", blocks)
    assert other.pending_ids == QA_IDS and other.missing == 0


def test_three_awaited_boards_on_canvas_pass():
    blocks = _qa_blocks() + _wait([{"id": i, "status": "done", "shapes": [{"id": i}]} for i in QA_IDS])
    sc = check(GOAL, blocks, canvas_ids=set(QA_IDS))
    assert sc.passed and sc.generated == 3 and sc.placed == 3 and sc.pending == 0
    assert sc.to_dict()["self_check"] == "pass"


def test_partial_wait_counts_done_and_in_flight():
    blocks = _qa_blocks() + _wait([
        {"id": QA_IDS[0], "status": "done", "shapes": [{"id": QA_IDS[0]}]},
        {"id": QA_IDS[1], "status": "running"},
        {"id": QA_IDS[2], "status": "done", "shapes": [{"id": QA_IDS[2]}]},
    ])
    sc = check(GOAL, blocks)
    assert (sc.generated, sc.placed, sc.pending, sc.missing) == (2, 2, 1, 0)
    assert sc.in_flight and sc.pending_ids == [QA_IDS[1]]


def test_failed_job_is_still_a_failure():
    blocks = _qa_blocks() + _wait([
        {"id": QA_IDS[0], "status": "done", "shapes": [{"id": QA_IDS[0]}]},
        {"id": QA_IDS[1], "status": "error", "error": "content filter"},
        {"id": QA_IDS[2], "status": "done", "shapes": [{"id": QA_IDS[2]}]},
    ])
    sc = check(GOAL, blocks)
    assert (sc.generated, sc.placed, sc.pending, sc.missing) == (2, 2, 0, 1)
    assert not sc.in_flight and sc.to_dict()["self_check"] == "fail"
    assert "要 3 张图，已生成 2 张，画布上 2 张，缺 1 张" in missing_note(sc, "zh")


def test_cancelled_quote_does_not_raise_the_goal():
    blocks = [b if not (b["type"] == "tool_result" and b["name"] == "quote_plan")
              else {**b, "text": json.dumps({"ok": False, "start": False, "cancelled": True})}
              for b in _qa_blocks()[:2]]
    assert confirmed_plan_count(blocks, "image") == 0


def test_wait_nudge_for_in_flight_jobs():
    from ComfyArt.bot import agent_loop
    assert "wait_generation" in agent_loop._SELF_CHECK_WAIT_NUDGE["zh"]
    assert "do not generate them again" in agent_loop._SELF_CHECK_WAIT_NUDGE["en"]


# --- 5. Plaza copy -------------------------------------------------------------------------------

def test_plaza_subtitle_matches_locales():
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    copy = json.loads((ROOT / "src/data/copy-748.json").read_text(encoding="utf-8"))
    desc = copy["skills"][SID]["description"] if "skills" in copy else copy[SID]["description"]
    assert desc["en"] == en["skills.desc.mobile-app-visual-design"] == "Visual systems for iOS, Android, and more"
    assert desc["zh"] == zh["skills.desc.mobile-app-visual-design"] == "为 iOS、Android 等平台建立移动端视觉体系"


def test_ask_user_tool_resolves_the_chat_skill(monkeypatch):
    from types import SimpleNamespace
    from ComfyArt.api import skill_param_guard
    from ComfyArt.api.mcp_tools import bot_tools
    for name in ("移动应用视觉设计", "Mobile APP Visual Design"):
        monkeypatch.setattr(skill_param_guard, "context_from_chat", lambda chat_id, n=name: SimpleNamespace(skill=n))
        assert bot_tools._active_skill("c1") == SID
    monkeypatch.setattr(skill_param_guard, "context_from_chat", lambda chat_id: SimpleNamespace(skill=""))
    assert bot_tools._active_skill("c1") == ""
