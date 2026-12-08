"""Generate a reproducible side-by-side audit of the real garment print and native layer."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import json

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ARTBOARD = (1536, 2048)
ROI = (646, 518, 926, 664)
REGION = (620, 470, 943, 716)


def load(path, digest):
    assert sha256(path.read_bytes()).hexdigest() == digest, path
    return Image.open(path).convert("RGB")


def print_extent(image):
    assert image.size == ARTBOARD
    r, g, b = np.asarray(image.crop(ROI), dtype=np.int16).transpose(2, 0, 1)
    results = {}
    for threshold in (92, 100, 110, 120):
        selected = (r >= threshold) & (g >= threshold + 20) & (b >= threshold + 25)
        selected &= (b > r + 15) & (b - r < 120)
        ys, xs = np.nonzero(selected)
        assert xs.size
        x0, x1 = np.quantile(xs, [0.01, 0.99]).round().astype(int)
        y0, y1 = np.quantile(ys, [0.01, 0.99]).round().astype(int)
        results[threshold] = [int(x1 - x0), int(y1 - y0)]
    return results


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("lovart", type=Path)
    args = parser.parse_args()
    current = json.loads((args.run / "portrait-receipt.json").read_text())
    fixture = json.loads(Path(__file__).with_name("contract.json").read_text())
    titled_images = {
        "Lovart · original": load(args.lovart, fixture["sources"]["lovart"]["sha256"]),
        "ComfyArt · paid, sized": load(args.run / "exact-paid-baseline.png", current["baseline"]["sha256"]),
        "ComfyArt · editable test": load(args.run / "exact-portrait.png", current["export_sha256"]),
    }
    report = {title: print_extent(image) for title, image in titled_images.items()}
    report["measurement"] = {
        "artboard_px": ARTBOARD, "crop_xyxy": ROI,
        "values": "[width, height] of bright ink at 1–99% coordinate spans",
        "scope": "Bright ink coverage does not measure complete drawing, sharpness, or line proximity.",
    }
    (args.run / "print-comparison.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")

    padding = 14
    box_width, box_height = (REGION[2] - REGION[0], REGION[3] - REGION[1])
    montage = Image.new("RGB", (3 * box_width + 4 * padding, box_height + 67), "#f0f0ed")
    draw = ImageDraw.Draw(montage)
    large = ImageFont.truetype("DejaVuSans-Bold.ttf", 15)
    small = ImageFont.truetype("DejaVuSans.ttf", 13)
    for index, (title, original) in enumerate(titled_images.items()):
        x = padding + index * (box_width + padding)
        width, height = report[title][100]
        draw.text((x, 10), title, font=large, fill="#182131")
        draw.text((x, 30), f"Bright ink span · {width} × {height} px", font=small, fill="#36475b")
        montage.paste(original.crop(REGION), (x, 50))
    montage.save(args.run / "comparison.jpg", quality=92, subsampling=0)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
