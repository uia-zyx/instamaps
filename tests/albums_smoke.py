"""Actual private/public album lifecycle with three CI users."""
from integration_smoke import request, sql

BASE='/api/v1/albums'

def check_albums(owner,peer,outsider,owner_id,post_id):
    uid,pid=int(owner_id),int(post_id)
    user_albums=f'/api/v1/users/{uid}/albums'
    request(BASE,'POST',{'title':'Unauthorized'},expected=(401,))
    request(BASE,'POST',{'title':' ','visibility':'public'},token=owner,expected=(400,422))
    request(BASE,'POST',{'title':'Test','visibility':'unknown'},token=owner,expected=(400,422))
    public=request(BASE,'POST',{'title':'Album public','description':'Synthetic album','visibility':'public'},token=owner,expected=(201,))
    private=request(BASE,'POST',{'title':'Album private'},token=owner,expected=(201,))
    aid,private_id=int(public['id']),int(private['id'])
    assert public['posts_count']==0 and private['visibility']=='private'
    path=f'{BASE}/{aid}'; private_path=f'{BASE}/{private_id}'
    assert request(private_path,token=owner)['album']['owner_id']==uid
    for token in [None,peer,outsider]:
        request(private_path,token=token,expected=(404,))
        assert [a['id'] for a in request(user_albums,token=token)['albums']]==[aid]
    assert len(request(user_albums,token=owner)['albums'])==2
    request(path,'PATCH',{'title':'Outsider edit'},token=peer,expected=(404,))
    request(path,'DELETE',token=outsider,expected=(404,))
    request(f'{path}/posts/{pid}','PUT',token=peer,expected=(404,))
    request(f'{path}/posts/{pid}','DELETE',token=outsider,expected=(404,))
    request(f'{path}/posts/{pid}','PUT',token=owner)
    request(f'{path}/posts/{pid}','PUT',token=owner)
    request(f'{private_path}/posts/{pid}','PUT',token=owner)
    assert request(path)['album']['posts_count']==1
    assert len(request(path)['posts'])==1 and int(request(path)['posts'][0]['id'])==pid
    # Another user's draft cannot be added even to a caller's own private album.
    foreign=request('/api/v1/posts','POST',{'title':'Foreign draft','status':'draft'},token=peer,expected=(201,))
    fid=int(foreign['id'])
    request(f'{path}/posts/{fid}','PUT',token=owner,expected=(404,))
    request(f'{path}/posts/{fid}','DELETE',token=owner)  # No existence oracle.
    sql(f"""DO $$ BEGIN
      BEGIN
        INSERT INTO instamaps_v3.album_posts(album_id,post_id) VALUES({aid},{fid});
        RAISE EXCEPTION 'expected ownership constraint';
      EXCEPTION WHEN check_violation THEN NULL; END;
    END $$""")
    draft=request('/api/v1/posts','POST',{'title':'Owner draft for album','status':'draft'},token=owner,expected=(201,))
    draft_id=int(draft['id'])
    request(f'{path}/posts/{draft_id}','PUT',token=owner)
    op=request(path+'?limit=1',token=owner)
    assert op['album']['posts_count']==2 and op['has_more'] and int(op['posts'][0]['id'])==draft_id
    nxt=request(path+f"?before={op['next_cursor']}&limit=1",token=owner)
    assert not nxt['has_more'] and nxt['next_cursor'] is None and int(nxt['posts'][0]['id'])==pid
    for token in [None,peer,outsider]:
        view=request(path,token=token)
        assert view['album']['posts_count']==1 and [int(p['id']) for p in view['posts']]==[pid]
    ap=request(user_albums+'?limit=1',token=owner)
    assert ap['has_more'] and int(ap['albums'][0]['id'])==private_id
    assert int(request(user_albums+f"?before={ap['next_cursor']}",token=owner)['albums'][0]['id'])==aid
    # Publication state is evaluated at read time, and album visibility updates are immediate.
    request(f'/api/v1/posts/{pid}','PATCH',{'status':'archived'},token=owner)
    assert request(path)['posts']==[] and request(path)['album']['posts_count']==0
    assert request(path,token=owner)['album']['posts_count']==2
    request(f'/api/v1/posts/{pid}','PATCH',{'status':'published'},token=owner)
    assert request(path,'PATCH',{'title':'Renamed','visibility':'private'},token=owner)['title']=='Renamed'
    request(path,token=peer,expected=(404,))
    request(path,'PATCH',{'visibility':'public'},token=owner)
    assert request(path,token=outsider)['album']['posts_count']==1
    # Deleting a post cleans membership automatically; deleting an album does not delete posts/files.
    request(f'/api/v1/posts/{draft_id}','DELETE',token=owner,expected=(204,))
    assert request(path,token=owner)['album']['posts_count']==1
    assert sql(f'SELECT count(*) FROM instamaps_v3.album_posts WHERE post_id={draft_id}')=='0'
    request(f'{private_path}/posts/{pid}','DELETE',token=owner)
    request(f'{private_path}/posts/{pid}','DELETE',token=owner)
    assert request(private_path,token=owner)['album']['posts_count']==0
    media=request(f'/api/v1/posts/{pid}')['images']
    request(path,'DELETE',token=owner,expected=(204,))
    request(private_path,'DELETE',token=owner,expected=(204,))
    request(path,token=owner,expected=(404,))
    assert request(f'/api/v1/posts/{pid}')['images']==media
    assert sql(f'SELECT count(*) FROM instamaps_v3.album_posts WHERE album_id IN ({aid},{private_id})')=='0'
    request(f'/api/v1/posts/{fid}','DELETE',token=peer,expected=(204,))
    print('PASS: album ownership, foreign/private access, public visibility, cursor, idempotent membership, post/file preservation')
