"""Verify archived source bytes, source-tip coordinates and pixel ROI readings."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image


def read_checked(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected["sha256"]:
        raise ValueError(f"Unexpected bytes for {expected['role']}")
    return raw


def roi_stats(rgb, box):
    left, top, right, bottom = box
    region = rgb[top:bottom, left:right]
    y_prime = region @ np.array([0.2126, 0.7152, 0.0722])
    percentiles = np.percentile(y_prime, [10, 50, 90, 99], method="linear")
    red, green, blue = region.transpose(2, 0, 1)
    violet = (blue - green >= 20) & (red - green >= 5) & (y_prime > 125)
    return {
        "y_prime_srgb_u8_p10_p50_p90_p99": np.round(percentiles, 1).tolist(),
        "bright_violet_pixels_pct": round(float(violet.mean() * 100), 1),
    }


def verify_reports(root, config):
    reports = {}
    for role, expected in config["native_replay"]["report_bytes"].items():
        reports[role] = json.loads(read_checked(root / expected["file"], expected | {"role": role}))
    case = reports["layout_case"]
    receipt = reports["native_receipt"]
    for key, role in {"anchor": "comfyart_alpha", "splash": "comfyart_splash"}.items():
        expected = config["images"][role]["sha256"]
        assert case["sources"][key]["sha256"] == receipt["source_bytes_after_reopen"][key] == expected
    assert receipt["native_delivery"]["sha256"] == config["images"]["comfyart_native_banner"]["sha256"]
    assert receipt["verified"] and receipt["native_byte_equal_after_reopened_1x"]
    assert receipt["pins"] == case["pins"] == config["native_replay"]["pins"]
    assert case["pixels"] == config["native_replay"]["artboard_pixels"]
    assert receipt["typography_bounds"] == config["native_replay"]["typography_1x_xyxy"]
    assert receipt["typography_bounds_400"] == config["native_replay"]["typography_400px_xyxy"]
    assert receipt["supplier_quotes"] == receipt["supplier_submits"] == 0
    assert case["sources"]["anchor"]["crop_px"] == config["geometry"]["exact_native"]["anchor_crop_xyxy"]
    assert case["sources"]["anchor"]["placement"] == config["geometry"]["exact_native"]["anchor_placement_xywh"]
    assert case["sources"]["splash"]["crop_px"] == config["geometry"]["exact_native"]["splash_crop_xyxy"]


def verify_pixels(paths, config):
    stats = {}
    for role, path in paths.items():
        expected = config["images"][role]
        raw = read_checked(path, expected | {"role": role})
        with Image.open(BytesIO(raw)) as image:
            assert image.format == expected["format"] and image.mode == expected["mode"]
            assert list(image.size) == expected["pixels"]
            if role in ("lovart_banner", "comfyart_native_banner"):
                rgb = np.asarray(image.convert("RGB"), dtype=np.float64)
                stats[role] = {
                    region["id"]: roi_stats(rgb, region["xyxy"])
                    for region in config["regions"]
                }
            elif role == "comfyart_alpha":
                probe = config["geometry"]["pixel_probe_alpha_tip"]
                left, top, right, bottom = probe["roi_xyxy"]
                alpha = np.asarray(image.getchannel("A"))
                ys, xs = np.nonzero(alpha[top:bottom, left:right] >= probe["alpha_min_inclusive"])
                bottom_row = ys.max()
                tip = [int(xs[ys == bottom_row].min() + left), int(bottom_row + top)]
                assert tip == probe["tip_xy"]
    for region in config["regions"]:
        for role in stats:
            assert stats[role][region["id"]] == region["measured"][role]
    return stats


def main():
    root = Path(__file__).resolve().parent
    config = json.loads((root / "audit.json").read_bytes())
    parser = argparse.ArgumentParser(description=__doc__)
    for role in config["images"]:
        parser.add_argument("--" + role.replace("_", "-"), type=Path, required=True)
    paths = vars(parser.parse_args())
    verify_reports(root, config)
    stats = verify_pixels(paths, config)
    print(json.dumps({"verified": True, "pixel_statistics": stats}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
