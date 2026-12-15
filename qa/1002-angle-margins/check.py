"""Compare independent cold projects. Each must contain all three export paths."""
import hashlib
import json
from pathlib import Path
import sys
from PIL import Image

def check(dirs):
    assert len(dirs) >= 2 and len(set(dirs)) == len(dirs)
    result = {}
    for cell in range(1, 4):
        digests = set()
        for directory in dirs:
            for suffix in ("", "-cold", "-toolbar"):
                file = directory / f"{cell}{suffix}.png"
                digests.add(hashlib.sha256(file.read_bytes()).hexdigest())
                with Image.open(file) as im:
                    assert im.format == "PNG" and im.size == (1080, 1080)
                    rgba = im.convert("RGBA")
                    assert rgba.getchannel("A").getextrema() == (255, 255)
                    for box in [(0,0,1080,1),(0,1079,1080,1080),(0,0,1,1080),(1079,0,1080,1080)]:
                        assert rgba.crop(box).getextrema() == ((255,255),)*4
        assert len(digests) == 1, (cell, digests)
        result[str(cell)] = digests.pop()
    assert len(set(result.values())) == 3
    print(json.dumps({"projects":len(dirs),"exports_per_view":len(dirs)*3,"board_sha256":result}, indent=2))

if __name__ == "__main__":
    check([Path(s).resolve() for s in sys.argv[1:]])
