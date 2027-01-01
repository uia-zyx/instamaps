#!/usr/bin/env python3
"""Real gateway + PostgreSQL search with synthetic, isolated fixture data only.

Run against disposable Compose deployment after migrations through 0014. Uses
registered owner (real bearer) and narrowly scoped SQL rows for controlled
rank/dates/media metadata; no media file processing or external services.
"""
import uuid
from integration_smoke import request, register, sql, RUN

MARKER='discovery_ci_'+RUN
OTHER='discovery_inactive_'+RUN

def get(q='',kind='posts',token=None,**filters):
    return request('/api/v1/search','POST',{'q':q,'type':kind,**filters},token=token)

def numeric_rows(output):
    return [int(line) for line in output.splitlines() if line.strip().isdigit()]

def ids(page):
    return [int(row['id']) for row in page['results']]

def check_response(page,kind):
    assert set(page)=={'type','results','total_count','has_more'},page
    assert page['type']==kind
    assert isinstance(page['total_count'],int) and page['total_count']>=len(page['results'])
    assert isinstance(page['has_more'],bool)

def main():
    owner, me, _ = register('discovery')
    uid=int(me['id'])
    inactive=numeric_rows(sql(f"""
      INSERT INTO instamaps_v3.users(username,email,password_hash,bio,is_active)
      VALUES ('{OTHER}','{OTHER}@example.test','invalid-test-hash','{MARKER}',false)
      RETURNING id
    """))[0]
    # Explicit synthetic DB fixtures, not hand-written API mocks.
    try:
        # Owner gets public discovery metadata only, never email/password.
        sql(f"UPDATE instamaps_v3.users SET bio='{MARKER} путешествия' WHERE id={uid}")
        rows=sql(f"""
            INSERT INTO instamaps_v3.posts(author_id,title,description,place_name,category,tags,status,location,created_at)
            VALUES
              ({uid},'Горы','северный пейзаж','Кавказ','Landscape',ARRAY['{MARKER}','Север'],'published',ST_SetSRID(ST_Point(42,43),4326),'2025-01-02 12:00Z'),
              ({uid},'Прогулка','горы видны издалека',NULL,'Other',ARRAY['{MARKER}'],'published',ST_SetSRID(ST_Point(45,43),4326),'2025-01-03 12:00Z'),
              ({uid},'Landscapes','North mountains','Alps','Landscape',ARRAY['{MARKER}'],'published',ST_SetSRID(ST_Point(10,45),4326),'2025-01-01 12:00Z'),
              ({uid},'Байкал','озеро','Сибирь','Travel',ARRAY['{MARKER}'],'published',ST_SetSRID(ST_Point(179,52),4326),'2025-01-04 12:00Z'),
              ({uid},'100%_!','literal punctuation',NULL,'Other',ARRAY['{MARKER}'],'published',ST_SetSRID(ST_Point(1,1),4326),'2025-01-05 12:00Z'),
              ({uid},'100xyz','nonmatch',NULL,'Other',ARRAY['{MARKER}'],'published',ST_SetSRID(ST_Point(1,1),4326),'2025-01-05 12:00Z'),
              ({uid},'Горы','owner private draft','Hidden','Landscape',ARRAY['{MARKER}'],'draft',NULL,'2025-01-06 12:00Z'),
              ({uid},'Горы','owner private archive','Hidden','Landscape',ARRAY['{MARKER}'],'archived',NULL,'2025-01-07 12:00Z'),
              ({inactive},'Горы','inactive author','Hidden','Landscape',ARRAY['{MARKER}'],'published',ST_SetSRID(ST_Point(42,43),4326),'2025-01-08 12:00Z')
            RETURNING id
        """)
        title,body,landscape,baikal,punctuation,other,draft,archived,hidden=numeric_rows(rows)
        pic,video=uuid.uuid4(),uuid.uuid4()
        sql(f"""INSERT INTO instamaps_v3.media(id,owner_id,relative_path,width,height,kind,mime_type,duration_ms)
                 VALUES ('{pic}',{uid},'{pic}.jpg',640,480,'image','image/jpeg',NULL),
                        ('{video}',{uid},'{video}.mp4',640,480,'video','video/mp4',800);
                 INSERT INTO instamaps_v3.post_images(post_id,media_id,position)
                 VALUES ({title},'{pic}',0),({baikal},'{video}',0)""")
        # Weighted title wins over description-only even when the latter is newer.
        p=get('горы',tags=[MARKER]);check_response(p,'posts')
        assert ids(p)[:2]==[title,body],p
        assert draft not in ids(p) and archived not in ids(p) and hidden not in ids(p)
        assert ids(get('горы',token=owner,tags=[MARKER]))[:2]==[title,body]
        assert set(ids(get('горами',tags=[MARKER])))>={title,body},'Russian morphology'
        assert landscape in ids(get('landscape',tags=[MARKER])),'English morphology'
        assert baikal in ids(get('байкалл',tags=[MARKER])),'bounded typo fallback'
        assert ids(get('%_!',tags=[MARKER]))==[punctuation], 'literal wildcard escaping'
        hostile=get("x'; DROP TABLE instamaps_v3.posts; --",tags=[MARKER])
        check_response(hostile,'posts')
        assert int(sql(f"SELECT count(*) FROM instamaps_v3.posts WHERE id IN ({title},{baikal})"))==2
        # Category/tags/date and antimeridian semantics; date end inclusive in UTC.
        selected=get('',tags=[MARKER,'север'],category='LANDSCAPE',bbox=[41,42,43,44],**{'from':'2025-01-02','to':'2025-01-02'})
        assert ids(selected)==[title],selected
        assert ids(get('',tags=[MARKER],bbox=[170,45,-170,60],media='video'))==[baikal]
        assert ids(get('',tags=[MARKER],media='image'))==[title]
        # Single ordered snapshot: stable descending id tie break, exact count even offset beyond result.
        expected=[other,punctuation,baikal,body,title,landscape]
        page1=get('',tags=[MARKER],sort='recent',limit=2,offset=0)
        page2=get('',tags=[MARKER],sort='recent',limit=2,offset=2)
        page3=get('',tags=[MARKER],sort='recent',limit=2,offset=4)
        assert ids(page1)+ids(page2)+ids(page3)==expected
        assert [p['total_count'] for p in (page1,page2,page3)]==[6,6,6]
        assert page1['has_more'] and page2['has_more'] and not page3['has_more']
        empty=get('',tags=[MARKER],offset=20);assert empty['total_count']==6 and not empty['results'] and not empty['has_more']
        # Search visibility and response whitelist for public profiles.
        profiles=get(MARKER,kind='users');check_response(profiles,'users')
        assert uid in ids(profiles) and inactive not in ids(profiles)
        record=next(r for r in profiles['results'] if int(r['id'])==uid)
        assert set(record)=={'id','username','bio','avatar_url'},record
        # Public album read model must count public posts only even for authenticated owner.
        album_ids=numeric_rows(sql(f"""
           INSERT INTO instamaps_v3.albums(owner_id,title,description,visibility)
           VALUES ({uid},'Фотографии {MARKER}','пейзажи','public'),
                  ({uid},'Фотографии {MARKER}','секретный альбом','private'),
                  ({inactive},'Фотографии {MARKER}','неактивный автор','public')
           RETURNING id
        """))
        public,private,inactive_album=album_ids
        sql(f"INSERT INTO instamaps_v3.album_posts(album_id,post_id) VALUES ({public},{title}),({public},{draft})")
        for t in (None,owner):
            albums=get(MARKER,kind='albums',token=t);check_response(albums,'albums')
            assert ids(albums)==[public],albums
            assert albums['results'][0]['posts_count']==1
            assert albums['results'][0]['visibility']=='public'
        # Generated indexes update transactionally on both edit and visibility change.
        sql(f"UPDATE instamaps_v3.posts SET title='Край водопадов',description='' WHERE id={title}")
        assert title in ids(get('водопадами',tags=[MARKER]))
        sql(f"UPDATE instamaps_v3.posts SET status='draft' WHERE id={title}")
        assert title not in ids(get('водопадами',tags=[MARKER],token=owner))
        sql(f"UPDATE instamaps_v3.albums SET visibility='private' WHERE id={public}")
        assert public not in ids(get(MARKER,kind='albums',token=owner))
        # Invalid body filters, ranges, and bounded pagination fail without exception leak.
        for data in (
            {'q':'a'*161}, {'q':'','limit':51}, {'q':'','offset':2001},
            {'q':'','type':'users','media':'video'},
            {'q':'','bbox':[42,43,42,45]},
            {'q':'','from':'2025-02-01','to':'2025-01-01'},
            {'q':'','unexpected':'no'},
        ):
            request('/api/v1/search','POST',data,expected=(400,422))
        print('PASS real intelligent public search: RU/EN stem, typo, literal escape, rank/ties, all filters, pagination, visibility, profiles/albums, edit/unpublish')
    finally:
        sql(f"DELETE FROM instamaps_v3.users WHERE id IN ({uid},{inactive})")

if __name__=='__main__':
    main()
