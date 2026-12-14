"""Verify a finished live operator session without replaying any edits."""
from hashlib import sha256
import json
from pathlib import Path
import sys

from PIL import Image

assets, manifest, run = map(Path, sys.argv[1:])


def read(file):
    return json.loads(file.read_text())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def rgba(path):
    with Image.open(path) as im:
        assert im.format == "PNG"
        return list(im.size), sha256(im.convert("RGBA").tobytes()).hexdigest()


def verify(label, spec):
    out = run / label
    for source in [spec, *spec.get("references", [])]:
        assert digest(assets / source["path"]) == source["sha256"]
    size, pixel_hash = rgba(assets / spec["path"])
    result = read(out / "receipt.json")
    assert size == spec["pixels"] == result["original"] == result["export"]
    assert result["display"][0] == 400 and result["cold_byte_equal"] and result["same_rgba"]
    for name in ("before.png", "after.png"):
        assert digest(out / name) == result["sha256"]
        assert rgba(out / name) == (size, pixel_hash)
    log = read(out / "trace.json")
    steps = []
    exports = []
    roles = {Path(ref["path"]).name:f"reference-{i}" for i,ref in enumerate(spec.get("references",[]),1)}
    roles[Path(spec["path"]).name] = "target"
    ids = {}
    for i, entry in enumerate(log):
        request = read(out / f"request-{i}.json")
        reply = read(out / f"reply-{i}.json")
        assert entry == dict(request, error=reply["error"], images=reply["images"])
        name = entry["name"]
        step = {"tool": name, "error": reply["error"]}
        if reply["images"]:
            step["previews"] = []
            for file in reply["images"]:
                with Image.open(out / file) as im:
                    step["previews"].append(list(im.size))
        if not reply["error"]:
            data = reply["result"]
            if name == "export_artboard":
                exports.append(data)
            if name == "create_frame":
                ids[data["id"]] = "frame"
            if name == "view_canvas":
                targets = request["arguments"].get("ids", [])
                if "tiles" in data:
                    assert [t["id"] for t in data["tiles"]] == targets
                step["targets"] = [ids.get(t,"other") for t in targets]
                for key in ("max_px", "crop", "tile_width", "tile_crops"):
                    if key in request["arguments"]:
                        step[key] = request["arguments"][key]
            if name == "get_canvas":
                for item in data["shapes"]:
                    if item.get("name") in roles:
                        ids.setdefault(item["id"],roles[item["name"]])
                step["source_sizes"] = [s["pixels"] for s in data["shapes"] if "pixels" in s]
            if name == "place_image":
                ids[data["id"]] = "placement"
                step["source"] = ids.get(request["arguments"].get("id"),"unknown")
                step["scale"] = [data["scale_x"], data["scale_y"]]
        steps.append(step)
    assert read(out / f"request-{len(log)}.json")["name"] == "finish"
    assert any(s.get("previews") for s in steps)
    assert exports[-1]["sha256"] == result["sha256"]
    assert [exports[-1]["width"], exports[-1]["height"]] == size
    return dict(result, rgba_sha256=pixel_hash, steps=steps)


print(json.dumps({k:verify(k, v) for k,v in read(manifest).items()}, indent=2))
