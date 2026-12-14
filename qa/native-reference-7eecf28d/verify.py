"""Recheck archived inputs, independent export hashes and blind vote order offline."""
import json
import sys
from hashlib import sha256
from pathlib import Path

from PIL import Image

case = Path(__file__).resolve().parent
assets, run = map(Path, sys.argv[1:])


def read(name):
    return json.loads((case / name).read_text())


def pixels(path):
    with Image.open(path) as image:
        return list(image.size), sha256(image.convert("RGBA").tobytes()).hexdigest()


def check(spec):
    path = assets / spec["path"]
    assert sha256(path.read_bytes()).hexdigest() == spec["sha256"]
    size, digest = pixels(path)
    assert size == spec["pixels"]
    return digest


check(read("reference.json"))
panel = read("votes.json")
left, right = panel["reviews"]
assert len(left["order"]) == 2 and left["order"] == right["order"][::-1]
assert set(left["order"]) == set(panel["sources"])
votes = {}
for width in panel["priorities"]:
    votes[width] = [panel["sources"][review["order"][{"A":0,"B":1}[review["picks"][width]]]]
                    for review in (left,right)]
exports = {}
for label, spec in read("sources.json").items():
    digest = check(spec)
    out = run / label
    meta = json.loads((out / "receipt.json").read_text())
    assert meta["display"][0] == 400 and meta["original"] == meta["export"] == spec["pixels"]
    assert meta["same_rgba"] and meta["cold_byte_equal"]
    for when in ("before", "after"):
        png = out / (when + ".png")
        assert sha256(png.read_bytes()).hexdigest() == meta["sha256"]
        assert pixels(png) == (spec["pixels"], digest)
    exports[label] = dict(meta, rgba_sha256=digest)
print(json.dumps(dict(votes=votes, exports=exports), indent=2))
