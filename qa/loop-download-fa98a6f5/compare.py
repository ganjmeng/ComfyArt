"""Compare the same subtitle pixels at every frame boundary on the authorized TONG pair."""
import subprocess,sys,numpy as np,json,hashlib
def read(path):
 raw=subprocess.check_output(['ffmpeg','-v','error','-threads','1','-i',path,'-vf','scale=390:520:flags=lanczos','-fps_mode','passthrough','-threads','1','-pix_fmt','rgb24','-f','rawvideo','-'])
 return np.frombuffer(raw,dtype=np.uint8).reshape(-1,520,390,3)[:,155:191,131:260].astype(float)@[.2126,.7152,.0722]
def measure(path,y,mask):
 a=y[:,mask]
 steps=np.abs(a-np.roll(a,1,axis=0)).mean(1)
 return dict(sha=hashlib.sha256(open(path,'rb').read()).hexdigest(),frames=len(a),wrap=steps[0],p95=np.percentile(steps[1:],95),internal_max=steps[1:].max(),edge_max=max(steps[1:15].max(),steps[-14:].max()),steps=steps.round(4).tolist())
p,q=sys.argv[1:]
y=read(p)
mask=np.median(y,axis=0)<140
print(json.dumps(dict(pixels=int(mask.sum()),original=measure(p,y,mask),smooth=measure(q,read(q),mask)),indent=2))
