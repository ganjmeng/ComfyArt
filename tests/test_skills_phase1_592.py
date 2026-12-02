"""#592 Phase1-S2: upgrade-9 production instructions / presets / inputs (no empty shells).
$0 static reads; no network."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS_TS = (ROOT / "src/skills.ts").read_text()

UPGRADE = ["brand-identity-director", "packaging-design-director", "poster-differentiated-compiler", "product-tvc-advertisement-generator", "character-sheet-design", "rednote-cover-maker", "motion-poster-generator", "banner-design-director", "cover-design-director"]
EFFECT = {"poster-differentiated-compiler", "banner-design-director", "cover-design-director"}  # #641: thumbnail dialog parity → EFFECT_INPUTS
TEMPLATE_COUNTS = {"product-tvc-advertisement-generator": 7, "brand-identity-director": 6, "packaging-design-director": 5, "character-sheet-design": 8, "motion-poster-generator": 2}  # product 7 (#784); motion 2 (#806)


def _entries() -> dict[str, str]:
    a = SKILLS_TS.index("export const BUILTIN_SKILLS")
    block = SKILLS_TS[a:next(i for i in (SKILLS_TS.find("\n])\n", a), SKILLS_TS.find("\n]\n", a)) if i >= 0)]
    parts = re.split(r"\n  \{ id: '", block)[1:]
    return {p.split("'", 1)[0]: p for p in parts}


def _instructions(entry: str) -> str:
    m = re.search(r"instructions: ((?:'([^']*)')|(?:`([^`]*)`))", entry)
    assert m, entry[:80]
    return m.group(2) if m.group(2) is not None else m.group(3)


def test_upgrade9_instructions_are_multistep_production():
    entries = _entries()
    for sid in UPGRADE:
        instr = _instructions(entries[sid])
        if sid not in ("poster-differentiated-compiler", "cover-design-director"):
            assert "You are a production" in instr, sid
        # Quoted TS string stores steps as backslash-n escapes.
        assert r"\n1)" in instr and r"\n2)" in instr, sid
        if sid in ("packaging-design-director", "poster-differentiated-compiler", "cover-design-director"):
            # #1047: DEFAULT PATH is steps 1–4. Do not require a fifth step and do not pad an empty one.
            assert r"\n4)" in instr and r"\n5)" not in instr, sid
        else:
            assert r"\n5)" in instr, sid
        assert "demo" not in instr.lower()
        assert len(instr) >= 400, (sid, len(instr))


def test_upgrade9_presets_examples_inputs_complete():
    entries = _entries()
    for sid in UPGRADE:
        e = entries[sid]
        assert "inputs:" in e, sid
        if sid in EFFECT:
            assert ("inputs: REF_CARD_INPUTS_687 }" if sid in ("poster-differentiated-compiler", "banner-design-director", "interior-architectural-visualization") else "inputs: EFFECT_INPUTS }") in e, sid  # #687
            assert len(re.findall(r"\bP\('", e)) == 0, sid
            if sid == "cover-design-director":
                assert "titleCopy" not in e, sid
                assert "cover: cover643('cover-design-director')" in e and "ex643(" not in e and "feat643('cover-design-director'" in e, sid
                assert "video: video('cover-design-director')" in e, sid
                assert "examples: [video(" not in e, sid  # #751 HOLD: Final examples = raw + wash-748.json (1:1, pendingWash)
            else:
                assert "ex541(" not in e and "examples: [video(" not in e, sid  # #751 HOLD: Final examples = raw + wash-748.json (1:1, pendingWash)
        elif sid == "rednote-cover-maker":
            # #635 Phase2-S2: Fashion UGC presets coexist with RedNote examples; custom inputs
            assert "ex541(" not in e, sid  # #751 HOLD: Final examples = raw + wash-748.json (1:1, pendingWash)
            assert "inputs: EFFECT_INPUTS" not in e, sid
            assert len(re.findall(r"\bP\('", e)) >= 2, sid
            body = e.split("presets:", 1)[1].split("inputs:", 1)[0]
            assert len(re.findall(r"Style: |Focus on |Template: ", body)) >= 2, sid
        else:
            n = TEMPLATE_COUNTS[sid]
            if not n:
                assert "presets:" not in e and len(re.findall(r"\bP\('", e)) == 0, sid
                continue
            assert len(re.findall(r"\bP\('", e)) == n, sid
            if sid == "motion-poster-generator":  # #806: production prompts, not Style:/Template: stubs
                assert "MOTION_POSTER_PROMPT" in e and "MOTION_START_END_PROMPT" in e
                assert "source_image" in e and "start_frame" in e and "motion_brief" in e
                continue
            # Count only preset prompt prefixes, not instruction prose
            body = e.split("presets:", 1)[1].split("inputs:", 1)[0]
            assert len(re.findall(r"Style: |Focus on |Template: ", body)) == n, sid


def test_upgrade9_keeps_existing_media_pins():
    entries = _entries()
    for sid in UPGRADE:
        e = entries[sid]
        pins = {
            "cover-design-director": (
                "cover: cover643('cover-design-director')",
                "video: video('cover-design-director')",
                "feat643('cover-design-director'",
                "quickStartCover: quickStartCover('cover-design-director')",
            ),
            "rednote-cover-maker": (  # #687
                "cover: cover687('rednote-cover-maker')",
                "video: video687('rednote-cover-maker')",
                "feat687('rednote-cover-maker', [1, 2, 3, 4, 5])",
            ),
            "packaging-design-director": (  # #777 cover; hover stays video()
                "cover: cover777('packaging-design-director')",
                "video: video('packaging-design-director')",
                "featured: feedCovers('packaging-design-director')",
            ),
            "banner-design-director": (  # #778 hover mp4
                "cover: cover('banner-design-director')",
                "video: pinned('778/wash/banner/examples', WASH_778_EX01, '01.mp4')",
                "featured: feedCovers('banner-design-director')",
            ),
        }.get(sid)
        if pins:
            for needle in pins:
                assert needle in e, (sid, needle)
        else:
            assert f"cover: cover('{sid}')" in e, sid
            assert f"video: video('{sid}')" in e, sid
            assert f"featured: feedCovers('{sid}')" in e, sid


def test_no_competitor_brand_in_src_skills():
    assert "Lovart" not in SKILLS_TS and "lovart" not in SKILLS_TS
