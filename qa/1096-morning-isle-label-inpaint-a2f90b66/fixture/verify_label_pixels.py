#!/usr/bin/env python3
"""Audit a regional board edit using its pinned source, browser mask and native paste box."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def read_polygon(size, vertices):
    region = Image.new("L", size)
    ImageDraw.Draw(region).polygon([tuple(p) for p in vertices], fill=255)
    return region


def allowed_regions(plan, size):
    tolerance = int(plan["raster_tolerance_px"])
    regions = {}
    for role, points in plan["polygons"].items():
        region = read_polygon(size, points)
        if tolerance:
            region = region.filter(ImageFilter.MaxFilter(2 * tolerance + 1))
        regions[role] = np.asarray(region) != 0
    return regions


def load_browser_mask(path, box, size):
    coordinates = tuple(box[key] for key in ("x", "y", "w", "h"))
    x, y, w, h = coordinates
    if x < 0 or y < 0 or w < 1 or h < 1 or x + w > size[0] or y + h > size[1]:
        raise ValueError("Native paste box is outside the pinned board")
    with Image.open(path) as mask:
        if mask.format != "PNG" or mask.mode != "RGBA" or mask.size != (w, h):
            raise ValueError("Native mask must be a PNG with RGBA alpha and matching paste dimensions")
        alpha = np.asarray(mask.getchannel("A"))
    selected = np.zeros((size[1], size[0]), dtype=bool)
    selected[y:y + h, x:x + w] = alpha != 255
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plan", "source", "final", "mask", "paste_box"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    box = json.loads(args.paste_box.read_text())
    initial_sha = digest(args.source)
    if initial_sha != plan["source_sha256"]:
        raise ValueError("Source bytes do not match the pinned paid board")
    with Image.open(args.source) as source, Image.open(args.final) as final:
        if source.format != "PNG" or final.format != "PNG" or list(source.size) != plan["source_pixels"] or final.size != source.size:
            raise ValueError("Both board PNGs must match the pinned pixel dimensions")
        size = source.size
        changed = np.any(np.asarray(source.convert("RGBA")) != np.asarray(final.convert("RGBA")), axis=2)
    regions = allowed_regions(plan, size)
    allowed = np.logical_or.reduce(list(regions.values()))
    selected = load_browser_mask(args.mask, box, size)
    per_label = {role: int(np.count_nonzero(region & changed)) for role, region in regions.items()}
    mask_outside = int(np.count_nonzero(selected & ~allowed))
    diff_outside_mask = int(np.count_nonzero(changed & ~selected))
    diff_outside_labels = int(np.count_nonzero(changed & ~allowed))
    passed = mask_outside == diff_outside_mask == diff_outside_labels == 0 and all(per_label.values())
    print(json.dumps({
        "source_sha256": initial_sha,
        "final_sha256": digest(args.final),
        "browser_mask_sha256": digest(args.mask),
        "approved_plan_sha256": digest(args.plan),
        "source_and_output_pixels": list(size),
        "paste_box": box,
        "selected_pixels_outside_approved_regions": mask_outside,
        "changed_pixels_outside_mask": diff_outside_mask,
        "changed_pixels_outside_approved_regions": diff_outside_labels,
        "changed_pixels_per_label": per_label,
        "pixel_invariants_pass": passed,
    }, ensure_ascii=False, indent=2))
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
