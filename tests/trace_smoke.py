#!/usr/bin/env python3
"""Verify one real HTTP → PostgreSQL outbox → Kafka → Celery trace in local Tempo."""
import base64
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from integration_smoke import BASE, register

TEMPO=os.getenv('INSTAMAPS_TEMPO_URL','http://127.0.0.1:3200').rstrip('/')
REQUIRED={'instamaps-api','instamaps-publisher','instamaps-dispatcher','instamaps-worker'}


def resources(obj):
    if isinstance(obj,dict):
        if 'resource' in obj and ('scopeSpans' in obj or 'instrumentationLibrarySpans' in obj):
            yield obj
        else:
            for v in obj.values():yield from resources(v)
    elif isinstance(obj,list):
        for v in obj:yield from resources(v)


def spans_by_service(data):
    result={}
    for rs in resources(data):
        attrs=rs.get('resource',{}).get('attributes',[])
        service=next((a.get('value',{}).get('stringValue') for a in attrs if a.get('key')=='service.name'),None)
        if service:
            spans=[span for scope in rs.get('scopeSpans',rs.get('instrumentationLibrarySpans',[])) for span in scope.get('spans',[])]
            result.setdefault(service,[]).extend(spans)
    return result


def id_hex(value):
    if not value:return ''
    if len(value) in (16,32) and all(c in '0123456789abcdefABCDEF' for c in value):return value.lower()
    return base64.b64decode(value).hex()


def main():
    token,me,email=register('trace_owner')
    trace_id=uuid.uuid4().hex; parent=uuid.uuid4().hex[:16]
    marker='private-trace-fixture-'+uuid.uuid4().hex
    req=urllib.request.Request(BASE+'/api/v1/posts',data=json.dumps({'title':marker,'description':marker,'status':'draft','image_ids':[]}).encode(),method='POST',headers={'Authorization':'Bearer '+token,'Content-Type':'application/json','traceparent':f'00-{trace_id}-{parent}-01','baggage':f'fixture={marker}','tracestate':f'fixture={marker}'})
    with urllib.request.urlopen(req,timeout=30) as r:
        assert r.status in (200,201)
        post=json.load(r)
    assert post['status']=='draft'
    end=time.monotonic()+120;observed=set()
    while time.monotonic()<end:
        try:
            with urllib.request.urlopen(TEMPO+'/api/traces/'+trace_id,timeout=6) as response:
                document=response.read();data=json.loads(document)
        except (urllib.error.HTTPError,urllib.error.URLError,TimeoutError):
            time.sleep(2);continue
        services=spans_by_service(data);observed=set(services)
        if REQUIRED <= observed:
            # Never include private fixture titles, credentials or identity in trace data.
            for private in [marker,email,me['username'],token]:
                assert private.encode() not in document,'Sensitive value leaked into trace'
            ids={id_hex(s.get('spanId')):service for service,spans in services.items() for s in spans}
            assert all(id_hex(span.get('traceId'))==trace_id for service in REQUIRED for span in services[service]),'Trace context was broken'
            assert any(s.get('name')=='POST /api/v1/posts' and id_hex(s.get('parentSpanId'))==parent for s in services['instamaps-api']), 'HTTP route or upstream context missing'
            expected={'instamaps-publisher':('outbox.publish','instamaps-api'),'instamaps-dispatcher':('kafka.dispatch','instamaps-publisher'),'instamaps-worker':('celery.process','instamaps-dispatcher')}
            for service,(span_name,parent_service) in expected.items():
                assert any(s.get('name')==span_name and ids.get(id_hex(s.get('parentSpanId')))==parent_service for s in services[service]),f'Missing connected processing span: {service}'
            print('PASS: real end-to-end OTLP trace stored in Tempo:', sorted(REQUIRED))
            return
        time.sleep(2)
    raise AssertionError(f'Expected four connected services in trace; observed {sorted(observed)}')

if __name__=='__main__':main()
