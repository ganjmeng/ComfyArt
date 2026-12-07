"""Compare frozen and derived raster geometry without altering either file."""

from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image
from scipy.ndimage import label

SOURCE_SHA = "15b666cef76311b8cb49b958e7c85c6157e49b343c6d549a0c7fc4f7bb52c21a"
ANCHORS = {
    "window_outer": (630, 500),
    "window_inner": (736, 500),
    "desk_top": (919, 749),
    "desk_leg": (400, 1510),
    "desk_apron": (800, 1440),
}
REMOVED = {
    "pen_stems_above_rim": (1479, 601, 1721, 715),
    "pen_stems_inside_cup_opening": (1532, 750, 1660, 779),
    "floating_block": (1714, 900, 1778, 1020),
}


def read(path):
    with Image.open(path) as image:
        assert image.format == "PNG" and image.size == (2048, 2048)
        return np.asarray(image.convert("RGB"))


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def area_bounds(mask):
    y, x = np.nonzero(mask)
    return [int(x.min()), int(y.min()), int(x.max()) + 1, int(y.max()) + 1]


def dark_bbox(scope, box):
    x0, y0, x1, y1 = box
    return int(np.count_nonzero(scope[y0:y1, x0:x1]))


def margin_white(rgb):
    width = round(rgb.shape[0] * 0.05)
    borders = (rgb[:width], rgb[-width:], rgb[width:-width, :width], rgb[width:-width, -width:])
    white = sum(np.count_nonzero((border == 255).all(axis=2)) for border in borders)
    return round(white / sum(border.shape[0] * border.shape[1] for border in borders), 6)


def main():
    source, cleaned, output = map(Path, sys.argv[1:])
    assert digest(source) == SOURCE_SHA
    original_rgb, derived_rgb = read(source), read(cleaned)
    original = original_rgb.max(axis=2) <= 80
    derivative = derived_rgb.max(axis=2) <= 80
    before_labels, _ = label(original)
    after_labels, _ = label(derivative)
    areas = {}
    for name, (x, y) in ANCHORS.items():
        left, right = before_labels[y, x], after_labels[y, x]
        assert left and right, name
        before, after = before_labels == left, after_labels == right
        iou = np.count_nonzero(before & after) / np.count_nonzero(before | after)
        assert iou >= 0.98, (name, iou)
        areas[name] = {"iou": round(iou, 6), "original_box": area_bounds(before), "derived_box": area_bounds(after)}
    omissions = {}
    for key, box in REMOVED.items():
        count = [dark_bbox(mask, box) for mask in (original, derivative)]
        assert count[0] > 500 and count[1] == 0, (key, count)
        omissions[key] = {"bbox": box, "original_dark_pixels": count[0], "derived_dark_pixels": count[1]}
    old_white, new_white = margin_white(original_rgb), margin_white(derived_rgb)
    assert old_white < new_white == 1
    cup_before = original[810:1040, 1480:1707]
    cup_after = derivative[810:1040, 1480:1707]
    cup_iou = np.count_nonzero(cup_before & cup_after) / np.count_nonzero(cup_before | cup_after)
    assert cup_iou > 0.98
    result = {
        "method": "2048px geometry, RGB max <=80; four-connected components picked from known interior points.",
        "source_sha256": digest(source), "derived_sha256": digest(cleaned), "pixels": [2048, 2048],
        "major_geometry": areas, "cup_body_iou_below_rim": round(cup_iou, 6),
        "dark_pixels_removed": omissions, "pure_white_outer_5pct_original": old_white,
        "pure_white_outer_5pct_derivative": new_white,
        "delivery_scope": "offline local vector derivative of right-hand accepted original",
        "provider_calls": 0,
    }
    output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
