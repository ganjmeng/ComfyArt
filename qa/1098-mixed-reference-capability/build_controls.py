"""Build two unrelated, locally authored QA source-order controls."""
from pathlib import Path

from PIL import Image, ImageDraw

out = Path(__file__).with_name("fixtures")
for name, accent, ink in (("primary-control", "#f4ad4e", "#442d27"), ("corroborating-control", "#48888c", "#1c3442")):
    img = Image.new("RGB", (256, 256), "#fcf5e6")
    draw = ImageDraw.Draw(img)
    if name == "primary-control":
        draw.ellipse((31, 31, 224, 225), fill=accent, outline=ink, width=9)
        draw.line([(67, 133), (107, 92), (149, 159), (192, 111)], fill=ink, width=9)
    else:
        draw.rectangle((35, 35, 219, 219), fill=accent, outline=ink, width=9)
        draw.line([(56, 170), (114, 89), (181, 165)], fill="#fcf5e6", width=9)
    img.save(out / f"{name}.png", optimize=True)
