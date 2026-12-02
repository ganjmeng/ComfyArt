"""#593 Phase1-S3: new-6 production instructions+presets; dual-column CTA Start making; #594 wash pins land on tip.
$0 static reads; no network."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS_TS = (ROOT / "src/skills.ts").read_text()
EXAMPLES = (ROOT / "src/ui/SkillExamples.tsx").read_text()
DLG = (ROOT / "src/ui/SkillRunDialog.tsx").read_text()
CSS = (ROOT / "src/styles/home.css").read_text()
ZH = json.loads((ROOT / "src/locales/zh.json").read_text())
EN = json.loads((ROOT / "src/locales/en.json").read_text())

PHASE1_NEW = ["universal-multi-angle-grid", "logo-material-explorer", "meta-ads-creative-director", "mobile-app-visual-design", "web-product-visual-design", "marketing-campaign-generator"]
NEW_CATEGORY = {
    "universal-multi-angle-grid": "ecommerce",
    "logo-material-explorer": "branding",
    "meta-ads-creative-director": "ads",
    "mobile-app-visual-design": "website",
    "web-product-visual-design": "website",
    "marketing-campaign-generator": "ads",
}


_COVER687 = {"meta-ads-creative-director", "marketing-campaign-generator"}


def _cover_needle(sid: str) -> str:
    return "cover: cover687(" if sid in _COVER687 else "cover: cover("


def _feat_needle(sid: str) -> str:
    return "featured: feat687(" if sid in _COVER687 else "featured: feedCovers("


def _video_needle(sid: str) -> str:
    return {
        "universal-multi-angle-grid": "video: video594('universal-multi-angle-grid')",
        "logo-material-explorer": "video: pinned('wash-lm/logo-material', WASH_LM, 'hero.mp4')",
        "meta-ads-creative-director": "video: video687('meta-ads-creative-director')",
        "mobile-app-visual-design": "video: pinned('wash-mu/mobile-ui', WASH_MU, 'hero.mp4')",
        "web-product-visual-design": "video: pinned('wash-wp/web-product', WASH_WP, 'hero.mp4')",
        "marketing-campaign-generator": "video: video687('marketing-campaign-generator')",
    }[sid]


def _entries() -> dict[str, str]:
    a = SKILLS_TS.index("export const BUILTIN_SKILLS")
    block = SKILLS_TS[a:next(i for i in (SKILLS_TS.find("\n])\n", a), SKILLS_TS.find("\n]\n", a)) if i >= 0)]
    parts = re.split(r"\n  \{ id: '", block)[1:]
    return {p.split("'", 1)[0]: p for p in parts}


def test_new6_production_instructions_and_presets():
    entries = _entries()
    assert len(entries) >= 17  # #634 +14 NEW
    for sid, cat in NEW_CATEGORY.items():
        e = entries[sid]
        assert f"category: '{cat}'" in e, sid
        head, _, rest = e.partition("inputs:")
        assert _cover_needle(sid) in head and _feat_needle(sid) in head, sid
        assert _video_needle(sid) in head, sid  # signed hover clip (video594 only for multi-angle)
        assert "quickStartCoverFit: 'contain'" in head and "examples: ex" not in head, sid  # #751 HOLD: Final examples come from raw + src/data/wash-748.json (1:1, pendingWash), no hand list
        if sid == "universal-multi-angle-grid":
            # #691/#687: reference-card parity → Upload + Additional only, no presets
            assert "presets:" not in head and "inputs: MULTI_ANGLE_INPUTS }" in e, sid
        elif sid in ("logo-material-explorer", "meta-ads-creative-director", "web-product-visual-design"):
            # #981/#1056: example card, no dead presets; Upload + Additional only.
            assert "presets:" not in head and "inputs: REF_CARD_INPUTS_687 }" in e, sid
        else:
            assert "presets:" in head, sid
            body = head.split("presets:", 1)[1]
            n = body.count("P(")
            assert n >= 4, (sid, n)
        instr = re.search(r"instructions: '((?:\\'|[^'])*)'", e)
        assert instr, sid
        steps = instr.group(1)
        if sid in ("universal-multi-angle-grid", "meta-ads-creative-director"):
            # #1003/#1056: 4-step workflow.
            assert "\\n1)" in steps and "\\n4)" in steps and "\\n5)" not in steps, sid
        else:
            assert "\\n1)" in steps and "\\n5)" in steps, sid
        assert "Template:" not in steps, sid  # keep Template:/Style: in preset prompts only
        assert "demo" not in steps.lower() and "Lovart" not in steps and "lovart" not in steps


def test_dual_column_dialog_start_making_and_numbered_filmstrip():
    assert ".ca-skillrun__left" in CSS and ".ca-skillrun__right" in CSS
    assert 'data-testid="skill-run-go"' in DLG
    assert ZH["skillRun.start"] == "开始制作"
    assert EN["skillRun.start"] == "Start making"
    # #601: header key distinct from CTA; filmstrip zero-padded
    assert ZH["skillRun.header"] == "开始创作" and EN["skillRun.header"] == "Start Creating"
    assert "skillRun.header" in DLG and "filmstripIndexLabel" in EXAMPLES and "filmstripIndexLabel" in SKILLS_TS
    assert "ca-skillrun__thumbnum" in EXAMPLES and "data-index" in EXAMPLES
    assert ".ca-skillrun__thumbnum" in CSS
    assert "Lovart" not in SKILLS_TS and "lovart" not in SKILLS_TS
    assert "Lovart" not in DLG and "Lovart" not in EXAMPLES


def test_website_chip_still_lit():
    assert "category: 'website'" in SKILLS_TS
    for sid in ("mobile-app-visual-design", "web-product-visual-design"):
        assert f"id: '{sid}'" in SKILLS_TS


def test_multi_angle_upload_additional_parity_691():
    # #691/#687: right pane exactly Upload then Additional; prompt defaults live in instructions, notes feed the ask
    e = _entries()["universal-multi-angle-grid"]
    assert "inputs: MULTI_ANGLE_INPUTS }" in e and "presets:" not in e
    # #1003: angle copy is planned per subject; the old universal shot list is gone.
    assert "pure 90° side profile" not in e and "neutral seamless" not in e
    assert "angleBrief" not in e and "subjectImage" not in e and "VISUAL" not in e
    assert "Additional notes" in e
    inputs_def = SKILLS_TS.split("const MULTI_ANGLE_INPUTS", 1)[1].split("\n", 1)[0]
    assert "Upload file" in inputs_def and "Additional notes" in inputs_def
    assert "ex594(" not in e  # #751 HOLD: example media = wash-748.json (1:1), no hand list
