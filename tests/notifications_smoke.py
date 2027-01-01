"""Private notification center integration over real PostgreSQL and HTTP."""
from integration_smoke import request, sql

BASE = '/api/v1/notifications'


def check_notifications(owner, peer, outsider, owner_id, peer_id, outsider_id, post_id):
    uid, aid, sid, pid = map(int,(owner_id,peer_id,outsider_id,post_id))
    follow = f'/api/v1/users/{uid}/follow'
    post = f'/api/v1/posts/{pid}'
    def inbox(token, suffix=''):
        return request(BASE+suffix,token=token)
    def mark(token, value):
        return request(BASE+'/read','POST',value,token=token)
    def empty(token):
        page=inbox(token)
        assert page=={'notifications':[],'has_more':False,'unread_count':0}, page
    request(BASE,expected=(401,))
    request(BASE+'/read','POST',{},expected=(401,))
    request(BASE+'?limit=101',token=owner,expected=(400,422))
    request(BASE+'?before=0',token=owner,expected=(400,422))
    empty(owner); empty(peer); empty(outsider)
    for _ in range(2):
        request(follow,'POST',token=peer,expected=(200,201))
    first=inbox(owner)
    assert first['unread_count']==1 and len(first['notifications'])==1
    f=first['notifications'][0]
    assert f['kind']=='follow' and f['actor']['id']==aid and f['post_id'] is None
    assert set(f['actor'])=={'id','username','avatar_url'}
    assert set(f)=={'id','kind','actor','post_id','comment_id','created_at','read_at'}
    request(follow,'DELETE',token=peer); empty(owner)
    # Trigger writes occur in the same source transaction (rolled-back insert leaves none).
    sql(f'BEGIN; INSERT INTO instamaps_v3.follows(follower_id,following_id) VALUES({sid},{uid}); ROLLBACK;')
    empty(owner)
    request(follow,'POST',token=peer,expected=(200,201))
    f=inbox(owner)['notifications'][0]
    for _ in range(2):
        request(post+'/like','POST',token=peer,expected=(200,201,204))
    c=request(post+'/comments','POST',{'text':'Notification fixture (not copied into inbox)'},token=peer,expected=(200,201))
    page=inbox(owner)
    assert page['unread_count']==3 and [n['kind'] for n in page['notifications']]==['comment','like','follow']
    comment,like,followed=page['notifications']
    assert followed['id']==f['id'] and comment['comment_id']==int(c['id']) and comment['post_id']==pid
    assert 'Notification fixture' not in str(page)
    empty(peer); empty(outsider)
    assert mark(outsider,{'through_id':comment['id']})=={'marked_count':0,'unread_count':0}
    assert inbox(owner)['unread_count']==3
    # Stable descending keyset, no overlap, total unread independent of page.
    a=inbox(owner,'?limit=1')
    b=inbox(owner,f"?before={a['notifications'][0]['id']}&limit=1")
    d=inbox(owner,f"?before={b['notifications'][0]['id']}&limit=1")
    assert a['has_more'] and b['has_more'] and not d['has_more']
    assert [a['notifications'][0]['id'],b['notifications'][0]['id'],d['notifications'][0]['id']]==[comment['id'],like['id'],f['id']]
    assert a['unread_count']==b['unread_count']==d['unread_count']==3
    assert mark(owner,{'through_id':like['id']})=={'marked_count':2,'unread_count':1}
    assert mark(owner,{'through_id':like['id']})=={'marked_count':0,'unread_count':1}
    request(post+'/like','POST',token=owner,expected=(200,201,204))
    self_comment=request(post+'/comments','POST',{'text':'Self test'},token=owner,expected=(200,201))
    assert len(inbox(owner)['notifications'])==3
    request(post+'/like','DELETE',token=owner,expected=(200,204))
    request(post+'/comments/'+str(self_comment['id']),'DELETE',token=owner,expected=(204,))
    request(post,'PATCH',{'status':'archived'},token=owner)
    hidden=inbox(owner)
    assert hidden['unread_count']==0 and [n['kind'] for n in hidden['notifications']]==['follow']
    assert mark(owner,{})=={'marked_count':0,'unread_count':0}
    # API cannot interact with an archived post as an outsider.
    request(post+'/like','POST',token=outsider,expected=(403,404))
    request(post,'PATCH',{'status':'published'},token=owner)
    assert inbox(owner)['unread_count']==1
    # Inactive actor events are not exposed even if the notification remains in storage.
    sql(f'UPDATE instamaps_v3.users SET is_active=false WHERE id={aid}')
    try: empty(owner)
    finally: sql(f'UPDATE instamaps_v3.users SET is_active=true WHERE id={aid}')
    assert inbox(owner)['unread_count']==1
    assert mark(owner,{})=={'marked_count':1,'unread_count':0}
    assert all(n['read_at'] is not None for n in inbox(owner)['notifications'])
    request(post+'/like','DELETE',token=peer,expected=(200,204))
    request(post+'/comments/'+str(c['id']),'DELETE',token=peer,expected=(204,))
    request(follow,'DELETE',token=peer)
    empty(owner)
    assert sql(f'SELECT count(*) FROM instamaps_v3.social_notifications WHERE recipient_id={uid}')=='0'
    print('PASS: durable private notifications, cursor, read ownership, source undo, inactive/archive suppression, rollback')
