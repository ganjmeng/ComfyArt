"""Lay out three unretouched source views and their measured face crops for QA."""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lovart", type=Path)
    parser.add_argument("native", type=Path)
    parser.add_argument("fill", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    font = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    heading = ImageFont.truetype(font, 18, index=2)
    label = ImageFont.truetype(font, 14, index=2)
    plate = Image.new("RGB", (1210, 1030), "#f4f2f6")
    draw = ImageDraw.Draw(plate)
    names = ["Lovart · 实付开屏", "ComfyArt · 同源原生开屏", "ComfyArt · 局部补光稿"]
    observations = ["眼距 19.70 px · 颊区 Y′ P50 214.72", "眼距 12.72 px · 颊区 Y′ P50 203.08", "眼距 12.72 px · 颊区 Y′ P50 205.80"]
    regions = [(520, 593, 660, 733), (504, 811, 644, 951), (504, 811, 644, 951)]
    files = [args.lovart, args.native, args.fill]
    for i, (filename, name, observation, region) in enumerate(zip(files, names, observations, regions, strict=True)):
        x = 12 + 398 * i
        with Image.open(filename) as image:
            rgb = image.convert("RGB")
            plate.paste(ImageOps.contain(rgb, (390, 694), Image.Resampling.LANCZOS), (x, 39))
            plate.paste(rgb.crop(region).resize((248, 248), Image.Resampling.BICUBIC), (x + 71, 769))
        draw.text((x, 10), name, font=heading, fill="#282333")
        draw.text((x, 740), observation, font=label, fill="#4e4558")
    plate.save(args.output, quality=92, optimize=True)


if __name__ == "__main__":
    main()
