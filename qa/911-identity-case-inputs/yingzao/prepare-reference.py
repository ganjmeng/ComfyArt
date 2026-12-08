"""Render the shared upload and an independent typography-size proof."""
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, __version__

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE / "dadaocheng-source.jpg"
SHARED = HERE / "yingzao-dihua-reference.jpg"
ORIGINAL_SHA = "593a3d73f8d385305e90fe0bbfb45a54e05b2d07185f9ebff0a67c60f92b80ce"
OUT = (1536, 2048)
PAPER, INK, ACCENT = "#eee8dc", "#25211e", "#723f33"
TYPO = [
    ("location", "臺北 · 大稻埕", "NotoSansCJK-Regular.ttc", 50, (104, 112), ACCENT),
    ("title", "立面之間", "NotoSerifCJK-Bold.ttc", 151, (96, 206), INK),
    ("subtitle", "迪化街街屋觀察", "NotoSansCJK-Regular.ttc", 61, (106, 418), INK),
    ("body", "紅磚柱、灰泥浮雕與木窗，", "NotoSansCJK-Regular.ttc", 55, (106, 1663), INK),
    ("body2", "構成連續的街屋立面。", "NotoSansCJK-Regular.ttc", 55, (106, 1748), INK),
]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def contrast(fg, bg):
    def luminance(rgb):
        channels = [int(rgb[offset:offset + 2], 16) / 255 for offset in (1, 3, 5)]
        linear = [n / 12.92 if n <= 0.04045 else ((n + 0.055) / 1.055) ** 2.4 for n in channels]
        return sum(n * c for n, c in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))
    light, dark = sorted((luminance(fg), luminance(bg)), reverse=True)
    return round((light + 0.05) / (dark + 0.05), 2)


def main():
    assert digest(ORIGINAL) == ORIGINAL_SHA
    with Image.open(ORIGINAL) as source:
        assert source.size == (4000, 3000) and source.mode == "RGB" and source.format == "JPEG"
        assert source.getexif().get(274, 1) == 1 and not source.getexif().get_ifd(34853)
        reference = source.resize((2400, 1800), Image.Resampling.LANCZOS)
        reference.save(SHARED, format="JPEG", quality=91, subsampling=0, optimize=True)
    with Image.open(SHARED) as shared:
        assert shared.size == (2400, 1800) and not shared.getexif()
        poster = Image.new("RGB", OUT, PAPER)
        poster.paste(shared.resize((1328, 996), Image.Resampling.LANCZOS), (104, 569))
    draw = ImageDraw.Draw(poster)
    draw.line((105, 1608, 1432, 1608), fill="#a59280", width=2)
    checks = []
    for key, text, filename, size, location, color in TYPO:
        font = ImageFont.truetype("/usr/share/fonts/opentype/noto/" + filename, size, index=3)
        bounds = draw.textbbox(location, text, font=font, anchor="lt")
        draw.text(location, text, fill=color, font=font, anchor="lt")
        assert 94 <= bounds[0] < bounds[2] <= OUT[0] - 94
        assert 94 <= bounds[1] < bounds[3] <= OUT[1] - 94
        assert bounds[3] < 569 or bounds[1] > 1608
        checks.append({"id": key, "text": text, "family": font.getname()[0], "font_px": size,
                       "bounds_px": list(bounds), "ink_height_at_width_384": round((bounds[3] - bounds[1]) / 4, 2),
                       "contrast_ratio": contrast(color, PAPER)})
    poster.save(HERE / "typography-study-1536x2048.jpg", quality=92, optimize=True)
    poster.resize((384, 512), Image.Resampling.LANCZOS).save(HERE / "typography-study-mobile.jpg", quality=91, optimize=True)
    proof = {"study_scope": "deterministic local typography and crop study only", "paired_output_count": 0,
             "pillow": __version__, "source_sha256": ORIGINAL_SHA, "shared_upload_sha256": digest(SHARED),
             "shared_upload_pixels": [2400, 1800], "shared_upload_bytes": SHARED.stat().st_size,
             "normalization": "JPEG, full uncropped frame, Lanczos, quality 91, 4:4:4, metadata omitted",
             "canvas_pixels": list(OUT), "mobile_pixels": [384, 512],
             "photo_box_px": [104, 569, 1328, 996], "safe_area_side_px": 94,
             "photo_canvas_area_fraction": str((Decimal(1328 * 996) / Decimal(1536 * 2048)).quantize(Decimal("0.001"))),
             "type": checks}
    (HERE / "typography-proof.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
