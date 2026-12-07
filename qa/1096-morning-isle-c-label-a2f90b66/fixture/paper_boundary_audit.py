#!/usr/bin/env python3
"""Measure a pasted label edge against the same clean paper of the paid source."""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from verify_label_pixels import allowed_regions, load_browser_mask


REC709 = np.array([0.2126, 0.7152, 0.0722])
DISTANCE = 2


def luminance(path):
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.float32) @ REC709


def clean_crossings(source, edited, selection, region, axis):
    length = selection.shape[axis]
    before = np.arange(length - DISTANCE)
    after = before + DISTANCE

    def pair(matrix):
        return np.take(matrix, before, axis=axis), np.take(matrix, after, axis=axis)

    ma, mb = pair(selection)
    ra, rb = pair(region)
    sa, sb = pair(source)
    ea, eb = pair(edited)
    clean = (ma != mb) & (ra | rb) & (np.minimum(sa, sb) > 150) & (np.abs(sa - sb) <= 3)
    return np.abs(ea[clean] - eb[clean])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("selection", "source", "edited", "browser_mask", "paste_box"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    plan = json.loads(args.selection.read_text())
    size = tuple(plan["source_pixels"])
    selection = load_browser_mask(args.browser_mask, json.loads(args.paste_box.read_text()), size)
    src, dst = (luminance(file) for file in (args.source, args.edited))
    if src.shape != selection.shape or dst.shape != selection.shape:
        raise ValueError("Both board PNGs and the pasted mask must share source dimensions")
    report = {}
    for role, region in allowed_regions(plan, size).items():
        steps = np.concatenate([clean_crossings(src, dst, selection, region, axis) for axis in (0, 1)])
        if not steps.size:
            raise ValueError(f"No eligible clean-paper samples in {role}")
        report[role] = {
            "samples": int(steps.size),
            "median_luminance_step": round(float(np.median(steps)), 2),
            "p90_luminance_step": round(float(np.quantile(steps, 0.9)), 2),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
