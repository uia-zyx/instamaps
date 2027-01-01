#!/usr/bin/env python3
"""Opt-in live cross-pod integration smoke for a DISPOSABLE InstaMaps deployment.

Use two distinct backend pods port-forwarded to different loopback ports;
not a gateway/Service that could route both requests to the same process.
This creates synthetic test accounts, a photo and a private conversation.
"""
import argparse
import time
import urllib.parse
import uuid

import integration_smoke as api
import messaging_ws_smoke as ws


def local_origin(value):
    parsed = urllib.parse.urlsplit(value.rstrip('/'))
    if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1')
            or parsed.port is None or parsed.path or parsed.query or parsed.fragment or parsed.username):
        raise argparse.ArgumentTypeError('Use an explicit HTTP loopback port-forward origin')
    return value.rstrip('/')


def select(base):
    api.BASE = base
    ws.BASE = base


def listener_ready(base):
    select(base)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if b'instamaps_ws_listener_connected 1\n' in api.request('/metrics'):
            return
        time.sleep(1)
    raise AssertionError('The selected pod never reported a connected PostgreSQL messaging listener')


def check(a, b, origin):
    for base in (a, b):
        select(base)
        assert api.request('/health/ready')['status'] == 'healthy'
        listener_ready(base)
    select(a)
    owner, me, _ = api.register('replica_owner')
    select(b)
    peer, friend, _ = api.register('replica_peer')
    assert api.request('/api/v1/auth/users/me',token=owner)['id'] == me['id']
    select(a)
    assert api.request('/api/v1/auth/users/me',token=peer)['id'] == friend['id']
    # Shared private media uploaded to A must be accessible to authenticated owner on B.
    media = api.upload(owner, api.png(160,112))
    select(b)
    photo = api.request(media['full_url'],token=owner)
    assert photo[:2] == b'\xff\xd8'
    api.request(media['full_url'],token=peer,expected=(401,403,404))
    marker = 'Replica CI photo ' + api.RUN
    query = '/api/v1/posts?' + urllib.parse.urlencode({'title':marker,'limit':20})
    # Prime B's public feed cache before A publishes.
    assert not api.request(query)['posts']
    api.request(query)
    post_id = None
    sockets = []
    try:
        select(a)
        payload = {'title':marker,'location':{'type':'Point','coordinates':[7.43,43.74]},'image_ids':[media['id']],'status':'published'}
        post_id = int(api.request('/api/v1/posts','POST',payload,token=owner,expected=(200,201))['id'])
        select(b)
        post = api.request(f'/api/v1/posts/{post_id}')
        assert post['title'] == marker
        assert post_id in [p['id'] for p in api.request(query)['posts']], 'B did not see A publication'
        assert api.request(media['thumb_url'])[:2] == b'\xff\xd8'
        api.request(f'/api/v1/posts/{post_id}/like','POST',token=peer,expected=(200,201,204))
        select(a)
        assert api.request(f'/api/v1/posts/{post_id}')['likes_count'] == 1
        # Both WebSocket sockets are pinned to distinct direct pod forwards.
        cid = int(api.request('/api/v1/conversations','POST',{'user_id':friend['id']},token=owner,expected=(200,201))['id'])
        owner_socket=ws.Socket(origin=origin);sockets.append(owner_socket);owner_socket.auth(owner)
        select(b)
        peer_socket=ws.Socket(origin=origin);sockets.append(peer_socket);peer_socket.auth(peer)
        select(a)
        body={'body':'Synthetic cross-pod message','client_id':str(uuid.uuid4())}
        path=f'/api/v1/conversations/{cid}/messages'
        first=api.request(path,'POST',body,token=owner,expected=(200,201))
        mid=int(first['id'])
        ws.expected_event(owner_socket,'message.created',cid,mid)
        ws.expected_event(peer_socket,'message.created',cid,mid)
        select(b)
        # A retry crossing pods must preserve one durable message.
        replay=api.request(path,'POST',body,token=owner,expected=(200,201))
        assert int(replay['id'])==mid
        listed=api.request(path,token=peer)['messages']
        assert len([r for r in listed if int(r['id'])==mid])==1
        assert next(r for r in listed if int(r['id'])==mid)['body']==body['body']
        print('PASS: cross-pod JWT, private media, published feed visibility, like, WebSocket signal and message retry')
    finally:
        for socket in sockets:
            socket.close()
        if post_id:
            select(a)
            api.request(f'/api/v1/posts/{post_id}','DELETE',token=owner,expected=(204,))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--a',required=True,type=local_origin)
    parser.add_argument('--b',required=True,type=local_origin)
    parser.add_argument('--origin',help='Configured browser public Origin for WS, if server requires it')
    parser.add_argument('--disposable',action='store_true',help='Confirm these are isolated test pods and test data is allowed')
    args=parser.parse_args()
    if not args.disposable or args.a==args.b:
        parser.error('Require --disposable and two distinct backend pod loopback ports')
    check(args.a,args.b,args.origin)


if __name__=='__main__':
    main()
