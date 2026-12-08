"""Show the paid board's C edge and the maximum editable translation."""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from measure_geometry import SOURCES, read_source

PAPER = "#f5f0e7"
TEXT = "#172841"
MUTED = "#40536d"
WARNING = "#b43739"
ACCENT = "#1e6492"
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


def crop_view(archive, role, fraction, width):
    read_source(archive, role)
    with Image.open(archive / SOURCES[role][0]) as source:
        cropped = source.crop((0, round(source.height * fraction), source.width, source.height))
        return cropped.resize((width, round(cropped.height * width / cropped.width)), Image.Resampling.LANCZOS)


parser = argparse.ArgumentParser()
parser.add_argument("archive", type=Path)
parser.add_argument("receipt", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
receipt = json.loads(args.receipt.read_text())
assert receipt["grid_dividers_hit_last_130_rows"] == [True, True, True]
assert receipt["layout_threshold_2048_px"] == 28
assert receipt["shift_only_max_2048_px"] == 19.2

sheet = Image.new("RGB", (1240, 516), PAPER)
draw = ImageDraw.Draw(sheet)
large = ImageFont.truetype(FONT, 31)
medium = ImageFont.truetype(FONT, 22)
small = ImageFont.truetype(FONT, 17)
mini = ImageFont.truetype(FONT, 16)
draw.text((26, 16), "#29 YouTube 频道横幅 · 方向 C 的下缘", font=large, fill=TEXT)
draw.text((26, 62), "下方展示两张实付方向板的 C 区，按相同宽度显示。", font=small, fill=MUTED)
for role, label, x in [("lovart", "Lovart · 同阶段原件", 26), ("comfyart", "ComfyArt · 同阶段原件", 636)]:
    draw.text((x, 102), label, font=medium, fill=TEXT)
    view = crop_view(args.archive, role, 993 / 1440, 578)
    sheet.paste(view, (x, 139))
    y = 139 + view.height
    draw.line((x, y, x + 577, y), fill=WARNING, width=2)
    bottom = receipt[f"{role}_vivid_free_bottom_rows_exact"]
    draw.text((x, y + 18), f"原件下沿连续无高色差像素的行数：{bottom}", font=small, fill=MUTED)

draw.text((26, 298), "保留 A/B 像素时，C 上移能腾出的下缘留白", font=medium, fill=TEXT)
zero, pixels = 400, 22
for y, width, label, color in (
    (359, receipt["shift_only_max_2048_px"], "原尺寸可移用的分隔带", ACCENT),
    (407, receipt["layout_threshold_2048_px"], "审图下缘目标", WARNING),
):
    draw.text((26, y - 1), label, font=small, fill=TEXT)
    end = zero + round(width * pixels)
    draw.rounded_rectangle((zero, y, end, y + 23), radius=4, fill=color)
    draw.text((end + 15, y - 3), f"{width:g} px", font=small, fill=TEXT)
draw.text((26, 465), "按 2048 px 审图宽度。三条蓝线在右侧原件最末行仍有像素，移动或缩小仍会保留截断。", font=mini, fill=MUTED)
sheet.save(args.output, quality=93, optimize=True)
