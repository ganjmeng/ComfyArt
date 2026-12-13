import json
from pathlib import Path
data=json.loads(Path(__file__).with_name('results.json').read_text())
for name,r in data.items():
    x,y,right,bottom=r['box']
    assert 0<=x<right<=1024 and 0<=y<bottom<=1024
    assert r['approx_percent']==round(100*(right-x)*(bottom-y)/1024**2,1)
    assert r['download_match'] and len(r['sha256'])==64
    if 'tools' in r:
        assert r['send']['refs']==0 and r['send']['frozen_brief_present']
        assert r['tools'][0]==['skill'] and 'generate_image' in r['tools'][-1]
        assert not r['stop']['image_dispatched'] and not r['stop']['submissions']
    print(name,r['approx_percent'])
