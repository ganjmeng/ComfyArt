"""Save deterministic review crops from screenshots of a completed fixture run."""
import argparse
from pathlib import Path

from PIL import Image

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("review", type=Path)
    options = parser.parse_args()
    options.review.mkdir(parents=True, exist_ok=True)
    for name, box in (
        ("composer-delivery.jpg", (0, 0, 1180, 710)),
        ("toolbar-png-1x.jpg", (465, 195, 1170, 710)),
        ("native-composer-crop.jpg", (638, 202, 1198, 714)),
    ):
        with Image.open(options.run / name) as native:
            native.crop(box).save(options.review / name, quality=93, subsampling=0)
