"""#1093 (#911 #22): logo-abstract — Lovart-aligned plaza flow, ALIGN-SKIP, 2K agent_plan."""
from __future__ import annotations

import json
from pathlib import Path

from ComfyArt.bot import skill_output as so

ROOT = Path(__file__).resolve().parents[1]
SKILLS_TS = ROOT / "src/skills.ts"
AUTO_MODELS = ROOT / "api/auto_models.json"


def _entry() -> str:
    src = SKILLS_TS.read_text(encoding="utf-8")
    start = src.index("{ id: 'logo-abstract',")
    end = src.index("\n  { id: ", start + 1)
    return src[start:end]


def test_logo_abstract_output_contract_is_agent_plan_2k():
    assert "logo-abstract" not in so.TYPE_OUTPUTS_982
    row = so.OUTPUTS["logo-abstract"]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 2048, "1:1", 1)
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ratio_pixels"] == so.AGENT_PLAN_RATIO_PIXELS
    assert "logo-abstract" in row["names"]
    assert "Minimal Geometric Abstract Logo" in row["names"]
    assert "极简几何抽象 Logo" in row["names"]
    ts = SKILLS_TS.read_text(encoding="utf-8")
    assert "'logo-abstract': { width: 2048, height: 2048, ratio: '1:1', images: 1, agent_plan: true, no_placeholder_quote: true, ratio_pixels: AGENT_PLAN_RATIO_PIXELS }" in ts


def test_logo_abstract_run_hint_and_apply_generate():
    hint = so.run_hint("logo-abstract", user_text="请把这张照片提炼成纯图形几何极简 Logo")
    assert "logo-abstract" in hint
    assert "no template selected" in hint
    bare = so.apply_generate({"skill": "logo-abstract", "prompt": "geometric mark"})
    assert bare["skill"] == "logo-abstract" and bare["count"] == 1
    assert "width" not in bare and "height" not in bare
    out = so.apply_generate({"skill": "logo-abstract", "prompt": "geometric mark", "count": 1, "ratio": "1:1"})
    assert (out["width"], out["height"], out["ratio"]) == (2048, 2048, "1:1")
    out_p = so.apply_generate({"skill": "logo-abstract", "prompt": "geometric mark", "count": 1, "ratio": "3:4"})
    assert (out_p["width"], out_p["height"], out_p["ratio"]) == (1536, 2048, "3:4")
    with_refs = so.apply_generate(
        {"skill": "logo-abstract", "prompt": "geometric mark", "count": 1, "ratio": "1:1",
         "refs": ["shape:source"], "ref_modes": ["content"]},
        "logo-abstract",
    )
    assert with_refs["refs"] == ["shape:source"]
    assert with_refs["ref_modes"] == ["content"]


def test_logo_abstract_ts_contract_plaza_align_skip_and_craft():
    entry = _entry()
    assert "plazaComposerDefault: true" in entry
    assert "inputs: REF_CARD_INPUTS_687" in entry
    assert "presets:" not in entry
    assert "P('circle'" not in entry and "P('angular'" not in entry
    assert "NEARMISS_INPUTS" not in entry
    low = entry.lower()
    assert "ask_user" in low
    assert "zero-preselect" in low or "zero preselect" in low or "preselect false" in low
    assert "quote_plan" in low
    assert "refs" in low and "ref_modes" in low
    assert "shape id" in low
    assert "white" in low
    assert "geometric" in low
    assert "wordmark" in low or "pure" in low
    assert "do not automatically issue another ask_user" in low
    assert "material" in low or "vi" in low


def test_logo_abstract_no_hardcoded_fixtures_or_competitors():
    entry = _entry()
    low = entry.lower()
    for forbidden in (
        "lovart", "gpt image", "sunburst", "seedream", "gemini", "seedance",
        "nano banana", "nano-banana", "uploaded file", "qwen-image", "flux",
        "木语工坊", "kigu",
    ):
        assert forbidden not in low, f"forbidden string {forbidden!r} in logo-abstract"


def test_logo_abstract_locales_and_auto_models_intact():
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["skills.logoAbstract"] == "极简几何抽象 Logo"
    assert en["skills.logoAbstract"] == "Minimal Geometric Abstract Logo"
    assert AUTO_MODELS.exists()
    assert "logo-abstract" not in AUTO_MODELS.read_text(encoding="utf-8")


def test_visual_guidance_reaches_planner_and_normalized_prompt_once():
    from ComfyArt.bot.skill_output import OUTPUTS, apply_generate, run_hint

    skill = "logo-abstract"
    guidance = OUTPUTS[skill]["visual_guidance"]
    source = "shape:source"
    authored_prompt = "Reduce the window, diagonal table and pencil cup. Keep the graphic text-free."
    args = {"skill": skill, "prompt": authored_prompt, "ratio": "1:1", "refs": [source]}
    planned = apply_generate(args, skill, user_text="Make a geometric mark")

    assert guidance in run_hint(skill)
    assert planned["prompt"] == f"{authored_prompt}\n{guidance}"
    assert planned["refs"] == [source]
    assert apply_generate(planned, skill) == planned

    other = "banner-design-director"
    prepared_other = apply_generate({**args, "skill": other}, other)
    assert prepared_other["prompt"] == authored_prompt
