"""Verify public evidence from the offline photo-split poster run."""
import argparse
import json
import re
from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageChops

SOURCE = Path("911/lovart-ai/photo-split-poster/originals/mEIVzUYDWb9mNgem.png")
SOURCE_SHA256 = "82f8b5a9b8dffec21cbe7d4504ce7779b045cce9b95316085122966694f0db01"
SIZE = (1200, 1600)
TOOLS = {
    "get_canvas", "view_canvas", "create_frame", "place_image", "export_artboard",
    "add_text", "update_shapes", "add_shape", "add_gradient_shape", "delete_shapes", "get_selection",
}


def digest(data):
    return sha256(data).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_png(path):
    with Image.open(path) as image:
        if image.format != "PNG":
            raise ValueError("expected PNG")
        return image.convert("RGBA")


def verify(source, run):
    report = {"checks": {}, "tool_calls": [], "evidence_errors": []}
    checks = report["checks"]
    errors = report["evidence_errors"]

    try:
        source_hash = digest(source.read_bytes())
    except OSError:
        source_hash = None
        errors.append("source PNG unavailable")
    report["source_sha256"] = source_hash
    checks["source_sha256_matches"] = source_hash == SOURCE_SHA256

    exports = {}
    images = {}
    report["pngs"] = {}
    for name in ("before", "after", "control"):
        path = run / f"{name}.png"
        try:
            exports[name] = path.read_bytes()
            images[name] = read_png(path)
        except (OSError, ValueError):
            errors.append(f"{name} PNG unavailable or invalid")
            continue
        report["pngs"][name] = {
            "size": list(images[name].size), "sha256": digest(exports[name]),
        }

    checks["native_png_dimensions"] = all(
        name in images and images[name].size == SIZE
        for name in ("before", "after", "control")
    )
    checks["cold_bytes_equal"] = (
        "before" in exports and "after" in exports and exports["before"] == exports["after"]
    )

    try:
        trace = read_json(run / "trace.json")
        if not isinstance(trace, list) or not trace:
            raise ValueError("expected nonempty trace")
    except (OSError, ValueError):
        errors.append("trace unavailable or invalid")
        trace = []

    receipt = None
    for index, row in enumerate(trace):
        call = {"index": index, "tool": None, "success": None, "preview_sizes": []}
        report["tool_calls"].append(call)
        try:
            request = read_json(run / f"request-{index}.json")
            reply = read_json(run / f"reply-{index}.json")
            name = request["name"]
            if name not in TOOLS or type(reply["error"]) is not bool:
                raise ValueError("invalid tool call")
            call["tool"] = name
            call["success"] = not reply["error"]
            if row != {**request, "error": reply["error"], "images": reply["images"]}:
                raise ValueError("trace disagrees with request and reply")
            if name == "export_artboard" and call["success"]:
                receipt = reply["result"]
            if not isinstance(reply["images"], list):
                raise ValueError("invalid preview listing")
            for filename in reply["images"]:
                if not re.fullmatch(rf"preview-{index}-[0-9]+\.png", filename):
                    raise ValueError("invalid preview name")
                call["preview_sizes"].append(list(read_png(run / filename).size))
        except (OSError, ValueError, TypeError, KeyError):
            errors.append(f"tool call {index} evidence unavailable or inconsistent")
    checks["trace_verified"] = bool(trace) and not any(
        issue.startswith("tool call ") for issue in errors
    )
    checks["preview_observed"] = any(call["preview_sizes"] for call in report["tool_calls"])

    if not isinstance(receipt, dict):
        receipt = {}
    receipt_hash = receipt.get("sha256")
    if not isinstance(receipt_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", receipt_hash):
        receipt_hash = None
    receipt_size = [receipt.get("width"), receipt.get("height")]
    report["last_successful_export"] = {
        "size": receipt_size if all(type(n) is int for n in receipt_size) else None,
        "sha256": receipt_hash,
    }
    checks["last_successful_export_matches"] = receipt_size == list(SIZE) and all(
        report["pngs"].get(name, {}).get("sha256") == receipt_hash and receipt_hash is not None
        for name in ("before", "after")
    )

    checks["left_half_matches_control"] = False
    report["left_half_comparison"] = None
    if "after" in images and "control" in images and images["after"].size == images["control"].size == SIZE:
        region = (0, 0, SIZE[0] // 2, SIZE[1])
        difference = ImageChops.difference(images["after"].crop(region), images["control"].crop(region))
        channels = difference.split()
        mask = channels[0]
        for channel in channels[1:]:
            mask = ImageChops.lighter(mask, channel)
        changed = mask.width * mask.height - mask.histogram()[0]
        bounds = mask.getbbox()
        report["left_half_comparison"] = {
            "region": list(region),
            "changed_pixels": changed,
            "total_pixels": mask.width * mask.height,
            "difference_bounds": list(bounds) if bounds else None,
            "maximum_rgba_channel_difference": mask.getextrema()[1],
        }
        checks["left_half_matches_control"] = changed == 0

    report["passed"] = all(checks.values()) and not errors
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    report = verify(args.assets / SOURCE, args.run)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
