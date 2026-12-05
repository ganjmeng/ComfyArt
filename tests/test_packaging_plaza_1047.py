"""#1047 packaging-design-director plaza default path.

The skill is a brief plus constraints through the shared tools, like brand
(#1027 / #1019). These tests fail on main 81eae891, where the default path
is still the #979 eco template (1536×2048, 3:4, 1 image) and the display
name is the collection-card title.

They do not pin question stems, option lists, question counts, step counts,
16:9, 3 direction boards, or 11-25 observed stages. Collection templates stay
for the collection entry. No WaveSpeed or LLM call.
"""
from __future__ import annotations

import json
import os
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

from ComfyArt.bot.agent_loop import autofill_skill_read
from ComfyArt.bot.skill_output import (
    OUTPUTS, accepted_image_counts, agent_visible_output, apply_agent_visible_skill_read,
    apply_generate, is_single, plan_for, run_hint,
)

ROOT = Path(__file__).resolve().parents[1]
SKILL = "packaging-design-director"
needs_node = pytest.mark.skipif(
    not (ROOT / "node_modules" / ".bin" / "rolldown").exists(),
    reason="needs node + node_modules",
)


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=2)
def js_report(lang: str = "en") -> dict:
    out = Path(os.environ.get("TMPDIR", "/tmp")) / f"packaging1047-{lang}-{os.getpid()}.mjs"
    subprocess.run(
        [str(ROOT / "node_modules/.bin/rolldown"), "-c", "tests/js/preset978/rolldown.config.mjs"],
        cwd=ROOT, check=True, capture_output=True,
        env={**os.environ, "OUT": str(out), "ENTRY": "../packaging1047/main.ts", "PRESET_LANG": lang},
    )
    return json.loads(subprocess.run(["node", str(out)], check=True, capture_output=True,
                                    text=True, timeout=60).stdout)


# --- name and subtitle ---------------------------------------------------------------------------

def test_plaza_name_and_subtitle_follow_packaging_design_not_the_collection_card():
    zh, en = _json(ROOT / "src/locales/zh.json"), _json(ROOT / "src/locales/en.json")
    assert zh["skills.packagingDesign"] == "包装设计"
    assert en["skills.packagingDesign"] == "Packaging Design"
    assert zh["skills.desc.packaging-design-director"] == "从概念到生产"
    assert en["skills.desc.packaging-design-director"] == "From concept to production"
    raw = _json(ROOT / "src/data/skills-748.json")["skills"][SKILL]
    assert raw["title"] == {"zh": "包装设计", "en": "Packaging Design"}
    copy = _json(ROOT / "src/data/copy-748.json")[SKILL]["description"]
    assert copy == {"zh": "从概念到生产", "en": "From concept to production"}
    names = OUTPUTS[SKILL]["names"]
    assert "包装设计" in names and "Packaging Design" in names
    # Old collection-card titles remain aliases so an existing chip still resolves.
    assert "品牌包装设计系统" in names and "Brand Packaging Design System" in names


@needs_node
def test_builtin_skill_carries_plaza_name_and_composer_default():
    # The harness i18n stub defaults to en (same as output979). zh/en copy is pinned above.
    got = js_report("en")
    assert got["name"] == "Packaging Design"
    assert got["description"] == "From concept to production"
    assert got["plazaComposerDefault"] is True
    assert got["output"]["agent_plan"] is True
    assert got["output"]["no_placeholder_quote"] is True
    assert got["output"]["ratio_pixels"]["16:9"] == [2048, 1152]
    # Stored row still has the placeholder and the five collection presets (#979 / P() unchanged).
    assert (got["output"]["width"], got["output"]["height"], got["output"]["ratio"],
            got["output"]["images"]) == (2048, 2048, "1:1", 1)
    assert list(got["output"]["presets"]) == ["eco", "gold", "playful", "panels", "shelf"]


@needs_node
def test_no_template_skill_read_omits_placeholder_and_collection_presets():
    """#1048 product: plaza default skill read has no 2048×2048 / 1:1 / images 1 and no
    five collection presets. Ratio table stays. Collection preset read is unchanged."""
    got = js_report("en")
    stored = got["output"]
    for visible in (got["readNoPreset"], got["readNullPreset"]):
        assert visible["agent_plan"] is True
        assert visible["no_placeholder_quote"] is True
        assert visible["ratio_pixels"] == list(stored["ratio_pixels"])
        # #1066: shared AGENT_PLAN_RATIO_PIXELS includes the 9:21 phone frame.
        assert visible["ratio_pixels"] == ["1:1", "16:9", "9:16", "3:4", "4:3", "4:5", "9:21", "2:3", "3:2"]
        for key in ("width", "height", "ratio", "images", "presets"):
            assert key not in visible, key
        blob = json.dumps(visible, ensure_ascii=False)
        assert "eco" not in blob and "gold" not in blob
        assert "playful" not in blob and "panels" not in blob and "shelf" not in blob
        # Names only. Do not show 1:1 as [2048, 2048] or any other canvas pixels.
        assert "2048" not in blob and "1152" not in blob and "1536" not in blob
        assert '"width"' not in blob and '"images"' not in blob
    eco = got["readEco"]
    assert eco == stored
    assert list(eco["presets"]) == ["eco", "gold", "playful", "panels", "shelf"]
    assert (eco["width"], eco["height"], eco["ratio"], eco["images"]) == (2048, 2048, "1:1", 1)
    # Brand plaza read is unchanged (no no_placeholder_quote).
    brand = got["readBrandNoPreset"]
    assert (brand["width"], brand["height"], brand["ratio"], brand["images"]) == (2048, 2048, "1:1", 1)
    assert "geometric" in brand["presets"]

    py = agent_visible_output(OUTPUTS[SKILL], "")
    assert "width" not in py and "height" not in py and "ratio" not in py
    assert "images" not in py and "presets" not in py
    assert py["ratio_pixels"] == ["1:1", "16:9", "9:16", "3:4", "4:3", "4:5", "9:21", "2:3", "3:2"]
    assert "2048" not in json.dumps(py["ratio_pixels"])
    assert agent_visible_output(OUTPUTS[SKILL], "eco") == OUTPUTS[SKILL]
    assert OUTPUTS[SKILL]["ratio_pixels"]["1:1"] == (2048, 2048)
    assert "width" in agent_visible_output(OUTPUTS["brand-identity-director"], "")
    assert "presets" in agent_visible_output(OUTPUTS["brand-identity-director"], "")

    # 8979 / 29dda1d8 skill-read shape the agent actually saw (JS keys only; ratio_pixels
    # still maps 1:1 to [2048, 2048]). Python skill MCP must rewrite it before the agent sees it.
    seen = {
        "id": SKILL,
        "name": "Packaging Design",
        "description": "From concept to production",
        "instructions": "x",
        "files": [],
        "images": [],
        "output": {
            "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
            "agent_plan": True, "no_placeholder_quote": True,
            "ratio_pixels": {
                "1:1": [2048, 2048], "16:9": [2048, 1152], "9:16": [1152, 2048],
                "3:4": [1536, 2048], "4:3": [2048, 1536], "4:5": [1638, 2048],
            },
            "presets": {
                "eco": {"width": 1536, "height": 2048, "ratio": "3:4", "images": 1},
                "gold": {"width": 2048, "height": 1152, "ratio": "16:9", "images": 3},
                "playful": {"width": 1536, "height": 2048, "ratio": "3:4", "images": 4},
                "panels": {"width": 2048, "height": 1152, "ratio": "16:9", "images": 1},
                "shelf": {"width": 2048, "height": 1152, "ratio": "16:9", "images": 1},
            },
        },
    }
    py_read = apply_agent_visible_skill_read(seen, {"action": "read", "name": "Packaging Design"})
    py_out = py_read["output"]
    assert py_out["ratio_pixels"] == ["1:1", "16:9", "9:16", "3:4", "4:3", "4:5"]
    assert py_out["ratio_pixels"] != {"1:1": [2048, 2048]}
    blob = json.dumps(py_out, ensure_ascii=False)
    assert "2048" not in blob and "1152" not in blob and "1536" not in blob
    for key in ("width", "height", "ratio", "images", "presets"):
        assert key not in py_out, key
    for pid in ("eco", "gold", "playful", "panels", "shelf"):
        assert pid not in blob
    assert "always_confirm" not in py_out and "exact_size_models" not in py_out
    eco_read = apply_agent_visible_skill_read(seen, {"action": "read", "id": SKILL, "preset": "eco"})
    assert eco_read["output"] == seen["output"]
    listed = apply_agent_visible_skill_read(seen, {"action": "list"})
    assert listed is seen or listed["output"] == seen["output"]
    already = apply_agent_visible_skill_read(
        {**seen, "output": py_out}, {"action": "read", "id": SKILL})
    assert already["output"]["ratio_pixels"] == py_out["ratio_pixels"]
    assert "2048" not in json.dumps(already["output"])

    from types import SimpleNamespace
    plaza = SimpleNamespace(current_skill=SKILL, current_preset="", skill_autofills=0,
                            run_id="r", store=None)
    assert autofill_skill_read(plaza, "skill", {"action": "read", "id": SKILL, "preset": "eco"}) == {
        "action": "read", "id": SKILL,
    }
    assert "preset" not in autofill_skill_read(plaza, "skill", {"action": "read", "name": SKILL})
    collection = SimpleNamespace(current_skill=SKILL, current_preset="eco", skill_autofills=0,
                                 run_id="r", store=None)
    assert autofill_skill_read(collection, "skill", {"action": "read", "id": SKILL})["preset"] == "eco"
    forged = autofill_skill_read(collection, "skill", {"action": "read", "id": SKILL, "preset": "gold"})
    assert forged["preset"] == "eco"


# --- composer / dialog: chip + brief, image not required, no five-template or generic form --------

@needs_node
def test_plaza_try_without_a_template_does_not_open_the_generic_dialog():
    """lovart 02/03: Try this skill → empty project, composer chip + brief. No SkillRunDialog,
    no five templates, no required 包装需求 maxLength 500. Collection template still opens it."""
    got = js_report("en")
    assert got["hasDialogNoPreset"] is False
    assert got["hasDialogNull"] is False
    assert got["hasDialogEmpty"] is False
    assert got["hasDialogEco"] is True
    assert got["defaultInputs"] is None
    # Brand plaza Try still opens its dialog (#1027). Packaging does not copy that.
    assert got["brandHasDialogNoPreset"] is True
    assert got["brandHasDialogGeometric"] is True
    skills = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    assert "PACKAGING_DEFAULT_INPUTS" not in skills
    assert "包装需求" not in skills
    home = (ROOT / "src/home/Home.tsx").read_text(encoding="utf-8")
    assert "if (hasSkillDialog(s, preset)) { setRunning({ id: s.id, preset }); return }" in home
    skills_page = (ROOT / "src/home/Skills.tsx").read_text(encoding="utf-8")
    assert "const tryCard = (s: Skill) => (hasSkillDialog(s) ? setRunning({ id: s.id, preset: null }) : startDirect(s))" in skills_page


@needs_node
def test_collection_templates_and_form_still_exist_for_the_collection_entry():
    got = js_report("en")
    assert got["presetIds"] == ["eco", "gold", "playful", "panels", "shelf"]
    eco = got["ecoInputs"]
    assert [f["key"] for f in eco] == ["product_info", "subject_image", "visual_direction"]
    info, images, direction = eco
    assert info["required"] is True and info["maxLength"] == 200
    assert images["required"] is False and images["maxCount"] == 9
    assert direction["required"] is False
    # #979 collection plans are unchanged.
    presets = OUTPUTS[SKILL]["presets"]
    assert (presets["eco"]["width"], presets["eco"]["height"], presets["eco"]["ratio"],
            presets["eco"]["images"]) == (1536, 2048, "3:4", 1)
    assert presets["gold"]["images"] == 3 and presets["playful"]["images"] == 4
    assert plan_for(SKILL, "eco")["preset"] == "eco"
    assert is_single(SKILL, "eco") is True
    assert is_single(SKILL, "gold") is False


# --- default delivery is agent_plan, not the #979 table ------------------------------------------

def test_default_path_uses_agent_plan_and_does_not_emit_hardcoded_979_counts():
    row = OUTPUTS[SKILL]
    assert row["agent_plan"] is True and row["no_template_default"] is True
    assert accepted_image_counts(SKILL, "") is None
    assert plan_for(SKILL, "")["preset"] == ""
    assert is_single(SKILL) is False
    hint = run_hint(SKILL, "栖木咖啡做包装", preset_id="")
    assert "no template selected" in hint and "quote_plan" in hint
    for banned in ("template=eco", "1536x2048", "2048x1152", "exactly 1", "exactly 3",
                   "stage 1", "skill default template"):
        assert banned not in hint, banned
    for ratio in row["ratio_pixels"]:
        assert ratio in hint
    # #1048 product: Output lock has the ratio table, not the placeholder row or presets.
    assert "2048x2048" not in hint and "2048×2048" not in hint
    assert "2048" not in hint and "1152" not in hint and "1536" not in hint
    assert "images: 1" not in hint and "images=1" not in hint
    for pid in ("eco", "gold", "playful", "panels", "shelf"):
        assert f"template={pid}" not in hint, pid
        assert pid not in hint, pid
    # A call that names a ratio takes that canvas; it does not fall back to eco 3:4.
    out = apply_generate({"skill": SKILL, "prompt": "front of pack", "ratio": "16:9"}, user_text="做一个包装")
    assert (out["width"], out["height"], out["ratio"], out["count"]) == (2048, 1152, "16:9", 1)
    assert not out.get("preset")
    # User-stated pixels still pin the exact-size model; a ratio-only call does not.
    explicit = apply_generate(
        {"skill": SKILL, "prompt": "front of pack", "ratio": "16:9"},
        user_text="按 2048x1152 像素出包装正面",
    )
    assert explicit["exact_size_pin"] is True
    assert (explicit["width"], explicit["height"]) == (2048, 1152)
    ratio_only = apply_generate(
        {"skill": SKILL, "prompt": "front of pack", "ratio": "16:9"},
        user_text="做一张包装正面",
    )
    assert "exact_size_pin" not in ratio_only
    # #1048: naming table ratio 1:1 still fills the stored canvas. That fill is not
    # user-stated pixels: no exact-size pin, no Qwen. User-written pixels still pin.
    named_square = apply_generate(
        {"skill": SKILL, "prompt": "front of pack", "ratio": "1:1"},
        user_text="栖木咖啡做包装",
    )
    assert (named_square["width"], named_square["height"], named_square["ratio"]) == (2048, 2048, "1:1")
    assert "exact_size_pin" not in named_square
    assert named_square.get("size_lock_mode") == "ratio"
    assert not named_square.get("model")
    assert not named_square.get("_user_pixels")
    user_square = apply_generate(
        {"skill": SKILL, "prompt": "front of pack", "ratio": "1:1"},
        user_text="按 2048x2048 像素出包装正面",
    )
    assert user_square.get("exact_size_pin") is True
    assert (user_square["width"], user_square["height"]) == (2048, 2048)
    # Placeholder row 2048×2048 / 1:1 / images 1 must not appear on a default-path quote.
    bare = apply_generate({"skill": SKILL, "prompt": "front of pack"}, user_text="栖木咖啡做包装")
    assert "width" not in bare and "height" not in bare
    assert "ratio" not in bare
    assert not bare.get("preset")
    copied = apply_generate(
        {"skill": SKILL, "prompt": "front of pack", "width": 2048, "height": 2048},
        user_text="栖木咖啡做包装",
    )
    assert "width" not in copied and "height" not in copied
    assert copied.get("ratio") != "1:1"
    other = apply_generate(
        {"skill": SKILL, "prompt": "front of pack", "width": 1536, "height": 2048, "ratio": "3:4"},
        user_text="栖木咖啡做包装",
    )
    assert (other["width"], other["height"], other["ratio"]) == (1536, 2048, "3:4")
    eco = apply_generate({"skill": SKILL, "prompt": "front of pack", "preset": "eco"}, user_text="x")
    assert (eco["width"], eco["height"], eco["ratio"]) == (1536, 2048, "3:4")
    # Brand plaza is unchanged: it still fills from its own row when no ratio is named.
    brand = apply_generate(
        {"skill": "brand-identity-director", "prompt": "mark"},
        user_text="品牌",
    )
    assert "width" in brand and "height" in brand
    assert brand.get("no_placeholder_quote") is not True
    assert not (OUTPUTS["brand-identity-director"].get("no_placeholder_quote"))


# --- agent asks from the brief rather than generating from a template ----------------------------

def test_default_path_instructions_ask_from_the_brief_and_do_not_hardcode_a_template_chain():
    skills = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    start = skills.index("{ id: 'packaging-design-director'")
    end = skills.index("inputs: REF_CARD_INPUTS_687 },", start)
    entry = skills[start:end]
    assert "DEFAULT PATH (no template)" in entry
    assert "TEMPLATE PATH" in entry
    # #1048 product: do not prescribe ask-before-image, option rows, free-text row, or preselect.
    assert "ask_user" in entry
    assert "Before any image, ask_user" not in entry
    assert "keep a free-text row" not in entry
    assert "do not preselect" not in entry
    assert "Write the questions and options for this brief" not in entry
    assert "quote_plan" in entry
    assert "plazaComposerDefault: true" in entry
    # #1048 product: one sentence only. Unanswered → brief only; do not treat own options /
    # default checkboxes / Recommended as the delivery; do not add brief-absent material or style.
    assert ("If the user did not answer, plan only from the brief; do not treat your own options, "
            "default checkboxes or Recommended as the delivery, and do not add a material or "
            "drawing style the brief does not have.") in entry
    assert entry.count("If the user did not answer") == 1
    assert "PACKAGING_DEFAULT_INPUTS" not in skills
    assert "defaultInputs" not in entry
    for banned in (
        "Apply the selected packaging style focus",
        "eco, foil, playful, panels, shelf",
        "1 of 3",
        "direction boards",
        "16:9",
        "invented font",
        "lock word",
        "思源黑体",
    ):
        assert banned not in entry, banned
    # Shared tools only: no packaging director module, no skill-name branch in shared code.
    assert not (ROOT / "api" / "packaging_design.py").exists()
    assert not (ROOT / "api" / "packaging_director.py").exists()
    for rel in ("api/bot.py", "api/bot_asks.py", "api/bot_turns.py", "api/mcp_tools/bot_tools.py",
                "api/mcp_tools/canvas.py", "bot/agent_loop.py", "bot/plan_quote.py", "bot/skill_output.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert 'sid == "packaging-design-director"' not in text, rel
        assert "packaging_director" not in text, rel


from ComfyArt.bot.assistant_history import (
    hide_unanswered_ask_choices, shield_unanswered_plan, unanswered_plan_refusal,
)
from ComfyArt.bot.agent_loop import _summarize


# 8980 real Skip card (ask_user arguments and tool result). Questions / options /
# defaults stay in stored history; the next model request must not see them,
# including question stems. Do not pin how many images.
_ASK_8980 = (
    '{"questions": [{"id": "style", "prompt": "栖木咖啡的视觉方向更偏哪一种？", "options": '
    '[{"id": "A", "label": "手作插画感", "description": "手绘线条插画 + 米白牛皮纸底，温暖自然，强调手作"}, '
    '{"id": "B", "label": "极简现代", "description": "大留白、无衬线字、单一主色，干净利落"}, '
    '{"id": "C", "label": "复古印章风", "description": "复古徽章、印章、衬线字，像老咖啡馆"}, '
    '{"id": "D", "label": "自然植物摄影", "description": "真实咖啡果实/枝叶摄影，质感写实"}]}, '
    '{"id": "color", "prompt": "主色调倾向？", "options": '
    '[{"id": "A", "label": "暖棕 + 米白", "description": "咖啡棕配米白，最经典温暖"}, '
    '{"id": "B", "label": "森林绿 + 米白", "description": "自然植物感，突出“栖木”的树木意象"}, '
    '{"id": "C", "label": "陶土橘 + 奶油", "description": "手作陶器感，明亮有活力"}, '
    '{"id": "D", "label": "深墨绿 + 金", "description": "更高级、精品感"}]}, '
    '{"id": "scope", "prompt": "这次需要交付哪些图？（可多选）", "multi_select": true, "defaults": ["A", "B", "C"], '
    '"options": [{"id": "A", "label": "正面主视觉", "description": "袋正面完整设计（1:1）"}, '
    '{"id": "B", "label": "背面信息版", "description": "背面：风味描述、冲煮建议、条码区（1:1）"}, '
    '{"id": "C", "label": "产品场景图", "description": "袋子放在桌面场景中的实拍感效果图（4:5）"}, '
    '{"id": "D", "label": "多角度展示", "description": "正/侧/背三视角并排展示（16:9）"}]}], '
    '"allow_skip": true}'
)
_SKIP_8980 = (
    '{"status": "answered", "selected": [], "other_text": "", "answers": {"style": {"selected": []}, '
    '"color": {"selected": []}, "scope": {"selected": []}}, "note": "user skipped this question; do NOT write a '
    'separate pre-generate confirmation (no Got it / 知道了 skip line before images). Immediately continue the '
    "user's original task (generation expected when they did not ask to wait). A paid generate_image still "
    'requires the existing quote/approval card to be confirmed first; do not skip that cost confirmation. Only '
    'if their own instructions asked you to wait or not generate yet, use the pinned wait sentences and do not '
    'generate this turn — do not re-ask immediately", "skipped": true}'
)
_ASK_ID = "call_00_R2HMumJpsfcdGeqvobvR3684"
_LEAKS = ("手绘线条插画", "米白牛皮纸", '"defaults"', "defaults", "recommended", "questions",
          "风味描述", "冲煮建议", "暖棕 + 米白", "森林绿 + 米白", "正面主视觉",
          "栖木咖啡的视觉方向更偏哪一种", "主色调倾向", "这次需要交付哪些图")


def _ask_history(*, result: str | None, arguments: str = _ASK_8980):
    assistant = {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": _ASK_ID,
            "type": "function",
            "function": {"name": "ask_user", "arguments": arguments},
        }],
    }
    messages = [{"role": "user", "content": "brief"}, assistant]
    if result is not None:
        messages.append({"role": "tool", "tool_call_id": _ASK_ID, "content": result})
    return messages, assistant


def _ask_args(messages):
    for m in messages:
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                if (tc.get("function") or {}).get("name") == "ask_user":
                    return (tc.get("function") or {}).get("arguments")
    return None


def test_skip_hides_unanswered_ask_user_questions_and_choices_from_the_next_model_request():
    stored, assistant = _ask_history(result=_SKIP_8980)
    shown = hide_unanswered_ask_choices(stored)
    assert shown is not stored
    assert stored[1] is assistant
    assert "手绘线条插画" in _ask_args(stored)
    assert "这次需要交付哪些图" in _ask_args(stored)
    assert json.loads(stored[2]["content"])["skipped"] is True
    assert stored[2]["content"] == _SKIP_8980
    args = json.loads(_ask_args(shown))
    blob = json.dumps(args, ensure_ascii=False)
    for leak in _LEAKS:
        assert leak not in blob, leak
        assert leak not in _ask_args(shown)
    assert "questions" not in args
    assert "options" not in args
    assert "defaults" not in args
    assert "recommended" not in args
    assert args["allow_skip"] is True
    assert shown[1]["tool_calls"][0]["id"] == _ASK_ID
    assert shown[2]["content"] == _SKIP_8980
    assert shown[2]["tool_call_id"] == _ASK_ID


def test_timeout_unanswered_ask_user_also_hides_options_from_the_next_model_request():
    note = "the user did not answer; proceed conservatively or end the turn"
    stored, _ = _ask_history(result=json.dumps({"status": "expired", "note": note}, ensure_ascii=False))
    shown = hide_unanswered_ask_choices(stored)
    blob = _ask_args(shown)
    assert "手绘线条插画" not in blob
    assert "这次需要交付哪些图" not in blob
    assert '"defaults"' not in blob
    parsed = json.loads(blob)
    assert "questions" not in parsed
    assert "options" not in parsed
    assert json.loads(stored[2]["content"])["note"] == note


def test_answered_ask_user_keeps_options_so_selected_ids_still_resolve():
    result = json.dumps({
        "status": "answered", "selected": ["A"], "other_text": "",
        "answers": {"style": {"selected": ["A"]}, "color": {"selected": []}, "scope": {"selected": ["B"]}},
        "note": "user answered",
    }, ensure_ascii=False)
    stored, assistant = _ask_history(result=result)
    shown = hide_unanswered_ask_choices(stored)
    assert shown is stored
    assert "手绘线条插画" in _ask_args(shown)
    assert json.loads(_ask_args(shown))["questions"][2]["defaults"] == ["A", "B", "C"]


def test_open_ask_user_without_a_result_keeps_options():
    stored, _ = _ask_history(result=None)
    assert hide_unanswered_ask_choices(stored) is stored


def test_quote_plan_and_other_tools_are_not_stripped():
    stored, _ = _ask_history(result=_SKIP_8980)
    stored.append({"role": "assistant", "content": None, "tool_calls": [{
        "id": "q1", "type": "function",
        "function": {"name": "quote_plan", "arguments": '{"steps": [{"text": "袋正面主视觉（1:1）"}]}'},
    }]})
    stored.append({"role": "tool", "tool_call_id": "q1", "content": '{"ok": true}'})
    shown = hide_unanswered_ask_choices(stored)
    quote = shown[-2]["tool_calls"][0]["function"]["arguments"]
    assert "袋正面主视觉（1:1）" in quote
    assert "手绘线条插画" not in _ask_args(shown)


def test_compress_summary_of_a_skipped_ask_does_not_keep_options_or_defaults():
    stored, _ = _ask_history(result=_SKIP_8980)
    text = _summarize([stored[1:]])
    for leak in ("手绘线条插画", "米白牛皮纸", '["A", "B", "C"]', "defaults",
                 "这次需要交付哪些图", "栖木咖啡的视觉方向"):
        assert leak not in text, leak
    assert "ask_user" in text


# After Skip the plan and quote may use only the brief. The card below is shaped
# like the unanswered delivery question: option A is a combined recommended
# delivery, option B is a shelf shot with no ratio of its own.
_BRIEF = "栖木咖啡 QIMU COFFEE，250g 中度烘焙咖啡豆，自立拉链袋，面向 25–35 岁城市白领，温暖、自然、手作；无现成素材"
_ASK_DELIVERY = json.dumps({
    "questions": [{
        "id": "scope",
        "prompt": "这次需要交付哪些图？",
        "multi_select": True,
        "defaults": ["A", "B"],
        "options": [
            {"id": "A", "label": "正面主视觉 + 背面信息面", "description": "两张 3:4 袋面设计",
             "recommended": True},
            {"id": "B", "label": "货架效果图", "description": "袋子放在货架上的效果",
             "recommended": True},
            {"id": "C", "label": "背面信息版", "description": "背面：风味描述、冲煮建议、条码区"},
        ],
    }],
    "allow_skip": True,
}, ensure_ascii=False)
_PLAN_FROM_CARD = {
    "steps": [
        {"text": "确定包装方向：温暖自然手作、暖调大地色、正面主视觉", "status": "active"},
        {"text": "生成正面主视觉（3:4）", "status": "pending"},
        {"text": "生成背面信息版（3:4）", "status": "pending"},
        {"text": "生成场景/货架效果图（4:3）", "status": "pending"},
    ],
}
_PLAN_FROM_BRIEF = {
    "steps": [
        {"text": "按栖木咖啡的原话做温暖、自然、手作的自立拉链袋", "status": "active"},
    ],
}


def _delivery_history(*, result: str | None, plan=None, quote=None, brief: str = _BRIEF,
                      reasoning: str = ""):
    assistant = {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": _ASK_ID,
            "type": "function",
            "function": {"name": "ask_user", "arguments": _ASK_DELIVERY},
        }],
    }
    if reasoning:
        assistant["reasoning_content"] = reasoning
    messages = [{"role": "user", "content": brief}, assistant]
    if result is not None:
        messages.append({"role": "tool", "tool_call_id": _ASK_ID, "content": result})
    if plan is not None or quote is not None:
        calls = []
        if plan is not None:
            calls.append({
                "id": "plan1", "type": "function",
                "function": {"name": "update_plan", "arguments": json.dumps(plan, ensure_ascii=False)},
            })
        if quote is not None:
            calls.append({
                "id": "q1", "type": "function",
                "function": {"name": "quote_plan", "arguments": json.dumps(quote, ensure_ascii=False)},
            })
        messages.append({"role": "assistant", "content": None, "tool_calls": calls})
    return messages


def test_skip_refuses_plan_and_quote_that_reuse_unanswered_delivery_names_or_ratios():
    stored = _delivery_history(result=_SKIP_8980, plan=_PLAN_FROM_CARD, quote={
        "steps": [{"text": "生成场景/货架效果图（4:3）", "tool": "generate_image",
                   "arguments": {"prompt": "货架效果图", "ratio": "4:3"}}],
    })
    # Skip note in this history is the shared 8980 note; the card is the delivery card.
    stored[2]["content"] = _SKIP_8980
    assert unanswered_plan_refusal(stored, _PLAN_FROM_CARD, "zh")
    assert unanswered_plan_refusal(stored, {
        "steps": [{"text": "生成场景/货架效果图（4:3）", "status": "pending"}],
    }, "zh")
    # 4:3 is not in option B. It is still not in the brief.
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "4:3", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "货架效果图", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "生成正面主视觉（3:4）", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "生成背面信息版（3:4）", "status": "pending"}]}, "zh")
    note = unanswered_plan_refusal(stored, _PLAN_FROM_CARD, "zh")
    for leak in ("正面主视觉", "背面信息版", "货架效果图", "3:4", "4:3", "两张"):
        assert leak not in note, leak
    assert unanswered_plan_refusal(stored, _PLAN_FROM_BRIEF, "zh") == ""
    assert unanswered_plan_refusal(stored, {}, "zh") == ""


def test_output_lock_ratio_table_does_not_authorize_a_ratio_after_skip():
    from ComfyArt.bot.skill_output import run_hint
    hint = run_hint("packaging-design-director", _BRIEF)
    brief = (
        "Use the ComfyArt skill 'packaging-design-director' for this task: first call "
        "the comfyart MCP tool skill with action='read' and "
        "name='packaging-design-director', then follow those instructions.\n"
        + hint + "\n\n" + _BRIEF
    )
    stored = _delivery_history(result=_SKIP_8980, brief=brief)
    stored[2]["content"] = _SKIP_8980
    assert "3:4" in hint and "4:3" in hint
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "3:4", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, _PLAN_FROM_BRIEF, "zh") == ""


def test_a_ratio_the_brief_states_is_allowed_and_the_card_name_is_not():
    stored = _delivery_history(result=_SKIP_8980, brief=_BRIEF + "，要 3:4")
    stored[2]["content"] = _SKIP_8980
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "按原话用 3:4", "status": "pending"}]}, "zh") == ""
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "货架效果图", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "4:3", "status": "pending"}]}, "zh")


def test_timeout_also_refuses_a_plan_that_reuses_the_unanswered_card():
    note = "the user did not answer; proceed conservatively or end the turn"
    stored = _delivery_history(result=json.dumps({"status": "expired", "note": note}, ensure_ascii=False))
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "正面主视觉", "status": "pending"}]}, "en")


def test_answered_card_does_not_refuse_the_selected_delivery():
    result = json.dumps({
        "status": "answered", "selected": ["A"], "other_text": "",
        "answers": {"scope": {"selected": ["A"]}},
        "note": "user answered",
    }, ensure_ascii=False)
    stored = _delivery_history(result=result, plan=_PLAN_FROM_CARD)
    assert unanswered_plan_refusal(stored, _PLAN_FROM_CARD, "zh") == ""
    assert shield_unanswered_plan(stored) is stored


def test_open_card_does_not_refuse_a_plan():
    stored = _delivery_history(result=None, plan=_PLAN_FROM_CARD)
    assert unanswered_plan_refusal(stored, _PLAN_FROM_CARD, "zh") == ""
    assert shield_unanswered_plan(stored) is stored


def test_request_after_skip_drops_card_names_from_reasoning_and_from_plan_calls():
    reasoning = "推荐正面主视觉和货架效果图，背面信息版用 3:4，场景用 4:3"
    stored = _delivery_history(
        result=_SKIP_8980, plan=_PLAN_FROM_CARD, quote={"steps": [{
            "text": "生成场景/货架效果图（4:3）", "tool": "generate_image",
            "arguments": {"prompt": "货架效果图", "ratio": "4:3"},
        }]},
        reasoning=reasoning,
    )
    stored[2]["content"] = _SKIP_8980
    shown = hide_unanswered_ask_choices(shield_unanswered_plan(stored))
    blob = json.dumps(shown, ensure_ascii=False)
    for leak in ("正面主视觉", "背面信息版", "背面信息面", "货架效果图", "3:4", "4:3",
                 "两张 3:4 袋面设计", "这次需要交付哪些图"):
        assert leak not in blob, leak
    assert stored[1]["reasoning_content"] == reasoning
    assert "正面主视觉" in stored[3]["tool_calls"][0]["function"]["arguments"]
    assert stored[2]["content"] == _SKIP_8980
    assert stored[1]["tool_calls"][0]["id"] == _ASK_ID
    assert shown[1]["tool_calls"][0]["id"] == _ASK_ID
    assert shown[3]["tool_calls"][0]["id"] == "plan1"
    assert shown[3]["tool_calls"][0]["function"]["arguments"] == '{"steps":[]}'
    assert shown[3]["tool_calls"][1]["id"] == "q1"
    assert json.loads(shown[3]["tool_calls"][1]["function"]["arguments"]) == {"steps": []}


def test_request_keeps_a_plan_that_uses_only_the_brief():
    stored = _delivery_history(result=_SKIP_8980, plan=_PLAN_FROM_BRIEF, quote={
        "steps": [{"text": "按栖木咖啡的原话做温暖、自然、手作的自立拉链袋",
                   "tool": "generate_image", "arguments": {"prompt": "栖木咖啡 自立拉链袋 温暖 自然 手作"}}],
    })
    stored[2]["content"] = _SKIP_8980
    shown = shield_unanswered_plan(stored)
    assert "自立拉链袋" in shown[-1]["tool_calls"][0]["function"]["arguments"]
    assert "栖木咖啡" in shown[-1]["tool_calls"][1]["function"]["arguments"]
    assert unanswered_plan_refusal(stored, _PLAN_FROM_BRIEF, "zh") == ""


def test_hide_alone_still_does_not_strip_quote_plan():
    # Request shielding is separate. hide_unanswered_ask_choices still leaves quote_plan.
    stored, _ = _ask_history(result=_SKIP_8980)
    stored.append({"role": "assistant", "content": None, "tool_calls": [{
        "id": "q1", "type": "function",
        "function": {"name": "quote_plan", "arguments": '{"steps": [{"text": "袋正面主视觉（1:1）"}]}'},
    }]})
    shown = hide_unanswered_ask_choices(stored)
    assert "袋正面主视觉（1:1）" in shown[-1]["tool_calls"][0]["function"]["arguments"]


def test_summary_of_a_skipped_ask_does_not_keep_a_later_plan_that_copied_the_card():
    stored = _delivery_history(result=_SKIP_8980, plan=_PLAN_FROM_CARD)
    stored[2]["content"] = _SKIP_8980
    text = _summarize([stored[1:]])
    for leak in ("正面主视觉", "货架效果图", "背面信息版", "3:4", "4:3"):
        assert leak not in text, leak


def test_dispatch_refuses_the_plan_before_emitting_a_checklist_or_quote_card():
    text = (ROOT / "bot/local_llm.py").read_text(encoding="utf-8")
    assert "unanswered_plan_refusal" in text
    assert "guarded_unanswered_call" in text
    start = text.index("if not reject and guarded_unanswered_call(name):")
    window = text[start:start + 700]
    assert "plan_blocked = True" in window
    hold = text.index('elif any(it.get("plan_blocked") for it in parsed):')
    assert 'decision = "hold"' in text[hold:hold + 400]
    blocked = text.index('if it.get("plan_blocked"):')
    branch = text[blocked:text.index("else:", blocked)]
    assert "_emit_result" not in branch


_QUEUED_PROMPT = (
    'Product packaging design render: a stand-up coffee bean pouch with a zip-lock top, '
    'matte kraft-paper feel with a warm natural handmade look. Front of the pouch: '
    'a small hand-drawn tree-branch mark above the brand name "栖木咖啡".'
)


def test_skip_refuses_generate_image_that_reuses_an_unanswered_ratio_or_option_wording():
    from ComfyArt.bot.assistant_history import guarded_unanswered_call
    stored = _delivery_history(result=_SKIP_8980)
    stored[2]["content"] = _SKIP_8980
    assert guarded_unanswered_call("generate_image")
    assert guarded_unanswered_call("edit_image")
    assert not guarded_unanswered_call("ask_user")
    ratio_call = {"prompt": _QUEUED_PROMPT, "ratio": "3:4", "skill": "packaging-design-director"}
    wording_call = {"prompt": "自立拉链袋，米白牛皮纸，手绘线稿插画", "skill": "packaging-design-director"}
    # The live card's option A is the style line; a sibling edit must not bypass either.
    style = {
        "questions": [{
            "id": "style",
            "prompt": "视觉方向？",
            "options": [
                {"id": "A", "label": "自然手作 · 米白牛皮纸 / 手绘线稿插画", "recommended": True},
                {"id": "D", "label": "侧面/细节特写（3:4）"},
            ],
        }],
        "allow_skip": True,
    }
    styled = _delivery_history(result=_SKIP_8980)
    styled[1]["tool_calls"][0]["function"]["arguments"] = json.dumps(style, ensure_ascii=False)
    styled[2]["content"] = _SKIP_8980
    assert unanswered_plan_refusal(stored, ratio_call, "zh")
    assert unanswered_plan_refusal(styled, wording_call, "zh")
    assert unanswered_plan_refusal(styled, {"prompt": "细节", "ratio": "3:4"}, "zh")
    assert unanswered_plan_refusal(styled, {
        "prompt": "栖木咖啡 自立拉链袋 温暖 自然 手作",
    }, "zh") == ""
    note = unanswered_plan_refusal(styled, wording_call, "zh")
    for leak in ("米白牛皮纸", "手绘", "kraft", "3:4"):
        assert leak not in note
    # Request copy must not keep the queued prompt for the next turn. Stored args stay.
    queued = _delivery_history(result=_SKIP_8980)
    queued[2]["content"] = _SKIP_8980
    queued.append({"role": "assistant", "content": None, "tool_calls": [{
        "id": "g1", "type": "function",
        "function": {"name": "generate_image", "arguments": json.dumps(ratio_call, ensure_ascii=False)},
    }]})
    shown = shield_unanswered_plan(queued)
    assert shown[-1]["tool_calls"][0]["id"] == "g1"
    assert json.loads(shown[-1]["tool_calls"][0]["function"]["arguments"]) == {}
    assert "kraft-paper" in queued[-1]["tool_calls"][0]["function"]["arguments"]
    assert queued[-1]["tool_calls"][0]["id"] == "g1"


def test_face_and_shelf_synonyms_are_refused_without_a_ratio():
    card = {
        "questions": [{
            "id": "scope",
            "prompt": "交付哪些？",
            "options": [
                {"id": "A", "label": "正面主视觉 + 背面信息面"},
                {"id": "B", "label": "货架场景效果图"},
            ],
        }],
        "allow_skip": True,
    }
    stored = _delivery_history(result=_SKIP_8980)
    stored[1]["tool_calls"][0]["function"]["arguments"] = json.dumps(card, ensure_ascii=False)
    stored[2]["content"] = _SKIP_8980
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "背面信息版", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, {"prompt": "只写背面信息版"}, "zh")
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "场景/货架效果图", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, {"prompt": "场景/货架效果图"}, "zh")
    # The other order is the same name.
    flipped = {
        "questions": [{
            "id": "scope",
            "prompt": "交付哪些？",
            "options": [{"id": "B", "label": "场景/货架效果图"}],
        }],
        "allow_skip": True,
    }
    other = _delivery_history(result=_SKIP_8980)
    other[1]["tool_calls"][0]["function"]["arguments"] = json.dumps(flipped, ensure_ascii=False)
    other[2]["content"] = _SKIP_8980
    assert unanswered_plan_refusal(other, {"steps": [{"text": "货架场景效果图", "status": "pending"}]}, "zh")


def test_parenthetical_label_core_and_enumerated_description_are_refused():
    """Live Skip rewrite: ratios were gone, but the core name and one listed
    description phrase remained. Parentheses are an annotation, not part of
    the name. 、 joins description items. Spaces and ratio colons do not."""
    card = {
        "questions": [{
            "id": "scope",
            "prompt": "这次需要交付哪些图？",
            "options": [
                {"id": "A", "label": "正面主视觉", "description": "两张 3:4 袋面设计"},
                {"id": "B", "label": "背面信息版（标签/说明）", "description": "风味描述、冲煮建议"},
            ],
        }],
        "allow_skip": True,
    }
    stored = _delivery_history(result=_SKIP_8980)
    stored[1]["tool_calls"][0]["function"]["arguments"] = json.dumps(card, ensure_ascii=False)
    stored[2]["content"] = _SKIP_8980
    live_plan = {"steps": [
        {"text": "第 1 步：栖木咖啡 250g 自立拉链袋主视觉（正面袋型效果）", "status": "pending"},
        {"text": "第 2 步：同一包装的背面信息面（风味、产地、冲煮建议）", "status": "pending"},
        {"text": "第 3 步：包装在真实场景中的陈列效果", "status": "pending"},
    ]}
    assert unanswered_plan_refusal(stored, live_plan, "zh")
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "背面信息面", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "冲煮建议", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, {"steps": [{
        "text": "背面信息面", "tool": "generate_image", "arguments": {"prompt": "冲煮建议"},
    }]}, "zh")
    assert unanswered_plan_refusal(stored, {"prompt": "只写冲煮建议"}, "zh")
    bag = {"steps": [{"text": "按原话做栖木咖啡自立拉链袋的袋面设计", "status": "pending"}]}
    bag_image = {"prompt": "栖木咖啡自立拉链袋的袋面设计，温暖、自然、手作"}
    assert unanswered_plan_refusal(stored, bag, "zh") == ""
    assert unanswered_plan_refusal(stored, bag_image, "zh") == ""
    assert unanswered_plan_refusal(stored, {"prompt": _QUEUED_PROMPT, "ratio": "3:4"}, "zh")


def test_english_card_aliases_and_slash_description_items_are_refused():
    card = {
        "questions": [{
            "id": "style",
            "prompt": "视觉与信息？",
            "options": [
                {"id": "A", "label": "自然手作", "description": "米白牛皮纸 / 手绘线稿插画"},
                {"id": "B", "label": "信息", "description": "风味/冲煮/信息排版"},
                {"id": "C", "label": "袋面", "description": "两张 3:4 袋面设计"},
            ],
        }],
        "allow_skip": True,
    }
    stored = _delivery_history(result=_SKIP_8980)
    stored[1]["tool_calls"][0]["function"]["arguments"] = json.dumps(card, ensure_ascii=False)
    stored[2]["content"] = _SKIP_8980
    kraft = {"steps": [{"text": "matte kraft-paper pouch, no ratio", "status": "pending"}]}
    drawn = {"steps": [{"text": "a hand-drawn branch mark", "tool": "generate_image",
                        "arguments": {"prompt": "hand-drawn"}}]}
    image = {"prompt": "matte kraft-paper feel, a small hand-drawn mark", "skill": "packaging-design-director"}
    assert unanswered_plan_refusal(stored, kraft, "zh")
    assert unanswered_plan_refusal(stored, drawn, "zh")
    assert unanswered_plan_refusal(stored, image, "zh")
    assert unanswered_plan_refusal(stored, {"prompt": "手绘线稿插画"}, "zh")
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "风味", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, {"steps": [{"text": "冲煮", "status": "pending"}]}, "zh")
    assert unanswered_plan_refusal(stored, {"prompt": "冲煮"}, "zh")
    bag = {"steps": [{"text": "按原话做栖木咖啡自立拉链袋的袋面设计", "status": "pending"}]}
    assert unanswered_plan_refusal(stored, bag, "zh") == ""
    assert unanswered_plan_refusal(stored, {"prompt": "栖木咖啡自立拉链袋的袋面设计"}, "zh") == ""
    assert unanswered_plan_refusal(stored, {}, "zh") == ""
    assert unanswered_plan_refusal(stored, {"prompt": ""}, "zh") == ""
    # The English words are not a standing ban. They attach only when the card has the term.
    plain = {
        "questions": [{
            "id": "scope",
            "prompt": "交付？",
            "options": [{"id": "A", "label": "正面主视觉"}],
        }],
        "allow_skip": True,
    }
    other = _delivery_history(result=_SKIP_8980)
    other[1]["tool_calls"][0]["function"]["arguments"] = json.dumps(plain, ensure_ascii=False)
    other[2]["content"] = _SKIP_8980
    assert unanswered_plan_refusal(other, image, "zh") == ""


def test_post_skip_guidance_restates_the_brief_and_allows_a_generic_picture():
    """After Skip the model sees the tool-result note and, if a plan is refused,
    the rewrite hint. Both say the approved plan only restates the brief.
    包装图 / 包装画面 are generic and allowed. The hint does not name a
    synonym face, and the matcher is not asked to refuse one."""
    from ComfyArt.api import bot_asks
    note = bot_asks.skip_note()
    for word in ("brand", "weight", "bag type", "audience", "tone",
                 "包装图", "包装画面", "delivery face", "front, back, or scene"):
        assert word in note, word
    assert "包装正面" not in note and "袋子正面" not in note

    stored = _delivery_history(result=_SKIP_8980, plan=_PLAN_FROM_CARD)
    stored[2]["content"] = _SKIP_8980
    zh = unanswered_plan_refusal(stored, _PLAN_FROM_CARD, "zh")
    en = unanswered_plan_refusal(stored, _PLAN_FROM_CARD, "en")
    assert zh and en
    for word in ("品牌", "克重", "袋型", "受众", "调性", "包装图", "包装画面", "交付面"):
        assert word in zh, word
    assert "不要另造原话里没有的正面、背面或场景交付" in zh
    for word in ("brand", "weight", "bag type", "audience", "tone",
                 "包装图", "包装画面", "delivery face", "front, back, or scene"):
        assert word in en, word
    for hint in (zh, en):
        assert "包装正面" not in hint and "袋子正面" not in hint
        assert "正面主视觉" not in hint
    generic = {"steps": [{
        "text": "按原话做栖木咖啡 250g 自立拉链袋的包装图，面向城市白领，温暖自然手作",
        "status": "pending",
    }]}
    picture = {"steps": [{"text": "栖木咖啡的包装画面，温暖、自然、手作", "status": "pending"}]}
    assert unanswered_plan_refusal(stored, generic, "zh") == ""
    assert unanswered_plan_refusal(stored, picture, "zh") == ""
    assert unanswered_plan_refusal(stored, {"steps": []}, "zh") == ""
    assert unanswered_plan_refusal(stored, {}, "zh") == ""


def test_description_fragment_does_not_refuse_a_brief_only_bag_face_plan():
    stored = _delivery_history(result=_SKIP_8980)
    stored[2]["content"] = _SKIP_8980
    brief_plan = {"steps": [{
        "text": "按栖木咖啡的原话做自立拉链袋的袋面设计，温暖、自然、手作",
        "status": "pending",
    }]}
    brief_image = {"prompt": "栖木咖啡自立拉链袋的袋面，温暖自然手作，无现成素材"}
    assert unanswered_plan_refusal(stored, brief_plan, "zh") == ""
    assert unanswered_plan_refusal(stored, brief_image, "zh") == ""
    assert unanswered_plan_refusal(stored, _PLAN_FROM_BRIEF, "zh") == ""


# Isolation: a quote_plan argument string that does not parse (trailing `}`)
# was collapsed to {} and approved, because an empty quote is allowed after Skip.
_ISOLATION_BRIEF = "生成栖木咖啡 QIMU COFFEE 250g 中度焙烘咖啡豆自立拉链袋包装图"
_ISOLATION_QUOTE = (
    '{"steps":[{"text":"matte kraft-paper-like surface","tool":"generate_image",'
    '"arguments":{"prompt":"matte kraft-paper-like surface","ratio":"3:4"}}]}'
    "}"
)
_BRIEF_ONLY_BROKEN = '{"steps":[{"text":"' + _ISOLATION_BRIEF + '"}]}' + "}"
_APPROVED_QUOTE = '{"ok": true, "start": true}'
_QUOTE_CALL = "call_00_vSeBJ1q8BSKbVd1d95fU7873"


def _isolation_history():
    stored, _ = _ask_history(result=_SKIP_8980)
    stored[0] = {**stored[0], "content": _ISOLATION_BRIEF}
    return stored


def _tool_call(name, arguments, call_id=_QUOTE_CALL):
    return [{"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}]


def _tool_text(messages, call_id):
    return next(m["content"] for m in messages if m.get("role") == "tool" and m.get("tool_call_id") == call_id)


async def _dispatch_calls(monkeypatch, messages, tool_calls):
    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
    quoted = []

    async def fake_quote(steps, _lang):
        quoted.append(list(steps) if isinstance(steps, list) else steps)
        return None

    async def fake_mcp(item, **_kwargs):
        return [{"role": "tool", "tool_call_id": item["id"] or item["name"], "content": "ran"}]

    monkeypatch.setattr(provider, "_quote_steps", fake_quote)
    monkeypatch.setattr(provider, "_emit_mcp", fake_mcp)
    events = []

    async def emit(ev):
        events.append(ev)

    await provider._dispatch_tools(
        tool_calls, session=None,
        turn=TurnRequest(chat_id="c", user_text=_ISOLATION_BRIEF, lang="zh"),
        emit=emit, handle=TurnHandle(), messages=messages, done=[], lang="zh",
        skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": None},
        gate=_PlanGate("c"), usage=None, llm_model="m",
    )
    return events, quoted


def test_unparsed_quote_text_is_scanned_and_is_not_an_empty_object():
    stored = _isolation_history()
    for raw in (_ISOLATION_QUOTE, _BRIEF_ONLY_BROKEN, "{}}"):
        with pytest.raises(json.JSONDecodeError):
            json.loads(raw)
    failure = {"prompt": "matte kraft-paper-like surface", "ratio": "3:4"}
    scanned = unanswered_plan_refusal(stored, {}, "zh", raw=_ISOLATION_QUOTE)
    assert scanned and scanned == unanswered_plan_refusal(stored, failure, "zh")
    assert "3:4" not in scanned and "kraft" not in scanned
    assert "包装正面" not in scanned and "袋子正面" not in scanned
    # A real empty object, and a brief-only object, stay allowed.
    assert unanswered_plan_refusal(stored, {}, "zh") == ""
    assert unanswered_plan_refusal(stored, {"steps": []}, "zh") == ""
    assert unanswered_plan_refusal(stored, {"prompt": ""}, "zh") == ""
    assert unanswered_plan_refusal(stored, {"steps": [{"text": _ISOLATION_BRIEF}]}, "zh") == ""
    # The same brief with a trailing brace, and a bare extra brace, are not {}.
    for raw in (_BRIEF_ONLY_BROKEN, "{}}"):
        note = unanswered_plan_refusal(stored, {}, "zh", raw=raw)
        assert note and note != scanned
        assert "包装正面" not in note and "袋子正面" not in note
    string_form = json.dumps("matte kraft-paper-like surface 3:4")
    assert isinstance(json.loads(string_form), str)
    assert unanswered_plan_refusal(stored, {}, "zh", raw=string_form) == scanned
    assert unanswered_plan_refusal(
        stored, {"steps": [{"text": "matte kraft-paper-like surface 3:4"}]}, "zh") == scanned


async def test_unparsed_quote_plan_is_refused_and_not_approved(monkeypatch):
    cases = (
        _ISOLATION_QUOTE,
        _BRIEF_ONLY_BROKEN,
        "{}}",
        json.dumps("matte kraft-paper-like surface 3:4"),
    )
    for raw in cases:
        stored = _isolation_history()
        calls = _tool_call("quote_plan", raw)
        events, quoted = await _dispatch_calls(monkeypatch, stored, calls)
        result = _tool_text(stored, _QUOTE_CALL)
        assert result == unanswered_plan_refusal(_isolation_history(), {}, "zh", raw=raw)
        assert _APPROVED_QUOTE not in result
        assert '"start": true' not in result and '"ok": true' not in result
        assert quoted == []
        assert not any(_APPROVED_QUOTE in (getattr(e, "text", "") or "") for e in events)
        assert calls[0]["function"]["arguments"] == raw


async def test_object_form_refusal_and_empty_objects_still_hold(monkeypatch):
    stored = _isolation_history()
    body = {"steps": [{"text": "matte kraft-paper-like surface", "arguments": {"ratio": "3:4"}}]}
    calls = _tool_call("quote_plan", json.dumps(body, ensure_ascii=False))
    _events, quoted = await _dispatch_calls(monkeypatch, stored, calls)
    result = _tool_text(stored, _QUOTE_CALL)
    assert result == unanswered_plan_refusal(_isolation_history(), body, "zh")
    assert _APPROVED_QUOTE not in result
    assert quoted == []

    image = {"prompt": "matte kraft-paper-like surface", "ratio": "3:4"}
    stored = _isolation_history()
    calls = _tool_call("generate_image", json.dumps(image, ensure_ascii=False), "g-bad")
    _events, quoted = await _dispatch_calls(monkeypatch, stored, calls)
    assert _tool_text(stored, "g-bad") == unanswered_plan_refusal(_isolation_history(), image, "zh")
    assert quoted == []

    for arguments in ('{"steps":[]}', "{}"):
        stored = _isolation_history()
        calls = _tool_call("quote_plan", arguments)
        events, quoted = await _dispatch_calls(monkeypatch, stored, calls)
        assert _tool_text(stored, _QUOTE_CALL) == _APPROVED_QUOTE
        assert quoted == [[]]
        assert any(e.t == "tool_result" and e.text == _APPROVED_QUOTE for e in events)

    stored = _isolation_history()
    calls = _tool_call("generate_image", "{}", "g-empty")
    _events, _quoted = await _dispatch_calls(monkeypatch, stored, calls)
    assert _tool_text(stored, "g-empty") == "ran"
