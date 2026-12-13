"""Verify original files against the frozen brief, not resampled previews."""
from pathlib import Path
import hashlib
import json
from PIL import Image

root = Path(__file__).resolve().parent
manifest = json.loads((root / "pair.json").read_text())
for name, entry in manifest["files"].items():
    path = root / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
        raise ValueError(f"Hash mismatch: {name}")
    if "pixels" in entry:
        with Image.open(path) as image:
            if list(image.size) != entry["pixels"]:
                raise ValueError(f"Dimension mismatch: {name}")
            image.verify()
    print(name, entry.get("pixels"), entry["sha256"])
