"""Verify a completed offline before/after layout replay."""
import argparse
import json
import math
import re
from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

WIDTH, HEIGHT = 2048, 1152
PANEL = WIDTH // 2
LAYOUT = {
    "get_canvas", "view_canvas", "create_frame", "place_image", "export_artboard",
    "add_text", "update_shapes", "add_shape", "add_gradient_shape", "delete_shapes",
    "get_selection",
}
COPY = {"翻新前", "翻新后", "木语工坊 KIGU", "效果示意 · 非实拍"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read_image(path, require_png=False):
    with Image.open(path) as image:
        if require_png and image.format != "PNG":
            raise ValueError("expected PNG")
        return image.convert("RGBA")


def difference(first, second):
    return ImageChops.difference(first.convert("RGB"), second.convert("RGB"))


def unpack_crop(props):
    crop = props.get("crop")
    if not crop:
        return (0, 0, 1, 1)
    return tuple(crop[corner][axis] for corner in ("topLeft", "bottomRight") for axis in ("x", "y"))


def visible_text(layer, final, control):
    props = layer["props"]
    x, y = layer["x"], layer["y"]
    width, height = props["w"], props["h"]
    label = props["text"]
    if not (width > 0 and height > 0 and 0 <= x < x + width <= WIDTH
            and 0 <= y < y + height <= HEIGHT and layer.get("opacity", 1) > 0
            and layer.get("rotation", 0) == 0 and props.get("size", 0) >= 24):
        return False
    if label == "翻新前" and x + width > PANEL or label == "翻新后" and x < PANEL:
        return False
    bounds = (math.floor(x), math.floor(y), math.ceil(x + width), math.ceil(y + height))
    return difference(final.crop(bounds), control.crop(bounds)).getbbox() is not None


def verify(assets, run):
    spec = read_json(assets / "sources.json")["design"]
    before_spec = spec
    after_spec, = spec["references"]
    source_specs = (before_spec, after_spec)
    source_paths = [assets / item["path"] for item in source_specs]
    originals = [read_image(path) for path in source_paths]
    checks = {
        "source_hashes_and_dimensions": (
            originals[0].size == originals[1].size
            and digest(source_paths[0]) != digest(source_paths[1])
            and all(digest(path) == item["sha256"] and image.size == tuple(item.get("pixels", image.size))
                    for item, path, image in zip(source_specs, source_paths, originals))
        ),
    }
    paths = {name: run / f"{name}.png" for name in ("before", "after", "control")}
    images = {name: read_image(path, require_png=True) for name, path in paths.items()}
    receipt = read_json(run / "receipt.json")
    export_hash = digest(paths["after"])
    checks["native_dimensions"] = (
        spec["output"] == [WIDTH, HEIGHT] and all(image.size == (WIDTH, HEIGHT) for image in images.values())
    )
    checks["cold_open_export_byte_equal"] = (
        receipt["cold_byte_equal"] is True and receipt["sha256"] == export_hash
        and paths["before"].read_bytes() == paths["after"].read_bytes()
    )
    # The replay fixture checks zero WebSocket quote and submit events before passing.
    checks["fixture_passed"] = bool(re.search(r"\b1 passed\b", (run.parent / "browser.log").read_text()))
    trace = read_json(run / "trace.json")
    valid = bool(trace)
    placements = {}
    export = {}
    preview_count = 0
    for index, row in enumerate(trace):
        request = read_json(run / f"request-{index}.json")
        reply = read_json(run / f"reply-{index}.json")
        valid &= (request["name"] in LAYOUT and type(reply["error"]) is bool
                  and row == {**request, "error": reply["error"], "images": reply["images"]})
        for filename in reply["images"]:
            if not re.fullmatch(rf"preview-{index}-\d+\.png", filename):
                raise ValueError("invalid preview filename")
            read_image(run / filename, require_png=True)
            preview_count += 1
        if not reply["error"] and request["name"] == "place_image":
            placements[reply["result"]["id"]] = (request["arguments"], reply["result"])
        if not reply["error"] and request["name"] == "export_artboard":
            export = reply["result"]
    checks["layout_trace_and_preview"] = valid and preview_count > 0
    checks["no_quote_or_generation"] = checks["fixture_passed"] and valid
    frame = export.get("id")
    checks["native_export_receipt"] = (
        bool(frame) and [export.get("width"), export.get("height")] == [WIDTH, HEIGHT]
        and export.get("sha256") == export_hash
    )

    layers = read_json(run / "layers.json")
    photos = sorted([layer for layer in layers if layer["type"] == "image"], key=lambda layer: layer["x"])
    texts = [layer for layer in layers if layer["type"] in {"ca-text", "text"}]
    checks["independent_editable_layers"] = (
        receipt["layers"] == len(layers) == len({layer["id"] for layer in layers})
        and all(layer["parentId"] == frame and layer["isLocked"] is False for layer in layers)
    )
    checks["visible_copy"] = (
        len(texts) == len(COPY) and {layer["props"].get("text") for layer in texts} == COPY
        and all(visible_text(layer, images["after"], images["control"]) for layer in texts)
    )
    checks["exactly_two_distinct_photos"] = (
        len(photos) == 2 and len({layer["props"]["assetId"] for layer in photos}) == 2
    )
    source_assets = read_json(run / "source-assets.json")
    cropped = []
    placement_checks = []
    crops = []
    photo_bounds = []
    for index, (layer, image) in enumerate(zip(photos, originals)):
        props = layer["props"]
        role = ("before", "after")[index]
        source_asset = source_assets[role]
        x, y, width, height = (layer["x"], layer["y"], props["w"], props["h"])
        photo_bounds.append((int(x), int(y), int(x + width), int(y + height)))
        crop = unpack_crop(props)
        crops.append(crop)
        left, top, right, bottom = crop
        crop_box = (left * image.width, top * image.height, right * image.width, bottom * image.height)
        arguments, result = placements.get(layer["id"], ({}, {}))
        request_crop = arguments.get("crop", dict(left=0, top=0, right=1, bottom=1))
        valid_crop = 0 <= left < right <= 1 and 0 <= top < bottom <= 1
        placement_checks.append(
            valid_crop and arguments.get("id") == source_asset["id"]
            and props["assetId"] == source_asset["asset"]
            and source_asset["pixels"] == list(image.size)
            and "skill_image" not in arguments
            and "_attached_image" not in arguments and not props.get("flipX") and not props.get("flipY")
            and tuple(request_crop[key] for key in ("left", "top", "right", "bottom")) == crop
            and layer.get("opacity", 1) == 1 and layer.get("rotation", 0) == 0
            and x == index * PANEL and width == PANEL and 0 <= y < y + height <= HEIGHT
            and y == int(y) and height == int(height)
            and math.isclose((crop_box[2] - crop_box[0]) / (crop_box[3] - crop_box[1]),
                             width / height, rel_tol=1e-3)
            and math.isclose(result["scale_x"], result["scale_y"], rel_tol=1e-3)
        )
        if valid_crop:
            cropped.append(image.resize((int(width), int(height)), Image.Resampling.BILINEAR, box=crop_box))
    checks["matched_native_crops_without_stretch"] = (
        len(placement_checks) == 2 and all(placement_checks) and crops[0] == crops[1]
        and photo_bounds[0][1::2] == photo_bounds[1][1::2]
    )
    # Browser interpolation can differ from PIL. Compare both candidate sources in each half.
    errors = []
    for index, reference in enumerate(cropped):
        panel = images["control"].crop(photo_bounds[index])
        other = cropped[1 - index] if len(cropped) == 2 else reference
        if other.size != reference.size:
            break
        errors.append(tuple(round(sum(ImageStat.Stat(difference(panel, candidate)).mean) / 3, 4)
                            for candidate in (reference, other)))
    checks["original_before_left_after_right"] = (
        len(errors) == 2 and all(own < 3 and own < swapped for own, swapped in errors)
        and all(images["control"].crop(bounds).getchannel("A").getextrema() == (255, 255)
                for bounds in photo_bounds)
    )
    return {
        "passed": all(checks.values()), "checks": checks, "export_sha256": export_hash,
        "pixel_mean_errors_expected_vs_swapped": errors, "tool_call_count": len(trace),
        "editable_layer_count": len(layers),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    try:
        result = verify(args.assets, args.run)
    except (OSError, ValueError, KeyError, TypeError, IndexError, ArithmeticError, AttributeError) as error:
        result = {"passed": False, "evidence_error": type(error).__name__}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
