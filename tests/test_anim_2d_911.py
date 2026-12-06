"""#1097 (#911 #24 anim-2d / 2D Animation Converter) offline unit tests ($0, no provider call):
1. Naming, description and entry: zh/en chip names, plazaComposerDefault, live-video -> flat 2D cel-shaded
   instructions (zero-preselect ask_user, reference_videos + <Video 1>, 5 s / high-res confirm).
2. Output contract: anim-2d is an OUTPUTS agent_plan/video row (not TYPE_OUTPUTS_982 / PROVISIONAL_982) and the
   frontend SKILL_OUTPUT row matches it.
3. api/paid_guard.py accepts reference_videos for generate_video and still blocks a call that passes no reference.
4. Zero-hardcode invariants (no pixel/ratio lock, no fixed question or option text, no "uploaded file").
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ComfyArt.api import paid_guard
from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot import skill_output as so
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    OUTPUTS,
    PROVISIONAL_982,
    SOURCE_VIDEO_SKILLS,
    TYPE_OUTPUTS_982,
    VIDEO_SKILLS,
    accepted_image_counts,
    agent_visible_output,
    resolve,
    run_hint,
    strip_ask_preselect,
)

ROOT = Path(__file__).resolve().parent.parent
SKILLS_TS = (ROOT / "src" / "skills.ts").read_text(encoding="utf-8")
SKILL_OUTPUT_PY = (ROOT / "bot" / "skill_output.py").read_text(encoding="utf-8")
ZH_JSON = json.loads((ROOT / "src" / "locales" / "zh.json").read_text(encoding="utf-8"))
EN_JSON = json.loads((ROOT / "src" / "locales" / "en.json").read_text(encoding="utf-8"))
SID = "anim-2d"


def _entry() -> str:
    """The whole anim-2d entry of BUILTIN_SKILLS (instructions through inputs)."""
    start = SKILLS_TS.index(f"{{ id: '{SID}', name: t('skills.anim2d')")
    end = SKILLS_TS.index("inputs: NEARMISS_INPUTS }", start) + len("inputs: NEARMISS_INPUTS }")
    return SKILLS_TS[start:end]


def _instructions() -> str:
    entry = _entry()
    m = re.search(r"instructions: '((?:[^'\\]|\\.)*)'", entry)
    assert m, "anim-2d instructions literal not found"
    return m.group(1)


def test_naming_description_and_plaza_entry():
    assert ZH_JSON["skills.anim2d"] == "2D动画转换器"
    assert EN_JSON["skills.anim2d"] == "2D Animation Converter"
    assert "实拍视频" in ZH_JSON["skills.desc.anim-2d"] and "2D" in ZH_JSON["skills.desc.anim-2d"]
    assert "video" in EN_JSON["skills.desc.anim-2d"].lower()
    for stale in ("静帧", "分层素材"):
        assert stale not in ZH_JSON["skills.desc.anim-2d"]
    assert "Still/layered" not in EN_JSON["skills.desc.anim-2d"]
    for alias in (SID, "2D动画转换器", "2D Animation Converter"):
        assert resolve(alias) == SID
    entry = _entry()
    assert "plazaComposerDefault: true" in entry
    assert "inputs: NEARMISS_INPUTS" in entry  # collection form / field parity untouched
    assert entry.count("P('") == 2  # the two collection templates stay


def test_instructions_are_live_video_to_flat_cel_shaded_with_source_video_refs():
    ins = _instructions()
    low = ins.lower()
    # Positioning: live-action video -> flat 2D cel-shaded cartoon, not still-image animation.
    assert "live-action video" in low and "flat 2d cel-shaded" in low
    assert "still or layered art" not in low and "primary visual" not in low
    # Style transfer only; nothing unrelated carried over from a style reference.
    assert "camera rhythm" in low and "composition" in low and "subject motion" in low
    for needle in ("crisp black outlines", "flat matte color blocks", "minimal shading", "geometric color-block backgrounds"):
        assert needle in low, needle
    assert "unrelated characters, props, clothing patterns, text, or watermarks" in low
    # Turn 1: no source video -> never refuse, one zero-preselect ask_user card, nothing paid.
    assert "never refuse" in low and "never generate or charge anything on that turn" in low
    assert "ask_user once" in low and "zero preselected options" in low and "allow_other true" in low
    assert "upload the source video" in low
    assert "style direction" in low and "audio preference" in low
    # 5 s / high resolution: confirm trim or split before generating.
    assert "5 seconds" in low and "high resolution" in low and "trim or split" in low
    # Paid step: quote_plan, explicit confirmation, generate_video with reference_videos + <Video 1>.
    assert "quote_plan" in low and "explicit user confirmation" in low
    assert "generate_video" in low and "reference_videos" in low and "<Video 1>" in ins
    assert "base footage and motion source" in low
    assert "image-to-video detour" in low and "extract still frames" in low


def test_output_contract_moved_out_of_typed_and_provisional_tables():
    assert SID not in TYPE_OUTPUTS_982
    assert SID not in PROVISIONAL_982
    assert "provisional" not in OUTPUTS[SID]
    row = OUTPUTS[SID]
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["media"] == "video"
    assert row["ratio_pixels"] is AGENT_PLAN_RATIO_PIXELS or row["ratio_pixels"] == AGENT_PLAN_RATIO_PIXELS
    assert SID in VIDEO_SKILLS and SID in SOURCE_VIDEO_SKILLS
    assert accepted_image_counts(SID) is None  # count follows the confirmed plan, never a fixed image count
    # No user-ratio lock table: a video's ratio follows its source video.
    assert SID not in so.USER_RATIOS
    vis = agent_visible_output(row, "")
    assert vis is not None
    for k in ("width", "height", "ratio", "images", "presets"):
        assert k not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)
    assert vis["media"] == "video"


def test_frontend_skill_output_row_matches_python_row():
    block = re.search(r"export const SKILL_OUTPUT[\s\S]*?\n\}", SKILLS_TS).group(0)
    line = next(ln for ln in block.splitlines() if ln.strip().startswith(f"'{SID}':"))
    assert "agent_plan: true" in line
    assert "no_placeholder_quote: true" in line
    assert "ratio_pixels: AGENT_PLAN_RATIO_PIXELS" in line
    assert "media: 'video'" in line
    assert "provisional" not in line and "refs:" not in line
    row = OUTPUTS[SID]
    assert f"width: {row['width']}, height: {row['height']}, ratio: '{row['ratio']}', images: {row['images']}" in line
    # Same shape as the sibling video agent_plan row (product TVC), key for key.
    sibling = next(ln for ln in block.splitlines() if ln.strip().startswith("'product-tvc-advertisement-generator':"))
    keys = lambda s: re.findall(r"(\w+):", s.split(":", 1)[1])  # noqa: E731
    assert keys(line) == keys(sibling)
    # The ratio table itself is the shared one on both sides.
    table = re.search(r"export const AGENT_PLAN_RATIO_PIXELS[\s\S]*?\n\}", SKILLS_TS).group(0)
    for ratio, (w, h) in AGENT_PLAN_RATIO_PIXELS.items():
        assert f"'{ratio}': [{w}, {h}]" in table, ratio


def test_run_hint_is_video_contract_and_non_polluting():
    brief = "把我拍的海边手冲咖啡短视频转成扁平 2D 赛璐璐卡通风格"
    hint = run_hint("2D动画转换器", user_text=brief)
    assert "skill='anim-2d'" in hint
    assert "reference_videos" in hint and "<Video 1>" in hint
    assert "quote_plan" in hint
    assert "no paid call" in hint and "zero-preselect" in hint
    assert "no still/storyboard image" in hint
    assert brief not in hint
    # No pixel or ratio lock: the video follows its source.
    assert not re.search(r"\d{3,4}\s*[x×]\s*\d{3,4}", hint)
    assert "ratio=" not in hint and "ratio table" not in hint and "The user named ratio" not in hint
    assert "follow the source video" in hint
    explicitly_scoped = run_hint(SID, user_text=brief + " 全部用4:5")
    assert "follow the source video" in explicitly_scoped
    assert "ratio=4:5" not in explicitly_scoped
    # Another agent_plan row keeps its own image hint (the video branch is anim-2d only).
    other = run_hint("产品广告片", user_text="x")
    assert "reference_videos" not in other and "Every generate_image passes" in other


def test_ask_card_is_zero_preselect_and_free_text_allowed():
    raw = {
        "defaults": ["A"],
        "questions": [{
            "id": "q1", "prompt": "q", "defaults": ["A"], "allow_other": True,
            "options": [{"id": "A", "label": "a", "recommended": True}, {"id": "B", "label": "b"}],
        }],
    }
    cleaned = strip_ask_preselect(raw, SID)
    assert "defaults" not in cleaned and "defaults" not in cleaned["questions"][0]
    assert all("recommended" not in o for o in cleaned["questions"][0]["options"])
    assert cleaned["questions"][0]["allow_other"] is True


def test_confirm_card_policy_comes_from_the_row():
    step = {"tool": "generate_video", "arguments": {"prompt": "p", "skill": SID, "reference_videos": ["shape:v1"]}}
    assert pq._skill_row_flag(step["arguments"], "always_confirm") is True
    assert pq._confirm_ttl([step]) == 600.0


# --- api/paid_guard.py: reference_videos ------------------------------------------------------

def test_paid_guard_declares_reference_videos_for_generate_video_only():
    fields = paid_guard.REF_FIELDS["generate_video"]
    assert "reference_videos" in fields
    assert fields[:3] == ("first_frame", "last_frame", "reference_images")  # image fields keep their order
    assert "reference_videos" not in paid_guard.REF_FIELDS["generate_image"]


def test_passes_ref_accepts_source_video_id_in_reference_videos():
    refs = ["shape:vid1"]
    assert paid_guard.passes_ref("generate_video", {"prompt": "p", "reference_videos": ["shape:vid1"]}, refs)
    assert paid_guard.passes_ref("generate_video", {"prompt": "p", "reference_videos": ["shape:x", "shape:vid1"]}, refs)
    # A bare string id and the older image fields keep working.
    assert paid_guard.passes_ref("generate_video", {"prompt": "p", "reference_videos": "shape:vid1"}, refs)
    assert paid_guard.passes_ref("generate_video", {"prompt": "p", "first_frame": "shape:vid1"}, refs)
    assert paid_guard.passes_ref("generate_video", {"prompt": "p", "reference_images": ["shape:vid1"]}, refs)
    # Still blocked: no reference at all, or only some other video id.
    assert not paid_guard.passes_ref("generate_video", {"prompt": "p"}, refs)
    assert not paid_guard.passes_ref("generate_video", {"prompt": "p", "reference_videos": ["shape:other"]}, refs)
    # No required refs (the common case): nothing is ever blocked.
    assert paid_guard.passes_ref("generate_video", {"prompt": "p"}, [])
    # generate_image does not take reference_videos as a ref field.
    assert not paid_guard.passes_ref("generate_image", {"prompt": "p", "reference_videos": ["shape:vid1"]}, refs)


def test_attached_video_lines_never_become_required_refs():
    text = ("Use the ComfyArt skill 'anim-2d'. 转换这段商品展示视频\n"
            "[Attached video 1: shape id shape:vid1 — /view?v. Use the shape id with reference_videos.]")
    assert paid_guard.product_refs(text) == []


def test_before_call_does_not_block_valid_source_video_reference():
    chat = "anim-2d-1097"
    try:
        # The user typed the source video id next to a product word, so the guard requires that id.
        text = "把商品展示视频（视频 id: shape:vid1）转成扁平 2D 卡通"
        guard = paid_guard.begin_turn(chat, text=text, provider_text=text, lang="zh")
        assert guard.refs == ["shape:vid1"]
        ok = {"prompt": "<Video 1> is the base footage", "reference_videos": ["shape:vid1"], "skill": SID}
        assert paid_guard.before_call(chat, "generate_video", ok) is None
        assert paid_guard.fallback_allowed(chat, "generate_video", ok) is True
        bare = paid_guard.before_call(chat, "generate_video", {"prompt": "no reference"})
        assert bare and "shape:vid1" in bare
        assert paid_guard.fallback_allowed(chat, "generate_video", {"prompt": "no reference"}) is False
    finally:
        paid_guard.TURNS.pop(chat, None)


# --- zero-hardcode invariants -----------------------------------------------------------------

def test_zero_hardcode_invariants():
    ins = _instructions()
    entry = _entry()
    assert "uploaded file" not in SKILLS_TS.lower()
    assert "uploaded file" not in SKILL_OUTPUT_PY.lower()
    # No fixed question text, option arrays or pixel/ratio locks in the skill brief.
    assert not re.search(r"\d{3,4}\s*[x×]\s*\d{3,4}", ins)
    assert not re.search(r"\bratio[=:]\s*['\"]?\d+:\d+", ins)
    assert "options:" not in ins and "options [" not in ins and "[{id:" not in ins
    assert "without hardcoding fixed questions, options, ratios, or pixel sizes" in ins
    # The row has no placeholder canvas leaking into a real quote, and no ratio/pixel lock keys.
    row = OUTPUTS[SID]
    assert row["no_placeholder_quote"] is True and row.get("lock") is None
    assert "exact_size_models" not in row and "presets" not in row and "stages" not in row and "calls" not in row
    # Collection templates are style prose only (no forbidden still-image wording, no pixel locks).
    for preset in re.findall(r"P\('[^']*', '[^']*', '[^']*', '([^']*)'", entry):
        assert preset.startswith("Style: ") and "source video" in preset
        assert not re.search(r"\d{3,4}\s*[x×]\s*\d{3,4}", preset) and "from the still" not in preset
    # api/auto_models.json is not part of this skill change; pin follows merged main (#1064 unpin).
    import hashlib
    assert hashlib.sha256((ROOT / "api" / "auto_models.json").read_bytes()).hexdigest() == (
        "30d65b166118787ca918d090c7cd510e4baa7cf931dc58e414cb1564f231a944")  # inherit main@6f844b16 (cover-design-director unpinned)
