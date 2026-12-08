"""Render QA contact sheet from the archived #1058 paid boards at equal display width."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import json

from PIL import Image, ImageDraw, ImageFont


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    controls = [
        ("Lovart · direction board", "911/lovart-ai/20261202-meta-ads/stage1-raw-2.png", (2048, 1152)),
        ("ComfyArt · direction board", "qa/pr1058-6a936dd1/raw-2-direction-board.png", (1712, 2144)),
    ]
    margin, width = 16, 410
    sheet = Image.new("RGB", (2 * width + 3 * margin, 585), "#f1f1ee")
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.truetype("DejaVuSans-Bold.ttf", 16)
    label = ImageFont.truetype("DejaVuSans.ttf", 14)
    rows = []
    for index, (role, filename, size) in enumerate(controls):
        source = args.archive / filename
        image = Image.open(source).convert("RGB")
        assert image.size == size, (filename, image.size)
        rows.append({"role": role, "path": filename, "pixels": size, "sha256": sha256(source.read_bytes()).hexdigest()})
        x = margin + index * (width + margin)
        draw.text((x, 12), role, font=title, fill="#16212e")
        draw.text((x, 35), f"{size[0]} × {size[1]} px  ·  archived supplier original", font=label, fill="#36465d")
        image = image.resize((width, round(width * size[1] / size[0])), Image.Resampling.LANCZOS)
        sheet.paste(image, (x, 55))
    sheet.save(args.output / "same-brief-real-direction-boards.jpg", quality=94)
    receipt = {"new_spend_usd": "0", "new_provider_tasks": 0, "equal_display_width_px": width, "sources": rows}
    (args.output / "direction-board-comparison.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
