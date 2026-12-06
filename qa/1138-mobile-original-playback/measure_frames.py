#!/usr/bin/env python3
"""Reproduce the independent loop-boundary and type-brightness measurements."""

from pathlib import Path
import json
import subprocess
import sys

import numpy as np

video = Path(sys.argv[1]).resolve(strict=True)
width, height = 417, 556
pixels = subprocess.check_output([
    "ffmpeg", "-nostdin", "-v", "error", "-i", str(video), "-f", "rawvideo", "-pix_fmt", "rgb24",
    "-s", f"{width}x{height}", "-",
])
frames = np.frombuffer(pixels, np.uint8).reshape(-1, height, width, 3)
assert len(frames) == 145


def mean_absolute(a, b):
    return float(np.abs(a.astype(np.int16) - b).mean())


type_stats = {}
for label, box in {"title": (55, 132, 145, 282), "subtitle": (495, 538, 135, 286)}.items():
    y0, y1, x0, x1 = box
    brightness = np.median(frames[:, y0:y1, x0:x1], axis=-1)
    stable_stroke = (brightness[0] > 165) & (brightness[72] > 165) & (brightness[-1] > 165)
    medians = np.median(brightness[:, stable_stroke], axis=1)
    type_stats[label] = {"strokePixels": int(stable_stroke.sum()), "p05P95": np.quantile(medians, [.05, .95]).tolist()}

print(json.dumps({
    "decodedRgbPixels": [width, height], "frames": len(frames), "units": "0–255",
    "firstLastMae": mean_absolute(frames[0], frames[-1]),
    "firstThreeSecondsMae": mean_absolute(frames[0], frames[72]),
    "neighbourMaeP95": float(np.quantile([mean_absolute(a, b) for a, b in zip(frames, frames[1:])], .95)),
    "typeStableStrokeMedian": type_stats,
}, ensure_ascii=False, indent=2))
