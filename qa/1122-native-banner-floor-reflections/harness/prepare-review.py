"""Compare the historical Lovart original and the two native 1× exports at 400 px."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent.parent


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def rgb(path):
    with Image.open(path) as image:
        return np.array(image.convert("RGB"))


def mobile_luminance(image, region):
    bounds = tuple(round(value * 400 / 2048) for value in region)
    crop = np.array(image.crop(bounds), dtype=float)
    y_prime = crop @ np.array([0.2126, 0.7152, 0.0722])
    return np.percentile(y_prime, [50, 90]).round(2).tolist()


def main():
    lovart, baseline, run, output = (Path(arg).resolve() for arg in sys.argv[1:])
    case = json.loads((ROOT / "case.json").read_text())
    proof = json.loads((run / "evidence.json").read_text())
    native = run / "xingqiong-native-floor-reflections-2048x1152.png"
    assert proof["verified"] and proof["native_reopened_1x_byte_equal"]
    assert digest(lovart) == case["lovart_png_sha256"]
    assert digest(baseline) == proof["baseline_sha256"] == proof["restored_sha256"]
    assert digest(native) == proof["native_sha256"]
    assert not any(proof["protected_pixels_changed"].values())
    output.mkdir(exist_ok=False)

    sheet = Image.new("RGB", (1256, 301), "#16131e")
    draw = ImageDraw.Draw(sheet)
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans"
    heading = ImageFont.truetype(font + "-Bold.ttf", 15)
    caption = ImageFont.truetype(font + ".ttf", 12)
    p90 = proof["luminance_y_prime_p50_p90"]["lower_left_400px_before_after"]
    rows = (
        (lovart, "Lovart · historical paid banner", "400 px wide | actual turning pose and palace scene"),
        (baseline, "ComfyArt · complete figure baseline", f"400 px wide | lower-left Y′ P90 {p90[0][1]:.2f}"),
        (native, "ComfyArt · editable floor reflections", f"400 px wide | lower-left Y′ P90 {p90[1][1]:.2f}"),
    )
    for index, (path, title, note) in enumerate(rows):
        x = 14 + index * 414
        draw.text((x, 12), title, fill="#f5e6cf", font=heading)
        draw.text((x, 34), note, fill="#c6bcd6", font=caption)
        with Image.open(path) as image:
            assert image.size == (2048, 1152)
            sheet.paste(image.convert("RGB").resize((400, 225), Image.Resampling.LANCZOS), (x, 59))
    sheet.save(output / "lovart-baseline-floor-reflections-400px.jpg", quality=93, subsampling=0, optimize=True)
    with Image.open(lovart) as original:
        mobile = original.convert("RGB").resize((400, 225), Image.Resampling.LANCZOS)
        reference_metrics = {
            "original_sha256": case["lovart_png_sha256"],
            "width_px": 400,
            "lower_left_y_prime_p50_p90": mobile_luminance(mobile, case["lower_left_roi"]),
            "copy_backdrop_y_prime_p50_p90": mobile_luminance(mobile, case["copy_backdrop_roi"]),
        }
    (output / "lovart-400px-regions.json").write_text(json.dumps(reference_metrics, indent=2) + "\n")
    before, after = rgb(baseline), rgb(native)
    differences = np.any(before != after, axis=2)
    assert int(differences.sum()) == proof["changed_pixel_count"]
    mask = np.empty_like(before)
    mask[:] = (16, 13, 26)
    mask[differences] = (214, 151, 234)
    mask_image = Image.fromarray(mask).resize((1024, 576), Image.Resampling.NEAREST)
    mask_draw = ImageDraw.Draw(mask_image)
    mask_draw.line((550, 0, 550, 575), fill="#557c76", width=1)
    mask_draw.text((1008, 11), "Entire right field begins at x=1100", fill="#91d7ce", font=caption, anchor="rt")
    for key, label in (
        ("copy_pixels_xyxy", "Original copy"),
        ("previous_visible_figure_xyxy", "Original figure"),
        ("sword_tip_probe_xyxy", "Original sword tip"),
    ):
        bounds = tuple(round(value / 2) for value in case[key])
        mask_draw.rectangle(bounds, outline="#91d7ce", width=1)
        mask_draw.text((bounds[0], bounds[1] - 16), label, fill="#91d7ce", font=caption)
    mask_draw.text((16, 14), "Changed pixels · original 1× export comparison · reduced map", fill="#f5e6cf", font=heading)
    mask_image.save(output / "protected-fields-pixel-difference.png", optimize=True)
    with Image.open(run / "native-floor-reopened.png") as screenshot:
        screenshot.thumbnail((1170, 750), Image.Resampling.LANCZOS)
        screenshot.convert("RGB").save(output / "native-floor-reopened.jpg", quality=89, optimize=True)
    for name in ("evidence.json", "browser.xml"):
        shutil.copyfile(run / name, output / name)
    for name in ("case.json", "run.sh", "fixture/test_floor_reflections.py", "harness/loopback.c",
                 "harness/playwright-replay.py", "harness/prepare-review.py"):
        dest = output / name
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / name, dest)


if __name__ == "__main__":
    main()
