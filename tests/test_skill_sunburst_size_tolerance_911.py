"""P1 hotfix (#911): Sunburst size tolerance and "a charged image is always delivered".

Bug on main 88cbd358: clothing-swap is pinned to openai/gpt-image-2.6-sunburst/edit and
locked to 1536×2048. Sunburst has no size field (only aspect_ratio + resolution 1k/2k/4k),
so 2k 3:4 comes back as 1664×2224. The exact-pixel size_lock rejected that already-charged
file (pred a266bb741a514ee8b664402a4a825854, $0.117) and the canvas got no image.

Fix (Tech, option A):
1. Sunburst-pinned skills (clothing-swap, studio-model) lock in ratio mode: ratio error <= 1%
   AND long side >= target long side. Pass -> the native file is delivered, no scale, no crop.
2. Every path: a charged file is ALWAYS delivered, even when the check fails. The failure is
   logged and carries a zh/en notice for the user. Nothing is resized to fake the target.

All provider calls go to a local mock (see test_wavespeed.ws). Nothing here is paid.
"""
from __future__ import annotations

import io
import json
import logging
import os
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest
from PIL import Image

from ComfyArt.api import wavespeed
from ComfyArt.api.image_delivery import RATIO_COVER
from ComfyArt.api.skill_size import (RATIO_MODE, audit_file, is_sunburst, ratio_error, ratio_ok,
                                     size_notice, size_reject)
from test_wavespeed import MODELS, ws  # noqa: F401 - pytest fixture (local mock WaveSpeed)

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = json.loads((ROOT / "tests/fixtures/wavespeed_catalog_subset.json").read_text(encoding="utf-8"))
SB_EDIT = "openai/gpt-image-2.6-sunburst/edit"
SB_T2I = "openai/gpt-image-2.6-sunburst/text-to-image"
QWEN = "wavespeed-ai/qwen-image-2.0/text-to-image"
PRED = "a266bb741a514ee8b664402a4a825854"


def _png(w: int, h: int, rgb=(12, 34, 56)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), rgb).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.parametrize("orientation, size, red_at", [(6, (60, 80), (15, 5)), (2, (80, 60), (35, 15))])
def test_delivery_audits_and_fits_displayed_pixels(orientation, size, red_at):
    from ComfyArt.api.image_delivery import audit_cover_file, flatten_opaque

    source = Image.new("RGBA", (80, 60))
    source.paste("red", (0, 0, 40, 60))
    exif = source.getexif()
    exif[274] = orientation
    buf = io.BytesIO()
    source.save(buf, "PNG", exif=exif)
    data = buf.getvalue()
    assert audit_file(data, size)["match"]
    assert "fitted" not in audit_cover_file(data, size)
    half = tuple(n // 2 for n in size)
    fitted = audit_cover_file(data, half)["fitted"]
    for raw, expected, scale in [(fitted, half, 1), (flatten_opaque(data), size, 2)]:
        with Image.open(io.BytesIO(raw)) as image:
            assert image.size == expected and 274 not in image.getexif()
            assert image.getpixel(tuple(n * scale for n in red_at))[:3] == (255, 0, 0)


@pytest.fixture
def sunburst_catalog():
    added = [FIXTURE[m] for m in (SB_EDIT, SB_T2I, QWEN) if not any(x.get("model_id") == m for x in MODELS)]
    MODELS.extend(added)
    wavespeed._catalog.update({"at": 0.0, "models": {}})
    yield
    for m in added:
        MODELS.remove(m)
    wavespeed._catalog.update({"at": 0.0, "models": {}})


# ---------- QA 1-4: the ratio-mode validator ----------

def test_qa1_portrait_3x4_1664x2224_accepted_and_delivered_unscaled():
    body = _png(1664, 2224)
    out = audit_file(body, (1536, 2048), RATIO_MODE)
    assert out["match"] is True and out["error"] is None and out["notice"] is None
    assert out["provider_output"] == out["delivered"] == {"width": 1664, "height": 2224}
    assert out["requested"] == {"width": 1536, "height": 2048}
    assert out["ratio_error_pct"] == pytest.approx(0.2398, abs=1e-3)
    # exact mode would still call it a mismatch: the tolerance is only for ratio mode
    assert audit_file(body, (1536, 2048))["match"] is False


def test_qa2_landscape_4x3_2224x1664_accepted():
    out = audit_file(_png(2224, 1664), (2048, 1536), RATIO_MODE)
    assert out["match"] is True
    assert out["delivered"] == {"width": 2224, "height": 1664}


def test_qa3_ratio_error_exactly_1pct_accepted_1_01pct_rejected():
    # 1:1 target
    assert ratio_error((1000, 1000), (1010, 1000)) == Fraction(1, 100)
    assert ratio_ok((1000, 1000), (1010, 1000)) is True
    assert ratio_error((1000, 1000), (10101, 10000)) == Fraction(101, 10000)
    assert ratio_ok((1000, 1000), (10101, 10000)) is False
    # 3:4 target 1536×2048: 1818/2400 = 0.75 × 1.01 ; 30303/40000 = 0.75 × 1.0101
    assert ratio_error((1536, 2048), (1818, 2400)) == Fraction(1, 100)
    assert ratio_ok((1536, 2048), (1818, 2400)) is True
    assert ratio_error((1536, 2048), (30303, 40000)) == Fraction(101, 10000)
    assert ratio_ok((1536, 2048), (30303, 40000)) is False
    assert audit_file(_png(1818, 2400), (1536, 2048), RATIO_MODE)["match"] is True


def test_qa4_long_side_shorter_than_target_rejected():
    out = audit_file(_png(768, 1024), (1536, 2048), RATIO_MODE)
    assert ratio_error((1536, 2048), (768, 1024)) == 0  # ratio is perfect, long side is not
    assert out["match"] is False
    assert out["delivered"] == {"width": 768, "height": 1024}
    assert out["notice"] == {"kind": "size", "zh": "出图尺寸低于预期（实际 768×1024），已按原图交付。",
                             "en": "Output is smaller than expected (768×1024). Delivered as generated."}
    assert ratio_ok((2048, 1536), (1024, 768)) is False


def test_only_sunburst_ids_get_ratio_mode():
    assert is_sunburst(SB_EDIT) and is_sunburst(SB_T2I)
    assert not is_sunburst("openai/gpt-image-2.5-flare/edit")
    assert not is_sunburst("wavespeed-ai/qwen-image-2.0/text-to-image")


# ---------- QA 5: rejected but charged -> still delivered, logged, notice ----------

async def _locked(ws, model, feature, body, *, w=1536, h=2048, mode=RATIO_MODE, **extra):
    ws["cdn"] = body
    inputs = {"feature": feature, "model": model, "prompt": "p", "width": w, "height": h, "size_lock": True, "confirmed": True, **extra}
    if mode:
        inputs["size_lock_mode"] = mode
    task = await wavespeed.submit(inputs)
    sent_model, payload = ws["submits"][-1]
    assert sent_model == model
    for key in ("size_lock", "size_lock_mode"):
        assert key not in payload  # internal flags never reach WaveSpeed
    hist = await wavespeed.poll(task)
    return task, payload, hist[f"ws:{task}"]


def _saved(out) -> bytes:
    import folder_paths
    ref = out["outputs"]["ws"]["images"][0]
    return wavespeed._read(os.path.join(folder_paths.get_output_directory(), ref["subfolder"], ref["filename"]))



# Neutral copy: no failure wording and no hint to run it again. Covers ratio and exact mode.
_NEUTRAL_BANNED = ("失败", "0 张成功", "重跑", "再发起", "重新生成", "fail", "rerun", "retry", "try again",
                   "没有通过", "Not accepted")


def _assert_neutral(*texts: str) -> None:
    for text in texts:
        low = text.lower()
        for bad in _NEUTRAL_BANNED:
            assert bad.lower() not in low, (bad, text)

async def test_qa1_poll_accepts_1664x2224_and_saves_original_bytes(ws, sunburst_catalog):
    body = _png(1664, 2224)
    task, payload, out = await _locked(ws, SB_T2I, "text_to_image", body)
    assert payload.get("aspect_ratio") == "3:4" and payload.get("resolution") == "2k"
    assert "size" not in payload
    assert out["generation_succeeded"] is True
    assert out["size_check"] == {"match": True, "mode": "ratio", "ratio_error_pct": pytest.approx(0.2398, abs=1e-3)}
    assert "size_notice" not in out
    assert out["delivered_size"] == out["provider_output"] == {"width": 1664, "height": 2224}
    assert _saved(out) == body  # not scaled, not cropped
    assert wavespeed._jobs[task]["size_mode"] == RATIO_MODE


async def test_qa5_rejected_but_charged_is_delivered_logged_and_noticed(ws, sunburst_catalog, caplog):
    body = _png(768, 1024)
    caplog.set_level(logging.WARNING)
    task, _payload, out = await _locked(ws, SB_T2I, "text_to_image", body)
    assert out["status"]["status_str"] == "completed"
    assert out["generation_succeeded"] is True
    assert out["outputs"]["ws"]["images"], "a charged image must never be dropped"
    assert _saved(out) == body
    assert out["size_check"]["match"] is False and out["size_check"]["mode"] == "ratio"
    notice = out["size_notice"]
    assert notice["zh"] == "出图尺寸低于预期（实际 768×1024），已按原图交付。"
    assert notice["en"] == "Output is smaller than expected (768×1024). Delivered as generated."
    _assert_neutral(notice["zh"], notice["en"])
    _assert_neutral(size_reject((1536, 2048), (768, 1024)), audit_file(body, (1536, 2048), RATIO_MODE)["error"] or "")
    assert any("P1 size check failed for charged task" in r.getMessage() and task in r.getMessage() for r in caplog.records)
    submits = len(ws["submits"])
    await wavespeed.poll(task)
    assert len(ws["submits"]) == submits == 1  # no retry, no second charge


async def test_qa5_main_bug_exact_lock_on_sunburst_no_longer_drops_the_image(ws, sunburst_catalog):
    """Exact pixels still differ, but 1664×2224 vs 1536×2048 passes the #924 ratio rule, so there is no notice."""
    body = _png(1664, 2224)
    _task, _payload, out = await _locked(ws, SB_EDIT, "image_edit", body, mode=None,
                                         images=["https://cdn.test/person.png", "https://cdn.test/garment.png"])
    assert out["generation_succeeded"] is True
    assert _saved(out) == body
    assert out["size_check"] == {"match": False, "mode": "exact"}
    assert "size_notice" not in out
    assert size_reject((1536, 2048), (1664, 2224)) == ""
    assert audit_file(body, (1536, 2048))["notice"] is None


async def test_qa5_exact_skill_mismatch_and_unreadable_also_delivered(ws, sunburst_catalog):
    """Safety net is for all paths, not only Sunburst: linkedin 1584×396 lock, wrong file."""
    t2i = QWEN
    _t, payload, out = await _locked(ws, t2i, "text_to_image", _png(2048, 682), w=1584, h=396, mode=None)
    assert payload.get("size") == "1584*396"
    assert out["generation_succeeded"] is True and out["outputs"]["ws"]["images"]
    assert "2048×682" in out["size_notice"]["zh"]
    _assert_neutral(out["size_notice"]["zh"], out["size_notice"]["en"],
                    size_reject((1584, 396), (2048, 682)),
                    audit_file(_png(2048, 682), (1584, 396))["error"] or "")
    _t, _p, dead = await _locked(ws, t2i, "text_to_image", b"NOTPNG", w=1584, h=396, mode=None)
    assert dead["generation_succeeded"] is True and dead["outputs"]["ws"]["images"]
    assert dead["size_notice"]["kind"] == "unread" and "已按原图交付" in dead["size_notice"]["zh"]
    _assert_neutral(dead["size_notice"]["zh"], dead["size_notice"]["en"],
                    size_reject((1584, 396), None),
                    audit_file(b"NOTPNG", (1584, 396))["error"] or "")


async def test_ratio_mode_flag_ignored_for_non_sunburst_model(ws, sunburst_catalog):
    t2i = QWEN
    task, _p, out = await _locked(ws, t2i, "text_to_image", _png(1664, 2224))
    assert "size_mode" not in wavespeed._jobs[task]
    assert out["size_check"]["mode"] == "exact" and out["size_check"]["match"] is False
    assert out["generation_succeeded"] is True  # still delivered


def test_size_notice_is_bilingual():
    n = size_notice((1536, 2048), (768, 1024), RATIO_MODE)
    assert n and set(n) == {"kind", "zh", "en"}
    # Ratio off > 1% and a short long side both use the one #924 sentence, even when the file is larger
    # or the edges are mixed. Same ratio with a long side that is not shorter is a pass: no notice.
    bigger = size_notice((1000, 1000), (10101, 10000), RATIO_MODE)
    assert bigger and bigger["zh"] == "出图尺寸低于预期（实际 10101×10000），已按原图交付。"
    exact = size_notice((1024, 1280), (2048, 682))
    unread = size_notice((1024, 1280), None)
    assert exact and exact["zh"] == "出图尺寸低于预期（实际 2048×682），已按原图交付。"
    assert exact["en"] == "Output is smaller than expected (2048×682). Delivered as generated."
    assert size_notice((1152, 2048), (1440, 2560)) is None
    assert unread and unread["zh"] == "出图尺寸未能核对，已按原图交付。"
    assert unread["en"] == "Output size could not be checked. Delivered as generated."
    assert size_reject((1024, 1280), (2048, 682)) == f"{exact['zh']} / {exact['en']}"
    assert size_reject((1024, 1280), None) == f"{unread['zh']} / {unread['en']}"
    assert size_reject((1152, 2048), (1440, 2560)) == ""
    _assert_neutral(n["zh"], n["en"], exact["zh"], exact["en"], unread["zh"], unread["en"],
                    size_reject((1024, 1280), (2048, 682)), size_reject((1024, 1280), None))


# ---------- pin wiring: which skills lock in ratio mode ----------

def _pipeline(skill: str, refs: bool, size: dict) -> dict:
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.bot.skill_output import apply_generate

    args = {"prompt": "p", "skill": skill, **size}
    if refs:
        args["refs"] = ["shape:person", "shape:garment"]
    args = apply_generate(args)
    choice = canvas._auto_choice("generate_image", dict(args))
    assert choice and choice.get("category") == "skill"
    return canvas._pin_args(dict(args), choice)


def test_clothing_swap_pin_locks_in_ratio_mode():
    out = _pipeline("clothing-swap", True, {})
    assert out["edit_model"] == SB_EDIT
    assert (out["width"], out["height"], out["ratio"], out["size_lock"]) == (1536, 2048, "3:4", True)
    assert out["size_lock_mode"] == RATIO_MODE


def test_studio_model_pin_locks_in_ratio_mode_only_when_locked():
    locked = _pipeline("studio-model", True, {"ratio": "3:4", "width": 1536, "height": 2048, "size_lock": True})
    assert locked["edit_model"] == SB_EDIT and locked["size_lock_mode"] == RATIO_MODE
    t2i = _pipeline("studio-model", False, {"ratio": "3:4", "width": 1536, "height": 2048, "size_lock": True})
    assert t2i["model"] == SB_T2I and t2i["size_lock_mode"] == RATIO_MODE
    free = _pipeline("studio-model", True, {"ratio": "3:4", "width": 1536, "height": 2048})
    assert "size_lock" not in free and "size_lock_mode" not in free


def test_other_pins_never_get_ratio_mode():
    for skill in ("ai-model", "pose-fission"):
        out = _pipeline(skill, True, {"ratio": "3:4", "width": 1536, "height": 2048, "size_lock": True})
        assert "size_lock_mode" not in out and "size_lock" not in out


# ---------- QA 6 (backend half): clothing-swap / studio-model full flow to a delivered file ----------

def _page_inputs(pinned: dict) -> dict:
    """What generate.ts sends for a pinned call: feature from refs, size_lock + size_lock_mode from meta."""
    edit = bool(pinned.get("edit_model"))
    out = {"feature": "image_edit" if edit else "text_to_image", "model": pinned.get("edit_model") or pinned["model"],
           "prompt": pinned["prompt"], "width": pinned["width"], "height": pinned["height"], "size_lock": True, "confirmed": True}
    if edit:
        out["images"] = ["https://cdn.test/person.png", "https://cdn.test/garment.png"]
    if pinned.get("size_lock_mode"):
        out["size_lock_mode"] = pinned["size_lock_mode"]
    return out


@pytest.mark.parametrize("skill,refs,size", [
    ("clothing-swap", True, {}),
    ("studio-model", True, {"ratio": "3:4", "width": 1536, "height": 2048, "size_lock": True}),
    ("studio-model", False, {"ratio": "3:4", "width": 1536, "height": 2048, "size_lock": True}),
])
@pytest.mark.parametrize("file_wh,passes", [((1664, 2224), True), ((768, 1024), False)])
async def test_qa6_skill_full_flow_delivers_the_file(ws, sunburst_catalog, skill, refs, size, file_wh, passes):
    pinned = _pipeline(skill, refs, size)
    body = _png(*file_wh)
    ws["cdn"] = body
    task = await wavespeed.submit(_page_inputs(pinned))
    model, payload = ws["submits"][-1]
    assert model == (SB_EDIT if refs else SB_T2I)
    assert payload.get("aspect_ratio") == "3:4" and payload.get("resolution") == "2k" and "size" not in payload
    out = (await wavespeed.poll(task))[f"ws:{task}"]
    assert out["generation_succeeded"] is True
    assert _saved(out) == body
    assert out["size_check"]["match"] is passes
    assert ("size_notice" in out) is (not passes)


# ---------- explicit cover fit (shared raster delivery) ----------

@pytest.mark.parametrize("name,metadata,extra,expect_cover", [
    ("CRT Retro Interface", None, {}, True),
    ("unlisted-canvas", {"still_delivery": RATIO_COVER}, {}, True),
    ("unlisted-canvas", {"still_delivery": "resize_everything"}, {}, False),
    ("unlisted-canvas", {"still_delivery": {"mode": RATIO_COVER}}, {}, False),
    ("unlisted-canvas", {"still_delivery": RATIO_COVER, "media": "video"}, {}, False),
    ("crt-interface", {}, {}, False),
    ("crt-interface", None, {"exact_size_pin": True}, False),
    ("unknown-canvas", None, {"size_lock_mode": RATIO_COVER}, False),
])
async def test_relay_cover_follows_output_metadata(monkeypatch, name, metadata, extra, expect_cover):
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.bot import skill_output

    if metadata is not None:
        # Register another row using the same alias index as the built-in rows.
        row = dict(skill_output.OUTPUTS["crt-interface"], names=(name,))
        row.pop("still_delivery", None)
        row.update(metadata)
        monkeypatch.setitem(skill_output.OUTPUTS, name, row)
        monkeypatch.setitem(skill_output._BY_NAME, name, name)
    sent = []

    async def submit(action, args, *_args, **_kwargs):
        sent.append(args)
        return {}

    async def catalog():
        return FIXTURE

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(wavespeed, "catalog", catalog)
    await canvas._relay_run("generate_image", {
        "skill": name, "prompt": "A ceramic vessel", "ratio": "4:3",
        **extra,
    }, "", 10)
    [args] = sent
    assert args["size_lock"] and args["width"] > 0 and args["height"] > 0
    assert (args.get("size_lock_mode") == RATIO_COVER) is expect_cover
    assert "skill" not in args and "still_delivery" not in args


def _assert_landscape_cover_delivery(out, body):
    import folder_paths

    provider = {"width": 2224, "height": 1664}
    target = {"width": 2048, "height": 1536}
    assert out["generation_succeeded"] is True
    assert out["size_check"]["mode"] == RATIO_COVER and out["size_check"]["match"] is True
    assert out["provider_output"] == provider
    assert out["requested_size"] == out["delivered_size"] == target
    assert "size_notice" not in out

    [ref] = out["outputs"]["ws"]["images"]
    metadata = ref["metadata"]
    original = metadata["original"]
    assert original["type"] == ref["type"] == "output" and original["filename"] != ref["filename"]
    original_path = Path(folder_paths.get_output_directory()) / original["subfolder"] / original["filename"]
    assert original_path.read_bytes() == body
    assert metadata["provider_output"] == provider and metadata["crop_px"] == {"width": 5, "height": 0}
    assert {key: metadata[key] for key in target} == target
    delivered = _saved(out)
    assert delivered != body
    with Image.open(io.BytesIO(delivered)) as image:
        assert image.format == "PNG" and image.size == (2048, 1536)


@pytest.mark.parametrize("mode", [
    pytest.param(RATIO_COVER, id="explicit-cover"),
    pytest.param(RATIO_MODE, id="legacy-ratio"),
    pytest.param(None, id="default-exact"),
])
async def test_landscape_provider_file_fits_only_when_explicitly_requested(ws, sunburst_catalog, mode):
    body = _png(2224, 1664)
    task, payload, out = await _locked(ws, SB_T2I, "text_to_image", body, w=2048, h=1536, mode=mode)
    assert payload.get("aspect_ratio") == "4:3" and payload.get("resolution") == "2k"
    assert "size" not in payload
    if mode == RATIO_COVER:
        _assert_landscape_cover_delivery(out, body)
    else:
        assert out["generation_succeeded"] is True
        assert out["size_check"]["mode"] == (mode or "exact")
        assert out["size_check"]["match"] is (mode == RATIO_MODE)
        assert out["provider_output"] == out["delivered_size"] == {"width": 2224, "height": 1664}
        assert "size_notice" not in out and _saved(out) == body
        [ref] = out["outputs"]["ws"]["images"]
        assert "original" not in ref["metadata"]
    history = await wavespeed.poll(task)
    assert history[f"ws:{task}"] == out and len(ws["submits"]) == ws["polls"] == 1


@pytest.mark.parametrize("pixels,matches", [
    pytest.param((2048, 1536), True, id="already-exact"),
    pytest.param((1600, 1200), False, id="undersized"),
    pytest.param((2048, 1535), False, id="one-edge-short"),
])
async def test_cover_keeps_provider_bytes_when_fitting_is_unnecessary_or_impossible(
        ws, sunburst_catalog, pixels, matches):
    body = _png(*pixels)
    _, _, out = await _locked(ws, SB_T2I, "text_to_image", body, w=2048, h=1536, mode=RATIO_COVER)
    assert out["generation_succeeded"] is True
    assert out["size_check"]["mode"] == RATIO_COVER and out["size_check"]["match"] is matches
    assert out["provider_output"] == out["delivered_size"] == {"width": pixels[0], "height": pixels[1]}
    assert ("size_notice" in out) is (not matches)
    if not matches:
        notice = out["size_notice"]
        assert notice["kind"] == "size"
        assert "已按原图交付" in notice["zh"] and "Delivered as generated" in notice["en"]
        _assert_neutral(notice["zh"], notice["en"])
    [ref] = out["outputs"]["ws"]["images"]
    assert "original" not in ref["metadata"]
    assert _saved(out) == body and len(ws["submits"]) == 1


async def test_pending_cover_fit_survives_loss_of_the_in_memory_job(ws, sunburst_catalog):
    from ComfyArt.api import gen_ledger

    body = _png(2224, 1664)
    ws["cdn"] = body
    task = await wavespeed.submit({
        "feature": "text_to_image", "model": SB_T2I, "prompt": "p", "width": 2048, "height": 1536,
        "size_lock": True, "size_lock_mode": RATIO_COVER, "confirmed": True,
    })
    assert len(ws["submits"]) == 1 and ws["polls"] == 0
    assert gen_ledger.run(task)["status"] == "submitted"
    wavespeed._jobs.clear()

    history = await wavespeed.poll(task)
    _assert_landscape_cover_delivery(history[f"ws:{task}"], body)
    assert gen_ledger.run(task)["status"] == "completed"
    assert len(ws["submits"]) == ws["polls"] == 1


async def test_cover_write_failure_still_completes_with_the_original(ws, sunburst_catalog, monkeypatch):
    from ComfyArt.api import gen_ledger

    body = _png(2224, 1664)
    write = wavespeed._write
    failed_writes = []

    def write_with_full_disk_for_fitted_copy(path, data):
        if path.endswith(".fitted.png"):
            failed_writes.append(path)
            raise OSError("simulated disk write failure")
        write(path, data)

    monkeypatch.setattr(wavespeed, "_write", write_with_full_disk_for_fitted_copy)
    task, _, out = await _locked(ws, SB_T2I, "text_to_image", body, w=2048, h=1536, mode=RATIO_COVER)
    assert len(failed_writes) == 1 and not Path(failed_writes[0]).exists()
    assert out["status"]["status_str"] == "completed" and out["generation_succeeded"] is True
    assert gen_ledger.run(task)["status"] == "completed"
    assert out["size_check"]["mode"] == RATIO_COVER and out["size_check"]["match"] is False
    assert out["requested_size"] == {"width": 2048, "height": 1536}
    assert out["provider_output"] == out["delivered_size"] == {"width": 2224, "height": 1664}
    assert _saved(out) == body
    [ref] = out["outputs"]["ws"]["images"]
    assert "original" not in ref["metadata"]
    notice = out["size_notice"]
    assert "原图" in notice["zh"] and "Delivered as generated" in notice["en"]
    _assert_neutral(notice["zh"], notice["en"])
    assert (await wavespeed.poll(task))[f"ws:{task}"] == out
    assert len(ws["submits"]) == ws["polls"] == 1


# ---------- page side (sizeLockPref.ts) ----------

def test_page_ratio_check_and_delivery_notice():
    proc = subprocess.run(
        ["node", "--experimental-strip-types", "--disable-warning=ExperimentalWarning",
         str(ROOT / "tests/js/size_tolerance_911_run.ts")],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    got = json.loads(proc.stdout)
    assert got["qa1"] is None
    assert got["qa2"] is None
    assert got["exact1"] is True and got["over1"] is False
    assert got["exact1_34"] is True and got["over1_34"] is False
    assert got["short"]["mode"] == "ratio" and got["short"]["kind"] == "size"
    assert got["short"]["got"] == {"width": 768, "height": 1024}
    assert got["ratioOff"]["kind"] == "size"
    assert got["exactMismatch"]["mode"] == "exact" and got["exactMismatch"]["kind"] == "size"
    assert got["sameRatioLarger"] is None
    assert got["unread"]["got"] is None and got["unread"]["kind"] == "unread"
    assert got["noLock"] is None
    jobs = (ROOT / "src/jobs.ts").read_text(encoding="utf-8")
    finish = jobs.split("async function finish(", 1)[1].split("\n}\n", 1)[0]
    assert "lockedDeliveryNotice(holder.meta, media)" in finish
    assert "throw new Error(refused)" not in finish
    assert "from './ui/ErrorToasts'" not in jobs and "reportInfo" not in jobs
    # placement happens before (and regardless of) the notice carried on the result
    assert finish.index("placers[job.placer") < finish.index("report(holderId")
    assert "notice" in finish
    toasts = (ROOT / "src/ui/ErrorToasts.tsx").read_text(encoding="utf-8")
    assert "export const reportInfo = (text: string) => errorAtom.set({ text, n: ++count, severity: 'info' })" in toasts
    assert "resultsAtom" in toasts and "reportInfo(r.notice)" in toasts
    zh = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
    en = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))
    assert zh["jobs.sizeNotice"] == "出图尺寸低于预期（实际 {0}×{1}），已按原图交付。"
    assert en["jobs.sizeNotice"] == "Output is smaller than expected ({0}×{1}). Delivered as generated."
    assert "jobs.sizeNoticeLarger" not in zh and "jobs.sizeNoticeActual" not in zh
    assert "jobs.sizeNoticeLarger" not in en and "jobs.sizeNoticeActual" not in en
    assert "不符" not in zh["jobs.sizeNotice"] and "does not match" not in en["jobs.sizeNotice"]
    assert "高于预期" not in json.dumps(zh, ensure_ascii=False) and "实际出图" not in json.dumps(zh, ensure_ascii=False)
    assert "已按原图交付" in zh["jobs.sizeNoticeUnread"] and "Delivered as generated" in en["jobs.sizeNoticeUnread"]
