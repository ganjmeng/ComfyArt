"""Measure full-height crop similarity for the QA source/poster originals."""

from hashlib import sha256
from pathlib import Path
import json

import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
ANALYSIS_HEIGHT = 400
LANCZOS = Image.Resampling.LANCZOS


def luma(rgb):
    return rgb @ np.array([0.2126, 0.7152, 0.0722])


def correlation(a, b):
    a = a.ravel() - a.mean()
    b = b.ravel() - b.mean()
    denominator = np.sqrt(np.sum(a * a) * np.sum(b * b))
    return float(np.sum(a * b) / denominator) if denominator else None


def gradients(gray):
    return np.stack(
        (gray[1:, 1:] - gray[1:, :-1], gray[1:, 1:] - gray[:-1, 1:]),
        axis=-1,
    )


def measure(source_rgb, target_rgb, horizontal_scale):
    source = luma(source_rgb)
    target = luma(target_rgb)
    width = target.shape[1]
    scores = [
        correlation(source[:, x:x + width], target)
        for x in range(source.shape[1] - width + 1)
    ]
    best = max((x for x, score in enumerate(scores) if score is not None),
               key=lambda x: scores[x])
    crop = source[:, best:best + width]
    crop_rgb = source_rgb[:, best:best + width]
    centered_crop = crop - crop.mean()
    slope = np.sum(centered_crop * (target - target.mean())) / np.sum(centered_crop ** 2)
    offset = target.mean() - slope * crop.mean()
    crop_edges, target_edges = gradients(crop), gradients(target)
    blocks = []
    for a_rows, b_rows in zip(np.array_split(crop, 4), np.array_split(target, 4)):
        blocks.append([
            correlation(gradients(a), gradients(b))
            for a, b in zip(np.array_split(a_rows, 2, axis=1),
                            np.array_split(b_rows, 2, axis=1))
        ])
    return {
        "offset_analysis_px": best,
        "offset_source_px": best * horizontal_scale,
        "search_offset_analysis_px_inclusive": [0, len(scores) - 1],
        "luma_pearson": scores[best],
        "raw_rgb_mae_0_to_255": float(np.mean(np.abs(crop_rgb - target_rgb))),
        "affine_luma_gain": float(slope),
        "affine_luma_bias_0_to_255": float(offset),
        "affine_luma_residual_rmse_0_to_255": float(np.sqrt(np.mean((target - (slope * crop + offset)) ** 2))),
        "gradient_pearson": correlation(crop_edges, target_edges),
        "gradient_pearson_tiles_top_to_bottom_left_to_right": blocks,
    }


def analyse(source_path, poster_path):
    with Image.open(source_path) as image:
        source = ImageOps.exif_transpose(image).convert("RGB")
    with Image.open(poster_path) as image:
        poster = ImageOps.exif_transpose(image).convert("RGB")
    panel_width = poster.width // 2
    analysis_height = ANALYSIS_HEIGHT
    source_width = round(source.width * analysis_height / source.height)
    analysis_width = round(panel_width * analysis_height / poster.height)
    source_rgb = np.asarray(source.resize((source_width, analysis_height), LANCZOS), dtype=float)
    panel = poster.crop((0, 0, panel_width, poster.height))
    target_rgb = np.asarray(panel.resize((analysis_width, analysis_height), LANCZOS), dtype=float)

    control_x = (source_width - analysis_width) // 2
    clean_control = source_rgb[:, control_x:control_x + analysis_width]
    tone_control = np.round(np.clip(0.85 * clean_control + np.array([24, 8, 14]), 0, 255))
    scale = source.width / source_width
    return {
        "source_size_px": source.size,
        "poster_size_px": poster.size,
        "source_sha256": sha256(source_path.read_bytes()).hexdigest(),
        "poster_sha256": sha256(poster_path.read_bytes()).hexdigest(),
        "poster_left_panel_right_edge_exclusive_px": panel_width,
        "analysis_source_size_px": [source_width, analysis_height],
        "analysis_panel_size_px": [analysis_width, analysis_height],
        "actual_poster_left_panel": measure(source_rgb, target_rgb, scale),
        "positive_control": {
            "known_offset_analysis_px": control_x,
            "identical_crop": measure(source_rgb, clean_control, scale),
            "same_crop_with_rgb_gain_and_bias": measure(source_rgb, tone_control, scale),
        },
    }


if __name__ == "__main__":
    pairs = {}
    import sys
    asset = Path(sys.argv[1]) / "qa/1193-photo-split-paid-9cf4b30f/originals"
    for key, path in (("paid",asset/"poster.png"), ("editable", ROOT/"poster.png")):
        pairs[key] = analyse(asset/"source.png", path)
    result = {
        "method": [
            "The left panel is the first half of the decoded poster width, from the top row to the bottom row.",
            "Normalize source and panel to 400 px high with Lanczos interpolation, retaining aspect ratio up to integer rounding.",
            "Search every whole analysis-pixel horizontal origin that permits a full-width crop. Maximize luma Pearson correlation.",
            "At that origin, measure RGB MAE, luma RMSE after fitting global gain and bias, and Pearson correlation of concatenated horizontal and vertical first differences.",
            "The 4-row by 2-column tiles use the same global registration, with derivatives computed separately inside each tile.",
            "The positive controls use the normalized source's exact centered crop, with or without RGB gain 0.85 and biases [24, 8, 14], clipped and rounded.",
        ],
        "limitations": [
            "This tests one geometric model. Vertical translations, zoom, band-specific adjustments, perspective, borders, and local warps are outside the search.",
            "Residuals can reflect color, noise, resampling, or geometry. Gradient correlation is sensitive to modest misalignment and cannot assign object identities or causality.",
            "Synthetic controls establish expected results on this pipeline for ideal digital crops. They are not thresholds, population estimates, or models of all real photo edits.",
        ],
        "pairs": pairs,
    }
    (ROOT / "metrics.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
