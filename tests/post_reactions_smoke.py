"""Actual REST emoji reaction and privacy regression on isolated CI posts."""
from integration_smoke import request, upload, png, sql, RUN

def check_post_reactions(owner,friend,stranger):
    image=upload(owner,png(128,96))
    post=request('/api/v1/posts','POST',{
        'title':'Reaction fixture '+RUN,'status':'published',
        'location':{'type':'Point','coordinates':[7.43,43.74]},'image_ids':[image['id']],
    },token=owner,expected=(200,201))
    pid=post['id']
    path=f'/api/v1/posts/{pid}'
    endpoint=path+'/reaction'
    rev=lambda:sql('SELECT revision FROM instamaps_v3.public_cache_revision WHERE singleton')
    assert post['reactions']==[] and post['my_reaction'] is None
    request(endpoint,'PUT',{'emoji':'👍'},expected=(401,))
    request(endpoint,'DELETE',expected=(401,))
    for bad in ['bad','👍👍','👍🏻','❤','❤️ ','']:
        request(endpoint,'PUT',{'emoji':bad},token=friend,expected=(400,422))
    before=rev()
    x=request(endpoint,'PUT',{'emoji':'👍'},token=friend)
    assert x=={'reactions':[{'emoji':'👍','count':1}],'my_reaction':'👍'}
    changed=rev(); assert changed!=before
    assert request(endpoint,'PUT',{'emoji':'👍'},token=friend)==x
    assert rev()==changed,'idempotent reaction invalidated public cache revision'
    x=request(endpoint,'PUT',{'emoji':'❤️'},token=friend)
    assert x=={'reactions':[{'emoji':'❤️','count':1}],'my_reaction':'❤️'}
    assert rev()!=changed
    x=request(endpoint,'PUT',{'emoji':'❤️'},token=stranger)
    assert x=={'reactions':[{'emoji':'❤️','count':2}],'my_reaction':'❤️'}
    # Aggregate labels only; never reactor identifiers in the read model.
    public=request(path)
    assert public['reactions']==[{'emoji':'❤️','count':2}] and public['my_reaction'] is None
    private=request(path,token=friend)
    assert private['my_reaction']=='❤️' and private['reactions']==public['reactions']
    listed=next(p for p in request('/api/v1/posts?title=Reaction%20fixture%20'+RUN)['posts'] if p['id']==pid)
    assert listed['reactions']==public['reactions'] and listed['my_reaction'] is None
    # Likes are independent and cannot change the viewer's emoji selection.
    request(path+'/like','POST',token=friend)
    both=request(path,token=friend)
    assert both['liked_by_me'] and both['my_reaction']=='❤️' and both['reactions']==public['reactions']
    request(path+'/like','DELETE',token=friend)
    assert not request(path,token=friend)['liked_by_me']
    # Preserve choices when archived/drafted, but hide aggregate AND own selection;
    # reject all reaction writes while the target is unpublished.
    for status in ('archived','draft'):
        row=request(path,'PATCH',{'status':status},token=owner)
        assert row['reactions']==[] and row['my_reaction'] is None
        request(path,expected=(404,))
        request(endpoint,'PUT',{'emoji':'😂'},token=owner,expected=(404,))
        request(endpoint,'PUT',{'emoji':'😂'},token=friend,expected=(404,))
        request(endpoint,'DELETE',token=stranger,expected=(404,))
    row=request(path,'PATCH',{'status':'published'},token=owner)
    assert row['reactions']==[{'emoji':'❤️','count':2}] and row['my_reaction'] is None
    x=request(endpoint,'DELETE',token=friend)
    assert x=={'reactions':[{'emoji':'❤️','count':1}],'my_reaction':None}
    changed=rev()
    assert request(endpoint,'DELETE',token=friend)==x and rev()==changed
    x=request(endpoint,'PUT',{'emoji':'🔥'},token=friend)
    assert x=={'reactions':[{'emoji':'❤️','count':1},{'emoji':'🔥','count':1}],'my_reaction':'🔥'}
    # Both dependent rows cascade on deleting the dedicated fixture.
    assert sql(f'SELECT count(*) FROM instamaps_v3.post_reactions WHERE post_id={int(pid)}')=='2'
    request(path,'DELETE',token=owner,expected=(200,204))
    assert sql(f'SELECT count(*) FROM instamaps_v3.post_reactions WHERE post_id={int(pid)}')=='0'
    request(endpoint,'PUT',{'emoji':'🔥'},token=friend,expected=(404,))
    request(endpoint,'DELETE',token=friend,expected=(404,))
    print('PASS: durable one-choice emoji reactions, idempotency, privacy, independent likes, revisions and cascade')
