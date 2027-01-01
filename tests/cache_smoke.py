#!/usr/bin/env python3
"""Real CI gateway/Redis/PostGIS cache smoke; creates only isolated synthetic records.

Run against disposable Compose test volumes with the backend cache enabled.
Temporarily stops and restarts the dedicated cache container only (never broker Redis).
"""
import json
import re
import subprocess
import time
import urllib.parse
from integration_smoke import RUN, register, request, upload, png, sql
from media_video_smoke import generate_video


def compose(*args):
    return subprocess.run(['docker', 'compose', *args], check=True, capture_output=True, text=True, timeout=30).stdout.strip()


def redis(*args):
    return compose('exec', '-T', 'cache', 'redis-cli', '--raw', *args)


def counts():
    output = compose('exec', '-T', 'backend', 'curl', '-fsS', 'http://127.0.0.1:8000/metrics')
    result = {label: int(value) for label, value in re.findall(r'^instamaps_cache_requests_total\{result="(\w+)"\} (\d+)$', output, re.M)}
    assert set(result) == {'hit', 'miss', 'error', 'bypass'}, result
    assert re.search(r'^instamaps_cache_configured 1$', output, re.M), 'cache must be configured for this test'
    return result


def generation():
    return sql('SELECT revision FROM instamaps_v3.public_cache_revision WHERE singleton=true')


def row(path, pid, **kw):
    result = request(path, **kw)
    matches = [p for p in result['posts'] if int(p['id']) == pid]
    assert len(matches) == 1, (pid, result['total_count'])
    return matches[0]


def verify():
    owner, me, _ = register('cacheowner')
    viewer, viewer_me, _ = register('cacheviewer')
    image = upload(owner, png(16, 16))
    video = upload(owner, generate_video(), 'video/mp4')
    assert image['kind']=='image' and video['kind']=='video'
    marker = f'Cache synthetic {RUN}'
    payload = {'title':marker, 'description':'Synthetic public cache smoke', 'status':'published', 'location':{'type':'Point','coordinates':[7.43,43.74]}, 'image_ids':[image['id'],video['id']]}
    post = request('/api/v1/posts', 'POST', payload, token=owner, expected=(200,201))
    pid = int(post['id'])
    path = '/api/v1/posts?' + urllib.parse.urlencode({'title':marker,'limit':20})
    alias = '/api/v1/posts?' + urllib.parse.urlencode({'q':marker,'offset':0,'limit':20,'status':'published'})
    before = counts()
    first = row(path, pid)
    assert first['status'] == 'published' and first['liked_by_me'] is False
    assert 'email' not in first['author']
    assert first['reactions']==[] and first['my_reaction'] is None
    assert [item['kind'] for item in first['images']]==['image','video']
    assert [item['projection'] for item in first['images']]==['flat','flat']
    assert first['images'][0]['video_url'] is None and first['images'][1]['video_url']==video['full_url']
    assert first['images'][1]['duration_ms']==video['duration_ms']
    assert row(alias, pid) == first, 'normalized aliases/defaults must share the same result'
    after = counts()
    assert after['miss'] > before['miss'] and after['hit'] > before['hit'], (before,after)
    revision = generation()
    keys = redis('--scan','--pattern',f'instamaps:public-feed:v4:{revision}:*').splitlines()
    assert len(keys) >= 1 and all(re.fullmatch(r'instamaps:public-feed:v4:[0-9a-f-]{36}:[0-9a-f]{64}',k) for k in keys)
    for key in keys:
        assert marker not in key and 0 < int(redis('TTL',key)) <= 60
    # Verify a rolled-back SQL mutation does not change the transactionally committed revision.
    sql(f"BEGIN; UPDATE instamaps_v3.posts SET status='draft' WHERE id={pid}; ROLLBACK;")
    assert generation() == revision
    assert row(path,pid)['status'] == 'published'

    request(f'/api/v1/posts/{pid}/like','POST',token=viewer,expected=(200,201,204))
    assert generation() != revision
    public = row(path,pid)
    assert public['likes_count'] == 1 and public['liked_by_me'] is False
    bypass = counts()['bypass']
    personal = row(path,pid,token=viewer)
    assert personal['liked_by_me'] is True and counts()['bypass'] > bypass
    assert row(path,pid)['liked_by_me'] is False

    # Idempotent retransmissions must not rotate the global public revision and
    # force every anonymous query to miss. Verify actual gateway + Redis metrics,
    # not merely the unchanged like counter, including zero-row SQL UPDATE.
    liked_generation = generation()
    like_metrics = counts()
    for _ in range(3):
        repeated = request(f'/api/v1/posts/{pid}/like','POST',token=viewer,expected=(200,201,204))
        assert repeated['liked_by_me'] and repeated['likes_count']==1
        assert generation()==liked_generation
        assert row(path,pid)['likes_count']==1
    sql(f"UPDATE instamaps_v3.likes SET created_at=now() WHERE post_id={pid} AND user_id=0")
    assert generation()==liked_generation
    after_like_noops=counts()
    assert after_like_noops['hit']>=like_metrics['hit']+3 and after_like_noops['miss']==like_metrics['miss'], (like_metrics,after_like_noops)
    # A real mutation still invalidates transactionally; a rolled-back delete
    # leaves the committed UUID and cache result unchanged.
    sql(f"BEGIN; DELETE FROM instamaps_v3.likes WHERE post_id={pid} AND user_id={int(viewer_me['id'])}; ROLLBACK;")
    assert generation()==liked_generation and row(path,pid)['likes_count']==1
    request(f'/api/v1/posts/{pid}/like','DELETE',token=viewer,expected=(200,204))
    unliked_generation=generation()
    assert unliked_generation!=liked_generation and row(path,pid)['likes_count']==0
    assert row(path,pid)['likes_count']==0  # warm the new generation
    unlike_metrics=counts()
    for _ in range(3):
        repeated = request(f'/api/v1/posts/{pid}/like','DELETE',token=viewer,expected=(200,204))
        assert not repeated['liked_by_me'] and repeated['likes_count']==0
        assert generation()==unliked_generation
        assert row(path,pid)['likes_count']==0
    after_unlike_noops=counts()
    assert after_unlike_noops['hit']>=unlike_metrics['hit']+3 and after_unlike_noops['miss']==unlike_metrics['miss'], (unlike_metrics,after_unlike_noops)
    request(f'/api/v1/posts/{pid}/like','POST',token=viewer,expected=(200,201,204))
    assert generation()!=unliked_generation and row(path,pid)['likes_count']==1
    print('PASS: six duplicate like/unlike writes kept revision and six public cache hits; actual writes invalidated, rollback preserved',flush=True)

    # New reaction read-model fields are required by the v3 Redis contract:
    # actual aggregate changes rotate the generation, public hits retain only
    # aggregate counts, authenticated viewer state must never enter Redis.
    reaction_endpoint=f'/api/v1/posts/{pid}/reaction'
    before_reaction=generation()
    request(reaction_endpoint,'PUT',{'emoji':'👍'},token=viewer)
    reacted_generation=generation()
    assert reacted_generation!=before_reaction
    reaction_metrics=counts()
    aggregate=row(path,pid)
    assert aggregate['reactions']==[{'emoji':'👍','count':1}] and aggregate['my_reaction'] is None
    assert row(alias,pid)==aggregate
    reaction_after=counts()
    assert reaction_after['miss']>reaction_metrics['miss'] and reaction_after['hit']>reaction_metrics['hit'], (reaction_metrics,reaction_after)
    personal_before=counts()['bypass']
    personal_reaction=row(path,pid,token=viewer)
    assert personal_reaction['my_reaction']=='👍' and personal_reaction['reactions']==aggregate['reactions']
    assert counts()['bypass']>personal_before
    assert row(path,pid)['my_reaction'] is None
    request(reaction_endpoint,'PUT',{'emoji':'🔥'},token=viewer)
    switched_generation=generation()
    assert switched_generation!=reacted_generation
    changed=row(path,pid)
    assert changed['reactions']==[{'emoji':'🔥','count':1}] and changed['my_reaction'] is None
    request(reaction_endpoint,'DELETE',token=viewer)
    assert generation()!=switched_generation
    assert row(path,pid)['reactions']==[] and row(path,pid)['my_reaction'] is None
    # Leave a real aggregate in the cache before the existing draft/outage/stale
    # replay checks below, so they also cover the expanded reaction read model.
    request(reaction_endpoint,'PUT',{'emoji':'❤️'},token=viewer)
    assert row(path,pid)['reactions']==[{'emoji':'❤️','count':1}]
    assert row(path,pid)['my_reaction'] is None
    print('PASS: public reaction aggregate Redis hit, private viewer bypass, switch/remove invalidation',flush=True)

    request(f'/api/v1/posts/{pid}/comments','POST',{'text':'Cache comment'},token=viewer,expected=(200,201))
    assert any(c['text']=='Cache comment' for c in row(path,pid)['comments'])
    newname = me['username']+'_new'
    request('/api/v1/users/me','PATCH',{'username':newname},token=owner)
    assert row(path,pid)['author']['username']==newname

    # Warm a public response then simulate an outage with a committed visibility change.
    # Save the old response so a Redis restart that restores stale cache data can be tested explicitly.
    stale_revision = generation()
    row(path,pid)
    stale_keys = redis('--scan','--pattern',f'instamaps:public-feed:v4:{stale_revision}:*').splitlines()
    stale = [(k, redis('GET',k)) for k in stale_keys]
    assert stale and any(pid in [int(p['id']) for p in json.loads(v)['posts']] for _,v in stale)
    compose('stop','-t','5','cache')
    try:
        request(f'/api/v1/posts/{pid}','PATCH',{'status':'draft'},token=owner)
        assert generation()!=stale_revision
        assert not request(path)['posts'], 'DB fallback must respect newly committed draft status'
        for item in (image,video):
            request(item['full_url'],expected=(404,))
        assert row(f'/api/v1/posts?status=draft&author_id={int(me["id"])}',pid,token=owner)['status']=='draft'
        assert not request(path)['posts']
        request('/health/ready')
    finally:
        compose('start','cache')
    deadline=time.monotonic()+15
    while True:
        try:
            if redis('PING')=='PONG': break
        except subprocess.CalledProcessError: pass
        if time.monotonic()>=deadline: raise AssertionError('dedicated cache did not restart')
        time.sleep(.25)
    # Inject back only the test-created stale Redis entries under their old revisions.
    # They must not be reachable by future anonymous requests, even if physically present.
    for key,value in stale:
        if value: assert redis('SETEX',key,'60',value)=='OK'
    hits = counts()['hit']
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        assert not request(path)['posts'], 'old revision must never reveal a now-private post'
        if counts()['hit']>hits: break
        time.sleep(.25)
    else: raise AssertionError('cache did not recover and serve new revision after restart')
    # Republish after warming an empty result; then delete and confirm invalidation both ways.
    request(f'/api/v1/posts/{pid}','PATCH',{'status':'published'},token=owner)
    assert row(path,pid)['status']=='published'
    request(f'/api/v1/posts/{pid}','DELETE',token=owner,expected=(200,204))
    assert not request(path)['posts']
    print('PASS: Redis miss/hit, canonical filters, private bypass, revision rollback, mutation invalidation, outage fallback, stale replay safety, reconnect and delete')


if __name__ == '__main__':
    verify()
