"""#1131 (#911 #41 crayon-sketch) offline unit tests ($0):

1. Plaza direct entry: plazaComposerDefault before inputs, REF_CARD_INPUTS_687, wax/pastel presets gone.
2. agent_plan contract: one image, default 3:4, media image, no_template_default, no_placeholder_quote,
   always_confirm, ask_allow_other, ratio_pixels = AGENT_PLAN_RATIO_PIXELS, USER_RATIOS synced to TYPED_USER_RATIOS_994.
3. Turn 1 is a dynamic zero-preselect ask_user (aspect ratio, paper texture, line/accent color) with allow_other
   on every question. No hardcoded question text, option list, model name, or pixel size. Zero quote before submit.
4. After submit, one quote_plan image; after confirm, exactly one generate_image and a clean stop (no video, no extra run).
5. Picture-book crayon look: dry black crayon lines, warm cream paper, flat 2D shapes and the approved accent count.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ComfyArt.api import bot_asks
from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot import skill_output as so

ROOT = Path(__file__).resolve().parents[1]
SKILLS_TS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
ZH = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
EN = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
SID = "crayon-sketch"
AUTO_MODELS_SHA256 = "30d65b166118787ca918d090c7cd510e4baa7cf931dc58e414cb1564f231a944"


def _entry() -> str:
    start = SKILLS_TS.index("{ id: 'crayon-sketch',")
    end = SKILLS_TS.index("\n  { id: ", start + 1)
    return SKILLS_TS[start:end]


def test_plaza_entry_drops_wax_pastel_and_keeps_media_pins():
    entry = _entry()
    assert "plazaComposerDefault: true" in entry
    assert entry.index("plazaComposerDefault: true") < entry.index("inputs:")
    assert "inputs: REF_CARD_INPUTS_687" in entry
    assert "presets:" not in entry
    assert "P('wax'" not in entry and "P('pastel'" not in entry
    assert "cover: cover812('crayon-sketch')" in entry
    assert "examples: ex812('crayon-sketch'" in entry
    assert "featured: feat812('crayon-sketch'" in entry
    assert "video:" not in entry  # #812 D wash has no hover mp4; do not invent one
    assert ZH["skills.crayonSketch"] == "潦草蜡笔画风"
    assert EN["skills.crayonSketch"] == "Rough Crayon Sketch"
    assert ZH["skills.desc.crayon-sketch"] == "写实转儿童绘本蜡笔风"
    assert EN["skills.desc.crayon-sketch"] == "Realistic subject as child-book crayon energy"
    assert hashlib.sha256((ROOT / "api/auto_models.json").read_bytes()).hexdigest() == AUTO_MODELS_SHA256


def test_output_contract_is_agent_plan_3_4():
    assert SID not in so.TYPE_OUTPUTS_982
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
    assert so.USER_RATIOS[SID] == so.TYPED_USER_RATIOS_994
    assert so.AGENT_PLAN_RATIO_PIXELS["3:4"] == (1536, 2048)
    assert "crayon-sketch" in row["names"]
    assert "潦草蜡笔画风" in row["names"] and "Rough Crayon Sketch" in row["names"]
    ts = SKILLS_TS[SKILLS_TS.index("'crayon-sketch': { width:"):]
    ts = ts[:ts.index("},") + 2]
    assert "width: 1536, height: 2048, ratio: '3:4', images: 1" in ts
    assert "media: 'image'" in ts and "agent_plan: true" in ts and "no_placeholder_quote: true" in ts
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in ts


def test_turn1_ask_is_dynamic_and_quote_is_one_image():
    entry = _entry().lower()
    assert "ask_user" in entry
    assert "zero pre-selection" in entry or "never set defaults" in entry
    assert "allow_other" in entry
    assert "quote_plan" in entry and "generate_image" in entry
    assert "3:4" in entry
    for focus in ("aspect ratio", "paper texture", "accent color"):
        assert focus in entry
    assert "wait_generation" in entry
    assert "generate_video" in entry  # named only so the run must not call it
    assert "auto-continuation" in entry or "do not start another image" in entry
    # Aesthetic anchor, without baking a fixed question card.
    for look in ("dry black crayon", "warm cream", "negative space", "flat 2d", "risograph", "watermarks"):
        assert look in entry
    assert "hairstyle" in entry and "glasses" in entry and "silhouette" in entry
    for banned in (
        "lovart", "nano-banana", "qwen-image", "flux", "gpt-image", "seedream", "sunburst",
        "1536", "2048", "1024", "uploaded file",
    ):
        assert banned not in entry, banned
    # No fixed question stem or option menu copied from the frozen card.
    for baked in ("绘本页感", "奶油米白", "暖黄色块", "q1=", "option a", "option b"):
        assert baked not in entry



def test_confirmed_art_direction_takes_priority_over_style_defaults():
    entry = _entry().lower()
    assert "keep the confirmed framing, paper texture, line treatment, and accent count" in entry
    assert "a picture-book page is a framing choice as well as a ratio" in entry
    assert "place a smaller subject below center with generous blank paper above" in entry
    assert "keep one accent on the subject" in entry
    assert "unless the user specified another placement" in entry
    assert "only when the user has left the accent treatment open" in entry
    assert "reuse the quoted prompt" in entry
    assert "pass its attached reference id" in entry


def test_apply_generate_uses_ratio_table_and_skips_placeholder():
    chosen = so.apply_generate(
        {"skill": SID, "prompt": "picture-book crayon portrait", "count": 1, "ratio": "3:4", "refs": ["shape:subject"]},
        SID,
    )
    assert (chosen["width"], chosen["height"], chosen["ratio"], chosen["count"]) == (1536, 2048, "3:4", 1)
    assert chosen["refs"] == ["shape:subject"]
    assert chosen["size_lock"] is True
    wide = so.apply_generate(
        {"skill": SID, "prompt": "picture-book crayon portrait", "count": 1, "ratio": "16:9"},
        SID,
        user_text="做成 16:9",
    )
    assert (wide["width"], wide["height"], wide["ratio"]) == so.AGENT_PLAN_RATIO_PIXELS["16:9"] + ("16:9",)
    bare = so.apply_generate({"skill": SID, "prompt": "crayon"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare
    hint = so.run_hint(SID, user_text="先确认构图比例再画")
    assert "no template selected" in hint
    assert "3:4" in hint
    assert "1536" not in hint and "2048" not in hint


def test_ask_card_forces_allow_other_and_drops_preselect():
    assert so.OUTPUTS[SID]["ask_allow_other"] is True
    raw = {
        "questions": [
            {
                "id": "ratio",
                "prompt": "构图比例？",
                "allow_other": False,
                "defaults": ["page"],
                "options": [
                    {"id": "page", "label": "3:4 绘本页（推荐）"},
                    {"id": "square", "label": "1:1"},
                ],
            },
            {
                "id": "paper",
                "prompt": "纸面底纹？",
                "allow_other": False,
                "options": [
                    {"id": "cream", "label": "奶油米白细颗粒纸"},
                    {"id": "white", "label": "纯白"},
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


async def test_offline_single_image_quote_plan():
    async def _pricer(_model: str, _params: dict):
        return 0.09

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/edit", 0.09)]

    q = await pq.build_quote(
        [{
            "tool": "generate_image",
            "arguments": {
                "prompt": "flat picture-book crayon portrait on warm cream paper",
                "count": 1,
                "skill": SID,
                "ratio": "3:4",
                "refs": ["shape:subject"],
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
