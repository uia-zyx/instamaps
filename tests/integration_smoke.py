#!/usr/bin/env python3
"""Exercise the deployed gateway, Rust API, authorization and durable jobs."""
import base64
import json
import math
import os
import struct
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib

BASE = os.getenv('INSTAMAPS_TEST_URL', 'http://127.0.0.1:8080').rstrip('/')
RUN = uuid.uuid4().hex[:12]
PASSWORD = 'Test-only-Password-2027!'


def request(path, method='GET', value=None, token=None, raw=None, content_type=None, expected=(200,)):
    headers = {'Accept': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    if value is not None:
        raw = json.dumps(value).encode()
        content_type = 'application/json'
    if content_type:
        headers['Content-Type'] = content_type
    req = urllib.request.Request(BASE + path, data=raw, headers=headers, method=method)
    try:
        response = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        body = response.read()
        assert response.status in expected, (method, path, response.status, body[:300])
        if 'json' in response.headers.get('Content-Type', '') and body:
            return json.loads(body)
        return body


def png(width=640, height=420, variant=0):
    """Deterministic original illustrated scene, not a real location/photo."""
    def chunk(name, data):
        payload = name + data
        return struct.pack('!I', len(data)) + payload + struct.pack('!I', zlib.crc32(payload) & 0xffffffff)
    palette = [((109, 161, 179), (242, 217, 171), (46, 73, 78), (74, 115, 111), (23, 71, 79)),
               ((191, 131, 118), (247, 215, 164), (79, 74, 95), (140, 103, 87), (94, 80, 104)),
               ((106, 162, 199), (210, 224, 217), (51, 80, 112), (107, 145, 119), (52, 94, 118))][variant%3]
    sky, horizon, far, near, water = palette
    lines = []
    for y in range(height):
        row = bytearray(b'\x00')
        v = y / height
        for x in range(width):
            u = x / width
            ridge1 = .45 + .07*math.sin(18*u+variant) + .065*math.sin(8*u-1) + .025*math.cos(44*u)
            ridge2 = .57 + .08*math.sin(9*u+variant) + .025*math.sin(45*u+1)
            grain = ((x*37 + y*71 + (x*y)%19) % 13) - 6
            t = min(1, v/.6)
            color = tuple(int(a*(1-t)+b*t) for a,b in zip(sky,horizon))
            if v > ridge1: color = tuple(c + int(22*(v-ridge1)) for c in far)
            if v > ridge2: color = tuple(c+int(10*math.sin(20*u+13*v)) for c in near)
            if v > .70 + .035*math.sin(9*u):
                wave = 7*math.sin(95*v+9*u) + 4*math.cos(123*v-4*u)
                color = tuple(int(c + wave + (1-v)*34) for c in water)
            sun_x, sun_y = .74-.2*variant, .22
            if (u-sun_x)**2 + ((v-sun_y)*height/width)**2 < .033**2 and v < ridge1:
                color = (249,222,153)
            row.extend(max(0,min(255,c+grain)) for c in color)
        lines.append(bytes(row))
    pixels = b''.join(lines)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', width, height, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(pixels)) + chunk(b'IEND', b'')


def upload(token, data, mime='image/png', expected=(200, 201)):
    boundary = 'insta-test-' + RUN
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="photo.png"\r\nContent-Type: {mime}\r\n\r\n'.encode() + data + f'\r\n--{boundary}--\r\n'.encode())
    return request('/api/v1/media', 'POST', token=token, raw=body, content_type=f'multipart/form-data; boundary={boundary}', expected=expected)


def register(suffix):
    # Keep test account creation within the real gateway's 20/minute auth limit.
    time.sleep(3)
    name = f'ci_{RUN}_{suffix}'
    email = f'{name}@example.test'
    result = request('/api/v1/auth/register', 'POST', {'username': name, 'email': email, 'password': PASSWORD}, expected=(200, 201))
    token = result['access_token']
    me = request('/api/v1/auth/users/me', token=token)
    assert me['username'] == name and me['email'] == email
    assert 'password_hash' not in me and 'hashed_password' not in me
    return token, me, email


def sql(statement):
    result = subprocess.run(['docker', 'compose', 'exec', '-T', 'postgres', 'sh', '-ec', 'psql -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"', 'sh', statement], check=True, capture_output=True, text=True, timeout=20)
    return result.stdout.strip()


def wait_jobs(post_id, media_id):
    # Verify both real events are delivered and completed, not only that queues start.
    deadline = time.monotonic() + 180
    where = f"((event_type='post.created' AND payload->>'post_id'='{post_id}') OR (event_type='media.uploaded' AND payload->>'media_id'='{uuid.UUID(media_id)}'))"
    while time.monotonic() < deadline:
        try:
            result = sql(f"SELECT count(*) FILTER(WHERE status='succeeded'), count(*) FILTER(WHERE status='failed') FROM public.instamaps_event_jobs WHERE {where}")
            good, bad = map(int, result.split('|'))
            if bad:
                raise AssertionError(f'Background task failed: {result}')
            if good >= 2:
                assert sql(f"SELECT count(*) FROM public.instamaps_event_jobs WHERE {where}") == '2', 'duplicate durable jobs'
                return
        except subprocess.CalledProcessError:
            pass
        time.sleep(2)
    raise AssertionError('Kafka/Celery events did not complete in 180 seconds')


def verify_queue_recovery(owner, source_post_id):
    # Deliberately pause only the CI worker; the API keeps accepting writes.
    subprocess.run(['docker','compose','stop','-t','10','worker'],check=True,timeout=30)
    try:
        draft = request('/api/v1/posts','POST',{'title':f'Queued during worker outage {RUN}','status':'draft','image_ids':[]},token=owner,expected=(200,201))
        pid=int(draft['id'])
        condition=f"event_type='post.created' AND payload->>'post_id'='{pid}'"
        deadline=time.monotonic()+80
        while time.monotonic()<deadline:
            if sql(f"SELECT status FROM public.instamaps_event_jobs WHERE {condition}") in ('received','queued'):
                break
            time.sleep(2)
        else: raise AssertionError('Event not durably recorded while worker down')
    finally:
        subprocess.run(['docker','compose','start','worker'],check=True,timeout=30)
    deadline=time.monotonic()+120
    while time.monotonic()<deadline:
        if sql(f"SELECT status FROM public.instamaps_event_jobs WHERE {condition}")=='succeeded': break
        time.sleep(2)
    else: raise AssertionError('Pending event not processed after worker restart')
    # Replay an existing completed event through real Kafka. Delivery may duplicate;
    # database job and completed effect must not duplicate.
    duplicate=f"event_type='post.created' AND payload->>'post_id'='{int(source_post_id)}'"
    before=sql(f"SELECT attempts FROM public.instamaps_event_jobs WHERE {duplicate}")
    payload=sql(f"SELECT payload::text FROM public.instamaps_event_jobs WHERE {duplicate}")
    script="""import os,sys; from confluent_kafka import Producer
p=Producer({'bootstrap.servers':os.environ['KAFKA_BOOTSTRAP_SERVERS'],'acks':'all'}); confirmed=[]; p.produce(os.environ['KAFKA_TOPIC'],value=sys.argv[1].encode(),on_delivery=lambda err,msg:confirmed.append(err is None)); assert p.flush(10)==0 and confirmed==[True]"""
    subprocess.run(['docker','compose','exec','-T','dispatcher','python','-c',script,payload],check=True,timeout=30)
    time.sleep(5)
    assert sql(f"SELECT count(*) FROM public.instamaps_event_jobs WHERE {duplicate}")=='1'
    assert sql(f"SELECT attempts FROM public.instamaps_event_jobs WHERE {duplicate}")==before
    print('PASS: durable job survives worker restart; Kafka replay does not duplicate its completed effect')


def main():
    request('/health/live')
    request('/health/ready')
    owner, me, email = register('owner')
    visitor, other, _ = register('visitor')
    request('/api/v1/auth/login', 'POST', {'email': email, 'password': 'wrong-password'}, expected=(401,))
    login = request('/api/v1/auth/login', 'POST', {'email': email, 'password': PASSWORD})
    assert login['access_token']
    request('/api/v1/auth/users/me', expected=(401,))
    request('/api/v1/auth/users/me', token='invalid', expected=(401,))
    profile = request(f'/api/v1/users/{me["id"]}')
    assert 'email' not in profile or profile['email'] is None, 'public response leaks email'
    changed = request('/api/v1/users/me', 'PATCH', {'bio': 'Integration test profile'}, token=owner)
    assert changed['bio'] == 'Integration test profile'
    upload(owner, b'not an image', expected=(400, 413, 415, 422))
    media = upload(owner, png())
    media_id = str(media['id'])
    uuid.UUID(media_id)
    request(media['full_url'], expected=(401, 403, 404))
    assert request(media['full_url'], token=owner)[:2] == b'\xff\xd8'
    marker = f'CI landscape {RUN}'
    payload = {'title': marker, 'description': 'Synthetic integration photograph', 'location': {'type': 'Point', 'coordinates': [7.43, 43.74]}, 'place_name': 'Test place', 'category': 'Nature', 'tags': ['landscape', 'integration'], 'image_ids': [media_id], 'status': 'published'}
    # Publication requires a valid geotag; draft/archived records remain optional.
    for bad_location in [None, {'type':'Point','coordinates':[181,0]},
                         {'type':'Point','coordinates':[0,91]},
                         {'type':'LineString','coordinates':[0,0]}]:
        request('/api/v1/posts', 'POST', {**payload,'location':bad_location}, token=owner, expected=(400,422))
    request('/api/v1/posts', 'POST', {k:v for k,v in payload.items() if k != 'location'}, token=owner, expected=(400,422))
    request('/api/v1/posts', 'POST', payload, token=visitor, expected=(400, 403, 404, 422))
    post = request('/api/v1/posts', 'POST', payload, token=owner, expected=(200, 201))
    pid = int(post['id'])
    assert post['title'] == marker and len(post['images']) == 1
    assert request(media['thumb_url'])[:2] == b'\xff\xd8'
    retrieved = request(f'/api/v1/posts/{pid}')
    assert retrieved['location']['coordinates'] == [7.43, 43.74]
    request(f'/api/v1/posts/{pid}', 'PATCH', {'location':None}, token=owner, expected=(400,422))
    assert request(f'/api/v1/posts/{pid}')['location']['coordinates'] == [7.43,43.74]
    # Bypassing the HTTP API must not circumvent the database publication guard.
    sql(f"""DO $$ BEGIN
      BEGIN
        INSERT INTO instamaps_v3.posts(author_id,title,status,location)
          VALUES({int(me['id'])},'ci geotag guard','published',NULL);
        RAISE EXCEPTION 'expected insert rejection';
      EXCEPTION WHEN check_violation THEN NULL; END;
      BEGIN
        UPDATE instamaps_v3.posts SET location=NULL WHERE id={pid};
        RAISE EXCEPTION 'expected update rejection';
      EXCEPTION WHEN check_violation THEN NULL; END;
    END $$;""")
    assert request(f'/api/v1/posts/{pid}')['location']['coordinates'] == [7.43,43.74]
    pending = request('/api/v1/posts', 'POST', {**payload,'title':f'Pending geotag {RUN}','status':'draft','location':None}, token=owner, expected=(200,201))
    pending_id = pending['id']
    request(f'/api/v1/posts/{pending_id}', 'PATCH', {'status':'published'}, token=owner, expected=(400,422))
    assert request(f'/api/v1/posts/{pending_id}',token=owner)['status'] == 'draft'
    assert request(f'/api/v1/posts/{pending_id}', 'PATCH', {'status':'published','location':{'type':'Point','coordinates':[0,0]}}, token=owner)['status'] == 'published'
    archived = request(f'/api/v1/posts/{pending_id}', 'PATCH', {'status':'archived','location':None}, token=owner)
    assert archived['status'] == 'archived' and archived['location'] is None
    request(f'/api/v1/posts/{pending_id}', 'PATCH', {'status':'published'}, token=owner, expected=(400,422))
    request(f'/api/v1/posts/{pending_id}', 'DELETE', token=owner, expected=(204,))

    query = urllib.parse.urlencode({'title': marker, 'bbox': '7,43,8,44', 'limit': 20})
    assert pid in [p['id'] for p in request('/api/v1/posts?' + query)['posts']]
    shallow=request('/api/v1/posts?'+query)
    deep=request('/api/v1/posts?'+query+'&offset=10000')
    assert deep['posts']==[] and deep['total_count']==shallow['total_count'] and deep['total_pages']==shallow['total_pages']

    query = urllib.parse.urlencode({'title': marker, 'bbox': '1,1,2,2'})
    assert pid not in [p['id'] for p in request('/api/v1/posts?' + query)['posts']]
    request('/api/v1/posts?bbox=0,0,999,999', expected=(400, 422))
    request(f'/api/v1/posts/{pid}', 'PATCH', {'title': 'Unauthorized'}, token=visitor, expected=(403, 404))
    request(f'/api/v1/posts/{pid}', 'DELETE', token=visitor, expected=(403, 404))
    for _ in range(2):
        request(f'/api/v1/posts/{pid}/like', 'POST', token=visitor, expected=(200, 201, 204))
    assert request(f'/api/v1/posts/{pid}', token=visitor)['likes_count'] == 1
    request(f'/api/v1/posts/{pid}/like', 'DELETE', token=visitor, expected=(200, 204))
    assert request(f'/api/v1/posts/{pid}')['likes_count'] == 0
    request(f'/api/v1/posts/{pid}/comments', 'POST', {'text': 'A real test comment'}, token=visitor, expected=(200, 201))
    comments = request(f'/api/v1/posts/{pid}/comments')
    if isinstance(comments, dict):
        comments = comments['comments']
    assert any(c['text'] == 'A real test comment' for c in comments)
    draft = request('/api/v1/posts', 'POST', {'title': f'Draft {RUN}', 'status': 'draft', 'image_ids': []}, token=owner, expected=(200, 201))
    draft_id = int(draft['id'])
    request(f'/api/v1/posts/{draft_id}', expected=(401, 403, 404))
    assert request(f'/api/v1/posts/{draft_id}', token=owner)['id'] == draft_id
    wait_jobs(pid, media_id)
    verify_queue_recovery(owner,pid)
    # Seed additional explicitly synthetic scenes for visual inspection of the deployed UI.
    for variant, name, coord in [(1, 'Тестовый закат над озером', [7.46, 43.76]), (2, 'Тестовый горный пейзаж', [7.39, 43.77])]:
        picture = upload(owner, png(640, 420, variant))
        request('/api/v1/posts', 'POST', {**payload, 'title': name, 'location': {'type': 'Point', 'coordinates': coord}, 'image_ids': [picture['id']]}, token=owner, expected=(200, 201))
    print('PASS: real Rust API auth, media isolation, PostGIS filtering, likes/comments, drafts, Kafka/Celery durable job results')
    # Leave only CI fixture account/posts for subsequent browser smoke; CI volumes are disposed by workflow.
    with open(os.getenv('INSTAMAPS_TEST_FIXTURE', '/tmp/instamaps-ci-fixture.json'), 'w', encoding='utf-8') as file:
        json.dump({'email': email, 'password': PASSWORD, 'post_id': pid, 'title': marker, 'username': me['username']}, file)


if __name__ == '__main__':
    main()
