#!/usr/bin/env python3
"""Exercise durable social and messenger features using an isolated local stack."""
import json
import uuid
from pathlib import Path
from integration_smoke import request, register, upload, png, sql, RUN, PASSWORD


def main():
    owner, me, owner_email = register('social_owner')
    friend, peer, peer_email = register('social_peer')
    stranger, outsider, _ = register('social_outsider')
    uid, peer_id = me['id'], peer['id']
    found = request('/api/v1/users/search?q=' + peer['username'], token=owner)['users']
    assert any(row['id'] == peer_id and 'email' not in row for row in found)
    request('/api/v1/users/search?q=a', expected=(401,))
    # Idempotent social operations and no self-follow.
    request(f'/api/v1/users/{uid}/follow', 'POST', token=owner, expected=(400, 409, 422))
    for _ in range(2):
        x = request(f'/api/v1/users/{peer_id}/follow','POST',token=owner,expected=(200,201))
        assert x['following_by_me'] is True and x['followers_count'] == 1
    assert request(f'/api/v1/users/{peer_id}/social')['followers_count'] == 1
    assert uid in [u['id'] for u in request(f'/api/v1/users/{peer_id}/followers')['users']]
    assert request(f'/api/v1/users/{peer_id}/follow','DELETE',token=owner)['following_by_me'] is False
    assert request(f'/api/v1/users/{peer_id}/social')['followers_count'] == 0
    # Conversation identity is shared across participants, never an outsider.
    convo = request('/api/v1/conversations','POST',{'user_id':peer_id},token=owner,expected=(200,201))
    cid = int(convo['id'])
    other = request('/api/v1/conversations','POST',{'user_id':uid},token=friend,expected=(200,201))
    assert int(other['id']) == cid
    request(f'/api/v1/conversations/{cid}/messages',expected=(401,))
    request(f'/api/v1/conversations/{cid}/messages',token=stranger,expected=(403,404))
    request('/api/v1/conversations','POST',{'user_id':uid},token=owner,expected=(400,409,422))
    client_id = str(uuid.uuid4())
    msg_payload = {'body':'Synthetic integration greeting', 'client_id':client_id}
    first = request(f'/api/v1/conversations/{cid}/messages','POST',msg_payload,token=owner,expected=(200,201))
    mid = int(first['id'])
    replay = request(f'/api/v1/conversations/{cid}/messages','POST',msg_payload,token=owner,expected=(200,201))
    assert replay['id'] == mid
    request(f'/api/v1/conversations/{cid}/messages','POST',{'body':'outsider','client_id':str(uuid.uuid4())},token=stranger,expected=(403,404))
    hist = request(f'/api/v1/conversations/{cid}/messages',token=friend)['messages']
    assert len(hist)==1 and hist[0]['body']==msg_payload['body']
    unread = next(c for c in request('/api/v1/conversations',token=friend)['conversations'] if c['id']==cid)
    assert unread['unread_count']==1
    request(f'/api/v1/conversations/{cid}/read','POST',{'message_id':mid},token=friend,expected=(200,204))
    assert next(c for c in request('/api/v1/conversations',token=friend)['conversations'] if c['id']==cid)['unread_count']==0
    request(f'/api/v1/conversations/{cid}/messages/{mid}','PATCH',{'body':'not owner'},token=friend,expected=(403,404))
    edit = request(f'/api/v1/conversations/{cid}/messages/{mid}','PATCH',{'body':'Edited greeting'},token=owner)
    assert edit['body']=='Edited greeting' and edit['edited_at'] is not None
    reply = request(f'/api/v1/conversations/{cid}/messages','POST',{'body':'Reply from peer','client_id':str(uuid.uuid4()),'reply_to_id':mid},token=friend,expected=(200,201))
    assert reply['reply_to_id']==mid
    rid=int(reply['id'])
    assert request(f'/api/v1/conversations/{cid}/messages?before={rid}&limit=1',token=owner)['messages'][0]['id']==mid
    assert request(f'/api/v1/conversations/{cid}/messages?after={mid}&limit=1',token=owner)['messages'][0]['id']==rid
    request(f'/api/v1/conversations/{cid}/messages/{mid}','DELETE',token=friend,expected=(403,404))
    request(f'/api/v1/conversations/{cid}/messages/{mid}','DELETE',token=owner,expected=(200,204))
    deleted=next(row for row in request(f'/api/v1/conversations/{cid}/messages',token=friend)['messages'] if row['id']==mid)
    assert deleted['deleted_at'] is not None and not deleted.get('body'), 'deleted message body remains visible'
    # Bookmarks are private; comment editing/deletion only authors.
    pic=upload(owner,png(640,420))
    post=request('/api/v1/posts','POST',{'title':f'Social example {RUN}','status':'published','location':{'type':'Point','coordinates':[7.43,43.74]},'image_ids':[pic['id']]},token=owner,expected=(200,201))
    pid=post['id']
    request(f'/api/v1/posts/{pid}/bookmark','POST',token=friend,expected=(200,201))
    assert request(f'/api/v1/posts/{pid}/bookmark',token=friend)['bookmarked_by_me'] is True
    assert any(p['id']==pid for p in request('/api/v1/users/me/bookmarks',token=friend)['posts'])
    assert not request('/api/v1/users/me/bookmarks',token=stranger)['posts']
    request(f'/api/v1/posts/{pid}/bookmark','DELETE',token=friend,expected=(200,204))
    assert request(f'/api/v1/posts/{pid}/bookmark',token=friend)['bookmarked_by_me'] is False
    c=request(f'/api/v1/posts/{pid}/comments','POST',{'text':'Original comment'},token=friend,expected=(200,201)); comment_id=c['id']
    request(f'/api/v1/posts/{pid}/comments/{comment_id}','PATCH',{'text':'not author'},token=owner,expected=(403,404))
    assert request(f'/api/v1/posts/{pid}/comments/{comment_id}','PATCH',{'text':'Edited comment'},token=friend)['text']=='Edited comment'
    request(f'/api/v1/posts/{pid}/comments/{comment_id}','DELETE',token=owner,expected=(403,404))
    request(f'/api/v1/posts/{pid}/comments/{comment_id}','DELETE',token=friend,expected=(204,))
    assert not request(f'/api/v1/posts/{pid}/comments')
    from notifications_smoke import check_notifications
    check_notifications(owner,friend,stranger,uid,peer_id,outsider['id'],pid)
    from following_feed_smoke import check_following_feed
    check_following_feed(owner,friend,stranger,uid,peer_id,outsider['id'])
    from media_video_smoke import check_media_video
    check_media_video(owner,friend,stranger)
    from post_reactions_smoke import check_post_reactions
    check_post_reactions(owner,friend,stranger)
    from albums_smoke import check_albums
    check_albums(owner,friend,stranger,uid,pid)
    if __import__("os").environ.get("INSTAMAPS_NATIVE_CLIENTS")=="1":
        from native_origin_smoke import check_native_origins
        check_native_origins(owner)
    from messaging_ws_smoke import check_ws
    check_ws(owner,friend,stranger,cid)
    from message_search_smoke import check_message_search
    search_trace_marker=check_message_search(owner,friend,stranger,cid,outsider["id"],verify_trace=False)
    from video_note_smoke import check_video_note
    check_video_note(owner,friend,stranger,cid,outsider["id"])
    # Fixture for two actual browser sessions; only isolated CI test accounts.
    Path('/tmp/instamaps-social-ci-fixture.json').write_text(json.dumps({'owner_email':owner_email,'peer_email':peer_email,'owner_username':me['username'],'peer_username':peer['username'],'password':PASSWORD,'conversation_id':cid,'post_id':pid,'post_title':post['title'],'owner_id':uid,'peer_id':peer_id,'search_trace_marker':search_trace_marker}))
    print('PASS: durable direct messages, permissions, idempotency, paging, read/edit/delete, social follows/bookmarks, comment ownership')


if __name__=='__main__':main()
