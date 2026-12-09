"""Measure the model-authored 1280×720 native hero at its intended desktop scale."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unicodedata

import numpy as np
from PIL import Image


PRODUCT = (0.309, 0.198, 0.688, 0.788)
REQUIRED_COPY = (
    "SONA Mini 2", "概览", "Overview", "声学", "Acoustics", "规格", "Specs",
    "铝镁合金", "声学腔体", "Al-Mg enclosure", "360°", "全向声场", "Omnidirectional sound",
    "24 小时", "续航", "24h battery life", "立即购买", "Buy", "查看规格", "View specs",
)


def normalize_copy(words):
    text = unicodedata.normalize("NFKC", words).casefold()
    return re.sub(r"[\s\-–—]+", "", text)


def project_product(photo):
    props = photo["props"]
    crop = props.get("crop") or {"topLeft": {"x": 0, "y": 0}, "bottomRight": {"x": 1, "y": 1}}
    left, top = crop["topLeft"]["x"], crop["topLeft"]["y"]
    right, bottom = crop["bottomRight"]["x"], crop["bottomRight"]["y"]
    x0, y0, x1, y1 = PRODUCT
    mapped = [
        photo["x"] + (x0 - left) * props["w"] / (right - left),
        photo["y"] + (y0 - top) * props["h"] / (bottom - top),
        photo["x"] + (x1 - left) * props["w"] / (right - left),
        photo["y"] + (y1 - top) * props["h"] / (bottom - top),
    ]
    return mapped, left <= x0 <= x1 <= right and top <= y0 <= y1 <= bottom


def photo_top_luminance(png, photo, product):
    image = np.asarray(png.convert("RGB"), dtype=np.float64)
    x0, y0 = round(photo["x"]), round(photo["y"])
    x1, y1 = round(photo["x"] + photo["props"]["w"]), round(product[1])
    if y0 < 8 or y1 - y0 < 12:
        return None
    luma = image @ np.array([0.2126, 0.7152, 0.0722])
    bounds = np.linspace(x0 + 10, x1 - 10, 4).astype(int)
    return [
        {
            "x_range": [int(left), int(right)],
            "seam_one_pixel": round(float(np.mean(np.abs(luma[y0, left:right] - luma[y0 - 1, left:right]))), 2),
            "max_4px_step_inside_photo": round(float(np.abs(line[4:] - line[:-4]).max()), 2),
        }
        for left, right in zip(bounds, bounds[1:])
        if right - left >= 60
        for line in [np.median(luma[y0:y1, left:right], axis=1)]
    ]


def main(run):
    proof = json.loads((run / "delivery-proof.json").read_text())
    shapes = tuple(proof["frame_and_children"].values())
    photos = [shape for shape in shapes if shape["type"] == "image"]
    photo, = photos
    product, intact = project_product(photo)
    text = normalize_copy("\n".join(proof["editable_text"]))
    crossed = [shape["props"]["text"] for shape in shapes if shape["type"] == "ca-text" and
               shape["x"] < product[2] and shape["x"] + shape["props"]["w"] > product[0] and
               shape["y"] < product[3] and shape["y"] + shape["props"]["h"] > product[1]]
    png_path = run / "model-export.png"
    with Image.open(png_path) as image:
        audit = {
            "export_sha256": sha256(png_path.read_bytes()).hexdigest(),
            "dimensions": list(image.size),
            "native_text_layers": len(proof["editable_text"]),
            "missing_required_copy": [item for item in REQUIRED_COPY if normalize_copy(item) not in text],
            "product_crop_contains_conservative_reference_box": intact,
            "product_box_at_640": [round(value / 2, 1) for value in product],
            "product_height_fraction": round((product[3] - product[1]) / image.height, 3),
            "text_boxes_intersect_product_box": crossed,
            "top_luminance_spans": photo_top_luminance(image, photo, product),
        }
    (run / "visual-audit.json").write_text(json.dumps(audit, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(audit, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
