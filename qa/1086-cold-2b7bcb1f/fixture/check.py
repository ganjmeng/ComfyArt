"""Audit the two independently ordered ballots and replay downloads. No model calls."""
from hashlib import sha256
import json
from pathlib import Path
import sys

from PIL import Image


def tally(panel):
    names = panel["sources"]
    first, second = panel["reviews"]
    if (len(names) != 2 or set(first["order"]) != set(names) or len(first["order"]) != 2
            or second["order"] != first["order"][::-1]):
        raise ValueError("Each reviewer must see the same pair in reverse order")
    result = {}
    for width in panel["priorities"]:
        picks = [review["picks"][width] for review in (first, second)]
        if not all(pick in ("A", "B", "tie") for pick in picks):
            raise ValueError("Expected A, B or tie")
        votes = [names[review["order"][("A","B").index(pick)]] if pick != "tie" else None
                 for review, pick in zip((first,second), picks)]
        result[width] = {"votes": votes, "unanimous": votes[0] if votes[0] == votes[1] else None,
                         "same_position": picks[0] == picks[1] != "tie"}
    return result


def verify(spec, root, run):
    original = (root / spec["path"]).read_bytes()
    assert sha256(original).hexdigest() == spec["sha256"]
    assert (run / "original.png").read_bytes() == original
    record = json.loads((run / "receipt.json").read_text())
    for name, digest in record["hashes"].items():
        assert sha256((run / name).read_bytes()).hexdigest() == digest
    assert record["original"] == record["display"] == spec["pixels"]
    assert (run / "before.png").read_bytes() == (run / "after.png").read_bytes()
    with Image.open(root / spec["path"]) as src, Image.open(run / "after.png") as export:
        assert src.size == export.size == tuple(spec["pixels"])
        assert src.convert("RGBA").tobytes() == export.convert("RGBA").tobytes()
    return record


if __name__ == "__main__":
    here = Path(__file__).resolve().parents[1]
    assets, run = map(Path, sys.argv[1:])
    panel = json.loads((here / "votes.json").read_text())
    specs = json.loads((here / "sources.json").read_text())
    assert set(specs) == set(panel["sources"])
    results = {key: verify(spec, assets, run / key) for key, spec in specs.items()}
    print(json.dumps({"review": tally(panel), "downloads": results}, indent=2))
