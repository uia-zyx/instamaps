#!/usr/bin/env python3
"""Offline Helm template checks; not a claim of a live Kubernetes rollout."""
from pathlib import Path
import argparse
import json
import subprocess
import yaml

ROOT=Path(__file__).resolve().parent
CHART=ROOT/'instamaps'
APP=('backend','frontend','publisher','dispatcher','worker')

def run(helm,args,expect=True):
    p=subprocess.run([helm,*args],text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if expect and p.returncode:
        raise AssertionError(p.stdout+p.stderr)
    if not expect and p.returncode==0:
        raise AssertionError('Invalid template rendered successfully: '+str(args))
    return p.stdout if expect else p.stderr

def render(helm, values=None):
    suffix=['-f',str(CHART/'ci'/values)] if values else []
    run(helm,['lint',str(CHART),*suffix])
    output=run(helm,['template','instamaps',str(CHART),'--namespace','insta-test',*suffix])
    docs=[x for x in yaml.safe_load_all(output) if x]
    result={(x['kind'],x['metadata']['name']):x for x in docs}
    assert len(result)==len(docs),'duplicate resource'
    assert not any(x['kind']=='Secret' for x in docs),'chart should only reference pre-existing secrets'
    return result

def env(container):return {e['name']:e for e in container.get('env',[])}

def workload(docs,name):return docs['Deployment','instamaps-'+name]['spec']['template']['spec']

def check(docs,local=False,multi=False,tracing=False):
    for component in APP:
        pod=workload(docs,component); container=pod['containers'][0]
        assert pod['automountServiceAccountToken'] is False
        assert container['securityContext']['runAsNonRoot'] is True
        assert container['securityContext']['readOnlyRootFilesystem'] is True
        assert container['securityContext']['capabilities']['drop']==['ALL']
        assert not container['securityContext']['allowPrivilegeEscalation']
        assert all(k in container for k in ('startupProbe','readinessProbe','livenessProbe','resources'))
        assert all('hostPort' not in p for p in container['ports'])
        svc=docs['Service','instamaps-'+component]; dep=docs['Deployment','instamaps-'+component]
        assert svc['spec']['type']=='ClusterIP'
        e=env(container)
        if tracing and component!='frontend':
            assert e['OTEL_TRACES_ENABLED']['value']=='1'
            assert e['OTEL_EXPORTER_OTLP_ENDPOINT']['value']=='https://otel-collector.example.invalid:4318'
            assert e['OTEL_EXPORTER_OTLP_PROTOCOL']['value']=='http/protobuf'
            assert e['OTEL_SERVICE_NAME']['value']=='instamaps-'+('api' if component=='backend' else component)
            assert e['OTEL_TRACES_SAMPLER']['value']=='parentbased_traceidratio' and e['OTEL_TRACES_SAMPLER_ARG']['value']=='0.25'
        else:
            assert not any(k.startswith('OTEL_') for k in e), 'tracing must be explicit and frontend stays uninstrumented' 
        assert all(dep['spec']['template']['metadata']['labels'][k]==v for k,v in svc['spec']['selector'].items())
    for comp in ('backend','worker'):
        pod=workload(docs,comp); volume=next(x for x in pod['volumes'] if x['name']=='media'); assert volume['persistentVolumeClaim']['claimName']=='instamaps-media'
        mount=next(x for x in pod['containers'][0]['volumeMounts'] if x['name']=='media'); assert bool(mount.get('readOnly',False))==(comp=='worker')
    assert docs['PersistentVolumeClaim','instamaps-media']['spec']['accessModes']==['ReadWriteMany' if multi else 'ReadWriteOnce']
    api_env=env(workload(docs,'backend')['containers'][0]); assert 'secretKeyRef' in api_env['JWT_SECRET']['valueFrom']
    assert 'secretKeyRef' in api_env['CACHE_REDIS_URL']['valueFrom']
    worker_env=env(workload(docs,'worker')['containers'][0]); assert 'KAFKA_SASL_PASSWORD' not in worker_env and 'JWT_SECRET' not in worker_env
    publisher_env=env(workload(docs,'publisher')['containers'][0]); assert 'CELERY_BROKER_URL' not in publisher_env
    assert publisher_env['KAFKA_BOOTSTRAP_SERVERS']['value']==('instamaps-kafka:9092' if local else 'kafka.example.invalid:9094' if multi else 'kafka.example.internal:9092')
    nginx=docs['ConfigMap','instamaps-nginx']['data']['nginx.conf']; assert 'location = /api/v1/messages/ws' in nginx and 'proxy_set_header Upgrade $http_upgrade' in nginx and '$request_uri' not in nginx
    assert 'location = /metrics { return 404; }' in nginx
    if local:
        assert ('Job','instamaps-kafka-init-1') in docs
        for component in ('postgres','redis-broker','kafka'):
            assert ('PersistentVolumeClaim','instamaps-'+component+'-data') in docs
        cache=workload(docs,'redis-cache')['containers'][0]; broker=workload(docs,'redis-broker')['containers'][0]
        assert 'allkeys-lru' in cache['command'] and 'noeviction' in broker['command']
        assert not any(k[0]=='HorizontalPodAutoscaler' for k in docs)
    if multi:
        assert ('Ingress','instamaps') in docs and docs['Ingress','instamaps']['spec']['tls'][0]['secretName']=='instamaps-tls'
        assert api_env['INSTAMAPS_PUBLIC_ORIGIN']['value']=='https://instamaps.example.invalid'
        assert publisher_env['KAFKA_SECURITY_PROTOCOL']['value']=='SASL_SSL'
        assert 'secretKeyRef' in publisher_env['KAFKA_SASL_PASSWORD']['valueFrom']
        assert any(v.get('secret',{}).get('secretName')=='external-kafka-ca' for v in workload(docs,'publisher')['volumes'])
        assert ('HorizontalPodAutoscaler','instamaps-backend') in docs
        assert ('PodDisruptionBudget','instamaps-worker') in docs
        assert docs['ServiceMonitor','instamaps-backend']['spec']['jobLabel']=='app.kubernetes.io/component'
        rule=docs['PrometheusRule','instamaps'];assert all('instamaps_release="instamaps"' in r['expr'] and 'instamaps_namespace="insta-test"' in r['expr'] for g in rule['spec']['groups'] for r in g['rules'])
        assert len(json.loads(docs['ConfigMap','instamaps-grafana-dashboard']['data']['overview.json'])['panels'])==29
    else:
        assert workload(docs,'worker')['affinity']['podAffinity']['requiredDuringSchedulingIgnoredDuringExecution'][0]['topologyKey']=='kubernetes.io/hostname'
    return len(docs)

def main():
    cli=argparse.ArgumentParser();cli.add_argument('--helm',default='helm');args=cli.parse_args()
    for values,local,multi,tracing in ((None,False,False,False),('values-local.yaml',True,False,False),('values-multinode.yaml',False,True,False),('values-tracing.yaml',False,False,True)):
        docs=render(args.helm,values); count=check(docs,local,multi,tracing)
        print(f'PASS: Helm lint/render {values or "default"}: {count} resources, selectors/probes/Secrets/PVCs checked')
    for override,substring in [('backend.replicas=2','RWO media'),('ingress.enabled=true,ingress.tls.enabled=true','existing certificate Secret'),('frontend.disruptionBudget.enabled=true','two replicas'),('monitoring.prometheusRule.enabled=true','ServiceMonitor'),('tracing.enabled=true','explicit HTTP(S)'),('tracing.enabled=true,tracing.otlpEndpoint=http://collector:4318/v1/traces','base URL'),('tracing.enabled=true,tracing.otlpEndpoint=http://collector:4318,tracing.samplerArg=2','between 0 and 1')]:
        message=run(args.helm,['template','instamaps',str(CHART),'--set',override],expect=False)
        assert substring in message, message
        print(f'PASS: rejected invalid deployment {override}')
    # Chart packages a copy of the visual configuration; make drift explicit.
    source=ROOT.parents[1]/'infra/grafana/dashboards/overview.json'
    assert source.read_bytes()==(CHART/'files/overview.json').read_bytes(),'Grafana dashboard copy drift'
    print('PASS: identical 29-panel Grafana dashboard source')

if __name__=='__main__':main()
