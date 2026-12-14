"""Verify the original brief and prepare matched, anonymous views for a set review."""
import json, subprocess, sys
from hashlib import sha256
from pathlib import Path
from PIL import Image

root, out = map(Path, sys.argv[1:])
case = Path(__file__).resolve().parent
l = Path('911/lovart-ai/product-to-packaging')
c = Path('qa/1106-real-packaging-58d82ac9')
r = json.loads((root/c/'receipt.json').read_text())
product = l/'input/product-input.jpg'
def digest(p):
    return sha256((root/p).read_bytes()).hexdigest()

assert digest(product) == r['input_sha256']
assert (root/l/'input/msg.txt').read_text().strip() == r['brief']
specs = {}
for i,(item,num) in enumerate(zip(['anchor','outer-box','label','inner-tray'],[1,3,4,2]),1):
    for alias,p in [('dune',c/f'{item}-original.png'),('lake',l/f'result-{num:02}.png')]:
        with Image.open(root/p) as im:
            assert im.format == 'PNG'
            spec = dict(path=str(p),sha256=digest(p),pixels=list(im.size))
        if alias == 'dune':
            assert spec['sha256'] == r['outputs'][item]['sha256'] == r['placements'][item]['sha256']
            assert spec['pixels'] == r['outputs'][item]['pixels']
        specs[f'{alias}{i}'] = spec
manifest = case/'sources.json'
if manifest.exists():
    assert json.loads(manifest.read_text()) == specs
else:
    manifest.write_text(json.dumps(specs,indent=2)+'\n')
out.mkdir()
for width in (320,1000):
    for name,p in [('ref',product)] + [(n,s['path']) for n,s in specs.items()]:
        subprocess.run(['convert',str(root/p),'-filter','Lanczos','-resize',f'{width}x','-strip',
                        str(out/f'{name}-{width}.png')],check=True)
