"""Measure border luminance and RGB temperature difference on exact-sized PNG exports."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image


def percentile(data, p):
    return round(float(np.percentile(data, p)), 2)


def metrics(path, rect):
    with Image.open(path) as source:
        assert source.size == (1280, 720)
        rgb = np.asarray(source.convert('RGB'), dtype='int16')
    x0, y0, x1, y1 = rect
    luma = rgb @ [.2126, .7152, .0722]
    temperature = rgb[:, :, 0] - rgb[:, :, 2]
    ys = slice(y0 + 16, y1 - 16)
    xs = slice(x0 + 16, x1 - 16)
    right_strip = luma[ys, x1-48:x1+1]
    result = {'photo_rect_1x':rect, 'photo_width_640':(x1-x0)/2,
              'page_right_margin_640':(1280-x1)/2,
              'photo_left_p90_red_blue_difference_jump':percentile(abs(temperature[ys, x0] - temperature[ys, x0-1]), 90),
              'photo_top_p90_red_blue_difference_jump':percentile(abs(temperature[y0, xs] - temperature[y0-1, xs]), 90),
              'photo_left_p90_luma_jump':percentile(abs(luma[ys, x0] - luma[ys, x0-1]), 90),
              'photo_top_p90_luma_jump':percentile(abs(luma[y0, xs] - luma[y0-1, xs]), 90),
              'right_strip_worst_p90_luma_4px':max(percentile(abs(right_strip[:, k+4]-right_strip[:, k]), 90)
                                                      for k in range(right_strip.shape[1]-4))}
    if x1 < rgb.shape[1]:
        result['photo_right_p90_luma_jump'] = percentile(abs(luma[ys, x1] - luma[ys, x1-1]), 90)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('png', type=Path)
    parser.add_argument('--bleed', action='store_true')
    args = parser.parse_args()
    print(json.dumps(metrics(args.png, (644,134,1280,610) if args.bleed else (616,134,1252,610)), indent=2))
