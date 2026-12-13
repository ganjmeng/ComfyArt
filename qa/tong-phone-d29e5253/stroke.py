"""Offline optical probe of the first horizontal stroke only. No media written."""
import subprocess,sys,hashlib,json
import numpy as np
from pathlib import Path
def measure(path,w,kernel):
 h=w*4//3
 data=subprocess.check_output(['ffmpeg','-v','error','-threads','1','-i',str(path),'-vf',f'scale={w}:{h}:flags={kernel}','-fps_mode','passthrough','-threads','1','-pix_fmt','rgb24','-f','rawvideo','-'])
 frames=np.frombuffer(data,dtype='uint8').reshape(-1,h,w,3)
 assert len(frames) in (144,145)
 y,x=round(w*.4345-.5),slice(round(w*.363),round(w*.401))
 d=round(w*.0167)
 patch=frames[:,y-d:y+d+1,x].astype(float)/255
 lum=np.where(patch<=.04045,patch/12.92,((patch+.055)/1.055)**2.4)@[.2126,.7152,.0722]
 fg=np.min(lum[:,d-1:d+2],axis=1)
 bg=(lum[:,0]+lum[:,-1])/2
 c=np.median((bg+.05)/(fg+.05),axis=1)
 pos=lum.argmin(axis=1)
 assert np.max(abs(pos-d))<=1
 return dict(kernel=kernel,width=w,frames=len(c),min_frame=int(c.argmin()),min_median_max=np.round(np.percentile(c,[0,50,100]),3).tolist(),below_2=int(sum(c<2)))
if __name__=='__main__':
 for arg in sys.argv[1:]:
  print(json.dumps(dict(sha256=hashlib.sha256(Path(arg).read_bytes()).hexdigest(),samples=[measure(arg,w,k) for k in ("lanczos","bilinear") for w in (168,240,390)])))
