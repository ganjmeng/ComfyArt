"""Assemble and audit only the frozen same-board dye/ink corrections."""
from __future__ import annotations

import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw


SOURCE = "qa/1096-morning-isle-paid-structured-a2f90b66/paid/supplier-original.png"
LEFT = "911/banner-design-director/lovart/originals/turn2-01.png"
SHARED_REPLAY = "qa/shared-masked-paste-harmonization-a1fa648d/native-on-01/blend-replay.json"
FAILED_C = "qa/1096-morning-isle-c-label-a2f90b66/live/live-inpaint-receipt.json"
PRIOR_BOARD = "qa/1096-morning-isle-abc-visible-ink-a2f90b66/replay/native-paste-merged.png"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def png(data, size):
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG" and image.size == size
        return image.convert("RGB")


def pinned_png(path, expected, size):
    data = path.read_bytes()
    assert sha(data) == expected, path
    return png(data, size)


def freeze_layers(root, stage, pin):
    artifact = root / "qa/1096-morning-isle-abc-visible-ink-a2f90b66"
    sys.path.insert(0, str(artifact))
    from paper_boundary_audit import clean_crossings, luminance
    from verify_label_pixels import allowed_regions, load_browser_mask

    size = tuple(pin["frame_pixels"])
    source_path = root / SOURCE
    source = pinned_png(source_path, pin["source_sha256"], size)
    pinned_png(root / LEFT, pin["lovart_sha256"], (1344, 2016))
    original = np.array(source)
    src_luma = luminance(source_path)
    composed = original.copy()
    selected_before = np.zeros((size[1], size[0]), dtype=bool)
    rectangles = np.zeros_like(selected_before)
    shared = json.loads((root / SHARED_REPLAY).read_text())
    excluded_c = json.loads((root / FAILED_C).read_text())
    assert excluded_c["source_sha256"] == pin["source_sha256"]
    assert excluded_c["canvas_paste_sha256"] == "ed0c740529de00ccde4554e6583fd492b5a1d8c0c15d27ec10bdf9aff811c15b"
    assert [entry["role"] for entry in pin["roles"]] == ["A", "B", "C"]

    base = {"role": "Source", "file": source_path, "x": 0, "y": 0,
            "width": size[0], "height": size[1], "asset_bytes_sha256": pin["source_sha256"]}
    layers = [base]
    for entry in pin["roles"]:
        role = entry["role"]
        historical = root / entry["historical"]
        acceptance = root / entry["accepted_board"]
        paid = json.loads((historical / "live-inpaint-receipt.json").read_text())
        mask_path = historical / "browser-mask.png"
        assert paid["verified"] is True and paid["source_sha256"] == pin["source_sha256"]
        assert paid["pins"]["head"] == pin["paid_head"] and paid["supplier_submits"] == paid["supplier_uploads"] == 1
        assert sha(mask_path.read_bytes()) == paid["mask"]["sha256"]
        provider_sha = paid["provider_crop"]["sha256"]
        assert sha((historical / paid["provider_crop"]["file"]).read_bytes()) == provider_sha
        if role == "A":
            assert shared["completion_harmonization"]["status"] == "applied"
            assert shared["canvas_paste_sha256"] == entry["accepted_sha256"]
            assert shared["supplier_crop_sha256"] == provider_sha and shared["browser_mask_sha256"] == paid["mask"]["sha256"]
        else:
            assert paid["canvas_paste_sha256"] == entry["accepted_sha256"]

        isolated = np.asarray(pinned_png(acceptance, entry["accepted_sha256"], size))
        mask = load_browser_mask(mask_path, paid["request_crop"], size)
        plan = json.loads((artifact / "selection.json").read_text())
        region = allowed_regions(plan, size)[role]
        edited_luma = luminance(acceptance)
        steps = np.concatenate([clean_crossings(src_luma, edited_luma, mask, region, axis) for axis in (0, 1)])
        p90 = round(float(np.quantile(steps, 0.9)), 2)
        assert p90 == entry["paper_boundary_p90"] and p90 <= 5
        assert not np.any(mask & selected_before)
        changed = np.any(isolated != original, axis=2)
        assert np.any(changed) and not np.any(changed & ~mask)
        ys, xs = np.nonzero(changed)
        x1, y1, x2, y2 = int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1)
        assert not np.any(rectangles[y1:y2, x1:x2])
        rectangles[y1:y2, x1:x2] = True
        selected_before |= mask
        composed[y1:y2, x1:x2] = isolated[y1:y2, x1:x2]
        cropped = stage / f"{role}-label-repair.png"
        Image.fromarray(isolated[y1:y2, x1:x2]).save(cropped)
        layers.append({
            "role": role, "file": cropped, "x": x1, "y": y1, "width": x2-x1, "height": y2-y1,
            "asset_bytes_sha256": sha(cropped.read_bytes()), "original_supplier_crop_sha256": provider_sha,
            "isolated_final_sha256": entry["accepted_sha256"], "historical_charge_usd": paid["usage_usd"],
            "paper_p90": p90, "boundary_samples": int(steps.size), "changed_pixels": int(np.count_nonzero(changed)),
        })
    assert [layer["y"] for layer in layers[1:]] == sorted(layer["y"] for layer in layers[1:])
    assert not np.any(np.any(composed != original, axis=2) & ~selected_before)
    return layers, sha(composed.tobytes()), excluded_c["canvas_paste_sha256"]


def compare_boards(root, exported, out):
    canvas = Image.new("RGB", (1290, 1010), "#f1efe9")
    draw = ImageDraw.Draw(canvas)
    columns = (
        ("Lovart / frozen A-B-C", pinned_png(root / LEFT, "43a16eb69de0bafd7f24553b6b5eb79cee3b005951e00fd4bdfeee729ef7e035", (1344, 2016))),
        ("ComfyArt / reopened A-B-C", png(exported, (1568, 2352))),
    )
    for (label, image), x in zip(columns, (20, 665), strict=True):
        draw.text((x, 12), label, fill="#121919", font_size=23)
        canvas.paste(image.resize((610, 915), Image.Resampling.LANCZOS), (x, 56))
    canvas.save(out, quality=91, optimize=True)
