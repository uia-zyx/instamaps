"""Actual mixed media integration against isolated Docker deployment."""
import subprocess
import urllib.error
import urllib.request
from integration_smoke import BASE, RUN, request, upload, png

def fetch(path, token=None, range_value=None, expected=200):
    headers={}
    if token: headers['Authorization']='Bearer '+token
    if range_value: headers['Range']=range_value
    req=urllib.request.Request(BASE+path,headers=headers)
    try: resp=urllib.request.urlopen(req,timeout=30)
    except urllib.error.HTTPError as error: resp=error
    with resp:
        assert resp.status==expected,(resp.status,expected)
        return resp.headers,resp.read()

def generate_video():
    command="""set -eu
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
ffmpeg -v error -f lavfi -i testsrc2=size=128x96:rate=15 -t 1 -c:v libx264 -pix_fmt yuv420p -metadata title=instamaps-private-video-marker "$d/input.mp4"
cat "$d/input.mp4"
"""
    return subprocess.check_output(['docker','compose','exec','-T','backend','sh','-c',command],timeout=30)

def check_media_video(owner,friend,stranger):
    raw=generate_video()
    assert b'instamaps-private-video-marker' in raw
    video=upload(owner,raw,'video/mp4')
    assert video['kind']=='video' and video['mime_type']=='video/mp4'
    assert 900<=video['duration_ms']<=1200
    assert (video['width'],video['height'])==(128,96)
    assert video['video_url']==video['full_url'] and video['full_url'].endswith('.mp4')
    photo=upload(owner,png(128,96))
    assert photo['kind']=='image' and photo['duration_ms'] is None and photo['video_url'] is None
    h,data=fetch(video['full_url'],owner)
    assert h['Content-Type']=='video/mp4' and h['Accept-Ranges']=='bytes'
    assert h['Cache-Control']=='private, no-store' and data[4:8]==b'ftyp'
    assert b'instamaps-private-video-marker' not in data
    h,chunk=fetch(video['full_url'],owner,'bytes=0-31',206)
    assert chunk==data[:32] and h['Content-Range']==f'bytes 0-31/{len(data)}'
    h,chunk=fetch(video['full_url'],owner,'bytes=-32',206)
    assert chunk==data[-32:]
    h,_=fetch(video['full_url'],owner,f'bytes={len(data)}-',416)
    assert h['Content-Range']==f'bytes */{len(data)}'
    for key in ['preview_url','thumb_url']:
        h,poster=fetch(video[key],owner)
        assert h['Content-Type']=='image/jpeg' and poster[:2]==b'\xff\xd8'
    for key in ['full_url','preview_url','thumb_url']:
        fetch(video[key],friend,expected=404);fetch(video[key],expected=404)
    upload(owner,b'\0\0\0\x18ftyp'+b'bad-video','video/mp4',expected=(400,422))
    request('/api/v1/users/me','PATCH',{'avatar_url':video['full_url']},token=owner,expected=(400,403,422))
    payload={'title':'Mixed media '+RUN,'status':'published','location':{'type':'Point','coordinates':[7.43,43.74]},'image_ids':[photo['id'],video['id']]}
    request('/api/v1/posts','POST',payload,token=stranger,expected=(400,403,404,422))
    post=request('/api/v1/posts','POST',payload,token=owner,expected=(200,201))
    pid=post['id']
    public=request(f'/api/v1/posts/{pid}')
    assert [m['id'] for m in public['images']]==[photo['id'],video['id']]
    assert [m['kind'] for m in public['images']]==['image','video']
    assert public['images'][1]['video_url']==video['video_url']
    assert fetch(video['video_url'],range_value='bytes=0-31',expected=206)[1]==data[:32]
    request(f'/api/v1/posts/{pid}','PATCH',{'status':'draft'},token=owner)
    fetch(video['video_url'],expected=404)
    fetch(video['video_url'],friend,expected=404)
    assert fetch(video['video_url'],owner,range_value='bytes=0-31',expected=206)[1]==data[:32]
    request(f'/api/v1/posts/{pid}','DELETE',token=owner,expected=(200,204))
    print('PASS: real normalized video, mixed ordered assets, private/public byte ranges, metadata stripping, ownership')
