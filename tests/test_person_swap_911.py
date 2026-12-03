"""#1080 (#911 #16 person-swap) offline unit tests ($0):
1. Entry & plaza alignment: plazaComposerDefault: true, no hardcoded presets, zh/en desc aligned.
2. Generic agent_plan contract: images=1, default 1536x2048 3:4, no_template_default, no_placeholder_quote,
   always_confirm, ratio_pixels=AGENT_PLAN_RATIO_PIXELS, FOLLOW_REF_SIZES preserved.
3. Three-image role instructions: ref1 pose/scene/lighting, ref2 identity no-leakage, ref3 outfit + footwear fallback,
   no unnecessary ask_user when 3 refs present, all 3 refs passed on quote_plan/generate_image, pure visual zero text.
4. Offline apply_generate (follow ref1 aspect, explicit 3:4 ratio, bare call without placeholder) + build_quote.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from PIL import Image

from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    FOLLOW_REF_SIZES,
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
SID = "person-swap"


def _skill_block(sid: str) -> str:
    marker = f"{{ id: '{sid}'"
    start = SKILLS_TS.index(marker)
    end = SKILLS_TS.index("inputs:", start) + 120
    return SKILLS_TS[start:end]


def _png(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (180, 180, 180)).save(buf, format="PNG")
    return buf.getvalue()


def test_entry_plaza_default_no_presets_and_instructions():
    assert "三图" in ZH_JSON["skills.desc.person-swap"]
    assert "单张" in ZH_JSON["skills.desc.person-swap"]
    assert "3-image" in EN_JSON["skills.desc.person-swap"]
    assert "one editorial still" in EN_JSON["skills.desc.person-swap"]

    for alias in (SID, "电商三图换人", "E-commerce 3-Image Person Swap"):
        assert resolve(alias) == SID

    block = _skill_block(SID)
    assert "plazaComposerDefault: true" in block
    assert "presets:" not in block
    assert "P('hero'" not in block
    assert "do NOT call ask_user" in block
    assert "never set defaults or recommended flags" in block
    assert "zero facial identity leakage" in block
    assert "naturally inherit footwear from image 1" in block
    assert "zero added text, labels, or watermarks" in block
    assert "quote_plan" in block and "generate_image" in block


def test_agent_plan_and_follow_ref_contract():
    row = OUTPUTS[SID]
    assert row["images"] == 1
    assert (row["width"], row["height"], row["ratio"]) == (1536, 2048, "3:4")
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ratio_pixels"] == AGENT_PLAN_RATIO_PIXELS
    assert SID in FOLLOW_REF_SIZES
    assert accepted_image_counts(SID) is None

    vis = agent_visible_output(row, "")
    assert vis is not None
    for k in ("width", "height", "ratio", "images"):
        assert k not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)

    hint = run_hint(SID)
    assert "exactly 3 separate images" not in hint
    assert "skill='person-swap'" in hint


def test_apply_generate_follows_ref1_and_no_placeholder():
    ref_34 = _png(768, 1024)
    got = apply_generate(
        {"skill": SID, "prompt": "editorial 3-image person swap", "refs": ["shape:1", "shape:2", "shape:3"]},
        SID,
        ref_image=ref_34,
    )
    assert (got["width"], got["height"], got["ratio"], got["count"]) == (1536, 2048, "3:4", 1)
    assert got["size_lock"] is True
    assert got["refs"] == ["shape:1", "shape:2", "shape:3"]

    explicit = apply_generate(
        {"skill": SID, "prompt": "editorial 3-image person swap", "ratio": "3:4", "refs": ["shape:1", "shape:2", "shape:3"]},
        SID,
    )
    assert (explicit["width"], explicit["height"], explicit["ratio"], explicit["count"]) == (1536, 2048, "3:4", 1)

    bare = apply_generate({"skill": SID, "prompt": "editorial swap"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare


async def test_offline_single_image_quote_plan():
    async def _pricer(_model: str, _params: dict):
        return 0.09

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/edit", 0.09)]

    q = await pq.build_quote(
        [{
            "tool": "generate_image",
            "arguments": {
                "prompt": "3-image person swap preserving ref1 pose and lighting",
                "count": 1,
                "skill": SID,
                "ratio": "3:4",
                "refs": ["shape:1", "shape:2", "shape:3"],
            },
        }],
        "zh",
        threshold=0.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert q is not None and q.ask is True
    assert len(q.lines) == 1
    assert q.total == 0.09


def test_ask_card_enforces_allow_other_and_no_preselect():
    """#1082 pre-QA P0 guard: missing-ref ask_user cards for person-swap enforce allow_other=True and zero preselect."""
    import json
    from ComfyArt.api import bot_asks
    from ComfyArt.bot import skill_output as so

    assert so.OUTPUTS[SID]["ask_allow_other"] is True
    raw = {
        "questions": [
            {
                "id": "missing_role",
                "prompt": "请补充缺失的参考图角色",
                "allow_other": False,
                "defaults": ["outfit"],
                "options": [
                    {"id": "outfit", "label": "补充图 3 穿搭图（推荐）"},
                    {"id": "face", "label": "补充图 2 模特脸部图"},
                ],
            },
        ]
    }
    out = so.strip_ask_preselect(raw, SID)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob and "defaults" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])
