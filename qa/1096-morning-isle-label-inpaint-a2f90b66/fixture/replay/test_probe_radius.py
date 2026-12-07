"""Check archived crop blend radii against original mask and likely ink."""
from io import BytesIO
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from ComfyArt.api import wavespeed
from inward_feather import inward_alpha, with_feather
from test_paid_replay import PAID_BOX, get_paid


def decode(data):
    with Image.open(BytesIO(data)) as image:
        return np.asarray(image.convert("RGB"))


def luma(rgb):
    return np.dot(rgb.astype(np.float32), (0.2126, 0.7152, 0.0722))


def clean_edges(mask, initial, candidate, region):
    before, after = luma(initial), luma(candidate)
    steps = []
    for axis in (0, 1):
        lo, hi = [slice(None), slice(None)], [slice(None), slice(None)]
        lo[axis], hi[axis] = slice(None, -1), slice(1, None)
        lo, hi = tuple(lo), tuple(hi)
        touches_boundary = (mask[lo] != mask[hi]) & (region[lo] | region[hi])
        looks_like_paper = (before[lo] > 130) & (before[hi] > 130) & (np.abs(before[lo] - before[hi]) <= 6)
        steps.extend(np.abs(after[lo] - after[hi])[touches_boundary & looks_like_paper])
    return {"samples": len(steps), "p90": round(float(np.percentile(steps, 90)), 2)}


def test_paid_feather_radius_probe():
    out = Path(os.environ["FEATHER_OUT"])
    paid_dir = Path(os.environ["LABEL_PAID"])
    source_plan = json.loads(Path(os.environ["LABEL_PLAN"]).read_text())
    origin = Path(source_plan["source_path"]).read_bytes()
    supplier = get_paid()
    hard_mask = (paid_dir / "browser-mask.png").read_bytes()
    original = decode(origin)
    paid = decode((paid_dir / "canvas-paste-final.png").read_bytes())
    full_size = tuple(source_plan["source_pixels"])
    x, y, w, h = (PAID_BOX[key] for key in ("x", "y", "w", "h"))
    crop_slice = (slice(y, y + h), slice(x, x + w))
    alpha = wavespeed.mask_array(hard_mask, (w, h))
    support = np.zeros(original.shape[:2], dtype=bool)
    support[crop_slice] = alpha > 0
    red, green, blue = np.moveaxis(original.astype(np.int16), -1, 0)
    dark_navy = ((red < 155) & (blue - red > 12) & (green - red > 5) & support)
    ink_fringe = np.asarray(Image.fromarray(dark_navy.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(5))) > 0
    regions = {}
    for region in source_plan["regions"]:
        shape = Image.new("L", full_size)
        ImageDraw.Draw(shape).polygon([tuple(point) for point in region["points"]], fill=255)
        regions[region["id"]] = np.asarray(shape) > 0
    report = {"baseline": {role: clean_edges(support, original, paid, region)
                            for role, region in regions.items()}, "radii": {}}
    for radius in (2, 3, 4, 5, 6):
        blended = inward_alpha(alpha, radius)
        assert not np.any((blended > 0) & (alpha == 0))
        candidate_bytes = with_feather(radius, wavespeed.paste_result)(origin, hard_mask, PAID_BOX, supplier)
        candidate = decode(candidate_bytes)
        hard_difference = np.any(candidate != paid, axis=2)
        source_difference = np.any(candidate != original, axis=2)
        assert not np.any(source_difference & ~support)
        report["radii"][str(radius)] = {
            "fade_mask_pixels": int(np.count_nonzero(blended < alpha - 0.001)),
            "outside_requested_mask_changed": int(np.count_nonzero(source_difference & ~support)),
            "changed_with_respect_to_paid_paste": int(np.count_nonzero(hard_difference)),
            "labels": {role: {"clean_edge_step": clean_edges(support, original, candidate, region),
                              "detected_ink_pixels": int(np.count_nonzero(dark_navy & region)),
                              "ink_rgb_diff_vs_paid": int(np.count_nonzero(dark_navy & region & hard_difference)),
                              "ink_fringe_rgb_diff_vs_paid": int(np.count_nonzero(ink_fringe & region & support & hard_difference))}
                       for role, region in regions.items()},
        }
        (out / f"inward-r{radius}.png").write_bytes(candidate_bytes)
    (out / "radius-sweep.json").write_text(json.dumps(report, indent=2) + "\n")
