"""Read and verify evidence from a completed offline poster run."""
import argparse
import json
import math
import re
from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parent
LAYOUT_TOOLS = {
    "get_canvas", "view_canvas", "create_frame", "place_image", "export_artboard",
    "add_text", "update_shapes", "add_shape", "add_gradient_shape", "delete_shapes",
    "get_selection",
}
TITLE = "北岸一号"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_png(path):
    with Image.open(path) as image:
        if image.format != "PNG":
            raise ValueError(f"expected PNG at {path}")
        return image.convert("RGBA")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def mask_difference(first, second):
    red, green, blue, alpha = ImageChops.difference(first, second).split()
    return ImageChops.lighter(ImageChops.lighter(red, green), ImageChops.lighter(blue, alpha))


def verify(assets, run):
    spec = read_json(ROOT / "sources.json")["design"]
    source = assets / spec["path"]
    width, height = spec["output"]
    seam = width // 2
    checks = {"pinned_source": digest(source) == spec["sha256"] and
              read_png(source).size == tuple(spec["pixels"])}
    images = {name: read_png(run / f"{name}.png") for name in ("before", "after", "control")}
    hashes = {name: digest(run / f"{name}.png") for name in images}
    receipt = read_json(run / "receipt.json")
    log = (run.parent / "browser.log").read_text(encoding="utf-8")
    checks["fixture_passed"] = bool(re.search(r"\b1 passed\b", log))
    checks["native_dimensions"] = all(im.size == (width, height) for im in images.values())
    checks["cold_export_hash"] = (
        receipt["cold_byte_equal"] is True and receipt["sha256"] == hashes["before"] == hashes["after"]
    )

    trace = read_json(run / "trace.json")
    export = None
    placements = {}
    trace_valid = bool(trace)
    previews = []
    for index, row in enumerate(trace):
        request = read_json(run / f"request-{index}.json")
        reply = read_json(run / f"reply-{index}.json")
        name = request["name"]
        trace_valid &= (type(reply["error"]) is bool and
                        row == {**request, "error": reply["error"], "images": reply["images"]})
        for filename in reply["images"]:
            if not re.fullmatch(rf"preview-{index}-\d+\.png", filename):
                raise ValueError(f"invalid preview path at call {index}")
            read_png(run / filename)
            previews.append(filename)
        if not reply["error"] and name == "export_artboard":
            export = reply["result"]
        if not reply["error"] and name == "place_image":
            placements[reply["result"]["id"]] = (request["arguments"], reply["result"])
    checks["trace_verified"] = trace_valid
    checks["native_preview_observed"] = bool(previews)
    # The fixture's passing assertion also checks for zero WebSocket quotes/submits.
    checks["no_payment_or_generation"] = (
        checks["fixture_passed"] and trace_valid and all(row["name"] in LAYOUT_TOOLS for row in trace)
    )
    export = export or {}
    frame = export.get("id")
    checks["native_export_receipt"] = (
        bool(frame) and [export.get("width"), export.get("height")] == [width, height] and
        export.get("sha256") == hashes["before"]
    )

    layers = read_json(run / "layers.json")
    photos = [layer for layer in layers if layer["type"] == "image"]
    texts = [layer for layer in layers if layer["type"] in {"ca-text", "text"}]
    geometry = [layer for layer in layers if layer["type"] in {"ca-shape", "geo"}]
    checks["independent_editable_layers"] = (
        bool(photos and texts and geometry) and receipt["layers"] == len(layers) and
        len({layer["id"] for layer in layers}) == len(layers) and
        all(layer["parentId"] == frame and layer["isLocked"] is False for layer in layers)
    )

    def right_title(layer):
        props = layer["props"]
        x, y = layer["x"], layer["y"]
        w, h = props.get("w", 0), props.get("h", 0)
        rotation = layer.get("rotation", 0)
        sine, cosine = math.sin(rotation), math.cos(rotation)
        corners = [(x + dx * cosine - dy * sine, y + dx * sine + dy * cosine)
                   for dx, dy in ((0, 0), (w, 0), (0, h), (w, h))]
        return (
            props.get("text") == TITLE and layer.get("opacity", 1) > 0 and w > 0 and h > 0 and
            all(seam <= px <= width and 0 <= py <= height for px, py in corners)
        )

    checks["exact_editable_title_on_right"] = bool(texts) and all(right_title(layer) for layer in texts)

    def native_placement(layer):
        if layer["id"] not in placements:
            return False
        arguments, result = placements[layer["id"]]
        crop = layer["props"].get("crop", {})
        initial = arguments.get("crop", {})
        return (
            "id" in arguments and "skill_image" not in arguments and "_attached_image" not in arguments and
            crop == {"topLeft": {"x": initial.get("left"), "y": initial.get("top")},
                     "bottomRight": {"x": initial.get("right"), "y": initial.get("bottom")}} and
            not layer["props"].get("flipX") and not layer["props"].get("flipY") and
            math.isclose(result["scale_x"], result["scale_y"], rel_tol=1e-3) and
            math.isclose(layer["props"]["w"] / layer["props"]["h"],
                         result["crop_width_px"] / result["crop_height_px"], rel_tol=1e-3)
        )

    checks["photo_uses_original_crop"] = bool(photos) and all(native_placement(layer) for layer in photos)
    checks["left_half_covered_by_photo"] = any(
        layer.get("rotation", 0) == 0 and layer.get("opacity", 1) == 1 and
        layer["x"] <= 0 and layer["y"] <= 0 and
        layer["x"] + layer["props"]["w"] >= seam and
        layer["y"] + layer["props"]["h"] >= height
        for layer in photos
    )
    region = (0, 0, seam, height)
    difference = mask_difference(images["after"].crop(region), images["control"].crop(region))
    changed = seam * height - difference.histogram()[0]
    checks["all_left_pixels_match_native_crop"] = checks["native_dimensions"] and changed == 0
    right = (seam, 0, width, height)
    checks["right_has_rendered_changes"] = (
        mask_difference(images["after"].crop(right), images["control"].crop(right)).getbbox() is not None
    )
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "sha256": hashes,
        "left_half": {"region": region, "total_pixels": seam * height, "changed_pixels": changed,
                      "difference_bounds": difference.getbbox()},
        "editable_layer_types": sorted({layer["type"] for layer in layers}),
        "tool_call_count": len(trace),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path, help="original assets directory")
    parser.add_argument("run", type=Path, help="completed design evidence directory")
    args = parser.parse_args()
    try:
        result = verify(args.assets, args.run)
    except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError) as error:
        result = {"passed": False, "evidence_error": str(error)}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
