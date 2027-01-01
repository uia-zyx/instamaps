#!/usr/bin/env python3
"""Exercise the actual Rust/PostGIS API with freshly registered CI-only accounts."""
from integration_smoke import request, register, upload, png, RUN


def main():
    owner, me, _ = register('social_owner')
    follower, friend, _ = register('social_friend')
    outsider, extra, _ = register('social_extra')
    mid, fid, xid = map(int,(me['id'],friend['id'],extra['id']))
    graph=f'/api/v1/users/{mid}'
    social=graph+'/social'
    follow=graph+'/follow'

    assert request(social)=={'followers_count':0,'following_count':0,'following_by_me':False}
    request(follow,'POST',expected=(401,))
    request(follow,'POST',token=owner,expected=(400,))
    request(f'/api/v1/users/9223372036854775807/follow','POST',token=follower,expected=(404,))
    for _ in range(2):
        value=request(follow,'POST',token=follower)
        assert value=={'followers_count':1,'following_count':0,'following_by_me':True}
    assert request(social)=={'followers_count':1,'following_count':0,'following_by_me':False}
    assert request(f'/api/v1/users/{fid}/social',token=follower)['following_count']==1
    assert request(follow,'POST',token=outsider)['followers_count']==2
    page=request(graph+'/followers?limit=1')
    assert len(page['users'])==1 and page['has_more'] and page['next_cursor']==fid
    assert page['users'][0]['id']==fid and 'email' not in page['users'][0]
    page2=request(graph+f'/followers?limit=1&after={fid}')
    assert [u['id'] for u in page2['users']]==[xid] and not page2['has_more'] and page2['next_cursor'] is None
    assert [u['id'] for u in request(f'/api/v1/users/{fid}/following')['users']]==[mid]
    request(graph+'/followers?limit=101',expected=(400,422))
    for _ in range(2):
        value=request(follow,'DELETE',token=follower)
        assert value=={'followers_count':1,'following_count':0,'following_by_me':False}
    assert request(f'/api/v1/users/{fid}/social')['following_count']==0

    media=upload(owner,png(640,420))
    post=request('/api/v1/posts','POST',{'title':f'Social test {RUN}','status':'published','location':{'type':'Point','coordinates':[7.43,43.74]},'image_ids':[media['id']]},token=owner,expected=(200,201))
    pid=int(post['id'])
    path=f'/api/v1/posts/{pid}'
    bookmark=path+'/bookmark'
    request(bookmark,'POST',expected=(401,))
    request('/api/v1/users/me/bookmarks',expected=(401,))
    assert not request(bookmark,token=follower)['bookmarked_by_me']
    for _ in range(2):
        assert request(bookmark,'POST',token=follower)['bookmarked_by_me']
    assert request(path,token=follower)['bookmarked_by_me']
    assert not request(path,token=outsider)['bookmarked_by_me']
    assert not request(path)['bookmarked_by_me']
    assert [p['id'] for p in request('/api/v1/users/me/bookmarks',token=follower)['posts']]==[pid]
    assert request('/api/v1/users/me/bookmarks',token=outsider)['total_count']==0
    assert request('/api/v1/users/me/bookmarks',token=follower)['total_count']==1

    # Comment ownership, same-post scoping, timestamp and real read model count.
    comment=request(path+'/comments','POST',{'text':'Original comment'},token=follower,expected=(200,201))
    cid=int(comment['id'])
    edit=path+f'/comments/{cid}'
    request(edit,'PATCH',{'text':'Unauthorized'},token=owner,expected=(403,404))
    request(edit,'DELETE',token=outsider,expected=(403,404))
    request(edit,'PATCH',{'text':' '},token=follower,expected=(400,422))
    changed=request(edit,'PATCH',{'text':'Edited comment'},token=follower)
    assert changed['text']=='Edited comment' and changed['editedAt']
    assert changed['createdAt']==comment['createdAt']
    # Idempotent edits do not change the edit timestamp if body stays unchanged.
    assert request(edit,'PATCH',{'text':'Edited comment'},token=follower)['editedAt']==changed['editedAt']
    visible=request(path)
    assert visible['comments_count']==1
    assert visible['comments'][0]['text']=='Edited comment' and visible['comments'][0]['editedAt']==changed['editedAt']
    request(edit,'DELETE',token=follower,expected=(204,))
    assert request(path)['comments_count']==0
    assert request(path+'/comments')==[]
    request(edit,'DELETE',token=follower,expected=(404,))

    # Archived or draft posts must never be readable through saved private state.
    request(path,'PATCH',{'status':'archived'},token=owner)
    request(bookmark,'GET',token=follower,expected=(404,))
    request(bookmark,'POST',token=follower,expected=(404,))
    assert request('/api/v1/users/me/bookmarks',token=follower)['total_count']==0
    # A user can still safely remove a hidden bookmark, twice, without learning its status.
    for _ in range(2):
        assert not request(bookmark,'DELETE',token=follower)['bookmarked_by_me']
    request(path,'PATCH',{'status':'published'},token=owner)
    assert not request(path,token=follower)['bookmarked_by_me']
    assert request('/api/v1/users/me/bookmarks',token=follower)['total_count']==0
    print('PASS: real follows (duplicate-safe and paginated), private bookmarks, owner-only comment edits/deletes, archived visibility')


if __name__=='__main__':
    main()
