"""Read-only approximate bright chest-print measurement on #39 frozen PNGs."""
from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image


FILES = {
    "lovart": (
        "911/lovart-ai/clothing-swap/result-original.png",
        "b94e9565314c2bb84f6ace5bd5782aa0f57550135eed609eba7f870b70d59f88",
        (1536,2048),
    ),
    "comfyart": (
        "qa/1119-clothing-real-ordered-d3400216/supplier-original.png",
        "6288ae5793193d4dd5172bfb04c50d50c78f69a26ea8905ae946b6d57a022192",
        (1664,2224),
    ),
}
ROI = (0.42,0.253,0.603,0.324)
CENTRAL_THRESHOLD = 100


def measurements(root, item):
    file, expected, size = item
    raw = (root/file).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == expected, file
    with Image.open(BytesIO(raw)) as image:
        assert image.size == size and image.format == "PNG", file
        data = np.asarray(image.convert("RGB"),dtype=np.int16)
    width,height = size
    x0,y0,x1,y1 = [round(scale*fraction) for scale,fraction in zip(
        (width,height,width,height),ROI,strict=True)]
    r,g,b = data[y0:y1,x0:x1].transpose(2,0,1)
    samples = {}
    for threshold in (92,100,110,120):
        ink = (r>=threshold) & (g>=threshold+20) & (b>=threshold+25) & (b>r+15) & (b-r<120)
        y,x = np.nonzero(ink)
        assert len(x)>0
        lo_x,hi_x = np.quantile(x,[0.01,0.99]).round().astype(int)+x0
        lo_y,hi_y = np.quantile(y,[0.01,0.99]).round().astype(int)+y0
        samples[str(threshold)] = {
            "bright_pixel_count": int(len(x)),
            "coordinate_percentiles_xyxy_rounded": [int(lo_x),int(lo_y),int(hi_x),int(hi_y)],
            "span_width_height_px": [int(hi_x-lo_x),int(hi_y-lo_y)],
            "width_percent_of_image": round(100*(hi_x-lo_x)/width,4),
            "height_percent_of_image": round(100*(hi_y-lo_y)/height,4),
        }

    center_fraction = 0.29
    center_y = round(height*center_fraction)
    rr,gg,bb = data[center_y-3:center_y+4].transpose(2,0,1)
    royal_blue = (bb-rr>34) & (bb-gg>20) & (bb>75)
    shirt_x = np.flatnonzero(royal_blue.mean(axis=0)>0.5)
    lo,hi = np.quantile(shirt_x,[0.01,0.99])
    chosen = samples[str(CENTRAL_THRESHOLD)]
    return {"source_file": file,"source_sha256": expected,"pixels": list(size),"roi_xyxy": [x0,y0,x1,y1],
            "sensitivity_rows": samples,"blue_shirt_row_y": center_y,"blue_shirt_span_px": round(float(hi-lo),2),
            "primary": {**chosen, "width_percent_of_blue_shirt_row": round(
                100*chosen["span_width_height_px"][0]/float(hi-lo),4)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    rows = {side: measurements(args.archive, item) for side,item in FILES.items()}
    left,right = [rows[side]["primary"] for side in ("lovart","comfyart")]
    keys = ("width_percent_of_image","height_percent_of_image","width_percent_of_blue_shirt_row")
    changes = {key: round(100*(right[key]/left[key]-1),2) for key in keys}
    output = {
        "title": "Visible bright chest-print approximation, not whole print area, shape or sharpness",
        "rank": 39, "pr": 1119, "comfyart_head": "d3400216ed260967886c07f07c737093297e39a5",
        "normalized_roi_xyxy": list(ROI),
        "bright_mask": "R>=t, G>=t+20, B>=t+25, 15 < B-R < 120; 1-99% coordinate spans",
        "primary_threshold": CENTRAL_THRESHOLD, "blue_shirt_row_y_fraction": 0.29,
        "comfyart_change_relative_to_lovart_percent": changes, "sources": rows,
        "artwork_modified": False, "new_supplier_requests": 0, "new_spend_usd": "0",
    }
    print(json.dumps(output,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
