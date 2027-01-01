#!/usr/bin/env python3
"""Real durable media queue integration; only disposable Compose synthetic data."""
import subprocess,time,uuid,urllib.parse
from integration_smoke import request,register,png,sql,RUN
from media_video_smoke import generate_video,fetch
from cache_smoke import counts

def submit(token,data,mime='image/png',projection='flat',client_id=None,expected=(202,)):
    key=str(client_id or uuid.uuid4());boundary='async-media-'+uuid.uuid4().hex
    fields=(f'--{boundary}\r\nContent-Disposition: form-data; name="client_id"\r\n\r\n{key}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="projection"\r\n\r\n{projection}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="synthetic"\r\nContent-Type: {mime}\r\n\r\n').encode()
    return request('/api/v1/media/jobs','POST',raw=fields+data+f'\r\n--{boundary}--\r\n'.encode(),content_type=f'multipart/form-data; boundary={boundary}',token=token,expected=expected)

def wait_job(token,id,want='ready',timeout=200):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        state=request(f'/api/v1/media/jobs/{id}',token=token)
        assert state['id']==id and state['status'] in ('queued','processing','ready','failed'),state
        if state['status'] in ('ready','failed'):
            assert state['status']==want,state
            return state
        assert state['media'] is None and state['error'] is None
        time.sleep(1)
    raise AssertionError('Durable media job timeout')

def wait_cleanup(id,timeout=60):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if sql(f"SELECT cleanup_pending FROM instamaps_v3.media_upload_jobs WHERE id='{uuid.UUID(id)}'")=='f':return
        time.sleep(1)
    raise AssertionError('Raw staging cleanup did not complete')

def main():
    owner,_,_=register('async_owner');peer,_,_=register('async_peer')
    data=png(64,48);client=uuid.uuid4()
    # With no worker running, submission must return a durable receipt and not
    # produce a publishable row. No simulated callbacks or fallback compression.
    subprocess.run(['docker','compose','stop','-t','10','worker'],check=True,timeout=30)
    try:
        submitted=submit(owner,data,client_id=client)
        assert submitted['status']=='queued' and submitted['media'] is None
        id=submitted['id']
        again=submit(owner,data,client_id=client);assert again['id']==id
        submit(owner,png(65,49),client_id=client,expected=(409,))
        assert request(f'/api/v1/media/jobs/{id}',token=owner)['status']=='queued'
        request(f'/api/v1/media/jobs/{id}',token=peer,expected=(404,))
        request(f'/api/v1/media/jobs/{id}',expected=(401,))
        request(f'/media/{id}-raw.upload',token=owner,expected=(404,))
        request(f'/media/{id}-raw.upload',expected=(404,))
        assert sql(f"SELECT count(*) FROM instamaps_v3.media WHERE id='{uuid.UUID(id)}'")=='0'
        payload={'title':'Pending '+RUN,'status':'published','location':{'type':'Point','coordinates':[7.43,43.74]},'image_ids':[id]}
        request('/api/v1/posts','POST',payload,token=owner,expected=(400,403,404))
    finally:
        subprocess.run(['docker','compose','start','worker'],check=True,timeout=30)
    ready=wait_job(owner,id)['media'];assert ready['kind']=='image' and ready['projection']=='flat' and ready['id']==id
    assert request(ready['full_url'],token=owner)[:2]==b'\xff\xd8'
    request(ready['full_url'],token=peer,expected=(404,))
    wait_cleanup(id)
    subprocess.run(['docker','compose','exec','-T','worker','test','!','-e',f'/data/media/{uuid.UUID(id)}-raw.upload'],check=True,timeout=10)
    assert submit(owner,data,client_id=client)['id']==id
    # Explicit invalid projection geometry is terminal and never publishable.
    invalid=submit(owner,png(64,48),projection='equirectangular')
    failed=wait_job(owner,invalid['id'],'failed');assert failed['media'] is None and failed['error']=='invalid_media'
    wait_cleanup(invalid['id'])
    assert sql(f"SELECT count(*) FROM instamaps_v3.media WHERE id='{uuid.UUID(invalid['id'])}'")=='0'
    pano_job=submit(owner,png(1024,512),projection='equirectangular')
    panorama=wait_job(owner,pano_job['id'])['media']
    assert panorama['kind']=='image' and panorama['projection']=='equirectangular' and panorama['width']==2*panorama['height']
    wait_cleanup(pano_job['id'])
    video_job=submit(owner,generate_video(),'video/mp4')
    video=wait_job(owner,video_job['id'])['media']
    assert video['kind']=='video' and video['projection']=='flat' and 900<=video['duration_ms']<=1200
    assert fetch(video['video_url'],owner,'bytes=0-31',206)[1][4:8]==b'ftyp'
    wait_cleanup(video_job['id'])
    # Published post retains verified projection, order and cache compatibility.
    marker='Async panorama '+RUN
    body={'title':marker,'status':'published','location':{'type':'Point','coordinates':[7.43,43.74]},'image_ids':[panorama['id'],video['id']]}
    post=request('/api/v1/posts','POST',body,token=owner,expected=(200,201))
    pid=post['id']
    path='/api/v1/posts?'+urllib.parse.urlencode({'q':marker,'limit':20})
    # Wait for existing media.uploaded analytics jobs (they don't mutate media)
    # to avoid returning an in-progress job as readiness.
    before=counts();first=request(path);second=request(path);after=counts()
    assert first==second and len(first['posts'])==1 and first['posts'][0]['id']==pid
    assert [m['projection'] for m in first['posts'][0]['images']]==['equirectangular','flat']
    assert after['hit']>before['hit'],(before,after)
    assert request(panorama['full_url'])[:2]==b'\xff\xd8'
    request(f'/api/v1/posts/{pid}','PATCH',{'status':'draft'},token=owner)
    request(panorama['full_url'],expected=(404,));request(video['video_url'],token=peer,expected=(404,))
    request(f'/api/v1/posts/{pid}','DELETE',token=owner,expected=(200,204))
    print('PASS: real asynchronous photo/video, worker outage, idempotency, privacy, raw cleanup, panorama, public cache')

if __name__=='__main__':main()
