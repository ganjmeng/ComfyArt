from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

p = Path("public-safe")
canvas = Image.new("RGB", (830, 674), "#edf1f4")
regular = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
bold = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
draw = ImageDraw.Draw(canvas)
draw.text((14, 10), "Yebai  /  same local review replay", font=bold, fill="#182334")
draw.text((14, 42), "Before submitting", font=regular, fill="#334155")
draw.text((416, 42), "After reopening the same history", font=regular, fill="#334155")
for x, name, top in ((14, "review-before-submit.png", 26), (416, "review-reopened.png", 15)):
    with Image.open(p / name) as shot:
        assert shot.size == (1280, 800)
        canvas.paste(shot.crop((0, top, 400, top + 604)), (x, 62))
canvas.save(p / "review-reopen-comparison.png", optimize=True)
