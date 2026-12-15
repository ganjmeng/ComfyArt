"""#1114 / #911 #36 live-promo-decor: plaza direct composer, agent_plan 9:16 output contract
(TS + Python in sync), zero hardcoding, a single zero-preselection ask_user with
allow_other, a no-invented-numbers copy rule, staged master -> text-free background +
overlays via refs, and a plain-text close.

No WaveSpeed call. $0 static. #805 featured/examples/cover/cover.mp4 pins, NEARMISS_INPUTS
and api/auto_models.json are unchanged.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    CALL_PLAN_SKILLS,
    OUTPUTS,
    PROVISIONAL_982,
    USER_RATIOS,
    agent_visible_output,
    apply_generate,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "live-promo-decor"
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
AUTO_MODELS_SHA256 = "30d65b166118787ca918d090c7cd510e4baa7cf931dc58e414cb1564f231a944"

HARDCODED = (
    "3× 9:16", "3x 9:16", "PROVISIONAL_982", "price tag 9:16", "corner badge 9:16",
    "page_count", "1152", "2048", "2560", "1440", "#982", "#911", "#805",
)


def _instructions() -> str:
    m = re.search(
        r"\{ id: 'live-promo-decor', name: t\('skills.livePromoDecor'\), instructions: '((?:\\.|[^'\\])*)'",
        SKILLS,
    )
    assert m, "live-promo-decor instructions string did not parse"
    return (
        m.group(1)
        .replace("\\\\", "\0")
        .replace("\\n", "\n")
        .replace("\\'", "'")
        .replace('\\"', '"')
        .replace("\\t", "\t")
        .replace("\0", "\\")
    )


def _entry() -> str:
    start = SKILLS.index("id: 'live-promo-decor'")
    end = SKILLS.index("id: 'linkedin-banner'", start)
    return SKILLS[start:end]


def test_plaza_composer_default_and_805_assets_kept():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.livePromoDecor"] == "电商直播素材"
    assert en["skills.livePromoDecor"] == "Live Commerce Promo Decor"

    block = _entry()
    assert "plazaComposerDefault: true" in block
    assert "cover: cover643('live-promo-decor')" in block
    assert "examples: ex643('live-promo-decor', [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], '497c6feeb559cc2c053a28fc9b45b3b11b595037')" in block
    assert "featured: [pinned('805/reuse/live-promo-decor', 'e1eb48ba0d2d6511264725c29bd2beebd61816aa', 'featured.webp')]" in block
    assert "video: pinned('805/reuse/live-promo-decor', 'b2ec2a5c7aeb294257087216057de4bb4105d944', 'cover.mp4')" in block
    assert "P('bg'" in block and "P('price'" in block and "P('badge'" in block
    assert "inputs: NEARMISS_INPUTS" in block


def test_output_contract_and_user_ratios():
    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (1152, 2048, "9:16", 1)
    assert row.get("agent_plan") is True
    assert row.get("no_template_default") is True
    assert row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    assert row.get("confirm_ttl_s") == 600
    assert row.get("ratio_pixels") == AGENT_PLAN_RATIO_PIXELS
    assert "calls" not in row and "provisional" not in row
    assert SID not in CALL_PLAN_SKILLS and SID not in PROVISIONAL_982
    assert row["names"] == (SID, "电商直播素材", "Live Commerce Promo Decor")
    ratios = USER_RATIOS[SID]
    assert ratios["9:16"] == (1152, 2048) and ratios["16:9"] == (2048, 1152)
    assert "1:1" in ratios and "3:4" in ratios

    vis = agent_visible_output(row)
    assert vis is not None and vis.get("agent_plan") is True
    assert "ratio" not in vis and "width" not in vis and "height" not in vis


def test_frontend_skill_output_syncs_with_backend():
    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", SKILLS).group(0)
    start = block.index("'live-promo-decor':")
    rest = block[start + len("'live-promo-decor':"):]
    i = rest.index("{")
    depth = 0
    end = None
    for j, ch in enumerate(rest[i:], i):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = j + 1
                break
    obj = rest[i:end]
    row = OUTPUTS[SID]
    assert f"width: {row['width']}" in obj
    assert f"height: {row['height']}" in obj
    assert f"ratio: '{row['ratio']}'" in obj
    assert f"images: {row['images']}" in obj
    assert "agent_plan: true" in obj
    assert "no_template_default: true" in obj
    assert "no_placeholder_quote: true" in obj
    assert "always_confirm: true" in obj
    assert "confirm_ttl_s: 600" in obj
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in obj
    assert "provisional" not in obj and "calls" not in obj


def test_auto_models_json_is_untouched():
    raw = (ROOT / "api/auto_models.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == AUTO_MODELS_SHA256
    assert SID not in json.loads(raw).get("skills", {})


def test_instructions_are_zero_hardcoding():
    instr = _instructions()
    for needle in HARDCODED:
        assert needle not in instr, needle
    assert "PROVISIONAL" not in _entry()
    assert "do not hardcode width, height, or pixels" in instr
    assert "never bake fixed question stems" in instr


def test_zero_cost_ask_user_allow_other_and_no_preselection():
    instr = _instructions()
    assert "0-cost upload prompt" in instr
    assert "do not call generate_image or quote_plan" in instr
    assert "Do not send an ask_user card until a product image is on the canvas" in instr
    assert "one zero-preselection ask_user card (allow_other: true)" in instr
    assert "Do not set defaults or recommended" in instr
    assert "Do not re-ask" in instr
    for scope in ("deliverable scope", "target platform", "product presentation",
                  "real promo or bottom-banner items"):
        assert scope in instr, scope


def test_no_invented_price_or_discount_numbers():
    instr = _instructions()
    assert "no invented numbers" in instr
    assert "only prices, discounts, dates and promo wording the user actually provided" in instr
    assert "never invent a price, a percentage, a discount strength or a countdown" in instr
    assert "non-monetary promo wording" in instr
    assert "exactly as confirmed" in instr


def test_staged_master_then_split_with_content_refs():
    instr = _instructions()
    assert "Stage 1" in instr and "master preview" in instr
    assert "quote_plan" in instr
    assert "skill ratio table" in instr and "default 9:16" in instr
    assert 'skill: "live-promo-decor"' in instr
    assert 'ref_modes: ["content"]' in instr
    assert 'ref_modes: ["content", "content"]' in instr
    for guard in ("clothing print", "platform overlay zones", "without drawing platform UI",
                  "independently usable element", "cutout margins", "without people, merchandise or overlays"):
        assert guard in instr
    assert "product image shape id" in instr
    assert "confirmed master shape id" in instr
    assert "Stage 2" in instr
    assert "text-free pure background" in instr
    assert "safe zone" in instr
    assert "top, side and bottom overlays or stickers" in instr
    assert "one generate_image call each, count 1" in instr
    assert instr.index("Stage 1") < instr.index("Stage 2")


def test_plain_text_close_mentions_canvas_background_removal():
    instr = _instructions()
    assert "finish in plain text" in instr
    assert "canvas background removal" in instr
    assert "Do not send another ask_user card" in instr


def test_apply_generate_maps_ratio_table_and_skips_placeholder():
    bare = apply_generate({"prompt": "live room background"}, SID)
    assert bare["skill"] == SID
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare
    assert bare.get("count") == 1

    g916 = apply_generate({"skill": SID, "prompt": "text-free background", "ratio": "9:16"}, SID)
    assert (g916["width"], g916["height"], g916["ratio"]) == (1152, 2048, "9:16")
    assert g916["size_lock"] is True

    g169 = apply_generate({"skill": SID, "prompt": "direction board", "ratio": "16:9"}, SID)
    assert (g169["width"], g169["height"], g169["ratio"]) == (2048, 1152, "16:9")

    locked = apply_generate(
        {"skill": SID, "prompt": "bottom overlay", "ratio": "3:2",
         "refs": ["shape:product", "shape:master"]},
        SID,
    )
    assert locked["refs"] == ["shape:product", "shape:master"]
    assert (locked["width"], locked["height"], locked["ratio"]) == (2048, 1366, "3:2")


def test_run_hint_is_agent_plan_without_placeholder_pixels():
    hint = run_hint(SID, user_text="帮我做一套直播间大促装饰素材")
    assert "ratio=" not in hint
    assert "width=1152" not in hint and "height=2048" not in hint
    assert "exactly 3" not in hint and "3 images" not in hint
    assert "quote_plan" in hint

    hint_916 = run_hint(SID, user_text="帮我做一套直播间大促装饰素材，9:16竖版。")
    assert "ratio=9:16" in hint_916
