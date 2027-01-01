#!/usr/bin/env python3
"""Verify one real HTTP → PostgreSQL outbox → Kafka → Celery trace in local Tempo."""
import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from integration_smoke import BASE, register, sql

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


def collector_canary():
    """Distinct synthetic diagnostic verifies collector-to-Tempo before SDK propagation."""
    trace_id=uuid.uuid4().hex; span_id=uuid.uuid4().hex[:16]
    now=time.time_ns()
    body=json.dumps({"resourceSpans":[{"resource":{"attributes":[{"key":"service.name","value":{"stringValue":"instamaps-diagnostic"}}]},"scopeSpans":[{"scope":{"name":"ci.transport"},"spans":[{"traceId":trace_id,"spanId":span_id,"name":"instamaps.operation","kind":1,"startTimeUnixNano":str(now),"endTimeUnixNano":str(now+1000000),"status":{"code":1}}]}]}]})
    code="import urllib.request,sys; req=urllib.request.Request('http://otel-collector:4318/v1/traces',data=sys.stdin.buffer.read(),headers={'Content-Type':'application/json'},method='POST'); print(urllib.request.urlopen(req,timeout=10).status)"
    result=subprocess.run(['docker','compose','exec','-T','publisher','python','-c',code],input=body,text=True,capture_output=True,timeout=20,check=True)
    assert result.stdout.strip()=='200','Collector rejected synthetic trace'
    deadline=time.monotonic()+35
    while time.monotonic()<deadline:
        try:
            with urllib.request.urlopen(TEMPO+'/api/traces/'+trace_id,timeout=5) as response:
                services=spans_by_service(json.load(response))
            if 'instamaps-diagnostic' in services:
                print('PASS: independent synthetic OTLP collector → Tempo transport')
                return
        except (urllib.error.HTTPError,urllib.error.URLError,TimeoutError):
            pass
        time.sleep(2)
    raise AssertionError('Collector accepted synthetic trace but Tempo did not return it')

def main():
    collector_canary()
    token,me,email=register('trace_owner')
    trace_id=uuid.uuid4().hex; parent=uuid.uuid4().hex[:16]
    marker='private-trace-fixture-'+uuid.uuid4().hex
    req=urllib.request.Request(BASE+'/api/v1/posts',data=json.dumps({'title':marker,'description':marker,'status':'draft','image_ids':[]}).encode(),method='POST',headers={'Authorization':'Bearer '+token,'Content-Type':'application/json','traceparent':f'00-{trace_id}-{parent}-01','baggage':f'fixture={marker}','tracestate':f'fixture={marker}'})
    with urllib.request.urlopen(req,timeout=30) as r:
        assert r.status in (200,201)
        post=json.load(r)
    assert post['status']=='draft'
    post_id=int(post['id'])
    # Verify the exact sampled W3C ID at the durable boundary before waiting for
    # export; report only boolean state, never fixture content or credentials.
    for service in ('backend','publisher','dispatcher','worker'):
        enabled=subprocess.run(['docker','compose','exec','-T',service,'printenv','OTEL_TRACES_ENABLED'],capture_output=True,text=True,check=True,timeout=10).stdout.strip()
        assert enabled=='1',f'Tracing is not enabled in {service}'
    condition=f"topic='post.created' AND payload->>'post_id'='{post_id}'"
    boundary=sql(f"SELECT count(*)||'|'||count(traceparent)||'|'||count(*) FILTER(WHERE substring(traceparent from 4 for 32)='{trace_id}')||'|'||count(*) FILTER(WHERE right(traceparent,2)='01') FROM public.instamaps_outbox WHERE {condition}")
    print('Outbox diagnostic counts (rows/context/matching ID/sampled):',boundary)
    assert boundary=='1|1|1|1','Expected sampled HTTP context absent from durable outbox' 
    print('PASS: HTTP trace context stored in transactional outbox')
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
    receipts=sql(f"SELECT coalesce(bool_and(substring(j.traceparent from 4 for 32)='{trace_id}'),false) FROM public.instamaps_event_jobs j JOIN public.instamaps_outbox o ON j.event_id=o.id WHERE o.topic='post.created' AND o.payload->>'post_id'='{post_id}'")
    print('Trace export diagnosis: durable dispatch context matched =',receipts=='t')
    # Read aggregate collector counters without logging trace data or secrets.
    code="import urllib.request; t=urllib.request.urlopen('http://otel-collector:8888/metrics',timeout=5).read().decode(); print(chr(10).join(x for x in t.splitlines() if not x.startswith('#') and any(v in x for v in ('accepted_spans','refused_spans','sent_spans','send_failed_spans'))))"
    proc=subprocess.run(['docker','compose','exec','-T','publisher','python','-c',code],capture_output=True,text=True,timeout=15)
    print(proc.stdout[:5000])
    raise AssertionError(f'Expected four connected services in trace; observed {sorted(observed)}')

if __name__=='__main__':main()
