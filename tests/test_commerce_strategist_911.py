"""Tests for #1081 (#17 commerce-strategist): plaza direct flow + two-stage strategy & Product Lock anchor."""
import asyncio
import json
import re
from pathlib import Path
from types import SimpleNamespace

from bot import skill_output as so

ROOT = Path(__file__).resolve().parent.parent
SKILLS_TS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
ZH_JSON = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
EN_JSON = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))


def _entry(sid: str) -> str:
    row = re.search(
        rf"^  \{{ id: '{re.escape(sid)}',.*?(?=^  \{{ id: '|^\])",
        SKILLS_TS,
        re.M | re.S,
    )
    assert row, f"skill entry not found: {sid}"
    entry, close, _ = row.group(0).rpartition("},")
    assert close, f"skill entry unclosed: {sid}"
    return entry + close


def test_backend_agent_plan_contract():
    row = so.OUTPUTS["commerce-strategist"]
    assert row["width"] == 2048 and row["height"] == 2048 and row["ratio"] == "1:1"
    assert row["images"] == 1
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["ratio_pixels"] is so.AGENT_PLAN_RATIO_PIXELS
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert "commerce-strategist" not in so.TYPE_OUTPUTS_982


def test_frontend_plaza_entry_and_two_stage_instructions():
    e = _entry("commerce-strategist")
    assert "plazaComposerDefault: true" in e
    assert "inputs: REF_CARD_INPUTS_687" in e
    assert "presets:" not in e
    assert "P('3c'" not in e and "P('beauty'" not in e and "P('food'" not in e
    assert "'commerce-strategist': { width: 2048, height: 2048, ratio: '1:1', images: 1, agent_plan: true, no_placeholder_quote: true, ratio_pixels: AGENT_PLAN_RATIO_PIXELS, refs: 'optional ref assets' }" in SKILLS_TS
    low = e.lower()
    assert "never call quote_plan or generate_image yet" in low
    assert "ask_user" in low and "defaults" in low and "recommended" in low
    assert "product lock" in low and "1-image quote_plan" in low
    assert "never auto-chain extra generations" in low
    assert "refs" in low and "ref_modes content" in low


def test_locales_and_no_hardcoded_fixture_or_competitor():
    assert EN_JSON["skills.desc.commerce-strategist"] == "Selling points into a confirmed visual strategy"
    assert ZH_JSON["skills.desc.commerce-strategist"] == "将商品卖点转化为可落地的视觉定位策略"
    e = _entry("commerce-strategist").lower()
    for bad in ("lovart", "mora atelier", "gpt image", "nano banana", "flux", "seedream"):
        assert bad not in e, bad


def test_offline_single_image_anchor_spec():
    spec = so.output_of("commerce-strategist")
    assert spec is not None
    assert spec["agent_plan"] is True
    assert spec["width"] == 2048 and spec["height"] == 2048 and spec["images"] == 1
    assert spec["no_template_default"] is True
    assert spec["no_placeholder_quote"] is True
    assert spec["always_confirm"] is True
    hint = so.run_hint("commerce-strategist")
    assert "commerce-strategist" in hint


def test_ask_card_enforces_allow_other_and_no_preselect():
    """#1083 pre-QA P0 guard: Turn 1/2 ask_user cards for commerce-strategist enforce allow_other=True and zero preselect."""
    import json
    from ComfyArt.api import bot_asks
    from ComfyArt.bot import skill_output as so
    sid = "commerce-strategist"

    assert so.OUTPUTS[sid]["ask_allow_other"] is True
    raw = {
        "questions": [
            {
                "id": "channel",
                "prompt": "主投电商渠道？",
                "allow_other": False,
                "defaults": ["tmall"],
                "options": [
                    {"id": "tmall", "label": "天猫/淘宝（推荐）"},
                    {"id": "jd", "label": "京东"},
                ],
            },
            {
                "id": "anchor",
                "prompt": "是否已有产品实拍图？",
                "allow_other": False,
                "options": [
                    {"id": "gen", "label": "先立单张真值锚点"},
                    {"id": "upload", "label": "上传实拍图"},
                ],
            },
        ]
    }
    out = so.strip_ask_preselect(raw, sid)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob and "defaults" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])
