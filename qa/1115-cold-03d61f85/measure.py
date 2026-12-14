"""Recheck frozen evidence and measure two local visual cues, never a pass score."""
import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from PIL import Image

root = Path(sys.argv[1])
case = Path(__file__).resolve().parent
source = root / '911/lovart-ai/clothing-swap'
receipt = json.loads((root / 'qa/1119-clothing-real-ordered-d3400216/receipt.json').read_text())
assert receipt['frozen_brief'] == (source / 'msg.txt').read_text().strip()
assert receipt['operator_answer']['garment_change']['selected'] == ['A']
refs = receipt['references']
assert [r['role'] for r in refs] == ['person', 'garment']
specs = json.loads((case / 'sources.json').read_text())
assert specs['maple']['sha256'] == receipt['left']['original_sha256']
assert specs['ash']['sha256'] == receipt['right']['sha256']
paths = {k: (source / ref['name'], ref['sha256']) for k, ref in zip(('one','two'), refs)}
paths.update({k: (root / v['path'], v['sha256']) for k, v in specs.items()})
out = Path(sys.argv[2])
out.mkdir()
for k, (src, digest) in paths.items():
    assert sha256(src.read_bytes()).hexdigest() == digest
    for w in (320, 1000):
        subprocess.run(['convert', str(src), '-filter', 'Lanczos', '-resize', f'{w}x',
                        '-strip', str(out / f'{k}{w}.png')], check=True)
    if k == 'two':
        continue
    im = Image.open(out / f'{k}320.png').convert('RGB')
    # First local dark edge from the wall into the viewer-left forearm.
    edge = [next(x for x in range(105, 123) if im.getpixel((x,y))[0] < 186)
            for y in range(160, 177, 4)]
    widths = []
    if k in specs:
        for threshold in (120, 145, 160):
            cols = [x for x in range(135, 192)
                    if sum(im.getpixel((x,y))[1] > threshold for y in range(105,140)) >= 5]
            widths.append(max(cols) - min(cols) + 1)
    print(k, edge, widths)
