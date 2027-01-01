"""Bounded original-to-derivative pipeline. No original bytes are returned.

Only local files supplied by the durable upload job are accepted. FFmpeg never
receives a remote URL, original filename, shell command or user argument.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
from threading import BoundedSemaphore
from contextlib import contextmanager
from uuid import UUID,uuid4
from PIL import Image,ImageOps,UnidentifiedImageError
from media_storage import materialize_media,put_media_file,delete_media_key

MAX_BYTES=64*1024*1024
MAX_PHOTO_BYTES=16*1024*1024
MAX_NORMAL_PIXELS=24_000_000
MAX_PANO_PIXELS=8192*4096
MAX_DURATION=120
FORMATS=('JPEG','PNG','WEBP')
PROCESSING=BoundedSemaphore(1) # one expensive decode/transcode per worker replica
MP4='mov,mp4,m4a,3gp,3g2,mj2'
WEBM='matroska,webm'


class InvalidMedia(ValueError):
    """Permanent sanitized rejection; don't burn retries on malformed input."""


class MediaBusy(RuntimeError):
    """Another bounded transcode is active. Requeue without consuming attempts."""


@contextmanager
def processing_slot():
    if not PROCESSING.acquire(blocking=False):raise MediaBusy()
    try:yield
    finally:PROCESSING.release()



def checked_id(value):
    return str(UUID(str(value)))


def raw_key(id):return checked_id(id)+'-raw.upload'


def file_digest(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block:=stream.read(1024*1024):digest.update(block)
    return digest.hexdigest()


def jpg(image,path,side,quality):
    # Re-encode pixels without copying EXIF, XMP, ICC or GPS. Orientation has
    # already been applied to the image; no upscaling.
    scaled=image.copy()
    try:
        scaled.thumbnail((side,side),Image.Resampling.LANCZOS)
        if scaled.mode!='RGB':
            rgb=scaled.convert('RGB');scaled.close();scaled=rgb
        scaled.save(path,format='JPEG',quality=quality,optimize=True)
        return scaled.size
    finally:
        scaled.close()


def photo(source,output,projection):
    Image.MAX_IMAGE_PIXELS=40_000_000
    max_pixels=MAX_PANO_PIXELS if projection=='equirectangular' else MAX_NORMAL_PIXELS
    max_side=8192
    if projection=='flat' and source.stat().st_size>MAX_PHOTO_BYTES:raise InvalidMedia('photo_size')
    try:
        with Image.open(source) as image:
            if image.format not in FORMATS or getattr(image,'is_animated',False):
                raise InvalidMedia('photo_format')
            if not (1<=image.width<=max_side and 1<=image.height<=max_side and image.width*image.height<=max_pixels):
                raise InvalidMedia('photo_dimensions')
            # No untrusted XMP copied; author-declared projection and exact
            # geometry are the authoritative metadata stored in the database.
            image.load()
            oriented=ImageOps.exif_transpose(image)
            try:
                if projection=='equirectangular' and not (oriented.width==oriented.height*2 and oriented.width>=512):
                    raise InvalidMedia('panorama_requires_2_to_1')
                width,height=jpg(oriented,output/'full.jpg',8192 if projection=='equirectangular' else 4096,89)
                jpg(oriented,output/'preview.jpg',1280,84)
                jpg(oriented,output/'thumb.jpg',400,80)
            finally:
                oriented.close()
    except InvalidMedia:raise
    except (UnidentifiedImageError,OSError,Image.DecompressionBombError,SyntaxError,ValueError) as exc:
        # ENOSPC/IO while writing is transient, not an invalid photo.
        if isinstance(exc,OSError) and exc.errno not in (None,):raise
        raise InvalidMedia('photo_decode') from None
    if projection=='equirectangular' and width!=2*height:raise InvalidMedia('panorama_geometry')
    return {'kind':'image','mime_type':'image/jpeg','width':width,'height':height,'duration_ms':None,'projection':projection}


def tool(args,timeout,output=None):
    try:
        # stdout is only used for ffprobe with a private file, never logs.
        subprocess.run(args,stdin=subprocess.DEVNULL,stdout=output or subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                       env={'PATH':'/usr/bin:/bin'},timeout=timeout,check=True)
    except (subprocess.CalledProcessError,subprocess.TimeoutExpired):
        raise InvalidMedia('video_processing_limit') from None


def probe(input,fmt,output):
    with (output/'probe.json').open('wb') as stdout:
        tool(['ffprobe','-v','error','-max_alloc','67108864','-protocol_whitelist','file','-format_whitelist',fmt,
              '-probesize','8388608','-analyzeduration','5000000','-show_entries',
              'format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate','-of','json','-i',str(input)],10,stdout)
    report=output/'probe.json'
    if report.stat().st_size>64*1024:raise InvalidMedia('video_streams')
    try:
        data=json.loads(report.read_bytes())
        duration=float(data['format']['duration'])
        streams=data['streams']
        video=[s for s in streams if s['codec_type']=='video']
        if len(video)!=1 or len(streams)>2 or any(s['codec_type'] not in ('video','audio') for s in streams):raise ValueError()
        stream=video[0];w,h=int(stream['width']),int(stream['height'])
        a,b=stream['avg_frame_rate'].split('/');fps=float(a)/float(b)
        if not (math.isfinite(duration) and 0<duration<=MAX_DURATION and 2<=w<=1920 and 2<=h<=1920
                and w*h<=1920*1080 and math.isfinite(fps) and 0<fps<=60):raise ValueError()
        return w,h,math.ceil(duration*1000)
    except (KeyError,TypeError,ValueError,ZeroDivisionError,OverflowError):
        raise InvalidMedia('video_dimensions_or_duration') from None


def ffmpeg_input(source,fmt):
    return ['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-xerror','-n','-max_alloc','67108864','-max_pixels','2073600',
            '-protocol_whitelist','file','-format_whitelist',fmt,'-threads','1','-i',str(source)]


def video(source,output,fmt):
    _,_,input_duration=probe(source,fmt,output)
    full=output/'full.mp4'
    tool(ffmpeg_input(source,fmt)+['-map','0:v:0','-map','0:a:0?','-map_metadata','-1','-map_chapters','-1',
        '-vf','scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1','-filter_threads','1','-threads','2',
        '-c:v','libx264','-preset','veryfast','-crf','23','-pix_fmt','yuv420p','-r','30',
        '-c:a','aac','-ac','2','-b:a','96k','-t','120','-fs',str(MAX_BYTES),'-movflags','+faststart','-f','mp4',str(full)],180)
    w,h,duration=probe(full,MP4,output)
    if abs(duration-input_duration)>1000 or not 0<full.stat().st_size<=MAX_BYTES:raise InvalidMedia('video_output_limit')
    poster=output/'poster.jpg'
    tool(ffmpeg_input(full,MP4)+['-map','0:v:0','-frames:v','1','-an','-map_metadata','-1','-q:v','3',
                                '-threads','1','-f','image2','-update','1',str(poster)],15)
    try:
        with Image.open(poster) as image:
            jpg(image,output/'preview.jpg',1280,84);jpg(image,output/'thumb.jpg',400,80)
    except (UnidentifiedImageError,ValueError):raise InvalidMedia('video_poster') from None
    return {'kind':'video','mime_type':'video/mp4','width':w,'height':h,'duration_ms':duration,'projection':'flat'}


def normalize(source,output,projection='flat'):
    source=Path(source);output=Path(output)
    if projection not in ('flat','equirectangular') or not 0<source.stat().st_size<=MAX_BYTES:raise InvalidMedia('media_limit')
    with source.open('rb') as stream:header=stream.read(12)
    fmt=MP4 if header[4:8]==b'ftyp' else WEBM if header[:4]==b'\x1aE\xdf\xa3' else None
    if fmt:
        if projection!='flat':raise InvalidMedia('panorama_image_only')
        info=video(source,output,fmt)
    else:info=photo(source,output,projection)
    names=['preview.jpg','thumb.jpg','full.mp4' if info['kind']=='video' else 'full.jpg']
    if any(not 0<(output/name).stat().st_size<=MAX_BYTES for name in names):raise InvalidMedia('output_size')
    return info


def process_upload(db,job_id):
    """Caller owns the durable event receipt lock. The job row is locked until
    all derivative writes and media insertion commit atomically in PostgreSQL.
    """
    id=checked_id(job_id)
    row=db.execute('SELECT j.*,u.is_active FROM instamaps_v3.media_upload_jobs j LEFT JOIN instamaps_v3.users u ON u.id=j.owner_id WHERE j.id=%s FOR UPDATE OF j',(id,)).fetchone()
    if row is None:return {'skipped':True}
    if row['status']=='ready':return {'ready':True}
    if row['status']=='failed':return {'failed':True}
    if row['status']!='processing' or not row['is_active']:raise InvalidMedia('upload_owner_unavailable')
    store=row['store_id']
    with processing_slot():
        with materialize_media(store,raw_key(id),raw=True) as original:
            if original.stat().st_size!=row['raw_bytes'] or file_digest(original)!=row['raw_sha256']:
                raise InvalidMedia('staging_integrity')
            with tempfile.TemporaryDirectory(prefix='instamaps-derivatives-') as tmp:
                folder=Path(tmp);info=normalize(original,folder,row['projection'])
                extension='mp4' if info['kind']=='video' else 'jpg'
                for key,source in [(f'{id}.{extension}',folder/f'full.{extension}'),(f'{id}-preview.jpg',folder/'preview.jpg'),(f'{id}-thumb.jpg',folder/'thumb.jpg')]:
                    put_media_file(store,key,source)
    relative=f'{id}.{extension}'
    db.execute("""INSERT INTO instamaps_v3.media(id,owner_id,relative_path,width,height,storage_id,kind,mime_type,duration_ms,projection)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(id,row['owner_id'],relative,info['width'],info['height'],store,info['kind'],info['mime_type'],info['duration_ms'],info['projection']))
    db.execute("UPDATE instamaps_v3.media_upload_jobs SET status='ready',updated_at=now() WHERE id=%s",(id,))
    # Preserve the existing durable media-uploaded analysis pipeline once the
    # sanitized row and all outputs are ready; never include original data in events.
    from psycopg.types.json import Jsonb
    event_id=str(uuid4())
    event={'event_id':event_id,'type':'media.uploaded','media_id':id,'relative_path':relative,'storage_id':store,'kind':info['kind']}
    db.execute("INSERT INTO public.instamaps_outbox(id,topic,payload) VALUES(%s,%s,%s)",(event_id,event['type'],Jsonb(event)))
    return {'ready':True}


def cleanup_job(db,id):
    row=db.execute("SELECT id,store_id,status,cleanup_pending FROM instamaps_v3.media_upload_jobs WHERE id=%s FOR UPDATE SKIP LOCKED",(id,)).fetchone()
    if row is None or not row['cleanup_pending'] or row['status'] not in ('ready','failed'):return False
    id=checked_id(row['id'])
    delete_media_key(row['store_id'],raw_key(id),raw=True)
    # A committed media row is the authority: never delete its live variants.
    exists=db.execute('SELECT 1 FROM instamaps_v3.media WHERE id=%s',(id,)).fetchone()
    if exists is None:
        for suffix in ('.jpg','.mp4','-preview.jpg','-thumb.jpg'):
            delete_media_key(row['store_id'],id+suffix)
    db.execute("UPDATE instamaps_v3.media_upload_jobs SET cleanup_pending=false,updated_at=now() WHERE id=%s",(id,))
    return True
