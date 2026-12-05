"""#1133 (#911 #42): ppt-visual plaza direct entry, zero-preselect ask_user, one 3:4 product hero.

The old cover/section/compare presets and the 3-call provisional pack are gone.
The 16:9 cover form is retired. Turn 1 is a dynamic ask_user (allow_other on every
question, nothing preselected, no recommendation mark). After submit, the plan step
is 产品主视觉定调: one 3:4 product hero with no title, text, or layout frame, then stop.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ComfyArt.bot import skill_output as so

ROOT = Path(__file__).resolve().parents[1]
SKILLS_TS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
SID = "ppt-visual"
ZH_NAME = "高级感 PPT 视觉"
EN_NAME = "Premium PPT Visual"
# api/auto_models.json is frozen for this card (same bytes as the clothing-swap pin).
AUTO_MODELS_SHA256 = "30d65b166118787ca918d090c7cd510e4baa7cf931dc58e414cb1564f231a944"


def _entry() -> str:
    start = SKILLS_TS.index("{ id: 'ppt-visual',")
    end = SKILLS_TS.index("\n  { id: ", start + 1)
    return SKILLS_TS[start:end]


def _instructions() -> str:
    m = re.search(r"instructions:\s*'((?:\\'|[^'])*)'", _entry())
    assert m, "missing ppt-visual instructions"
    return m.group(1)


def test_output_contract_is_one_3_4_agent_plan_hero():
    assert SID not in so.TYPE_OUTPUTS_982
    assert SID not in so.PROVISIONAL_982
    assert SID not in so.CALL_PLAN_SKILLS
    assert SID not in so.VIDEO_SKILLS
    row = so.OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (1536, 2048, "3:4", 1)
    assert row["media"] == "image"
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ask_allow_other"] is True
    assert row["ratio_pixels"] is so.AGENT_PLAN_RATIO_PIXELS
    assert row["ratio_pixels"]["3:4"] == (1536, 2048)
    assert "calls" not in row and "provisional" not in row
    assert SID in row["names"] and ZH_NAME in row["names"] and EN_NAME in row["names"]
    # User text must not steer this frame. 3:4 pixels stay on the row / ratio_pixels.
    assert SID not in so.USER_RATIOS


def test_frontend_skill_output_matches_the_agent_plan_row():
    m = re.search(rf"'{SID}':\s*\{{([^}}]+)\}}", SKILLS_TS)
    assert m, "missing SKILL_OUTPUT entry"
    body = m.group(1)
    assert "width: 1536" in body and "height: 2048" in body
    assert "ratio: '3:4'" in body and "images: 1" in body
    assert "media: 'image'" in body
    assert "agent_plan: true" in body and "no_placeholder_quote: true" in body
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in body
    assert "calls:" not in body and "provisional:" not in body
    assert "optional brand or product reference; pass via refs when provided" in body


def test_plaza_direct_entry_drops_the_three_presets():
    entry = _entry()
    assert "plazaComposerDefault: true" in entry
    assert entry.index("plazaComposerDefault: true") < entry.index("inputs:")
    assert "inputs: REF_CARD_INPUTS_687" in entry
    assert "NEARMISS_INPUTS" not in entry
    assert "presets:" not in entry
    for preset in ("P('cover'", "P('section'", "P('compare'"):
        assert preset not in entry
    assert "cover: cover673('ppt-visual')" in entry
    assert "examples: ex673('ppt-visual', [1])" in entry
    assert "featured: feat673('ppt-visual', [1, 2])" in entry
    assert "category: 'website'" in entry
    assert "video:" not in entry.split("inputs:", 1)[0]


def test_turn1_is_dynamic_zero_preselect_then_one_product_hero():
    instr = _instructions()
    low = instr.lower()
    assert "ask_user" in low
    assert "allow_other" in low
    assert "nothing preselected" in low
    assert "before any quote_plan or generate_image" in low
    assert "quote_plan" in low and "generate_image" in low and "wait_generation" in low
    assert "3:4" in instr
    assert "16:9" not in instr
    assert "产品主视觉定调" in instr
    assert "do not name it 封面" in low
    assert STYLE_MARK in instr
    assert "never mark an option" not in low
    assert "(recommended)" not in low
    assert "no title" in low and "no on-image text" in low and "no layout frame" in low
    assert "do not generate video" in low and "do not continue automatically" in low
    assert "refs" in low and "ref_modes" in low
    assert "watermark" in low
    # pixels and model names stay out of the prompt; the Output lock table supplies size
    for banned in ("2048", "1152", "1536", "lovart", "seedream", "nano-banana", "qwen-image", "flux", "gpt-image"):
        assert banned not in low, banned
    assert "do not hardcode fixed question copy" in low


# Issue #1133 acceptance text. It names a 16:9 cover; that ratio is for later pages.
LOCKED_16_9 = (
    "为原创声学硬件品牌「AURA·K」的新品发布会准备一套 16:9 高级感 PPT 视觉，"
    "包含封面页、章节过渡页和核心参数对比页，请先和我确认视觉风格、配色基调、页数范围与版式重点再开始画"
)
STYLE_MARK = (
    "On the style-direction question only, append （推荐） to the first option label; still preselect nothing."
)
FIRST_FRAME = (
    "The first frame is always a 3:4 product key visual. "
    "Any ratio named in the brief applies to later page frames, not to this one."
)


def _mock_model_quote(instructions: str, brief: str) -> dict:
    """Offline stand-in. It follows the template sentence and never calls a provider."""
    text = instructions.replace("\\n", "\n")
    assert FIRST_FRAME in text
    assert "16:9" in brief
    return {"skill": SID, "prompt": "product hero", "count": 1, "ratio": "3:4"}


def test_template_locks_the_first_frame_to_3_4():
    instr = _instructions()
    assert FIRST_FRAME in instr.replace("\\n", "\n")
    assert "when the user named none, use 3:4" not in instr.lower()
    assert "when the user named a ratio from the output lock table, use that ratio" not in instr.lower()
    quote = _mock_model_quote(instr, LOCKED_16_9)
    assert quote["count"] == 1 and quote["ratio"] == "3:4"
    out = so.apply_generate(dict(quote), SID, user_text=LOCKED_16_9)
    assert (out["width"], out["height"], out["ratio"], out["count"]) == (1536, 2048, "3:4", 1)
    assert out["ratio"] != "16:9"


async def test_mock_model_quotes_one_3_4_frame_when_the_brief_names_16_9():
    from ComfyArt.bot import plan_quote as pq

    quote = _mock_model_quote(_instructions(), LOCKED_16_9)

    async def _pricer(_model: str, _params: dict):
        return 0.09

    async def _models(_kind: str):
        return [("mock/image", 0.09)]

    card = await pq.build_quote(
        [{"tool": "generate_image", "arguments": quote}],
        "zh",
        threshold=0.0,
        pricer=_pricer,
        models_for=_models,
        active_skill=SID,
    )
    assert card is not None and card.ask is True
    assert len(card.lines) == 1
    out = so.apply_generate(dict(quote), SID, user_text=LOCKED_16_9)
    assert (out["width"], out["height"], out["ratio"], out["count"]) == (1536, 2048, "3:4", 1)


POSE = (
    "The product stands upright at eye level, centered, on a dark floor with a soft reflection "
    "and generous empty margin; no tilt, no floating three-quarter angle unless the user asks for it."
)
_NO_ASK = (
    "do not ask about product form, camera angle, floating, a three-quarter view, "
    "or layout as product placement"
)


def test_first_card_covers_lovart_topics_without_angle_or_product_form():
    instr = _instructions().replace("\\n", "\n")
    low = instr.lower()
    assert POSE in instr
    for topic in ("style direction", "color palette", "page-count range"):
        assert topic in low
    assert _NO_ASK in low
    assert "how the product should be shown" not in low
    assert "A. " not in instr and "B. " not in instr and "C. " not in instr


Q4 = (
    "Q4 asks where the comparison data comes from: placeholder values, "
    "real values the user provides, or a framework with no numbers."
)


def test_q4_asks_where_comparison_data_comes_from():
    instr = _instructions()
    assert Q4 in instr
    assert "how the data is presented" not in instr.lower()


def test_flare_3_4_wire_payload_maps_1536x2048_without_inventing_pixels():
    """Flare's schema has no size/width/height. 1536x2048 is the row we hand it.

    build_payload can only send aspect_ratio plus a resolution tier. 1664x2224 is
    the provider's native 2k 3:4 file, not a size this payload contains.
    """
    import asyncio
    import json

    from ComfyArt.api.wavespeed import _schema, build_payload
    from ComfyArt.api.mcp_tools.canvas import select_model

    catalog = json.loads((ROOT / "tests/fixtures/wavespeed_catalog_subset.json").read_text())
    args = so.apply_generate(
        {"skill": SID, "prompt": "product hero", "ratio": "3:4", "count": 1}, SID,
    )
    assert (args["width"], args["height"], args["ratio"]) == (1536, 2048, "3:4")
    choice = select_model("generate_image", args, catalog=catalog)
    assert choice["model"] == "openai/gpt-image-2.6-flare/text-to-image"
    assert choice["auto"] is True
    schema = _schema(catalog[choice["model"]])
    props = schema.get("properties") or {}
    assert "size" not in props and "width" not in props and "height" not in props
    payload = asyncio.run(build_payload(None, schema, {
        "prompt": args["prompt"], "width": args["width"], "height": args["height"],
        "ratio": args["ratio"],
    }, choice["model"]))
    assert payload["aspect_ratio"] == "3:4"
    assert payload["resolution"] == "2k"
    assert "size" not in payload and "width" not in payload and "height" not in payload
    blob = json.dumps(payload)
    assert "1536" not in blob and "2048" not in blob
    assert "1664" not in blob and "2224" not in blob


def test_u7_locked_16_9_text_does_not_steer_this_frame():
    assert "16:9" in LOCKED_16_9
    hint = so.run_hint(SID, user_text=LOCKED_16_9)
    assert "ratio=16:9" not in hint
    out = so.apply_generate(
        {"skill": SID, "prompt": "product hero", "ratio": "3:4"},
        SID,
        user_text=LOCKED_16_9,
    )
    assert (out["width"], out["height"], out["ratio"]) == (1536, 2048, "3:4")


def test_quote_and_generate_one_3_4_hero_and_stop():
    hint = so.run_hint(SID, user_text="先出产品主视觉")
    assert "no template selected" in hint
    assert "3:4" in hint
    assert "deliver exactly 3" not in hint
    assert "PROVISIONAL" not in hint
    bare = so.apply_generate({"skill": SID, "prompt": "hero"}, SID)
    assert "width" not in bare and "height" not in bare and bare.get("count") == 1
    out = so.apply_generate({"skill": SID, "prompt": "hero", "ratio": "3:4", "count": 3}, SID)
    assert (out["width"], out["height"], out["ratio"], out["count"]) == (1536, 2048, "3:4", 1)
    assert out["size_lock"] is True
    visible = so.agent_visible_output(so.OUTPUTS[SID], "")
    assert "width" not in visible and "images" not in visible
    assert visible["ratio_pixels"] == list(so.AGENT_PLAN_RATIO_PIXELS)
    assert visible["media"] == "image"


def test_ask_allow_other_strips_preselect_on_every_question():
    from ComfyArt.api import bot_asks

    raw = {
        "questions": [
            {
                "id": "style",
                "prompt": "视觉风格方向？",
                "allow_other": False,
                "defaults": ["navy"],
                "options": [
                    {"id": "navy", "label": "午夜深蓝（推荐）"},
                    {"id": "other", "label": "其他"},
                ],
            },
            {
                "id": "pages",
                "prompt": "首张定调页？",
                "options": [
                    {"id": "cover", "label": "封面 (Recommended)"},
                    {"id": "section", "label": "章节页"},
                ],
            },
        ]
    }
    out = so.strip_ask_preselect(raw, SID)
    blob = json.dumps(out, ensure_ascii=False)
    assert "午夜深蓝（推荐）" in blob and "封面 (Recommended)" in blob
    assert "defaults" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])


def test_ppt_visual_keeps_recommended_mark_and_clears_preselect():
    raw = {
        "questions": [{
            "id": "style",
            "prompt": "风格方向？",
            "defaults": ["navy"],
            "preselect": True,
            "options": [
                {"id": "navy", "label": "午夜深蓝（推荐）", "recommended": True},
                {"id": "ink", "label": "水墨 (Recommended)"},
            ],
        }]
    }
    assert so.OUTPUTS[SID]["ask_keep_recommended"] is True
    out = so.strip_ask_preselect(raw, SID)
    question = out["questions"][0]
    assert question["options"][0]["label"] == "午夜深蓝（推荐）"
    assert question["options"][1]["label"] == "水墨 (Recommended)"
    assert "recommended" not in question["options"][0]
    assert "defaults" not in question and "preselect" not in question
    assert question["allow_other"] is True


def test_animated_poster_without_the_field_still_strips_recommended(monkeypatch):
    """animated-poster has no ask_keep_recommended. Its typed row is not an open card,
    so this gives it ask_allow_other and leaves the keep field unset. The mark is stripped."""
    sid = "animated-poster"
    row = dict(so.OUTPUTS[sid])
    assert "ask_keep_recommended" not in row
    row["agent_plan"] = True
    row["ask_allow_other"] = True
    outputs = dict(so.OUTPUTS)
    outputs[sid] = row
    monkeypatch.setattr(so, "OUTPUTS", outputs)
    raw = {
        "questions": [{
            "id": "style",
            "prompt": "风格方向？",
            "defaults": ["a"],
            "options": [
                {"id": "a", "label": "方向（推荐）", "recommended": True},
                {"id": "b", "label": "方向 (Recommended)"},
            ],
        }]
    }
    out = so.strip_ask_preselect(raw, sid)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob
    assert out["questions"][0]["allow_other"] is True
    assert "defaults" not in out["questions"][0]
    assert "recommended" not in out["questions"][0]["options"][0]


def test_locale_pins_and_auto_models_stay():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.pptVisual"] == ZH_NAME
    assert en["skills.pptVisual"] == EN_NAME
    assert zh["skills.desc.ppt-visual"] == "模块化演示稿视觉与风格库"
    assert en["skills.desc.ppt-visual"] == "Modular deck visuals with a shared style library"
    assert zh["skills.cat.ppt-visual"] == "网站"
    assert en["skills.cat.ppt-visual"] == "Website"
    digest = hashlib.sha256((ROOT / "api/auto_models.json").read_bytes()).hexdigest()
    assert digest == AUTO_MODELS_SHA256
