"""Measure and compare original SONA cast-shadow bands, without retouching media."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
DEFAULT_ARCHIVE = HERE.parent / "comfyart-911-frozen-evidence"
ASSET_PIN = "e11e619274d9a1f4cead27b69474380785af5a72"
LEFT_ROOT = "911/product-website/lovart/originals"
RIGHT_ROOT = "qa/1109-sona-native-b53bd57/paid"
WEIGHTS = np.array([0.2126, 0.7152, 0.0722])
EDGE = (0.99, 1.0)
# Each measurement follows its visible shadow stripe. Anchor rows use an
# identical fit; the differently framed Hero originals use separate row bands.
CASES = (
    ("anchor", "Lovart", f"{LEFT_ROOT}/turn2-01.png",
     "5f4cc67609850ade30df2bea24ef57e2178cbcc23e9fbe2f69ca80f22ac850e2",
     (2048, 1536), (0.71, 0.75), (0.60, 0.63), (0.82, 0.85), 0.75, 0.60, 12.2),
    ("anchor", "ComfyArt", f"{RIGHT_ROOT}/supplier-anchor.png",
     "9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5",
     (2224, 1664), (0.71, 0.75), (0.60, 0.63), (0.82, 0.85), 0.70, 0.60, 15.5),
    ("Hero", "Lovart", f"{LEFT_ROOT}/turn2-02.png",
     "63e2e299432b9d299f192470df04f86674babc3465ea7482d6dc4e70ac3e257e",
     (2048, 1152), (0.72, 0.77), (0.61, 0.64), (0.86, 0.89), 0.852, 0.72, 36.9),
    ("Hero", "ComfyArt", f"{RIGHT_ROOT}/supplier-hero.png",
     "b3720f6077a18c3ab0c3a99b990e95837ced7dd59fa9a7cb8ccf90a32a549c6e",
     (2560, 1440), (0.73, 0.77), (0.64, 0.67), (0.85, 0.88), 0.885, 0.74, 53.3),
)


def bounds(unit_interval, pixels):
    return tuple(round(value * pixels) for value in unit_interval)


def quantiles(values):
    return [round(float(value), 1) for value in np.quantile(values, [0.1, 0.5, 0.9])]


def measure(archive, case):
    stage, side, path, expected_sha, size, shadow, above, below, profile_start, image_start, edge_median = case
    data = (archive / path).read_bytes()
    assert sha256(data).hexdigest() == expected_sha, path
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG" and image.size == size, path
        source = image.convert("RGB")
    width, height = size
    upper_y = bounds(above, height)
    shadow_y = bounds(shadow, height)
    lower_y = bounds(below, height)
    x1, x2 = bounds(EDGE, width)
    # Work on the right edge and adjacent studio plane only. Use the code
    # values as recorded, without a gamma conversion or a physical light claim.
    start = round(profile_start * width)
    sample = source.crop((start, upper_y[0], width, lower_y[1]))
    array = np.asarray(sample, dtype=np.float64) @ WEIGHTS

    def row_median(ys):
        offset = upper_y[0]
        return np.median(array[ys[0] - offset:ys[1] - offset], axis=0)

    position = (np.mean(shadow) - np.mean(above)) / (np.mean(below) - np.mean(above))
    reference = (1 - position) * row_median(upper_y) + position * row_median(lower_y)
    shadow_values = row_median(shadow_y)
    residual = reference - shadow_values
    edge = residual[x1 - start:x2 - start]
    edge_values = quantiles(edge)
    assert edge_values[1] == edge_median, path

    # Absolute x bins make the values reproducible without storing source pixels.
    last_bands = []
    for band in ((0.91, 0.94), (0.94, 0.97), (0.97, 0.99), EDGE):
        left, right = bounds(band, width)
        last_bands.append({
            "x_fraction": band, "x_pixels_half_open": [left, right],
            "shadow_deficit_q10_q50_q90": quantiles(residual[left - start:right - start]),
        })
    return source, residual, {
        "stage": stage, "side": side, "source_relative": path, "format": "PNG",
        "source_size": size, "source_sha256": expected_sha,
        "source_url": f"https://github.com/ganjmeng/ComfyArt/blob/{ASSET_PIN}/{path}",
        "shadow_rows_fraction": shadow, "upper_rows_fraction": above, "lower_rows_fraction": below,
        "shadow_rows_px_half_open": shadow_y, "upper_rows_px_half_open": upper_y,
        "lower_rows_px_half_open": lower_y,
        "lower_reference_weight": round(float(position), 6),
        "profile_start_x_fraction": profile_start, "profile_start_x_px": start,
        "preview_start_x_fraction": image_start,
        "edge_x_px_half_open": [x1, x2], "edge_columns": x2 - x1,
        "edge_deficit_q10_q50_q90": edge_values,
        "edge_shadow_median_y_prime": round(float(np.median(shadow_values[x1 - start:])), 1),
        "edge_interpolated_ambient_median_y_prime": round(float(np.median(reference[x1 - start:])), 1),
        "last_band_deficits": last_bands,
    }


def comparison(rows):
    sheet = Image.new("RGB", (1260, 1000), "#f2f4f6")
    draw = ImageDraw.Draw(sheet)
    normal = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    title = ImageFont.truetype(bold, 29)
    panel = ImageFont.truetype(bold, 18)
    label = ImageFont.truetype(normal, 15)
    small = ImageFont.truetype(normal, 13)
    ink, accent = "#213449", "#285b85"
    draw.text((25, 18), "SONA Mini 2 · archived shadow at the source edge", font=title, fill=ink)
    draw.text((25, 58), "Stage-paired original PNGs. Positive values indicate a darker shadow stripe than the adjacent studio plane.",
              font=label, fill=ink)
    draw.text((25, 82), "Cropped extracts end at the original right edge. Traces use the same rightmost 10% and 0–100 scale.",
              font=label, fill=ink)

    for index, (source, residual, record) in enumerate(rows):
        x = (25, 639)[index % 2]
        y = (119, 539)[index // 2]
        w, h = record["source_size"]
        stage, side = record["stage"], record["side"]
        left = round(record["preview_start_x_fraction"] * w)
        top, bottom = bounds((0.55, 0.91), h)
        sample = source.crop((left, top, w, bottom))
        sample.thumbnail((565, 211), Image.Resampling.LANCZOS)
        photo_x, photo_y = x, y + 35
        draw.text((x, y), f"{stage} · {side} · {w}×{h} original", font=panel, fill=ink)
        sheet.paste(sample, (photo_x, photo_y))
        photo_end = photo_x + sample.width
        marker_x = photo_end + 7
        draw.line((marker_x, photo_y, marker_x, photo_y + sample.height), fill="#537b97", width=1)
        s1, s2 = record["shadow_rows_px_half_open"]
        u = record["upper_rows_px_half_open"]
        l = record["lower_rows_px_half_open"]
        for label_text, position, color in (
            ("ambient", np.mean(u), "#678596"),
            ("shadow", np.mean((s1, s2)), "#285b85"),
            ("ambient", np.mean(l), "#678596"),
        ):
            row = photo_y + round((position - top) * sample.height / (bottom - top))
            draw.line((photo_end, row, min(marker_x + 4, x + 589), row), fill=color, width=2)
            if photo_end + 75 <= x + 595:
                draw.text((marker_x + 7, row - 8), label_text, fill=color, font=small)
        chart = (x + 32, y + 273, x + 572, y + 352)
        lft, t, rgt, btm = chart
        draw.rectangle(chart, fill="#fff", outline="#d0dae0")
        threshold_edge = rgt - (rgt - lft) // 10
        draw.rectangle((threshold_edge, t, rgt - 1, btm), fill="#e7eef3")
        for level in (0, 50, 100):
            py = btm - round(level * (btm - t) / 100)
            draw.line((lft, py, rgt, py), fill="#d8e0e4")
            draw.text((x, py - 8), str(level), font=small, fill=ink)
        clip = residual[round(0.90 * w) - record["profile_start_x_px"]:]
        points = [(lft + round(i * (rgt - lft) / (len(clip) - 1)),
                   btm - round(float(np.clip(v, 0, 100)) * (btm - t) / 100))
                  for i, v in enumerate(clip)]
        draw.line(points, width=2, fill=accent)
        draw.text((lft, btm + 5), "90%", font=small, fill=ink)
        draw.text((rgt - 40, btm + 5), "100%", font=small, fill=ink)
        qlo, median, qhi = record["edge_deficit_q10_q50_q90"]
        draw.text((x + 32, y + 382), f"Last 1% columns · median {median:.1f} Y′ · 10th–90th pct {qlo:.1f}–{qhi:.1f}",
                  font=label, fill=ink)
    draw.text((25, 961), "Source-bound observation only. Pixels beyond the source and full natural falloff remain unverified.",
              font=label, fill=ink)
    output = BytesIO()
    sheet.save(output, format="JPEG", quality=91, subsampling=0, optimize=True, progressive=True)
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--check", action="store_true", help="check the two existing outputs without writing")
    args = parser.parse_args()
    rows = [measure(args.archive, case) for case in CASES]
    jpeg = comparison(rows)
    receipt = {
        "schema": "comfyart-sona-stage-paired-shadow-source-v1",
        "scope": {
            "rank": 26, "issue": 1103, "pr": 1109,
            "source_measurement_only": True, "paired_stages": ["anchor", "Hero"],
            "supports_claim_of_full_natural_shadow_falloff": False,
            "outside_source_pixels_observed": False, "natural_shadow_status": "HOLD",
            "native_effect_evaluated": False, "release_approval": False,
            "new_supplier_requests": 0, "new_supplier_spend_usd": 0,
        },
        "method": {
            "source_sRGB_code_luma_y_prime": WEIGHTS.tolist(),
            "shadow_reference": "Per-column linear interpolation of medians in adjacent upper and lower rows, using relative band midpoints.",
            "shadow_deficit": "Interpolated reference minus target stripe median. Positive means target stripe darker.",
            "window_rounding": "Python round(normalized bound times dimension), then half-open slices.",
            "last_x_fraction": EDGE, "chart_x_fraction": [0.90, 1.0],
            "rows_selected_by_visual_inspection": True,
            "qualification": "Descriptive RGB-code difference under each scene's local interpolation; material and camera differ. No physical or causal shadow length inferred.",
        },
        "source_index": [record for _, _, record in rows],
        "figure": {"file": "sona-shadow-source-2x2.jpg", "sha256": sha256(jpeg).hexdigest(),
                   "bytes": len(jpeg), "pixels": [1260, 1000]},
    }
    outputs = {
        "sona-shadow-source-2x2.jpg": jpeg,
        "receipt.json": (json.dumps(receipt, indent=2, ensure_ascii=False) + "\n").encode(),
    }
    for name, data in outputs.items():
        out = HERE / name
        if args.check:
            assert out.read_bytes() == data, out
        else:
            out.write_bytes(data)
    print("Verified source edge medians:", [(r["stage"], r["side"], r["edge_deficit_q10_q50_q90"][1])
                                           for _, _, r in rows])
    print(receipt["figure"])


if __name__ == "__main__":
    main()
