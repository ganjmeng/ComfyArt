import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageOps


def review_cover(path: Path, preview: Path) -> dict:
    with Image.open(path) as source:
        source.load()
        dimensions = source.size
        file_format = source.format
        display = ImageOps.exif_transpose(source).convert("RGBA")

    display = Image.alpha_composite(
        Image.new("RGBA", display.size, "white"), display
    ).convert("RGB")
    display = display.resize(
        (390, round(390 * display.height / display.width)), Image.Resampling.LANCZOS
    )
    display.save(preview, "PNG")
    with path.open("rb") as original:
        digest = hashlib.file_digest(original, "sha256").hexdigest()

    return {
        "name": path.name,
        "bytes": path.stat().st_size,
        "sha256": digest,
        "format": file_format,
        "dimensions": dimensions,
        "target_match": file_format == "PNG" and dimensions == (1536, 2048),
        "preview": {"name": preview.name, "dimensions": display.size},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect actual vertical cover files and create width-390 review previews.")
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--lovart", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    receipt = {
        "comfyart": review_cover(args.candidate, args.output / "comfyart-390.png"),
        "lovart": None,
    }
    if args.lovart:
        receipt["lovart"] = review_cover(args.lovart, args.output / "lovart-390.png")
    (args.output / "cover-review.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
