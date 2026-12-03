"""#1078 (#911 #15): web-product-visual-design four-place parity, plazaComposerDefault,
general agent_plan output, and two-stage no-preselect exploration contract."""

import json
import re
from pathlib import Path

from bot import skill_output

ROOT = Path(__file__).resolve().parent.parent
SID = "web-product-visual-design"
ZH_NAME = "Web 产品视觉设计"
EN_NAME = "Web Product Visual Design"
ZH_DESC = "为 Web 产品建立统一可扩展的视觉方向，并在核心页面与组件中验证落地"
EN_DESC = (
    "Establishes a unified, scalable visual direction for web products, "
    "then validates it across core pages and components."
)


def _skill_entry(ts_text: str, sid: str) -> str:
    m = re.search(rf"\{{\s*id:\s*'{re.escape(sid)}'.*?\}},", ts_text, re.S)
    assert m, f"missing skill entry {sid}"
    return m.group(0)


def test_four_place_title_and_subtitle_parity():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    s748 = json.loads((ROOT / "src/data/skills-748.json").read_text(encoding="utf-8"))

    assert zh["skills.webProductVisualDesign"] == ZH_NAME
    assert en["skills.webProductVisualDesign"] == EN_NAME
    assert zh[f"skills.desc.{SID}"] == ZH_DESC
    assert en[f"skills.desc.{SID}"] == EN_DESC

    entry748 = s748["skills"][SID]
    assert entry748["title"]["zh"] == ZH_NAME
    assert entry748["title"]["en"] == EN_NAME

    out = skill_output.OUTPUTS[SID]
    assert SID in out["names"]
    assert ZH_NAME in out["names"]
    assert "Web产品视觉设计" in out["names"]  # legacy spaceless alias retained
    assert EN_NAME in out["names"]


def test_backend_and_frontend_skill_output_agent_plan():
    assert SID not in skill_output.TYPE_OUTPUTS_982
    out = skill_output.OUTPUTS[SID]
    assert out["width"] == 2048
    assert out["height"] == 1152
    assert out["ratio"] == "16:9"
    assert out["images"] == 1
    assert out["agent_plan"] is True
    assert out["no_template_default"] is True
    assert out["no_placeholder_quote"] is True
    assert out["ratio_pixels"] is skill_output.AGENT_PLAN_RATIO_PIXELS
    assert out["always_confirm"] is True
    assert out["confirm_ttl_s"] == 600
    assert SID in skill_output.USER_RATIOS

    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(rf"'{re.escape(SID)}':\s*\{{([^}}]+)\}}", ts)
    assert m, "missing SKILL_OUTPUT entry in src/skills.ts"
    body = m.group(1)
    assert "width: 2048" in body
    assert "height: 1152" in body
    assert "ratio: '16:9'" in body
    assert "images: 1" in body
    assert "agent_plan: true" in body
    assert "no_placeholder_quote: true" in body
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in body


def test_plaza_direct_entry_and_no_hardcoded_presets():
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    entry = _skill_entry(ts, SID)
    assert "plazaComposerDefault: true" in entry
    assert entry.index("plazaComposerDefault: true") < entry.index("inputs:")
    assert "presets:" not in entry
    assert "inputs: REF_CARD_INPUTS_687" in entry


def test_instructions_two_stage_no_preselect_and_zero_hardcoding():
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    entry = _skill_entry(ts, SID)
    m = re.search(r"instructions:\s*'([^']+)'", entry)
    assert m, "missing instructions string"
    instr = m.group(1)
    low = instr.lower()

    # Turn 1 zero-cost single-card ask_user, zero pre-selection, no early quote/gen
    assert "ask_user" in low
    assert "zero pre-selected" in low
    assert "never call quote_plan or generate_image before" in low

    # Turn 2 3x 16:9 structurally distinct direction boards + deduplicated thumbnail selection
    assert "3 separate 16:9" in low
    assert "count=1" in low
    assert "diverge structurally" in low
    assert "never color swaps" in low
    assert "thumbnail" in low
    assert "zero duplicate options" in low

    # Turn 3 finals only after user picks direction and confirms quote_plan
    assert "picks a direction" in low
    assert "never auto-generate extra rounds" in low

    # Zero forbidden hardcoding / model names / competitor mentions
    for banned in ("lovart", "uploaded file", "seedream", "nano-banana", "flux", "gpt-image", "taktflow"):
        assert banned not in low, f"forbidden token {banned!r} in instructions"


def test_ask_allow_other_strips_preselect_on_every_question():
    """Every web-product-visual-design ask_user question is open: allow_other and zero preselection."""
    import json

    from ComfyArt.api import bot_asks

    assert skill_output.OUTPUTS[SID]["ask_allow_other"] is True
    raw = {
        "questions": [
            {
                "id": "pacing",
                "prompt": "这轮先对齐到哪一步？",
                "allow_other": False,
                "defaults": ["boards"],
                "options": [
                    {"id": "boards", "label": "先出方向板（推荐）"},
                    {"id": "finals", "label": "直接出落地页"},
                ],
            },
            {
                "id": "format",
                "prompt": "交付物形态？",
                "allow_other": False,
                "options": [
                    {"id": "landing", "label": "核心落地页"},
                    {"id": "system", "label": "组件体系"},
                ],
            },
            {
                "id": "copy",
                "prompt": "界面文案语言？",
                "options": [
                    {"id": "zh", "label": "中文 (Recommended)"},
                    {"id": "en", "label": "英文"},
                ],
            },
        ]
    }
    out = skill_output.strip_ask_preselect(raw, SID)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob and "defaults" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    assert all("preselect" not in q and "defaults" not in q for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])
