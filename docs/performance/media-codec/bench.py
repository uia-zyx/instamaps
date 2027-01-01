"""Synthetic-only codec benchmark. Run with Pillow/numpy/ffmpeg installed."""
from PIL import Image,ImageDraw,features
import numpy as np
from pathlib import Path
import tempfile,io,time,statistics,subprocess,re,json
rng=np.random.default_rng(42)
def image(kind,w,h):
    y,x=np.mgrid[0:h,0:w].astype(np.float32)
    y/=h;x/=w
    wave=np.sin(x*31+y*9)+np.sin(y*12-x*4)+.3*np.cos(x*113+y*41)
    if kind=='landscape':
        rgb=np.stack([135+30*wave,155+31*wave,130+25*wave],axis=-1)
        rgb+=rng.normal(0,5,(h,w,1))
        sky=y<.29+.045*np.sin(x*25)
        rgb[sky]=np.stack([110+100*y,145+75*y,220+20*y],axis=-1)[sky]
        rgb[y>.74]=rgb[y>.74]*.65+[10,48,68]
    elif kind=='texture':
        rgb=np.stack([146+38*wave,125+35*wave,103+28*wave],axis=-1)+rng.normal(0,14,(h,w,1))
    else:
        rgb=np.stack([30+10*wave,43+10*wave,60+10*wave],axis=-1)
    im=Image.fromarray(np.uint8(np.clip(rgb,0,255)))
    if kind=='graphic':
        d=ImageDraw.Draw(im)
        for i in range(25):
            a=40+i*72
            d.rectangle((a,200,a+50,900),fill=(160+i*3,90+i*4,120))
            d.text((a,100),str(i),fill='white')
        d.ellipse((300,300,1400,920),outline='white',width=6)
    return im
def psnr(a,b):
    mse=np.mean((a.astype(np.float32)-b.astype(np.float32))**2)
    return round(float(10*np.log10(255**2/max(mse,1e-10))),2)
def run_images():
    modes=[('jpeg-baseline','JPEG',dict(optimize=True,quality=89)),('jpeg-progressive','JPEG',dict(optimize=True,quality=89,progressive=True)),('webp-q89','WEBP',dict(quality=89,method=4)),('avif-q75','AVIF',dict(quality=75,speed=6,max_threads=2))]
    for kind in ['landscape','texture','graphic']:
        full=image(kind,2048,1365)
        for size in [2048,1280,400]:
            im=full.copy();im.thumbnail((size,size),Image.Resampling.LANCZOS);original=np.asarray(im)
            for name,fmt,opts in modes:
                if fmt=='AVIF' and not features.check('avif'):continue
                if fmt=='WEBP' and not features.check('webp'):continue
                durations=[];decode=[];data=None
                # Warmup+3 measured attempts.
                for i in range(4):
                    f=io.BytesIO();t=time.perf_counter();im.save(f,format=fmt,**opts);d=time.perf_counter()-t
                    t=time.perf_counter();f.seek(0)
                    with Image.open(f) as out: rgb=np.asarray(out.convert('RGB'));dd=time.perf_counter()-t
                    if i:durations.append(d);decode.append(dd)
                    data=f.getvalue()
                print(json.dumps(dict(kind=kind,side=size,codec=name,bytes=len(data),encode_ms=round(1000*statistics.median(durations),2),decode_ms=round(1000*statistics.median(decode),2),psnr_db=psnr(original,rgb))),flush=True)
def cmd(args,capture=False):
    return subprocess.run(['ffmpeg','-hide_banner','-nostdin','-y']+args,check=True,stdout=subprocess.PIPE if capture else subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=60)
def run_video():
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp);src=tmp/'source.mkv'
        cmd(['-loglevel','error','-f','lavfi','-i','testsrc2=size=1280x720:rate=30','-t','2','-an','-threads','2','-c:v','ffv1',str(src)])
        modes=[('h264-veryfast','mp4',['-c:v','libx264','-preset','veryfast','-crf','23']),('h264-fast','mp4',['-c:v','libx264','-preset','fast','-crf','23']),('h264-medium','mp4',['-c:v','libx264','-preset','medium','-crf','23']),('vp9','webm',['-c:v','libvpx-vp9','-crf','32','-b:v','0','-deadline','good','-cpu-used','4','-row-mt','1']),('av1','mp4',['-c:v','libaom-av1','-crf','32','-b:v','0','-cpu-used','6','-row-mt','1'])]
        for name,ext,opts in modes:
            path=tmp/(name+'.'+ext);dur=[]
            for i in range(3):
                t=time.perf_counter();cmd(['-loglevel','error','-threads','1','-i',str(src),'-an','-pix_fmt','yuv420p','-threads','2']+opts+(['-movflags','+faststart'] if ext=='mp4' else [])+[str(path)]);dur.append(time.perf_counter()-t)
            t=time.perf_counter();cmd(['-loglevel','error','-threads','2','-i',str(path),'-f','null','-']);decode=time.perf_counter()-t
            s=cmd(['-i',str(path),'-i',str(src),'-lavfi','ssim','-an','-f','null','-']).stderr.decode()
            val=re.findall(r'All:([0-9.]+)',s)
            print(json.dumps(dict(kind='video',codec=name,bytes=path.stat().st_size,encode_ms=round(1000*statistics.median(dur),2),decode_ms=round(1000*decode,2),ssim=float(val[-1]))),flush=True)
if __name__=='__main__':run_images();run_video()
