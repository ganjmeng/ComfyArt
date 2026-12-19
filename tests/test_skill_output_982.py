"""#982 — no declared canvas must not fall back to a smaller default.

The $0 audit (#911 comment 6873212793) saw 512x512, but that was the fixed
512 red image in `tests/test_e2e_comment_edit.py` (`RESULT`, line 45), not a
production size. The real page always sends width/height: `GENERATOR_DEFAULTS`
resolution 1K (`GeneratorShape.tsx:22`) -> `targetSize` short side 1024
(`generate.ts:47-53`) -> `pixelSizeOf` (`:62-70`) -> the WaveSpeed request.

Product HOLD 6874283882: keep the floor mechanism, but floor != product default.
- 8 skills are accepted at 1024x1024.
- 25 get a typed default: 16:9 1824x1024, 3:4 1024x1360, multi-ratio packs,
  9:19.5, 4:3, video stills, follow-ref, multi-asset kits.
- 6 pinned skills stay untouched (paired follow-up card).
- A custom/unknown skill gets a neutral 1024x1024 last-resort floor; its explicit
  ratio uses the page's 1024 SHORT side, never a shrunken 1024 long side.

The literals are deliberate: reverting a type to 1:1, or changing
`pixels_for_ratio` back to long-side semantics, turns these red.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from PIL import Image

from ComfyArt.bot.skill_output import (
    CALL_PLAN_SKILLS,
    CHARACTER_PRESETS_982,
    FALLBACK_OUTPUT_982,
    FOLLOW_REF_SIZES,
    LOGO_MATERIAL_SIZE_982,
    LOGO_MATERIALS_982,
    OUTPUTS,
    PRESET_PLAN_SKILLS,
    VIDEO_SKILLS,
    accepted_image_counts,
    apply_generate,
    is_single,
    pixels_for_ratio,
    plan_for,
    preset_from_text,
    run_hint,
    single_image_skip,
)

ROOT = Path(__file__).resolve().parents[1]
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
LOGO = "logo-material-explorer"
CHARACTER = "character-sheet-design"

needs_node = pytest.mark.skipif(
    not (ROOT / "node_modules" / ".bin" / "rolldown").exists(),
    reason="needs node + node_modules",
)

LOGO_SIZE = (LOGO_MATERIAL_SIZE_982, LOGO_MATERIAL_SIZE_982, "1:1", 4)
CHARACTER_EXPECTED = {
    # Design 6874380577 raised 1:1; QA HOLD 6874585151 aligns it to the provider's
    # real 2K square (2048), editorial 3:4 is 1536x2048, 16:9 stays 2048x1152.
    "turnaround": (2048, 2048, "1:1", 1),
    "expression": (2048, 1152, "16:9", 1),
    "modeling": (2048, 1152, "16:9", 1),
    "outfit": (2048, 2048, "1:1", 1),
    "prop": (2048, 2048, "1:1", 1),
    "basic": (2048, 1152, "16:9", 1),
    "technical": (2048, 1152, "16:9", 1),
    "editorial": (1536, 2048, "3:4", 1),
}

# Product HOLD 6874283882: 8 accepted 1:1, 25 typed. Total 33 unpinned students.
SQUARE_1024 = {
    "logo-abstract", "fabric-collage", "naive-illustration",
}
WIDE_16_9 = {
    "banner-design-director", "product-website",
}
# The non-provisional wide skill is one image; the website
# skills that remain provisional multi-page sets are covered by CALLS.
# #1129: restaurant-website left this table for a single 16:9 agent_plan hero.
# #1137: interior-architectural-visualization left this table for a single 16:9 agent_plan hero.
# #1123: premium-website left this table for a plaza agent_plan path.
# #1133: ppt-visual left this table for one 16:9 presentation cover.
WIDE_16_9_SINGLE = {"banner-design-director"}
PORTRAIT_3_4 = {"yingzao"}
PHOTO_SPLIT = {"photo-split-poster"}
PACKS = set()
PHONE = set()
# #1135: crt-interface left this table for a single 4:3 agent_plan hero.
VIDEO = {
    "anim-2d",
}
FOLLOW_REF = set()
MULTI_ASSET = {"creator-identity", "live-promo-decor"}
TYPED = (SQUARE_1024 | WIDE_16_9 | PORTRAIT_3_4 | PHOTO_SPLIT | PACKS | PHONE
         | VIDEO | FOLLOW_REF | MULTI_ASSET)

# #982 design 6874380577: not final. These are the current provisional values;
# the test below says "this is what is provisional now", not "this is correct".
PROVISIONAL = {
    "photo-split-poster": "4:5 vs 3:4 pending visual review; current 4:5",
    "product-website": "page count pending visual review; current 3",
    "anim-2d": "still ratio pending visual review; current 16:9",
    "creator-identity": "asset set pending visual review; current avatar+cover+1:1",
    "live-promo-decor": "asset set pending visual review; current 3x 9:16",
}
PROVISIONAL_CURRENT = {
    "photo-split-poster": (1638, 2048, "4:5", 1),
    "product-website": (2048, 1152, "16:9", 3),
    "anim-2d": (2048, 1152, "16:9", 1),
    "creator-identity": (1024, 1024, "1:1", 3),
    "live-promo-decor": (1152, 2048, "9:16", 3),
}

CALLS = {
    "creator-identity": [
        (1024, 1024, "1:1"), (2048, 1152, "16:9"), (1024, 1024, "1:1")],
    "live-promo-decor": [
        (1152, 2048, "9:16"), (1152, 2048, "9:16"), (1152, 2048, "9:16")],
    "product-website": [
        (2048, 1152, "16:9"), (2048, 1152, "16:9"), (2048, 1152, "16:9")],
}
VIDEO_STILL = {
    "anim-2d": (2048, 1152, "16:9"),
}

# Still missing after this card: only the six pinned skills. Their pins own size
# (#708/#911/#912); a separate gap card covers their product defaults.
PINNED_MISSING = [
    "studio-model", "youtube-channel-banner",
    "ai-model", "product-to-packaging", "portrait-studio",
]


def _builtin_ids() -> list[str]:
    start = SKILLS.index("export const BUILTIN_SKILLS")
    end = SKILLS.index("/** #460/#461")
    seen: list[str] = []
    for sid in re.findall(r"id: '([^']+)'", SKILLS[start:end]):
        if sid not in seen:
            seen.append(sid)
    return seen


def test_the_typed_table_covers_every_unpinned_missing_skill():
    ids = _builtin_ids()
    declared = set(OUTPUTS)
    assert len(ids) == 49
    assert len(declared) == 43  # #911 multi-angle is interactive, not a static delivery row
    assert [sid for sid in ids if sid not in declared and sid != "universal-multi-angle-grid"] == PINNED_MISSING
    assert TYPED == set(declared) - {  # 8 existing + 2 (logo/character) + 33 typed
        "before-after", "universal-multi-angle-grid", "pose-fission", "game-art",
        "linkedin-banner", "clothing-swap", "brand-identity-director",
        "taobao-product",
        "packaging-design-director", "meta-ads-creative-director", "product-tvc-advertisement-generator", "flash-cut-video", "mobile-app-visual-design", "rednote-cover-maker", "poster-differentiated-compiler", "lifestyle-scene", "marketing-campaign-generator", "style-transfer", "web-product-visual-design", "logo-animation", "restaurant-website", "interior-architectural-visualization", "crayon-sketch", "promo-ecommerce", "person-swap", "commerce-strategist", "cover-design-director", "premium-website", "ppt-visual", "crt-interface", "motion-poster-generator", "animated-poster", LOGO, CHARACTER,
    }
    assert CALL_PLAN_SKILLS == set(CALLS)
    assert VIDEO_SKILLS == VIDEO | {"product-tvc-advertisement-generator", "flash-cut-video", "logo-animation", "motion-poster-generator", "animated-poster"}


def test_logo_default_is_four_1254_square_material_studies():
    # #1052: logo-material-explorer moved to agent_plan + no_placeholder_quote + always_confirm
    # (no hardcoded 4x1254 lock or fixed 4-material list).
    row = OUTPUTS[LOGO]
    assert row["agent_plan"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert "materials" not in row and "lock" not in row
    assert row["names"] == (LOGO, "标志材质探索器", "徽标材质探索器", "Logo Material Explorer")
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 2048, "1:1", 1)
    # Explicit ratio maps through ratio_pixels and preserves refs; missing ratio stays placeholder-free.
    args = apply_generate({"skill": LOGO, "prompt": "brushed metal logo",
                           "refs": ["shape:logo"], "ratio": "1:1", "count": 1}, LOGO)
    assert (args["width"], args["height"], args["ratio"], args["count"]) == (2048, 2048, "1:1", 1)
    assert args["size_lock"] is True and args["skill"] == LOGO
    assert "size_lock_mode" not in args
    assert args["refs"] == ["shape:logo"]
    again = apply_generate(dict(args))
    assert (again["width"], again["height"], again["ratio"], again["count"]) == (2048, 2048, "1:1", 1)
    bare = apply_generate({"skill": LOGO, "prompt": "logo study", "refs": ["shape:logo"]}, LOGO)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare
    hint = run_hint("Logo Material Explorer")
    assert "exactly once" not in hint
    assert "1254" not in hint and "exactly 4 separate images" not in hint
    assert "skill='logo-material-explorer'" in hint and "count=1" in hint
    assert "16:9" in hint and "1:1" in hint
    assert is_single(LOGO) is False
    assert accepted_image_counts(LOGO) is None
    assert single_image_skip("generate_image", LOGO, "en", 1) is None


def test_character_has_one_plan_per_template():
    assert set(CHARACTER_PRESETS_982) == set(CHARACTER_EXPECTED)
    assert PRESET_PLAN_SKILLS == {"brand-identity-director",
                                  "packaging-design-director", CHARACTER}
    assert (OUTPUTS[CHARACTER]["width"], OUTPUTS[CHARACTER]["height"],
            OUTPUTS[CHARACTER]["ratio"], OUTPUTS[CHARACTER]["images"]) == CHARACTER_EXPECTED["turnaround"]
    assert (OUTPUTS[CHARACTER]["width"], OUTPUTS[CHARACTER]["height"]) == (2048, 2048)
    for pid, want in CHARACTER_EXPECTED.items():
        plan = plan_for(CHARACTER, pid)
        assert (plan["width"], plan["height"], plan["ratio"], plan["images"]) == want, pid
        assert plan["preset"] == pid and plan["total_images"] == 1


@pytest.mark.parametrize("pid", list(CHARACTER_EXPECTED))
def test_character_each_template_fills_and_states_its_own_canvas(pid):
    want = CHARACTER_EXPECTED[pid]
    args = apply_generate({"skill": CHARACTER, "preset": pid, "prompt": "character sheet"}, CHARACTER)
    assert (args["width"], args["height"], args["ratio"], args["count"]) == want
    assert args["size_lock"] is True and args["preset"] == pid and args["stage"] == 1
    again = apply_generate(dict(args))
    assert (again["width"], again["height"], again["ratio"],
            again["preset"], again["stage"]) == (*want[:3], pid, 1)
    hint = run_hint(CHARACTER, "", preset_id=pid)
    assert preset_from_text(hint) == pid
    assert f"template={pid}" in hint
    assert f"width={want[0]}" in hint and f"height={want[1]}" in hint and f"ratio={want[2]}" in hint
    assert "exactly once" in hint and "count=1" in hint
    assert is_single(CHARACTER, pid) is True


def test_character_without_a_template_uses_turnaround():
    # #1054: plaza default path (no template selected) is agent-planned with no placeholder/turnaround lock.
    bare = apply_generate({"skill": CHARACTER, "prompt": "a character"}, CHARACTER)
    assert not bare.get("preset") and "width" not in bare and "height" not in bare and "size_lock" not in bare
    planned = apply_generate({"skill": CHARACTER, "prompt": "a character", "ratio": "16:9"}, CHARACTER)
    assert (planned["width"], planned["height"], planned["ratio"]) == (2048, 1152, "16:9")
    assert not planned.get("preset")
    hint = run_hint(CHARACTER)
    assert "no template selected" in hint and "quote_plan" in hint and "template=turnaround" not in hint


@pytest.mark.parametrize("sid", sorted(SQUARE_1024))
def test_accepted_square_skills_are_1024(sid):
    args = apply_generate({"skill": sid, "prompt": "a still"}, sid)
    assert (args["width"], args["height"], args["ratio"], args["count"]) == (1024, 1024, "1:1", 1)
    assert args["size_lock"] is True and args["skill"] == sid
    assert is_single(sid) is True


def test_taobao_product_defaults_to_one_2k_image_in_the_shared_agent_plan():
    sid = "taobao-product"
    row = OUTPUTS[sid]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 2048, "1:1", 1)
    assert all(row[key] is True for key in ("agent_plan", "no_template_default", "no_placeholder_quote", "always_confirm"))
    assert row["confirm_ttl_s"] == 600
    for ratio, pixels in (("1:1", (2048, 2048)), ("3:4", (1536, 2048))):
        args = apply_generate({"skill": sid, "prompt": "main image", "ratio": ratio}, sid)
        assert (args["width"], args["height"]) == pixels
        assert (args["ratio"], args["count"], args["size_lock"], args["skill"]) == (ratio, 1, True, sid)
    hint = run_hint(sid)
    assert "no template selected" in hint
    assert "exactly 4 separate 1:1 images" not in hint


def test_poster_allows_one_or_two_images_at_3_to_4():
    # #1062: poster moved to general agent_plan + no_placeholder_quote + always_confirm
    # (no hardcoded 3:4 default); Stage 1 16:9 board and Stage 2 user-selected ratio (e.g. 2:3)
    # resolve via AGENT_PLAN_RATIO_PIXELS.
    sid = "poster-differentiated-compiler"
    row = OUTPUTS[sid]
    assert row.get("agent_plan") is True and row.get("no_placeholder_quote") is True
    assert row.get("always_confirm") is True
    args_169 = apply_generate({"skill": sid, "prompt": "a board", "ratio": "16:9"}, sid)
    assert (args_169["width"], args_169["height"], args_169["ratio"]) == (2048, 1152, "16:9")
    args_23 = apply_generate({"skill": sid, "prompt": "a poster", "ratio": "2:3"}, sid)
    assert (args_23["width"], args_23["height"], args_23["ratio"]) == (1366, 2048, "2:3")
    hint = run_hint(sid)
    assert "width=1536 height=2048 ratio=3:4" not in hint


def test_flash_cut_stays_16_9_2k_and_is_not_a_1_1_todo():
    """#1070: flash-cut-video uses agent_plan 16:9 2K video contract (not a 1:1 TODO)."""
    row = OUTPUTS["flash-cut-video"]
    assert row["agent_plan"] is True
    assert (row["width"], row["height"], row["ratio"]) == (2048, 1152, "16:9")
    assert row.get("media") == "video"


def test_mobile_app_keeps_main_9_21_two_screens():
    """#1066: mobile-app-visual-design uses staged agent_plan with 16:9 direction board default and 9:21 phone ratio in ratio_pixels."""
    row = OUTPUTS["mobile-app-visual-design"]
    assert row["agent_plan"] is True
    assert (row["width"], row["height"], row["ratio"]) == (2048, 1152, "16:9")
    assert row["ratio_pixels"]["9:21"] == (880, 2048)


def test_character_and_rednote_sizes_are_unchanged_from_985():
    assert (OUTPUTS["character-sheet-design"]["width"],
            OUTPUTS["character-sheet-design"]["height"],
            OUTPUTS["character-sheet-design"]["ratio"]) == (2048, 2048, "1:1")
    assert CHARACTER_PRESETS_982["turnaround"]["width"] == 2048
    assert CHARACTER_PRESETS_982["editorial"] == {
        "width": 1536, "height": 2048, "ratio": "3:4", "images": 1,
        "name": "Editorial Fashion Sheet",
    }
    # rednote/meta 4:5 and 9:16 stay on the #985 provider-2K convention.
    assert OUTPUTS["rednote-cover-maker"].get("agent_plan") is True
    assert OUTPUTS["rednote-cover-maker"]["ratio_pixels"]["3:4"] == (1536, 2048)
    assert OUTPUTS["rednote-cover-maker"]["ratio_pixels"]["4:5"] == (1638, 2048)
    assert OUTPUTS["rednote-cover-maker"]["ratio_pixels"]["9:16"] == (1152, 2048)
    # #1056: meta-ads-creative-director moved to agent_plan + AGENT_PLAN_RATIO_PIXELS.
    assert OUTPUTS["meta-ads-creative-director"]["agent_plan"] is True


@pytest.mark.parametrize("sid", sorted(WIDE_16_9_SINGLE))
def test_wide_skills_use_provider_2k(sid):
    args = apply_generate({"skill": sid, "prompt": "a wide frame"}, sid)
    assert (args["width"], args["height"], args["ratio"], args["count"]) == (2048, 1152, "16:9", 1)
    assert args["size_lock"] is True
    assert (args["width"], args["height"]) != (1024, 1024)
    assert is_single(sid) is True


@pytest.mark.parametrize("sid", sorted(PORTRAIT_3_4))
def test_portrait_skills_use_provider_2k_3to4(sid):
    args = apply_generate({"skill": sid, "prompt": "a portrait poster"}, sid)
    assert (args["width"], args["height"], args["ratio"], args["count"]) == (1536, 2048, "3:4", 1)
    assert args["size_lock"] is True
    assert (args["width"], args["height"]) != (1024, 1024)
    # poster's instruction says default 3:4; this is the regression the HOLD named.
    assert args["ratio"] == "3:4"


def test_photo_split_is_provisional_4to5():
    args = apply_generate({"skill": "photo-split-poster", "prompt": "split"}, "photo-split-poster")
    assert (args["width"], args["height"], args["ratio"]) == (1638, 2048, "4:5")
    assert OUTPUTS["photo-split-poster"]["provisional"].startswith("4:5 vs 3:4")


def test_crt_is_agent_plan_4_3_not_a_flat_fill():
    """#1135: crt-interface left the typed 4:3 row for one confirmed hero."""
    sid = "crt-interface"
    row = OUTPUTS[sid]
    assert row["agent_plan"] is True and row["no_placeholder_quote"] is True
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1536, "4:3", 1)
    # The CRT contract caps both the quote and execution at one 4:3 frame.
    explicit = apply_generate({"skill": sid, "prompt": "crt", "ratio": "4:3", "count": 5}, sid)
    assert (explicit["width"], explicit["height"], explicit["ratio"], explicit["count"]) == (2048, 1536, "4:3", 1)
    bare = apply_generate({"skill": sid, "prompt": "crt"}, sid)
    assert "width" not in bare and "height" not in bare
    assert is_single(sid) is True


@pytest.mark.parametrize("sid,want", sorted(VIDEO_STILL.items()))
def test_video_skills_have_a_still_default_not_a_one_image_film(sid, want):
    args = apply_generate({"skill": sid, "prompt": "a still"}, sid)
    assert (args["width"], args["height"], args["ratio"], args["count"]) == (*want, 1)
    assert OUTPUTS[sid]["media"] == "video"
    assert is_single(sid) is False
    # A second still is legitimate for storyboard/style candidates; never skip it.
    assert single_image_skip("generate_image", sid, "en", 1) is None
    hint = run_hint(sid)
    assert "video skill" in hint and "generate_video" in hint and "animate_image" in hint
    assert f"width={want[0]}" in hint and f"height={want[1]}" in hint


@pytest.mark.parametrize("sid", sorted(CALLS))
def test_multi_call_defaults_state_each_canvas(sid):
    row = OUTPUTS[sid]
    calls = CALLS[sid]
    assert len(row["calls"]) == len(calls)
    assert row["images"] == len(calls)
    assert (row["width"], row["height"], row["ratio"]) == calls[0]
    assert is_single(sid) is False
    hint = run_hint(sid)
    assert f"deliver exactly {len(calls)} separate images" in hint
    for i, (w, h, r) in enumerate(calls, 1):
        assert f"call {i}" in hint
        assert f"width={w}" in hint and f"height={h}" in hint and f"ratio={r}" in hint
        got = apply_generate({"skill": sid, "ratio": r, "prompt": f"call {i}"}, sid)
        assert (got["width"], got["height"], got["ratio"], got["count"]) == (w, h, r, 1)
        assert got["size_lock"] is True
    # No ratio → call 1; relay keeps the chosen call.
    first = apply_generate({"skill": sid, "prompt": "first"}, sid)
    assert (first["width"], first["height"], first["ratio"]) == calls[0]
    assert apply_generate(dict(first))["width"] == calls[0][0]


def _png(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 180, 160)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.parametrize("sid,fallback", [
    ("person-swap", (1536, 2048, "3:4")),
])
def test_follow_ref_skills_take_image_1_size(sid, fallback):
    assert sid in FOLLOW_REF_SIZES
    ref = _png(768, 1024)  # 3:4
    got = apply_generate({"skill": sid, "prompt": "x", "refs": ["shape:1"]}, sid, ref_image=ref)
    assert (got["width"], got["height"], got["ratio"]) == (1536, 2048, "3:4")
    assert got["size_lock"] is True
    bare = apply_generate({"skill": sid, "prompt": "x"}, sid)
    if sid == "person-swap":
        assert "width" not in bare and "height" not in bare
    else:
        assert (bare["width"], bare["height"], bare["ratio"]) == fallback
    hint = run_hint(sid)
    if sid == "person-swap":
        assert "exactly 3 separate images" not in hint
        assert "skill='person-swap'" in hint
    else:
        assert "image 1" in hint


def test_pixels_for_ratio_uses_provider_2k_output():
    # QA HOLD 6874585151: provider 2K is the fact source. The old 1024-short-side
    # values (1824x1024 / 1024x1360) did not match the provider's 2K canvas.
    assert pixels_for_ratio("16:9") == (2048, 1152)
    assert pixels_for_ratio("3:4") == (1536, 2048)
    assert pixels_for_ratio("4:5") == (1638, 2048)
    assert pixels_for_ratio("9:16") == (1152, 2048)
    assert pixels_for_ratio("4:3") == (2048, 1536)
    assert pixels_for_ratio("1:1") == (1024, 1024)
    assert pixels_for_ratio("9:21") == (880, 2048)
    assert pixels_for_ratio("wide") is None and pixels_for_ratio("0:1") is None
    assert pixels_for_ratio("16:9") != (1024, 576)
    assert pixels_for_ratio("3:4") != (768, 1024)
    assert pixels_for_ratio("16:9") != (1824, 1024)
    assert pixels_for_ratio("3:4") != (1024, 1360)


def test_typed_defaults_never_fall_below_the_main_card():
    """HOLD: the floor must not shrink what main already delivered at 1K."""
    card = {"1:1": (1024, 1024), "16:9": (1824, 1024), "3:4": (1024, 1360),
            "4:5": (1024, 1280), "9:16": (1024, 1824), "4:3": (1360, 1024)}
    checked = 0
    for sid, row in OUTPUTS.items():
        if sid in PINNED_MISSING or row.get("ratio") == "9:21":
            continue
        sizes = [row] + list(row.get("calls") or [])
        for item in sizes:
            if not item.get("ratio"):
                continue
            cw, ch = card[item["ratio"]]
            assert item["width"] >= cw and item["height"] >= ch, (sid, item, (cw, ch))
            checked += 1
    assert checked >= 40
    # The one design exception is the enum-supported phone frame.
    assert (OUTPUTS["mobile-app-visual-design"]["width"],
            OUTPUTS["mobile-app-visual-design"]["height"],
            OUTPUTS["mobile-app-visual-design"]["ratio"]) == (2048, 1152, "16:9")
    assert OUTPUTS["mobile-app-visual-design"]["ratio_pixels"]["9:21"] == (880, 2048)


def test_mobile_ratio_is_enum_supported_and_aliases_the_old_wording():
    # Design 6874380577: the page must accept 9:21 or startGenerator rejects it.
    assert "'9:21'" in (ROOT / "src/genOptions.ts").read_text(encoding="utf-8")
    got = apply_generate({"prompt": "x", "ratio": "9:19.5"}, "my-custom-skill")
    assert (got["ratio"], got["width"], got["height"]) == ("9:21", 880, 2048)
    assert got["size_lock"] is True


def test_custom_skill_floor_is_neutral_but_ratio_aware():
    custom = apply_generate({"prompt": "a still"}, "my-custom-skill")
    assert (custom["width"], custom["height"], custom["ratio"], custom["skill"]) == \
        (1024, 1024, "1:1", "my-custom-skill")
    assert custom["size_lock"] is True
    wide = apply_generate({"prompt": "x", "ratio": "16:9"}, "my-custom-skill")
    assert (wide["width"], wide["height"], wide["ratio"]) == (2048, 1152, "16:9")
    portrait = apply_generate({"prompt": "x", "ratio": "3:4"}, "my-custom-skill")
    assert (portrait["width"], portrait["height"], portrait["ratio"]) == (1536, 2048, "3:4")
    imported = {"prompt": "x", "skill": "my-custom-skill", "aspect_ratio": "3:4"}
    assert apply_generate(imported) == portrait
    assert apply_generate({**imported, "ratio": "16:9"}) == wide
    for ratio_alias in (" 16 ： 9 ", "32:18"):
        assert apply_generate({**imported, "aspect_ratio": ratio_alias}) == wide
    assert apply_generate({**imported, "ratio": " 3 ： 4 ", "aspect_ratio": "16:9"}) == portrait
    landscape = apply_generate({**imported, "aspect_ratio": "3:2"})
    assert (landscape["width"], landscape["height"]) == (2048, 1366)
    assert apply_generate({**imported, "aspect_ratio": "16:9 or 3:4"})["ratio"] == "1:1"
    assert apply_generate(portrait) == portrait
    assert apply_generate({"prompt": "x", "aspect_ratio": "auto"}, "my-custom-skill")["ratio"] == "1:1"
    assert apply_generate({"prompt": "cat"}) == {"prompt": "cat"}
    assert apply_generate({"prompt": "cat", "ratio": "1:1"}) == {"prompt": "cat", "ratio": "1:1"}


@pytest.mark.parametrize("sid", PINNED_MISSING)
def test_pinned_skills_keep_their_pin_owned_size(sid):
    args = apply_generate({"skill": sid, "prompt": "a still"}, sid)
    assert "width" not in args and "height" not in args
    assert "ratio" not in args and "size_lock" not in args


def test_explicit_size_wins_only_for_a_custom_floor():
    # A declared contract wins over a model-invented size (yingzao must stay 3:4).
    poster = apply_generate({"skill": "yingzao", "prompt": "x",
                             "width": 1536, "height": 1024, "ratio": "1:1"}, "yingzao")
    assert (poster["width"], poster["height"], poster["ratio"]) == (1536, 2048, "3:4")
    custom = "my-custom-skill"
    for size in (
        {"width": 1536, "height": 1024},
        {"resolution": "2k"},
        {"ratio": "16:9", "resolution": "2k"},
        {"edit_resolution": "2k"},
    ):
        for skill_arg in ({}, {"skill": ""}):
            args = {"prompt": "x", **size, **skill_arg}
            assert apply_generate(args, custom) == {**args, "skill": custom}
    args = {"prompt": "x", "width": 1536, "height": 1024, "skill": "another-custom-skill"}
    assert apply_generate(args, custom) == args
    tier = {"prompt": "x", "resolution": "2k", "aspect_ratio": "16:9"}
    assert apply_generate(tier, custom) == {"prompt": "x", "resolution": "2k", "ratio": "16:9", "skill": custom}
    assert apply_generate({**tier, "aspect_ratio": "9:19.5"}, custom) == {
        "prompt": "x", "resolution": "2k", "ratio": "9:21", "skill": custom,
    }
    pixels = {**args, "aspect_ratio": "32:18"}
    assert apply_generate(pixels, custom) == pixels


def test_agent_can_request_image_tiers():
    from ComfyArt.api import mcp
    from ComfyArt.bot.local_llm import LocalLlmProvider

    tool = next(t for t in mcp._tools_list()["tools"] if t["name"] == "generate_image")
    chat = LocalLlmProvider._build_tools([tool])[0]["function"]
    for schema in (tool["inputSchema"], chat["parameters"]):
        assert schema["properties"]["resolution"]["enum"] == ["1k", "2k", "4k"]
        assert "resolution" not in schema["required"]


@pytest.mark.asyncio
@pytest.mark.parametrize("extra,tier", [
    ({}, "4k"),
    ({"refs": ["shape:subject"], "aspect_ratio": " 16 ： 9 "}, "4k"),
    ({"skill": ""}, "4k"),
    ({"skill": "taobao-product"}, "2k"),
    ({"width": 2048, "height": 1152}, "2k"),
    ({"width": 2048, "height": 1152, "refs": ["shape:subject"], "resolution": None}, "2k"),
    ({"skill": "taobao-product", "width": 2048, "height": 1152}, "2k"),
])
async def test_imported_tier_reaches_canvas_and_quote(monkeypatch, extra, tier):
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.api.wavespeed import resolution_from_inputs

    sent = {}

    async def capture(action, args, *rest, **kwargs):
        sent.update(args)
        return {"ids": ["shape:job"], **{k: args[k] for k in ("width", "height") if k in args}}

    monkeypatch.setattr(canvas, "submit_command", capture)
    args = {"prompt": "x", "skill": "my-custom-skill", "ratio": "16:9", "resolution": "4k", **extra}
    if "aspect_ratio" in extra:
        args.pop("ratio")
    if args["resolution"] is None:
        args.pop("resolution")
    _, inputs = canvas.quote_route("generate_image", args)
    _, prefilled = canvas.quote_route("generate_image", apply_generate(args))
    assert inputs["resolution"] == prefilled["resolution"]
    receipt = await canvas._relay_run("generate_image", args, "", 20)
    assert inputs["ratio"] == sent["ratio"] == "16:9"
    actual = sent.get("edit_resolution") or resolution_from_inputs(sent, ["1k", "2k", "4k"])
    assert inputs["resolution"] == actual == tier
    if "width" in extra:
        assert "resolution" not in sent and "edit_resolution" not in sent
        assert inputs["size_lock"] is sent["size_lock"] is True
        if args.get("refs"):
            assert sent["edit_model"] == inputs["_model_choice"]["model"]
        assert receipt["requested_size"] == {"width": 2048, "height": 1152}
        assert receipt["delivered_size"] is None
    elif not sent.get("width"):
        assert not sent.get("size_lock") and "requested_size" not in receipt


def test_provisional_rows_are_explicit_not_final():
    """Design 6874380577: these values are TODO, not a product contract."""
    assert set(PROVISIONAL) == set(PROVISIONAL_CURRENT)
    assert len(PROVISIONAL) == 5  # #1138 animated-poster moved to agent_plan
    for sid, note in PROVISIONAL.items():
        row = OUTPUTS[sid]
        assert row.get("provisional") == note, sid
        assert (row["width"], row["height"], row["ratio"], row["images"]) == \
            PROVISIONAL_CURRENT[sid], sid
        hint = run_hint(sid)
        assert "PROVISIONAL" in hint and "visual review pending" in hint, (sid, hint)
        # Current value is deterministic, but the hint never calls it final.
        if sid not in CALLS:
            got = apply_generate({"skill": sid, "prompt": "x"}, sid)
            assert (got["width"], got["height"], got["ratio"]) == PROVISIONAL_CURRENT[sid][:3]


@needs_node
def test_ts_and_python_typed_rows_agree():
    from test_template_output_979 import js_report
    js = js_report()
    ts = js["skillOutput"]
    assert set(ts) == set(OUTPUTS)
    for sid, row in OUTPUTS.items():
        got = ts[sid]
        for key in ("width", "height", "images"):
            assert got[key] == row[key], (sid, key)
        assert got.get("ratio") == row.get("ratio"), sid
        assert got.get("media") == row.get("media"), sid
        assert got.get("refs") == row.get("refs"), sid
        assert got.get("calls") == row.get("calls"), sid
        assert got.get("provisional") == row.get("provisional"), sid
        assert got.get("images_min") == row.get("images_min"), sid
        assert got.get("images_max") == row.get("images_max"), sid
        assert got.get("lock") == row.get("lock"), sid
        assert tuple(got.get("materials") or ()) == tuple(row.get("materials") or ()), sid
    assert [p["id"] for p in js["presets"]["character"]] == list(CHARACTER_EXPECTED)


def test_generate_image_description_documents_the_typed_contract():
    from ComfyArt.api.mcp_tools import canvas
    desc = canvas.SPECS["generate_image"]["description"]
    assert "type default" in desc or "typed" in desc or "16:9" in desc
    assert "1024x1024" in desc
    assert "custom" in desc.lower() or "unknown" in desc.lower()


def test_no_declared_or_floored_output_is_512():
    for sid, row in OUTPUTS.items():
        assert (row["width"], row["height"]) != (512, 512), sid
    assert (FALLBACK_OUTPUT_982["width"], FALLBACK_OUTPUT_982["height"]) == (1024, 1024)


def test_logo_1254_selects_the_2k_tier_on_tier_only_models():
    from ComfyArt.api.wavespeed import _resolution
    assert _resolution(["1k", "2k", "4k"], 1254) == "2k"
    assert _resolution(["1k", "2k", "4k"], 1024) == "1k"
    # 1254 * 0.9 = 1128.6, so 1k (1024) does not qualify.
    assert 1024 < 1254 * 0.9 <= 2048
