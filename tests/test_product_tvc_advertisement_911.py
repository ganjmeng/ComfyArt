"""#1060 (#911 #7 product-tvc-advertisement-generator) offline unit tests ($0):
1. Naming, description & entry alignment (zh "产品广告片", en "Product TVC Advertisement", plazaComposerDefault: true, no ecommerce static copy or hardcoded lipstick/yellow-check preset text).
2. Generic agent_plan + no_template_default + no_placeholder_quote + always_confirm + AGENT_PLAN_RATIO_PIXELS + media="video".
3. Product Truth Gate, Stage 1 anchor + ref binding, Stage 2 scene/cast gate, refs on generate_image/animate_image, no user_text pollution in run_hint.
4. Offline apply_generate + build_quote (16:9 anchor, 16:9 ref-bound keyframe, bare call without placeholder).
"""
from __future__ import annotations

import json
from pathlib import Path

from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    accepted_image_counts,
    agent_visible_output,
    apply_generate,
    resolve,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SKILLS_TS = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
ZH_JSON = json.loads((ROOT / "src" / "locales" / "zh.json").read_text(encoding="utf-8"))
EN_JSON = json.loads((ROOT / "src" / "locales" / "en.json").read_text(encoding="utf-8"))
SID = "product-tvc-advertisement-generator"


def _skill_block(sid: str) -> str:
    marker = f"{{ id: '{sid}'"
    start = SKILLS_TS.index(marker)
    end = SKILLS_TS.index("inputs:", start) + 80
    return SKILLS_TS[start:end]


def test_naming_desc_entry_and_instructions():
    assert ZH_JSON["skills.eCommerceProductImages"] == "产品广告片"
    assert EN_JSON["skills.eCommerceProductImages"] == "Product TVC Advertisement"
    assert "TVC" in ZH_JSON["skills.desc.product-tvc-advertisement-generator"]
    assert "TV commercials" in EN_JSON["skills.desc.product-tvc-advertisement-generator"]
    assert "电商主图" not in ZH_JSON["skills.desc.product-tvc-advertisement-generator"]
    assert "Ecommerce listing" not in EN_JSON["skills.desc.product-tvc-advertisement-generator"]

    for alias in (SID, "产品广告片", "Product TVC Advertisement", "Product Commercial", "电商产品图", "E-commerce Product Images"):
        assert resolve(alias) == SID

    block = _skill_block(SID)
    assert "plazaComposerDefault: true" in block
    assert "red lipstick" not in block
    assert "yellow-check top" not in block
    assert "uploaded file" not in SKILLS_TS.lower()
    assert "ask_user" in block
    assert "quote_plan" in block
    assert "generate_image" in block
    assert "animate_image" in block


def test_agent_plan_contract_and_non_polluting_run_hint():
    row = OUTPUTS[SID]
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["media"] == "video"
    assert row["ratio_pixels"] == AGENT_PLAN_RATIO_PIXELS
    assert accepted_image_counts(SID) is None

    vis = agent_visible_output(row, "")
    assert vis is not None
    for k in ("width", "height", "ratio", "images"):
        assert k not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)

    brief = "为我们的原创高端降噪蓝牙耳机 SONA Air Pro 拍一支产品 TVC 商业广告片"
    hint = run_hint("产品广告片", user_text=brief)
    assert "skill='product-tvc-advertisement-generator'" in hint
    assert "16:9" in hint and "9:16" in hint
    assert brief not in hint
    assert "The user named ratio" not in hint


def test_apply_generate_anchor_keyframe_and_no_placeholder():
    anchor = apply_generate(
        {"skill": SID, "prompt": "SONA Air Pro 3-view studio product anchor", "ratio": "16:9"},
        SID,
    )
    assert (anchor["width"], anchor["height"], anchor["ratio"], anchor["count"]) == (2048, 1152, "16:9", 1)
    assert anchor["size_lock"] is True

    kf = apply_generate(
        {"skill": SID, "prompt": "subway to misty forest transition keyframe", "ratio": "16:9", "refs": ["shape:anchor1"]},
        SID,
    )
    assert (kf["width"], kf["height"], kf["ratio"], kf["count"]) == (2048, 1152, "16:9", 1)
    assert kf["refs"] == ["shape:anchor1"]

    bare = apply_generate({"skill": SID, "prompt": "product commercial"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare


async def test_offline_quote_plan():
    async def _pricer(_model: str, _params: dict):
        return 0.09

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/text-to-image", 0.09)]

    q = await pq.build_quote(
        [{"tool": "generate_image", "arguments": {"prompt": "product 3-view anchor", "count": 1, "skill": SID, "ratio": "16:9"}}],
        "zh",
        threshold=0.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert q is not None and q.ask is True
    assert len(q.lines) == 1
    assert q.total == 0.09


def test_serial_single_anchor_and_zero_preselect_instructions():
    block = _skill_block(SID)
    assert "NEVER generate two product anchor sheets in the same parallel batch" in block
    assert "ONLY ONE clean pure-white studio multi-view geometry product anchor sheet" in block
    assert "generate it serially in a later step passing that primary geometry anchor shape id in refs" in block
    assert block.count("never set defaults or recommended flags") >= 2


def test_strip_ask_preselect_for_agent_plan_and_non_agent_plan():
    from ComfyArt.bot.skill_output import strip_ask_preselect

    raw = {
        "defaults": ["A"],
        "questions": [
            {
                "id": "q1",
                "prompt": "如何建立产品视觉锚点？",
                "defaults": ["A"],
                "allow_other": True,
                "options": [
                    {"id": "A", "label": "纯白棚拍概念锚点", "recommended": True},
                    {"id": "B", "label": "我上传实拍图"},
                ],
            },
            {
                "id": "q2",
                "prompt": "画面里是否出现人物？",
                "options": [
                    {"id": "A", "label": "纯产品无人物", "recommended": True},
                    {"id": "B", "label": "加入真实人物互动"},
                ],
            },
        ],
    }
    cleaned = strip_ask_preselect(raw, SID)
    assert "defaults" not in cleaned
    for q in cleaned["questions"]:
        assert "defaults" not in q
        for o in q["options"]:
            assert "recommended" not in o
    assert cleaned["questions"][0]["allow_other"] is True
    assert [o["id"] for o in cleaned["questions"][0]["options"]] == ["A", "B"]

    # Non-agent_plan skill must remain untouched.
    # youtube-channel-banner is agent_plan on this tip, so strip_ask_preselect
    # returns a cleaned copy; use a skill that is still a static lock row.
    legacy = strip_ask_preselect(raw, "before-after")
    assert legacy is raw
