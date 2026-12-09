"""Check every export pixel and measure the wordmark at native 390 px."""
from hashlib import sha256
import json
from pathlib import Path
import sys

from PIL import Image, ImageChops, ImageDraw

BASE = Path(sys.argv[1])
NEW = Path(sys.argv[2])
ROOT = Path(sys.argv[3])
ROOT.mkdir(parents=True, exist_ok=True)
# Half-open pixel regions for the two edited layers at 1x.
EDIT_RECTS = [(1000, 85, 1450, 194), (112, 194, 1425, 215)]


def rgba(path):
    with Image.open(path) as image:
        return image.convert('RGBA')


def ink_bounds(image, region, color, min_coverage):
    rgb = image.convert('RGB').crop(region)
    marks = Image.new('L', rgb.size)
    paper = (7, 14, 18)
    ink_vector = tuple(ink - background for ink, background in zip(color, paper))
    threshold = min_coverage * sum(channel ** 2 for channel in ink_vector)
    marks.putdata([255 if sum((p - bg) * axis for p, bg, axis in zip(pixel, paper, ink_vector)) >= threshold else 0
                   for pixel in rgb.get_flattened_data()])
    x0, y0, x1, y1 = marks.getbbox()
    left, top, _, _ = region
    return [x0 + left, y0 + top, x1 + left, y1 + top]


def read_mobile(directory):
    mobile = rgba(directory / 'cover-mobile-390.png')
    assert mobile.size == (390, 520)
    chinese = ink_bounds(mobile, (25, 20, 110, 49), (211, 182, 144), 0.50)
    line = ink_bounds(mobile, (180, 48, 220, 56), (201, 119, 20), 0.50)
    english = {}
    for coverage in (0.35, 0.50, 0.85):
        bbox = ink_bounds(mobile, (245, 18, 366, 49), (211, 182, 144), coverage)
        english[str(coverage)] = {'bbox': bbox, 'height': bbox[3]-bbox[1]}
    return {'chinese_ink_bbox_at_half_coverage': chinese, 'english_ink_by_coverage': english,
            'horizontal_line_bbox_y_slice_at_half_coverage': line, 'chinese_to_line_gap': line[1]-chinese[3]}


first = BASE / 'cover-native-1x.png'
second = NEW / 'cover-native-1x.png'
cold = NEW / 'cover-cold-toolbar-1x.png'
baseline = rgba(first)
refined = rgba(second)
assert baseline.size == refined.size == (1536, 2048)
assert second.read_bytes() == cold.read_bytes()
diff = ImageChops.difference(baseline, refined)
union = Image.new('L', baseline.size)
for channel in diff.split():
    union = ImageChops.lighter(union, channel)
edit_mask = Image.new('L', baseline.size)
draw = ImageDraw.Draw(edit_mask)
for x0, y0, x1, y1 in EDIT_RECTS:
    draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=255)
protected_diffs = ImageChops.multiply(union, ImageChops.invert(edit_mask))
measurements = {'before': read_mobile(BASE), 'after': read_mobile(NEW)}
report = {
    'edit_rects_1x_half_open': EDIT_RECTS,
    'changed_px_bbox_1x_half_open': union.getbbox(),
    'changed_px_count': sum(union.histogram()[1:]),
    'outside_edit_rects_changed_px_count': sum(protected_diffs.histogram()[1:]),
    'full_photo_background_wordmark_cn_and_bottom_content_unchanged': protected_diffs.getbbox() is None,
    'measurement': 'Project each sRGB pixel onto the color vector from the paper to the target ink. Regions and thresholds are fixed across both PNGs.',
    'mobile_390': measurements,
    'native_initial_sha256': sha256(first.read_bytes()).hexdigest(),
    'native_refined_sha256': sha256(second.read_bytes()).hexdigest(),
    'cold_refined_sha256': sha256(cold.read_bytes()).hexdigest(),
}
(ROOT / 'pixel-protection.json').write_text(json.dumps(report, indent=2)+'\n')
edit_mask.save(ROOT / 'editable-pixel-budget.png', optimize=True)
print(json.dumps(report, indent=2))
assert union.getbbox() and protected_diffs.getbbox() is None
assert measurements['after']['english_ink_by_coverage']['0.5']['height'] >= 11
assert measurements['after']['chinese_to_line_gap'] >= 4
