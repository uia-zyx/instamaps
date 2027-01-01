"""Private round video note integration with real streaming WebM and PostgreSQL."""
import subprocess,uuid
from integration_smoke import request,RUN,png,sql
from media_video_smoke import fetch

def recording():
    command="""set -eu
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
ffmpeg -v error -f lavfi -i testsrc2=size=128x96:rate=15 -f lavfi -i sine=frequency=440:sample_rate=48000 -t 1 -c:v libvpx -b:v 100k -c:a libopus -metadata title=instamaps-private-note-marker -f webm -live 1 "$d/input.webm"
cat "$d/input.webm"
"""
    return subprocess.check_output(['docker','compose','exec','-T','backend','sh','-c',command],timeout=30)

def upload_note(cid,token,data,mime='video/webm',expected=(201,)):
    boundary='instamaps-circle-'+RUN
    body=f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="note.webm"\r\nContent-Type: {mime}\r\n\r\n'.encode() + data + f'\r\n--{boundary}--\r\n'.encode()
    return request(f'/api/v1/conversations/{cid}/video-notes','POST',token=token,raw=body,content_type='multipart/form-data; boundary='+boundary,expected=expected)

def check_video_note(owner,peer,outsider,cid,outsider_id):
    cid=int(cid);path=f'/api/v1/conversations/{cid}/messages'
    raw=recording()
    assert b'instamaps-private-note-marker' in raw
    upload_note(cid,None,raw,expected=(401,))
    upload_note(cid,outsider,raw,expected=(403,404))
    upload_note(cid,owner,png(128,96),'image/png',expected=(400,415,422))
    note=upload_note(cid,owner,raw)
    assert note['kind']=='video' and note['mime_type']=='video/mp4'
    assert note['width']==note['height']==96 and 900<=note['duration_ms']<=1200
    note_id=str(uuid.UUID(note['id']))
    assert sql(f"SELECT count(*) FROM public.instamaps_outbox WHERE payload->>'media_id'='{note_id}'")=='0'
    headers,data=fetch(note['full_url'],owner)
    assert headers['Cache-Control']=='private, no-store' and data[4:8]==b'ftyp' and b'instamaps-private-note-marker' not in data
    for target in [None,peer,outsider]:fetch(note['full_url'],target,expected=404)
    request('/api/v1/posts','POST',{'title':'Should not attach private note','status':'published','location':{'type':'Point','coordinates':[7,44]},'image_ids':[note_id]},token=owner,expected=(400,403,404,422))
    other=request('/api/v1/conversations','POST',{'user_id':int(outsider_id)},token=owner,expected=(200,201))
    request(f'/api/v1/conversations/{other["id"]}/messages','POST',{'body':'','client_id':str(uuid.uuid4()),'video_note_id':note_id},token=owner,expected=(404,))
    request(path,'POST',{'body':'','client_id':str(uuid.uuid4()),'video_note_id':note_id},token=peer,expected=(404,))
    body={'body':'','client_id':str(uuid.uuid4()),'video_note_id':note_id}
    msg=request(path,'POST',body,token=owner,expected=(201,))
    assert msg['body']=='' and msg['video_note']['id']==note_id
    mid=int(msg['id'])
    assert request(path,'POST',body,token=owner)['id']==mid
    request(path,'POST',{**body,'client_id':str(uuid.uuid4())},token=owner,expected=(409,))
    hist=request(path,token=peer)['messages']
    assert next(m for m in hist if int(m['id'])==mid)['video_note']['video_url']==note['full_url']
    assert fetch(note['full_url'],peer,range_value='bytes=0-31',expected=206)[1]==data[:32]
    assert fetch(note['thumb_url'],peer)[1][:2]==b'\xff\xd8'
    for target in [None,outsider]:
        for key in ['full_url','thumb_url','preview_url']:fetch(note[key],target,expected=404)
    request(f'{path}/{mid}','DELETE',token=peer,expected=(403,404))
    removed=request(f'{path}/{mid}','DELETE',token=owner)
    assert removed['video_note'] is None and removed['deleted_at'] is not None
    for target in [owner,peer,outsider,None]:
        for key in ['full_url','thumb_url','preview_url']:fetch(note[key],target,expected=404)
    assert request(path,'POST',body,token=owner)['video_note'] is None
    print('PASS: private square WebM-to-MP4 video note, duration/metadata, participant access, replay, no publication, tombstone')
