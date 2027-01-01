#!/usr/bin/env python3
"""Opt-in disposable Docker integration: real private local and S3 media stores.

This test restarts only the CI API/worker and creates test accounts/media. Never
run it against a production installation. No credentials or media data printed.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
from integration_smoke import request, register, upload, png, sql
from async_media_smoke import submit,wait_job as wait_async,wait_cleanup

ROOT=Path(__file__).resolve().parents[1]
CONFIG={name:{'endpoint':'http://s3-test:8333','bucket':bucket,'region':'us-east-1',
              'access_key_env':'MEDIA_DEV_ACCESS_KEY','secret_key_env':'MEDIA_DEV_SECRET_KEY','allow_http':True}
        for name,bucket in [('dev','instamaps-media'),('alternate','instamaps-media-alt')]}


def compose(*args,env=None,timeout=240):
    p=subprocess.run(['docker','compose',*args],cwd=ROOT,env=env or {**os.environ,'MEDIA_STORE_ENV_FILE':'.env.media'},capture_output=True,text=True,timeout=timeout)
    if p.returncode:
        # Never output arbitrary Compose stderr: it can contain interpolated
        # environment variables and credentials. Report bounded reason labels.
        error=(p.stderr+'\n'+p.stdout).lower()
        reason=next((label for label,markers in (
            ('image_unavailable', ('manifest unknown','manifest not found','pull access denied','repository does not exist')),
            ('registry_auth', ('unauthorized','authentication required','denied:')),
            ('registry_rate_limited', ('toomanyrequests','rate limit')),
            ('daemon_unavailable', ('cannot connect to the docker daemon','error during connect')),
            ('disk_space', ('no space left on device',)),
            ('network_timeout', ('i/o timeout','context deadline exceeded','tls handshake timeout')),
            ('configuration', ('invalid compose','invalid interpolation','is not allowed','error while interpolating')),
            ('container_health', ('unhealthy','dependency failed to start')),
        ) if any(marker in error for marker in markers)), 'unknown')
        service=next((a for a in args if a in ('s3-test','s3-test-init','backend','worker')), 'stack')
        raise RuntimeError(f'Docker compose step failed: {service}, {reason} (exit {p.returncode})')
    return p.stdout.strip()


def switch(default):
    env={**os.environ,'MEDIA_STORES_JSON':json.dumps(CONFIG,separators=(',',':')),'MEDIA_DEFAULT_STORE':default,'MEDIA_STORE_ENV_FILE':'.env.media'}
    compose('up','-d','--no-deps','--force-recreate','backend','worker',env=env,timeout=240)
    deadline=time.monotonic()+80
    while time.monotonic()<deadline:
        try:request('/health/ready');return
        except Exception:time.sleep(2)
    raise AssertionError('API did not recover after store switch')


def wait_job(media_id):
    where=f"event_type='media.uploaded' AND payload->>'media_id'='{uuid.UUID(media_id)}'"
    deadline=time.monotonic()+120
    while time.monotonic()<deadline:
        status=sql(f'SELECT status FROM public.instamaps_event_jobs WHERE {where}')
        if status=='succeeded':return
        if status=='failed':raise AssertionError('S3-backed media worker failed')
        time.sleep(2)
    raise AssertionError('S3-backed media worker did not finish')


def verify_remote(owner,peer,media,store):
    mid=str(uuid.UUID(str(media['id'])))
    assert sql(f"SELECT storage_id FROM instamaps_v3.media WHERE id='{mid}'") == store
    body=request(media['full_url'],token=owner)
    assert body[:2]==b'\xff\xd8'
    request(media['full_url'],expected=(401,403,404))
    request(media['full_url'],token=peer,expected=(401,403,404))
    expected=hashlib.sha256(body).hexdigest()
    # Run inside the actual worker container, authenticate with its own configured
    # S3 client, compare hash and test direct unauthenticated request rejection.
    code='''import hashlib,sys,urllib.request,urllib.error
from media_storage import _client
store,mid,expected=sys.argv[1:4];client,bucket=_client(store)
for suffix in ('.jpg','-preview.jpg','-thumb.jpg'):
 key=mid+suffix; meta=client.head_object(Bucket=bucket,Key=key);assert meta['ContentLength']>0
 if suffix=='.jpg':
  body=client.get_object(Bucket=bucket,Key=key)['Body'];assert hashlib.sha256(body.read()).hexdigest()==expected;body.close()
try:urllib.request.urlopen('http://s3-test:8333/'+bucket+'/'+mid+'.jpg',timeout=5)
except urllib.error.HTTPError as error:assert error.code in (401,403,404)
else:raise AssertionError('Private raw bucket allowed anonymous access')
print('PASS')'''
    assert compose('exec','-T','worker','python','-c',code,store,mid,expected,timeout=30)=='PASS'
    wait_job(mid)
    return expected


def main():
    if os.environ.get('INSTAMAPS_STORAGE_SMOKE')!='1':
        raise SystemExit('Set INSTAMAPS_STORAGE_SMOKE=1 only on disposable CI stack')
    if (ROOT/'.env.media').exists():
        raise SystemExit('Existing .env.media detected; use an isolated test checkout')
    if os.getenv('MEDIA_DEFAULT_STORE','local')!='local' or os.getenv('MEDIA_STORES_JSON','{}') not in ('','{}'):
        raise SystemExit('Test requires initial local-only configuration')
    owner,_,_=register('storage_owner');peer,_,_=register('storage_peer')
    original=upload(owner,png(160,112));original_id=str(uuid.UUID(str(original['id'])))
    assert sql(f"SELECT storage_id FROM instamaps_v3.media WHERE id='{original_id}'")=='local'
    old_hash=hashlib.sha256(request(original['full_url'],token=owner)).hexdigest()
    subprocess.run([sys.executable,str(ROOT/'infra/setup-media-store.py')],check=True,capture_output=True,timeout=10)
    compose('--profile','object-storage','up','-d','s3-test')
    compose('--profile','object-storage','run','--rm','s3-test-init')
    # Create a second separate private bucket on this same test server; deployment
    # can instead use independent configured HTTPS endpoints on different servers.
    create='''import os,boto3
from botocore.config import Config
c=boto3.client('s3',endpoint_url='http://s3-test:8333',region_name='us-east-1',aws_access_key_id=os.environ['MEDIA_DEV_ACCESS_KEY'],aws_secret_access_key=os.environ['MEDIA_DEV_SECRET_KEY'],config=Config(signature_version='s3v4',s3={'addressing_style':'path'}));c.create_bucket(Bucket='instamaps-media-alt')'''
    compose('--profile','object-storage','run','--rm','s3-test-init','python','-c',create)
    try:
        switch('dev');remote=upload(owner,png(180,120,1));dev_hash=verify_remote(owner,peer,remote,'dev')
        async_job=submit(owner,png(1024,512),projection='equirectangular')
        async_pano=wait_async(owner,async_job['id'])['media']
        assert async_pano['projection']=='equirectangular'
        async_hash=verify_remote(owner,peer,async_pano,'dev')
        wait_cleanup(async_job['id'])
        code_raw="from media_storage import _client;import sys;c,b=_client('dev');r=c.list_objects_v2(Bucket=b,Prefix=sys.argv[1]+'-raw.upload');assert r.get('KeyCount')==0;print('PASS')"
        assert compose('exec','-T','worker','python','-c',code_raw,async_job['id'],timeout=30)=='PASS'

        assert hashlib.sha256(request(original['full_url'],token=owner)).hexdigest()==old_hash
        switch('alternate');second=upload(owner,png(200,130,2));alt_hash=verify_remote(owner,peer,second,'alternate')
        assert hashlib.sha256(request(remote['full_url'],token=owner)).hexdigest()==dev_hash
        switch('local');new_local=upload(owner,png(160,120,1));uid=str(uuid.UUID(str(new_local['id'])))
        assert sql(f"SELECT storage_id FROM instamaps_v3.media WHERE id='{uid}'")=='local'
        for asset,expected in [(original,old_hash),(remote,dev_hash),(second,alt_hash),(async_pano,async_hash)]:
            assert hashlib.sha256(request(asset['full_url'],token=owner)).hexdigest()==expected
        print('PASS: real private S3 storage, separate named buckets, auth, worker analysis, local/S3 reads preserved on default switch')
    finally:
        # Preserve both registry IDs while restoring new uploads to local. Never
        # delete persistent data here; the disposable CI teardown owns its volumes.
        switch('local')

if __name__=='__main__':main()
