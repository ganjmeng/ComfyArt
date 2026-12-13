"""Verify a delivered poster and all display frames of the same-source video, offline."""
import json,sys,hashlib,subprocess
from pathlib import Path
from fractions import Fraction
import numpy as np
from PIL import Image

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def inspect(cover,video):
    streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',video]))['streams']
    [s]=streams
    assert s['codec_type']=='video' and s['width']*4==s['height']*3
    assert abs(float(s['duration'])-6)<0.1
    raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-threads','1','-i',video,'-an','-vf','scale=390:520:flags=lanczos','-fps_mode','passthrough','-threads','1','-pix_fmt','rgb24','-f','rawvideo','-'])
    frames=np.frombuffer(raw,dtype=np.uint8).reshape(-1,520,390,3)
    assert len(frames)==int(s['nb_frames'])
    still=np.array(Image.open(cover).convert('RGB').resize((390,520),Image.Resampling.LANCZOS),dtype=np.float32)
    assert Image.open(cover).size==(1536,2048)
    zones={'full':[0,0,390,520],'title':[109,58,283,149],'subtitle':[131,155,260,191],'glass':[129,210,262,460],'mist':[270,201,379,430]}
    metrics={}
    for key,(x,y,r,b) in zones.items():
        box=frames[:,y:b,x:r].astype('float32')@np.array([.2126,.7152,.0722],dtype='float32')
        steps=np.abs(np.diff(box,axis=0)).mean(axis=(1,2))
        metrics[key]=dict(box=zones[key],wrap=round(float(np.abs(box[0]-box[-1]).mean()),3),
            mid=round(float(np.abs(box[0]-box[len(box)//2]).mean()),3),p95=round(float(np.percentile(steps,95)),3))
    return dict(still_sha256=sha(cover),video_sha256=sha(video),pixels=[s['width'],s['height']],codec=s['codec_name'],
        frames=len(frames),fps=float(Fraction(s['avg_frame_rate'])),duration=float(s['duration']),audio_streams=0,
        rgb_first_vs_still=round(float(np.abs(still-frames[0]).mean()),3),luma=metrics)
if __name__=='__main__':
    print(json.dumps(inspect(*sys.argv[1:]),indent=2))
