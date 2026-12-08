"""Measure editable layout room around the frozen paid C strip without changing pixels."""

import argparse
import hashlib
import json
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image


SOURCES = {
    "comfyart": (
        "qa/1110-youtube-paid-board-1d06dd0c/supplier-original.png",
        "d8854004c294c8d37ffb1e18ab3fe8b0553bbf2161210feb539ca6097643f2d5",
        (2560, 1440),
    ),
    "lovart": (
        "911/lovart-ai/youtube-channel-banner/step-1-original.png",
        "fe40c2ac372c4a83c48068350c51f04846544d1507ddacadb20d647fb5ea9c5f",
        (2048, 1152),
    ),
}


def read_source(root, name):
    relpath, expected, expected_size = SOURCES[name]
    path = root / relpath
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected:
        raise ValueError(f"Frozen {name} bytes changed: {digest}")
    with Image.open(path) as file:
        if file.size != expected_size or file.mode != "RGB":
            raise ValueError(f"Unexpected frozen {name} geometry or mode: {file.size}, {file.mode}")
        pixels = np.array(file, dtype=np.int16)
    return {"sha256": digest, "size": list(expected_size)}, pixels


def contiguous_at(flags, centre):
    if not flags[centre]:
        raise ValueError(f"Expected the neutral centre row at y={centre}")
    start = centre
    while start > 0 and flags[start - 1]:
        start -= 1
    stop = centre + 1
    while stop < len(flags) and flags[stop]:
        stop += 1
    return start, stop


def quiet_bottom(pixels):
    vivid = (np.ptp(pixels, axis=2) > 44) & (pixels.min(axis=2) < 205)
    occupied = np.flatnonzero(vivid.any(axis=1))
    return len(pixels) - int(occupied[-1]) - 1


def measure(root):
    right_info, right = read_source(root, "comfyart")
    left_info, left = read_source(root, "lovart")
    neutral_pixel = (right.min(axis=2) > 226) & (np.ptp(right, axis=2) < 40)
    start, stop = contiguous_at(neutral_pixel.all(axis=1), 980)
    width, height = right_info["size"]
    review_scale = Fraction(2048, width)
    scale_small = Fraction(600, width)
    target_margin = 28
    target_source_margin = target_margin / review_scale
    sample_height = height - stop
    assert target_source_margin.denominator == 1
    target_source_margin = int(target_source_margin)
    max_shift = stop - start
    seam_rows = target_source_margin - max_shift
    grid_run_windows = ((1134, 1152), (1377, 1396), (2199, 2215))
    blue = (right[:, :, 2] - right[:, :, 0] > 28) & (right[:, :, 2] - right[:, :, 1] > 8) & (right[:, :, 0] < 188)
    tip = [bool(blue[-130:, left_x:right_x].any(axis=1).all()) for left_x, right_x in grid_run_windows]
    assert tip == [True, True, True]
    return {
        "scope": "read-only measurement of native layout room for the first paid three-direction board",
        "sources": {"comfyart": right_info, "lovart": left_info},
        "coordinate_convention": "zero-based source coordinates, upper bounds exclusive",
        "full_width_neutral_separator_y": [start, stop],
        "neutral_definition": "all pixels on the row have min(R,G,B)>226 and max(R,G,B)-min(R,G,B)<40",
        "protected_ab_source_rect": [0, 0, width, start],
        "observable_c_source_rect": [0, stop, width, height],
        "original_c_closed": False,
        "grid_dividers_hit_last_130_rows": tip,
        "lovart_vivid_free_bottom_rows_exact": quiet_bottom(left),
        "comfyart_vivid_free_bottom_rows_exact": quiet_bottom(right),
        "layout_threshold_source_px": target_source_margin,
        "layout_threshold_2048_px": target_margin,
        "full_resolution_shift_only_max_px": max_shift,
        "shift_only_max_2048_px": float(max_shift * review_scale),
        "shift_only_max_600_px": float(max_shift * scale_small),
        "min_additional_row_room_needed_px": seam_rows,
        "max_uniform_c_scale_keep_separator": float(Fraction(sample_height - target_source_margin, sample_height)),
        "max_uniform_c_scale_consume_separator": float(Fraction(sample_height - seam_rows, sample_height)),
        "known_absent_original_rows_recovered": 0,
        "right_actual_direction_selected": False,
        "native_candidate_created": False,
        "supplier_calls": 0,
        "new_spend_usd": "0",
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive", type=Path)
    print(json.dumps(measure(cli.parse_args().archive), indent=2))
