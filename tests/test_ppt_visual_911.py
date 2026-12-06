"""#1133 (#911 #42): ppt-visual plaza direct entry, zero-preselect ask_user, one 16:9 cover.

The old cover/section/compare presets and the 3-call provisional pack are gone.
Turn 1 is a dynamic ask_user (allow_other on every question, nothing preselected).
After submit, quote and generate exactly one 16:9 cover, then stop.
"""
from __future__ import annotations

import hashlib
import json
import re
from io import BytesIO
from pathlib import Path

from PIL import Image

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


def test_output_contract_is_one_16_9_agent_plan_cover():
    assert SID not in so.TYPE_OUTPUTS_982
    assert SID not in so.PROVISIONAL_982
    assert SID not in so.CALL_PLAN_SKILLS
    assert SID not in so.VIDEO_SKILLS
    row = so.OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1152, "16:9", 1)
    assert row["media"] == "image"
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ask_allow_other"] is True
    assert not row.get("ask_keep_recommended")
    assert row["ratio_pixels"] is so.AGENT_PLAN_RATIO_PIXELS
    assert row["ratio_pixels"]["16:9"] == (2048, 1152)
    assert "calls" not in row and "provisional" not in row
    assert SID in row["names"] and ZH_NAME in row["names"] and EN_NAME in row["names"]
    assert so.USER_RATIOS[SID] == so.TYPED_USER_RATIOS_994


def test_frontend_skill_output_matches_the_agent_plan_row():
    m = re.search(rf"'{SID}':\s*\{{([^}}]+)\}}", SKILLS_TS)
    assert m, "missing SKILL_OUTPUT entry"
    body = m.group(1)
    assert "width: 2048" in body and "height: 1152" in body
    assert "ratio: '16:9'" in body and "images: 1" in body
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


def test_turn1_is_dynamic_zero_preselect_then_one_cover():
    instr = _instructions()
    low = instr.lower()
    assert "ask_user" in low
    assert "allow_other" in low
    assert "nothing preselected" in low or "zero preselect" in low
    assert "never call quote_plan or generate_image" in low or "before any quote_plan or generate_image" in low
    assert "quote_plan" in low and "generate_image" in low and "wait_generation" in low
    assert "count 1" in low and "16:9" in low
    assert "3-slide" in low or "3 slide" in low
    assert "3:4" in low
    assert "refs" in low and "ref_modes" in low
    assert "editorial grid" in low and "negative space" in low
    assert "midnight navy" in low and "cobalt" in low
    assert "watermark" in low
    # pixels and model names stay out of the prompt; the Output lock table supplies size
    for banned in ("2048", "1152", "1536", "lovart", "seedream", "nano-banana", "qwen-image", "flux", "gpt-image"):
        assert banned not in low, banned
    assert "do not hardcode fixed question copy" in low
    assert "one card with four questions" not in low
    assert "when the brief includes a comparison page" in low
    assert "if the source is still unclear" in low
    assert "never mark an option recommended" in low
    assert "short title plus subtitle rendered accurately inside quotes" in low
    assert "do not generate video" in low and "do not continue automatically" in low


def test_quote_and_generate_one_16_9_cover_and_stop():
    hint = so.run_hint(SID, user_text="做一张演示封面")
    assert "no template selected" in hint
    assert "16:9" in hint
    assert "deliver exactly 3" not in hint
    assert "PROVISIONAL" not in hint
    bare = so.apply_generate({"skill": SID, "prompt": "cover"}, SID)
    assert "width" not in bare and "height" not in bare and bare.get("count") == 1
    out = so.apply_generate({"skill": SID, "prompt": "cover", "ratio": "16:9", "count": 3}, SID)
    assert (out["width"], out["height"], out["ratio"], out["count"]) == (2048, 1152, "16:9", 1)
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
                "preselect": True,
                "options": [
                    {"id": "navy", "label": "午夜深蓝（推荐）", "recommended": True},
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
    assert "推荐" not in blob and "Recommended" not in blob
    assert "recommended" not in blob and "defaults" not in blob and "preselect" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])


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

AURA_BRIEF = (
    "为原创声学硬件品牌「AURA·K」的新品发布会准备一套 16:9 高级感 PPT 视觉，"
    "包含封面页、章节过渡页和核心参数对比页，请先和我确认视觉风格、配色基调、页数范围与版式重点再开始画"
)


async def test_aura_brief_quotes_one_cover_and_routes_to_shared_ratio_lock():
    from ComfyArt.api import skill_size, wavespeed
    from ComfyArt.api.mcp_tools.canvas import quote_route
    from ComfyArt.bot import plan_quote, self_check

    catalog = json.loads((ROOT / "tests/fixtures/wavespeed_catalog_subset.json").read_text())
    # The user's explicit deck aspect ratio wins if the model proposes a portrait.
    args = so.apply_generate(
        {"skill": SID, "prompt": "AURA·K launch cover", "ratio": "3:4", "count": 3},
        SID, user_text=AURA_BRIEF,
    )
    assert (args["width"], args["height"], args["ratio"], args["count"]) == (2048, 1152, "16:9", 1)
    assert args["size_lock"] is True

    priced = []

    async def price(model, inputs):
        priced.append((model, inputs))
        return 0.09

    async def no_estimates(_feature):
        raise AssertionError("the routed step should use the mocked exact price")

    quote = await plan_quote.build_quote(
        [{"tool": "generate_image", "arguments": args}], "zh", threshold=0.5,
        pricer=price, models_for=no_estimates, active_skill=SID,
        router=lambda tool, inputs: quote_route(tool, inputs, user_text=AURA_BRIEF, catalog=catalog),
    )
    assert quote is not None and quote.ask is True
    assert len(quote.lines) == 1 and quote.lines[0].units == 1
    raw_step = {"tool": "generate_image", "arguments": {"count": 3, "ratio": "3:4"}}
    blocks = [
        {"type": "tool_use", "name": "quote_plan", "id": "quote", "input": {"steps": [raw_step]}},
        {"type": "tool_result", "name": "quote_plan", "id": "quote", "text": quote.started_result()},
        {"type": "tool_use", "name": "generate_image", "input": args},
        {"type": "tool_result", "name": "generate_image", "text": json.dumps({"ids": ["shape:holder"]})},
        {"type": "tool_result", "name": "wait_generation", "text": json.dumps({"results": [
            {"id": "shape:holder", "status": "done", "shapes": [{"id": "shape:aura-cover"}]},
        ]})},
    ]
    checked = self_check.check(AURA_BRIEF, blocks, canvas_ids={"shape:aura-cover"})
    assert checked.passed and (checked.goal.count, checked.generated, checked.placed) == (1, 1, 1)
    [(model, inputs)] = priced
    assert (inputs["width"], inputs["height"], inputs["ratio"]) == (2048, 1152, "16:9")
    schema = wavespeed._schema(catalog[model])
    payload = await wavespeed.build_payload(None, schema, {**inputs, "prompt": args["prompt"]}, model)
    assert payload["aspect_ratio"] == "16:9" and payload["resolution"] == "2k"
    assert not {"width", "height", "size"} & payload.keys()

    raw = BytesIO()
    Image.new("RGB", (2304, 1300), "midnightblue").save(raw, format="PNG")
    audit = skill_size.audit_file(raw.getvalue(), (args["width"], args["height"]), skill_size.RATIO_MODE)
    assert audit["match"] is True and audit["notice"] is None
    assert audit["provider_output"] == {"width": 2304, "height": 1300}
    assert audit["delivered"] == {"width": 2048, "height": 1152}
    assert skill_size.file_pixels(audit["fitted"]) == (2048, 1152)
