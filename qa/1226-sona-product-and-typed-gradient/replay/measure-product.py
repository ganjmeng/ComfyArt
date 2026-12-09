from pathlib import Path
import json
import sys

import numpy as np
from PIL import Image

root = Path(__file__).resolve().parent


def luminance(data):
    return np.asarray(data, dtype='float64') @ [0.2126, 0.7152, 0.0722]


def percentile(data, p):
    return round(float(np.percentile(data, p)), 2)


def edge_evidence(image, rect):
    x, y, w, h = rect
    sample = luminance(image)
    top_x = slice(x+w//5, x+w*4//5)
    left_y = slice(y+h//5, y+h*4//5)
    zones = {'top': sample[y-1:y+111, top_x],
             'bottom': np.flip(sample[y+h-84:y+h+1, top_x], axis=0),
             'left': sample[left_y, x-1:x+93].T}
    return {name:{'boundary_p90_adjacent_px': percentile(abs(block[0]-block[1]), 90),
                  'within_transition_p90_4px':percentile(abs(block[4:]-block[:-4]), 90),
                  'within_transition_peak_p90_4px':max(percentile(abs(block[i+4]-block[i]),90)
                                                     for i in range(len(block)-4))}
            for name, block in zones.items()}


def relative_lum(hex_value):
    rgb = np.array([int(hex_value[i:i+2], 16) / 255 for i in (0, 2, 4)])
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb+0.055)/1.055)**2.4)
    return float(luminance(linear))


def review(path, rect, text_color):
    with Image.open(path) as source:
        image = source.convert('RGB')
        edge = edge_evidence(np.asarray(image), rect)
        thumb = np.asarray(image.resize((640, 360), Image.Resampling.LANCZOS))
    paper = relative_lum('F3F0EA')
    contrast = (paper + .05) / (relative_lum(text_color) + .05)
    eyebrow = luminance(thumb[68:86, 38:280])
    active_rows = np.flatnonzero((eyebrow < 175).any(axis=1))
    return {'photo_frame_1280':rect, 'photo_frame_640':[value/2 for value in rect],
            'edge_luma':edge, 'eyebrow_nominal_contrast_ratio':round(contrast,2),
            'eyebrow_ink_rows_640_inclusive':[int(active_rows[0]+68), int(active_rows[-1]+68)],
            'eyebrow_ink_height_640':int(active_rows[-1]-active_rows[0]+1)}

baseline = root / 'frozen-before'
if not baseline.is_dir():
    baseline = root / 'frozen-spacing-final'
stages = {'before': review(baseline / 'model-export.png', (680, 150, 560, 419), '6F6A62')}
for path in sys.argv[1:]:
    stages[path] = review(root/path/'model-export.png', (644, 134, 636, 476), '46413A')
print(json.dumps(stages, indent=2))
