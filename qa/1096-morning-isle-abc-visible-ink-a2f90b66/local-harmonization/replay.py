"""Replay the same paid crop using the exact pinned local compositor."""

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess

import conftest
from ComfyArt.api.wavespeed import mask_array, mask_png, paste_result
import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import binary_dilation, distance_transform_edt, percentile_filter


LUMA = np.array([0.2126, 0.7152, 0.0722])
REVIEW_CROP = (1058, 244, 1260, 639)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pixels(data):
    with Image.open(BytesIO(data)) as image:
        return np.asarray(image.convert("RGB"))


def ink_outline(crop, x, y):
    """Mark old ink by contrast and hue inside the known lower print field."""
    ink_roi = np.zeros(crop.shape[:2], dtype=bool)
    ink_roi[382-y:600-y, 1089-x:1229-x] = True
    brightness = crop @ LUMA
    paper = percentile_filter(brightness, percentile=80, size=9)
    is_blue = (crop[:, :, 2].astype(int) - crop[:, :, 0]) > 3
    is_ink = ((paper - brightness) > 13) | is_blue
    return binary_dilation(is_ink & ink_roi, iterations=1)


def clean_boundary(source, edited, selected):
    values = []
    for orig, result, mask in ((source, edited, selected), (source.T, edited.T, selected.T)):
        clean = (orig[:-2] > 150) & (orig[2:] > 150) & (np.abs(orig[:-2] - orig[2:]) <= 3)
        crossing = mask[:-2] != mask[2:]
        values.extend(np.abs(result[:-2] - result[2:])[clean & crossing])
    return len(values), np.round(np.percentile(values, [50, 90]), 4).tolist()


def run(args):
    evidence = json.loads((args.evidence / "live-inpaint-receipt.json").read_text())
    pins = subprocess.check_output(
        ["git", "-C", args.repo, "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True,
    ).splitlines()
    assert pins == [evidence["pins"][k] for k in ("head", "tree", "dist")]
    source = args.source.read_bytes()
    raw = (args.evidence / evidence["provider_crop"]["file"]).read_bytes()
    mask = (args.evidence / "browser-mask.png").read_bytes()
    recorded = (args.evidence / "canvas-paste-final.png").read_bytes()
    box = evidence["request_crop"]
    for data, sha in ((source, evidence["source_sha256"]), (raw, evidence["provider_crop"]["sha256"]),
                      (mask, evidence["mask"]["sha256"]), (recorded, evidence["canvas_paste_sha256"])):
        assert digest(data) == sha
    assert paste_result(source, mask, box, raw) == recorded
    args.out.mkdir()
    orig = pixels(source)
    x, y, w, h = (box[field] for field in ("x", "y", "w", "h"))
    orig_crop = orig[y:y+h, x:x+w]
    native_weight = mask_array(mask, (w, h))
    selected = native_weight > 0
    depth = distance_transform_edt(selected)
    ink = ink_outline(orig_crop, x, y)
    assert np.all(native_weight[ink] == 1)
    orig_luma = orig_crop @ LUMA
    variants = [("native", 0)]
    variants.extend((f"inward-{radius}", radius) for radius in (5, 6, 12, 18))
    review = {}
    candidates = {}
    overlay = orig_crop.copy()
    overlay[ink] = [244, 0, 70]
    Image.fromarray(overlay).save(args.out / "ink-detection.png")
    for name, radius in variants:
        weight = native_weight.copy()
        if radius:
            t = np.clip((depth - 1) / radius, 0, 1)
            weight = native_weight * (t*t*(3-2*t))
        enc = mask if not radius else mask_png(weight)
        actual_weight = mask_array(enc)
        assert np.all(actual_weight[~selected] == 0)
        png = paste_result(source, enc, box, raw)
        panel = pixels(png)
        cropped = panel[y:y+h, x:x+w]
        samples, edge = clean_boundary(orig_luma, cropped @ LUMA, selected)
        changed = (panel != orig).any(2)
        changed_count = int(changed.sum())
        changed_out = changed_count - int(changed[y:y+h, x:x+w][selected].sum())
        assert changed_out == 0
        record = {
            "radius_inward_px": radius, "clean_paper_samples": samples,
            "luminance_step_median": edge[0], "luminance_step_p90": edge[1],
            "ink_pixels_incomplete": int((actual_weight[ink] < 1).sum()),
            "lowest_ink_weight": float(actual_weight[ink].min()),
            "changed_pixels": changed_count, "changed_outside_paid_mask": changed_out,
            "prototype_sha256": digest(png),
        }
        review[name] = record
        candidates[name] = (png, Image.fromarray(panel).crop(REVIEW_CROP))
    included = [("Source", Image.fromarray(orig).crop(REVIEW_CROP))] + [
        (name, item[1]) for name, item in candidates.items()
    ]
    tile_width, tile_height = included[0][1].size
    sheet = Image.new("RGB", ((tile_width+10)*len(included), tile_height+30), "#ebe8e2")
    draw = ImageDraw.Draw(sheet)
    for i, (label, tile) in enumerate(included):
        offset = i*(tile_width+10)
        draw.text((offset+5, 4), label, fill="black")
        sheet.paste(tile, (offset+5, 24))
    sheet.save(args.out / "review-100percent.png")
    focus = ("native", "inward-5", "inward-12", "inward-18")
    detail = Image.new("RGB", ((tile_width*2+10)*2, (tile_height*2+25)*2), "#ebe8e2")
    draw = ImageDraw.Draw(detail)
    for i, key in enumerate(focus):
        u = (i % 2)*(tile_width*2+10)
        v = (i // 2)*(tile_height*2+25)
        draw.text((u+5, v+4), key, fill="black")
        detail.paste(candidates[key][1].resize((tile_width*2, tile_height*2), Image.Resampling.NEAREST), (u+5, v+21))
    detail.save(args.out / "review-200percent.png")
    proof = {
        "pins": evidence["pins"], "paste_box": box, "source_sha256": digest(source),
        "paid_supplier_crop_sha256": digest(raw), "paid_browser_mask_sha256": digest(mask),
        "exact_native_paste_before_feather": digest(recorded),
        "visible_ink_guard": {"pixels": int(ink.sum()), "minimum_depth_px": float(depth[ink].min())},
        "method": "smoothstep from 0 at the inner edge to 1 one radius inward",
        "mode": "local derivative via pinned paste_result, no new supplier work", "new_supplier_calls": 0,
        "variant_metrics": review,
    }
    (args.out / "results.json").write_text(json.dumps(proof, indent=2)+"\n")
    for name, variant in review.items():
        if 0 < variant["radius_inward_px"] and variant["ink_pixels_incomplete"] == 0:
            (args.out / f"{name}-local-derivative.png").write_bytes(candidates[name][0])
    print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for item in ("repo", "source", "evidence", "out"):
        cli.add_argument(item, type=Path)
    run(cli.parse_args())
