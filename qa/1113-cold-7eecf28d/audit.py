"""Audit reverse-order multi-candidate votes and two distinct PNG delivery paths."""
import json
import sys
from hashlib import sha256
from pathlib import Path

from PIL import Image


def read(path):
    return json.loads(path.read_text())


def pixels(path):
    with Image.open(path) as image:
        return list(image.size), sha256(image.convert("RGBA").tobytes()).hexdigest()


def verify(root, spec, out):
    src = root / spec["path"]
    assert sha256(src.read_bytes()).hexdigest() == spec["sha256"]
    assert src.read_bytes() == (out / "original.png").read_bytes()
    record = read(out / "receipt.json")
    for name in ("before.png", "after.png", "original.png"):
        assert sha256((out / name).read_bytes()).hexdigest() == record["hashes"][name]
    original = pixels(src)
    assert original[0] == record["original"] == spec["pixels"]
    export = pixels(out / "after.png")
    assert export == pixels(out / "before.png") and record["cold_rgba_equal"]
    assert record["hashes"]["before.png"] == record["hashes"]["after.png"]
    assert all(abs(a-b)<1 for a,b in zip(export[0],record["display"],strict=True))
    assert (export == original) == record["source_rgba_equal"]
    record["export"] = export[0]
    return record


def tally(panel, key):
    a, b = panel[key]
    assert a["order"] == b["order"][::-1] and len(set(a["order"])) == len(a["order"])
    choices = [panel["labels"][k] for k in a["order"]]
    rows = {}
    for width, first, second in zip(panel["widths"], a["picks"], b["picks"], strict=True):
        assert all(p in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[:len(choices)] and len(p)==1 for p in (first,second))
        rows[width] = [choices[ord(first)-65], choices[::-1][ord(second)-65]]
    return rows


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    root, *runs = map(Path, sys.argv[1:])
    panel = read(here / "votes.json")
    specs = read(here / "sources.json")
    ref = read(here / "context.json")["source"]
    assert sha256((root / ref["path"]).read_bytes()).hexdigest() == ref["sha256"]
    assert set(specs) == set(panel["labels"])
    results = {}
    for key, spec in specs.items():
        [out] = [r / key for r in runs if (r / key / "receipt.json").is_file()]
        results[key] = verify(root, spec, out)
    print(json.dumps({"votes": {key: tally(panel,key) for key in ("02","03")},
                      "downloads": results}, indent=2))
