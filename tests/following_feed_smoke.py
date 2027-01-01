#!/usr/bin/env python3
"""Actual personalized feed integration; reuses three isolated social CI accounts."""
import urllib.parse
import uuid

from integration_smoke import RUN, png, request, sql, upload


def check_following_feed(owner, friend, stranger, owner_id, friend_id, stranger_id):
    """Call from social_smoke after its original follow/unfollow checks.

    All posts/accounts below are synthetic CI fixtures; no new login requests.
    """
    owner_id,friend_id,stranger_id=map(int,(owner_id,friend_id,stranger_id))
    marker="Following fixture "+uuid.uuid4().hex[:12]
    created=[]

    def post(token,title,status,media=None,point=None,category="Nature"):
        body={"title":f"{marker} {title}","description":"Synthetic following feed integration",
              "status":status,"tags":["Following-Fixture","Nature"],
              "category":category,"image_ids":[media] if media else []}
        if point is not None:
            body["location"]={"type":"Point","coordinates":point}
            body["place_name"]="Synthetic mapped place"
        p=request("/api/v1/posts","POST",body,token=token,expected=(200,201))
        created.append((token,int(p["id"])))
        return p

    def feed(token,following=True,expected=(200,),**query):
        params={"title":marker}
        if following is not None:
            params["following"]="true" if following else "false"
        params.update(query)
        return request("/api/v1/posts?"+urllib.parse.urlencode(params),token=token,expected=expected)

    def follow(target,enable):
        res=request(f"/api/v1/users/{int(target)}/follow","POST" if enable else "DELETE",token=owner)
        assert res["following_by_me"] is enable

    def expect_posts(page,expected_ids,total=None,pages=None):
        assert [p["id"] for p in page["posts"]]==expected_ids,(page["posts"],expected_ids)
        if total is not None:
            assert page["total_count"]==total,(page["total_count"],total)
        if pages is not None:
            assert page["total_pages"]==pages,(page["total_pages"],pages)
        assert all(p["status"]=="published" for p in page["posts"])
        return page

    # These are known generated accounts, so clean the fixture's follow edges.
    follow(friend_id,False);follow(stranger_id,False)
    friend_media=upload(friend,png(640,420,0))["id"]
    stranger_media=upload(stranger,png(640,420,1))["id"]
    owner_media=upload(owner,png(640,420,2))["id"]
    first=post(friend,"near","published",friend_media,[7.43,43.74])
    second=post(friend,"far","published",friend_media,[8.43,44.74],"Urban")
    draft=post(friend,"draft","draft")
    archived=post(friend,"archive","archived")
    outsider=post(stranger,"unfollowed","published",stranger_media,[7.44,43.75])
    own=post(owner,"own","published",owner_media,[7.43,43.74])
    own_draft=post(owner,"own draft","draft")
    public_ids=[own["id"],outsider["id"],second["id"],first["id"]]

    # Normal public feed unchanged, even if a public cache hit predates follow/unfollow.
    expect_posts(feed(None,following=None),public_ids,4,1)
    expect_posts(feed(None,following=False),public_ids,4,1)
    expect_posts(feed(owner,following=False),public_ids,4,1)
    feed(None,expected=(401,))
    feed("invalid",expected=(401,))
    expect_posts(feed(owner),[],0,0)
    expect_posts(feed(stranger),[],0,0)

    follow(friend_id,True)
    p=expect_posts(feed(owner),[second["id"],first["id"]],2,1)
    assert all(row["author_id"]==friend_id for row in p["posts"])
    assert not {draft["id"],archived["id"],own_draft["id"],own["id"],outsider["id"]} & {row["id"] for row in p["posts"]}
    expect_posts(feed(owner,status="published"),[second["id"],first["id"]],2,1)
    feed(owner,status="draft",expected=(400,))
    feed(owner,status="archived",expected=(400,))
    expect_posts(feed(owner,author_id=owner_id),[],0,0)
    expect_posts(feed(owner,author_id=stranger_id),[],0,0)
    expect_posts(feed(owner,author_id=friend_id),[second["id"],first["id"]],2,1)

    expect_posts(feed(owner,limit=1,offset=0),[second["id"]],2,2)
    expect_posts(feed(owner,limit=1,offset=1),[first["id"]],2,2)
    expect_posts(feed(owner,limit=1,offset=2),[],2,2)
    # Exercise the existing materialized-page branch without needing 10,000 live fixtures.
    expect_posts(feed(owner,limit=1,offset=10000),[],2,2)
    expect_posts(feed(owner,bbox="7.40,43.70,7.50,43.80",tags="following-fixture"),[first["id"]],1,1)
    expect_posts(feed(owner,polygon_wkt="POLYGON((7.40 43.70,7.50 43.70,7.50 43.80,7.40 43.80,7.40 43.70))"),[first["id"]],1,1)
    expect_posts(feed(owner,longitude=7.43,latitude=43.74,distance=500),[first["id"]],1,1)
    expect_posts(feed(owner,category="Nature"),[first["id"]],1,1)
    expect_posts(feed(owner,tags="never-a-following-fixture-tag"),[],0,0)
    expect_posts(feed(owner,title=marker+" far"),[second["id"]],1,1)

    follow(stranger_id,True)
    expect_posts(feed(owner),[outsider["id"],second["id"],first["id"]],3,1)
    # Temporarily deactivate only the exact generated outsider fixture. An existing
    # follow edge must not expose posts of inactive accounts; restore in finally.
    fixture_name=f"ci_{RUN}_social_outsider"
    where=f"id={stranger_id} AND username='{fixture_name}'"
    assert sql(f"SELECT count(*) FROM instamaps_v3.users WHERE {where} AND is_active")=="1"
    try:
        sql(f"UPDATE instamaps_v3.users SET is_active=false WHERE {where}")
        expect_posts(feed(owner),[second["id"],first["id"]],2,1)
        expect_posts(feed(None,following=False),[own["id"],second["id"],first["id"]],3,1)
    finally:
        sql(f"UPDATE instamaps_v3.users SET is_active=true WHERE {where}")
    expect_posts(feed(owner),[outsider["id"],second["id"],first["id"]],3,1)
    follow(friend_id,False)
    expect_posts(feed(owner),[outsider["id"]],1,1)
    follow(stranger_id,False)
    expect_posts(feed(owner),[],0,0)

    # Repeated anonymous access cannot obtain personalized following output.
    feed(None,expected=(401,))
    expect_posts(feed(None,following=False),public_ids,4,1)
    expect_posts(feed(owner,following=False),public_ids,4,1)
    # Keep browser capture fixtures clean (only exact posts created by this helper).
    for token,pid in reversed(created):
        request(f"/api/v1/posts/{pid}","DELETE",token=token,expected=(204,))
    print("PASS: actual following feed, follow/unfollow, active/public/owner privacy, exact pagination, geo/tag/search/category, anonymous feed/cache isolation")
