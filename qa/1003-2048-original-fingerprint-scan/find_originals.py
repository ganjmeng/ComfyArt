"""Search archived image files for the three recorded 2048-square supplier originals."""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path

from PIL import Image, UnidentifiedImageError

ORIGINALS = {
    "e2ed4235b0800bc562d9ee717fd9365162fd3eb54de4a0248898e8e87790513f": 1,
    "04de226c0936b665f649a70cc9677f15423d27706137382ef1c16088e972c18e": 2,
    "49bd246f0a6ac5d817cbea22581b5a2fb2ab5b866a692ad68b206e4fd7d26022": 3,
}
SKIP = {".git", ".aws", ".codex", ".comfyart-private", ".cache", "node_modules", "__pycache__", ".venv", "site-packages"}
TYPES = {".png", ".jpeg", ".jpg", ".webp", ".tiff", ".tif"}


def scan(roots):
    seen = set()
    result = {
        "image_files": 0,
        "square_2048_hashed": 0,
        "unreadable_image_headers": 0,
        "matches": [],
    }
    for root in roots:
        for folder, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("."))
            for name in sorted(names):
                path = Path(folder, name)
                if path.suffix.lower() not in TYPES or path.is_symlink():
                    continue
                try:
                    info = path.stat()
                    inode = (info.st_dev, info.st_ino)
                    if inode in seen:
                        continue
                    seen.add(inode)
                    result["image_files"] += 1
                    with Image.open(path) as image:
                        if image.size != (2048, 2048):
                            continue
                        image_format = image.format
                    with path.open("rb") as image:
                        digest = file_digest(image, "sha256").hexdigest()
                except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError):
                    result["unreadable_image_headers"] += 1
                    continue
                result["square_2048_hashed"] += 1
                if digest in ORIGINALS:
                    result["matches"].append({
                        "cell": ORIGINALS[digest],
                        "sha256": digest,
                        "format": image_format,
                        "bytes": info.st_size,
                        "workspace_path": str(path),
                    })
    return result


parser = argparse.ArgumentParser()
parser.add_argument("roots", nargs="+", type=Path)
args = parser.parse_args()
assert all(root.is_dir() for root in args.roots)
print(json.dumps(scan(args.roots), indent=2))
