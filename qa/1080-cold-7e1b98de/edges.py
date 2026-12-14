"""Locate the lower diagonal shadow outside the subject, in normalized frame coordinates."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from PIL import Image, ImageStat

case = Path(__file__).resolve().parent
for manifest in ("references", "sources"):
    for key, spec in json.loads((case / (manifest + ".json")).read_text()).items():
        path = Path(sys.argv[1]) / spec["path"]
        if sha256(path.read_bytes()).hexdigest() != spec["sha256"]:
            raise ValueError(key)
        if manifest == "references" and key != "ref1":
            continue
        with Image.open(path) as image:
            gray = image.convert("L")
        w, h = gray.size
        for pct in (75, 85, 95):
            x = round(w * pct / 100)
            r, d = round(w * .005), round(h * .008)
            def drop(y):
                def mean(a, b):
                    return ImageStat.Stat(gray.crop((x-r, a, x+r, b))).mean[0]
                return mean(y-d, y) - mean(y, y+d)
            delta, row = max((drop(y), y) for y in range(round(.35*h), round(.65*h)))
            print(key, pct, round(row / h * 100, 2), round(delta, 1))
