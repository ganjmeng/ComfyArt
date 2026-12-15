"""Verify originals and separate independent revisions from the paired sets."""
import json, subprocess, sys
from pathlib import Path
from hashlib import sha256
from PIL import Image

root, out = map(Path, sys.argv[1:])
case = Path(__file__).resolve().parent
studio = Path('911/lovart-ai/portrait-studio')
original = Path('qa/1108-real-portraits-3cecf086')
single = Path('qa/1108-paid-single-three-quarter')
full = Path('qa/1108-paid-full-capture-5eb2cd61')
def read(folder):
    return json.loads((root/folder/'receipt.json').read_text())

def digest(path):
    return sha256((root/path).read_bytes()).hexdigest()

base = read(original)
ref = studio/'person-input.png'
assert base['brief'] in (root/studio/'notes.txt').read_text()
assert all(x['selected']==['A'] for x in base['answer'].values())
assert digest(ref)==base['source_sha256']
assert len(base['uploads']) == 3 and all(x['sha256']==digest(ref) for x in base['uploads'])
specs = {}
def add(name,path,expected):
    assert digest(path)==expected
    with Image.open(root/path) as im:
        assert im.format == 'PNG'
        specs[name] = dict(path=str(path),sha256=expected,pixels=list(im.size))

for i,(role,num) in enumerate(zip(('closeup','half','three_quarter'),(3,1,2)),1):
    expected = base['originals'][role]['sha256']
    assert base['placements'][role]['recomputed_sha256']==expected
    add(f'clay{i}',original/f'{role}-original.png',expected)
    photo = studio/f'result-0{num}.png'
    add(f'moss{i}',photo,digest(photo))
for i,r in enumerate(read(single)['runs'],1):
    assert r['source_sha256']==digest(ref)
    add(f'redo{i}',single/r['original'],r['original_sha256'])
r = read(full)
assert digest(ref)==r['source_sha256']
capture = full/r['capture']['file']
assert digest(capture)==r['capture']['sha256']
add('redo3',full/r['crop']['file'],r['crop']['sha256'])
with Image.open(root/capture) as src, Image.open(root/specs['redo3']['path']) as crop:
    area = src.crop(r['crop_box_pixels'])
    assert area.size == crop.size and area.convert('RGBA').tobytes()==crop.convert('RGBA').tobytes()
manifest = case/'sources.json'
if manifest.exists():
    assert specs == json.loads(manifest.read_text())
else:
    manifest.write_text(json.dumps(specs,indent=2)+'\n')
out.mkdir()
for w in (320,1000):
    for name,path in [('ref',ref)]+[(n,v['path']) for n,v in specs.items()]:
        subprocess.run(['convert',str(root/path),'-filter','Lanczos','-resize',f'{w}x','-strip',str(out/f'{name}-{w}.png')],check=True)
