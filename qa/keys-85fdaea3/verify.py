"""Verify the external ZIP and native layers, without the paid background."""
import hashlib, json, zipfile
from pathlib import Path
from PIL import Image, ImageColor
root = Path(__file__).resolve().parent
def sha(data):
    return hashlib.sha256(data).hexdigest()
r=json.loads((root/'receipt.json').read_text())
assert sha((root/'keys.zip').read_bytes())==r['package_sha256']
with zipfile.ZipFile(root/'keys.zip') as z:
    data=z.read('pulse-84-editable-sequencer/sequencer.json')
assert sha(data)==r['layout_read_sha256']
spec=json.loads(data)
image=Image.open(root/'native-layers.png').convert('RGBA')
assert list(image.size)==spec['canvas']==[2048,1536]
x,y,w,h=spec['grid']
xx=[round(x+(w-x)*i/16) for i in range(17)]
yy=[round(y+(h-y)*i/4) for i in range(5)]
def color(x,y):
    return image.getpixel((x,y))[:3]
def rgb(name):
    return ImageColor.getrgb(spec['colors'][name])
for i,u in enumerate(xx):
    assert color(u,y+10)==rgb('playhead' if i==spec['playhead_boundary'] else 'rail')
assert all(color(x+12,v)==rgb('rail') for v in yy)
assert [[i+1 for i in range(16) if color((xx[i]+xx[i+1])//2,(yy[j]+yy[j+1])//2)==rgb('lit')] for j in range(4)]==spec['rows']
assert [color(1432+i*36,1391)[1] for i in range(15)]==[204]*14+[255]
assert all(color(1414+i*36,1355)[1]==70 for i in (1,2,4,5,6,8,9,11,12,13))
assert image.getchannel('A').getbbox()==(82,906,2010,1456)
print('OK',sha((root/'native-layers.png').read_bytes()),r['editable_layers'])
