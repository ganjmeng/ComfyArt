"""Recheck hashes, download integrity and hand-marked cover bounds at source resolution."""
from pathlib import Path
from hashlib import sha256
import json,sys
from PIL import Image
def digest(data):return sha256(data).hexdigest()
def load(p):return json.loads(p.read_text())
def check(name, box):
    d=Path(name)
    orig=d/'original.png'
    proof=load(d/'browser/receipt.json')
    plan=load(d/'plan.json')
    assert plan['skill_sha']==digest((d/'skills.ts').read_bytes())
    assert plan['brief']==Path('square/brief.zh.txt').read_text().strip()
    assert digest(plan['prompt'].encode())==load(d/'attempt.json')['prompt_sha']
    assert proof['tree']==(d/'pins.txt').read_text().splitlines()[1]
    assert proof['closed_and_relaunched'] and proof['identical_pixels']
    assert orig.read_bytes()==(d/'browser/download.png').read_bytes()
    h=digest(orig.read_bytes())
    assert h==proof['source_sha256']==proof['download_sha256']==load(d/'receipt.json')['original_sha']
    assert (d/'browser/exit.txt').read_text().strip()=='0'
    w,ht=Image.open(orig).size
    assert (w,ht)==(1024,1024)
    x,y,r,b=box
    return dict(sha256=h,tree=proof['tree'],download_match=True,box=box,approx_percent=round((r-x)*(b-y)*100/(w*ht),1),planner_cost=plan['usage']['cost'],quote=load(d/'attempt.json')['price'][0])
if __name__=='__main__':
    boxes=load(Path('boxes.json'))
    assert Path('repeat/skills.ts').read_bytes()==Path('square/skills.ts').read_bytes()
    print(json.dumps({k:check(k,v) for k,v in boxes.items()},indent=2))
