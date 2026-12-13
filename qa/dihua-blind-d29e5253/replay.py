"""Offline audit of the three manually transcribed observations. Run with Python + Pillow."""
from PIL import Image, ImageStat
from pathlib import Path
import sys
# Input order: original public B.jpg, original public A.jpg, Lovart PNG
def edges(file):
    im=Image.open(file).convert("RGB")
    w,h=im.size
    # Common photographic region. Both strips lie inside the two side margins of T.
    strips=[im.crop((x, round(h*.56),x+w//32,round(h*.72))) for x in [0,w-w//32]]
    return tuple(round(ImageStat.Stat(strip.convert("L")).stddev[0],2) for strip in strips)
if __name__=="__main__":
    assert len(sys.argv)==4, "python replay.py B.jpg A.jpg lovart.png"
    measured={}
    for k,path in zip("MTQ",sys.argv[1:]):
        sig=edges(path)
        assert max(sig)<5 or min(sig)>15, "ambiguous edge, inspect manually"
        measured[k]=max(sig)<5
        print(k,sig,measured[k])
    assert measured==dict(M=False,T=True,Q=False)
    cases=[("MTQ",[0,1,1]),("QTM",[0,1,0]),("MMQ",[0,0,1])]
    errors=[(order,i+1) for order,flags in cases for i,k in enumerate(order) if flags[i]!=measured[k]]
    assert errors==[("MTQ",3),("MMQ",3)]
    ranks=["QTM","MQT"]
    assert len(set(r[0] for r in ranks))>1
    print("margin disagreements",errors,"winner unstable, HOLD")
