#!/usr/bin/env python3
"""Real REST message search/context integration. Reuses three existing CI tokens."""
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
import uuid

from integration_smoke import BASE, request, sql


def check_trace(search_path, token, body, marker):
    """Optional when the actual CI monitoring profile is enabled."""
    if os.getenv("OTEL_TRACES_ENABLED")!="1":
        return
    from trace_smoke import TEMPO, spans_by_service, id_hex
    trace_id=uuid.uuid4().hex
    parent=uuid.uuid4().hex[:16]
    req=urllib.request.Request(BASE+search_path,data=json.dumps(body).encode(),method="POST",
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/json",
                 "traceparent":f"00-{trace_id}-{parent}-01","baggage":f"private_search={marker}"})
    with urllib.request.urlopen(req,timeout=30) as response:
        assert response.status==200
        assert json.load(response)["messages"],"Search trace fixture returned no results"
    deadline=time.monotonic()+60
    while time.monotonic()<deadline:
        try:
            with urllib.request.urlopen(TEMPO+"/api/traces/"+trace_id,timeout=6) as response:
                raw=response.read()
                data=json.loads(raw)
        except (urllib.error.HTTPError,urllib.error.URLError,TimeoutError):
            time.sleep(2);continue
        spans=spans_by_service(data).get("instamaps-api",[])
        if spans:
            assert marker.encode() not in raw and token.encode() not in raw,"Sensitive search value leaked into trace"
            assert any(re.fullmatch(r"POST /api/v1/conversations/\{[^}]+\}/messages/search",s.get("name",""))
                       and id_hex(s.get("parentSpanId"))==parent for s in spans),"Private search tracing lacked normalized route or parent"
            return
        time.sleep(2)
    raise AssertionError("Private search trace not found in Tempo")


def check_message_search(owner, friend, stranger, cid, outsider_id, *,verify_trace=True):
    """Call after existing messaging assertions; no additional registrations/logins."""
    base=f"/api/v1/conversations/{int(cid)}/messages"
    search_path=base+"/search"
    context_path=base+"/context"
    marker="search-private-fixture-"+uuid.uuid4().hex
    edited="edited-private-fixture-"+uuid.uuid4().hex

    def send(token,text,path=base):
        return request(path,"POST",{"body":text,"client_id":str(uuid.uuid4())},
                       token=token,expected=(200,201))
    def search(token,q,expected=(200,),**kw):
        return request(search_path,"POST",{"q":q,**kw},token=token,expected=expected)
    def context(token,mid,limit=3,expected=(200,)):
        return request(f"{context_path}?message_id={int(mid)}&limit={int(limit)}",token=token,expected=expected)
    def ids(page):
        return [r["id"] for r in page["messages"]]

    first=send(owner,marker+" 50%_! alpha")
    decoy=send(owner,marker+" 50XXY! decoy")
    last=send(friend,marker.upper()+" 50%_! gamma")
    f,d,l=map(int,(first["id"],decoy["id"],last["id"]))
    assert f<d<l

    other=request("/api/v1/conversations","POST",{"user_id":int(outsider_id)},token=owner,expected=(200,201))
    other_cid=int(other["id"])
    other_mid=int(send(owner,marker+" 50%_! cross-thread",
                       path=f"/api/v1/conversations/{other_cid}/messages")["id"])
    assert other_cid!=cid

    # Verify both read cursors directly, not just what the conversation list renders.
    cursor_query=f"SELECT low_read_message_id||'|'||high_read_message_id FROM instamaps_v3.conversations WHERE id={int(cid)}"
    before=sql(cursor_query)
    unread=next(c for c in request("/api/v1/conversations",token=friend)["conversations"] if c["id"]==cid)["unread_count"]

    literal=marker+" 50%_!"
    search(None,literal,expected=(401,))
    search(stranger,literal,expected=(404,))
    context(None,f,expected=(401,))
    context(stranger,f,expected=(404,))
    context(owner,other_mid,expected=(404,))
    request(f"/api/v1/conversations/{other_cid}/messages/search","POST",{"q":literal},token=friend,expected=(404,))
    other_result=request(f"/api/v1/conversations/{other_cid}/messages/search","POST",{"q":literal},token=owner)
    assert ids(other_result)==[other_mid]

    a=search(friend,literal,limit=1)
    assert ids(a)==[l] and a["has_more"] is True
    b=search(friend,literal,before=l,limit=1)
    assert ids(b)==[f] and b["has_more"] is False
    all_hits=search(owner,literal)
    assert ids(all_hits)==[l,f] and all_hits["has_more"] is False
    assert all(m["conversation_id"]==cid and m["deleted_at"] is None for m in all_hits["messages"])
    assert d not in ids(all_hits) and other_mid not in ids(all_hits), "Literal wildcard or scope failure"

    middle=context(friend,d,limit=3)
    assert ids(middle)==[f,d,l]
    assert middle["has_older"] is True and middle["has_newer"] is False
    tail=context(owner,l,limit=3)
    assert ids(tail)==[f,d,l] and tail["has_newer"] is False
    single=context(friend,d,limit=1)
    assert ids(single)==[d] and single["has_older"] is True and single["has_newer"] is True
    assert sql(cursor_query)==before,"Search/context mutated read receipt cursors"
    assert next(c for c in request("/api/v1/conversations",token=friend)["conversations"] if c["id"]==cid)["unread_count"]==unread

    # Current text is searchable, not superseded or soft-deleted text.
    request(f"{base}/{f}","PATCH",{"body":edited},token=owner)
    assert ids(search(owner,literal))==[l]
    assert ids(search(friend,edited))==[f]
    request(f"{base}/{l}","DELETE",token=friend,expected=(200,204))
    assert ids(search(owner,literal))==[]
    context(owner,l,expected=(404,))
    tombstones=context(friend,d,limit=3)["messages"]
    deleted=next(row for row in tombstones if row["id"]==l)
    assert deleted["deleted_at"] is not None and not deleted["body"],"Historical context exposed deleted body"

    for q in ("","   ","x"*121):
        search(owner,q,expected=(400,))
    search(owner,"%_",before=0,expected=(400,))
    search(owner,"%_",limit=51,expected=(400,))
    context(owner,d,limit=101,expected=(400,))
    context(owner,0,expected=(400,))

    if verify_trace:
        check_trace(search_path,owner,{"q":edited},edited)

    # Real service logs and Prometheus exporter, never expose marker or access token.
    logs=subprocess.run(["docker","compose","logs","--no-color","--since","10m","frontend","backend","postgres"],
                        check=True,capture_output=True,timeout=30)
    raw=logs.stdout+logs.stderr
    metrics=subprocess.run(["docker","compose","exec","-T","backend","curl","-fsS","http://127.0.0.1:8000/metrics"],
                           check=True,capture_output=True,timeout=15).stdout
    for secret in (marker,marker.upper(),edited,owner,friend,stranger):
        assert secret.encode() not in raw,"Search fixture marker or token leaked into service logs"
        assert secret.encode() not in metrics,"Search fixture marker or token leaked into metrics"
    assert re.search(rb'route="/api/v1/conversations/\{[^}]+\}/messages/search"',metrics),"Search metric lacked normalized route"
    assert f'/api/v1/conversations/{cid}/messages/search'.encode() not in metrics
    print("PASS: real private message search, escaped literal %, _, !, cursor, context, edit/delete, 3-user access isolation and no query leak")
    return edited
