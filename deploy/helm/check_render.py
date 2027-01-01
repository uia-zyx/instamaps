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
        spread=pod['topologySpreadConstraints'][0]
        assert spread['topologyKey']=='kubernetes.io/hostname' and spread['whenUnsatisfiable']=='ScheduleAnyway' and spread['maxSkew']==1
        assert spread['labelSelector']['matchLabels']==svc['spec']['selector']
        if component in ('backend','frontend'):
            assert container['lifecycle']['preStop']['exec']['command']==['sleep','5']
            assert pod['terminationGracePeriodSeconds']>=245
        if multi:
            assert dep['spec']['strategy']['type']=='RollingUpdate'
            assert dep['spec']['strategy']['rollingUpdate']=={'maxUnavailable':0,'maxSurge':1}
    for comp in ('backend','worker'):
        pod=workload(docs,comp); volume=next(x for x in pod['volumes'] if x['name']=='media'); assert volume['persistentVolumeClaim']['claimName']=='instamaps-media'
        mount=next(x for x in pod['containers'][0]['volumeMounts'] if x['name']=='media'); assert not bool(mount.get('readOnly',False)), 'API stages originals and worker writes normalized derivatives only on the private media PVC'
    assert docs['PersistentVolumeClaim','instamaps-media']['spec']['accessModes']==['ReadWriteMany' if multi else 'ReadWriteOnce']
    api_env=env(workload(docs,'backend')['containers'][0]); assert 'secretKeyRef' in api_env['JWT_SECRET']['valueFrom']
    assert 'secretKeyRef' in api_env['CACHE_REDIS_URL']['valueFrom']
    assert api_env['WS_CONNECTION_LIMIT']['value']=='128'
    assert 'INSTAMAPS_NATIVE_CLIENTS' not in api_env
    assert docs['Deployment','instamaps-backend']['metadata']['annotations']['instamaps.io/planned-db-connections']==('77' if multi else '23')
    worker_env=env(workload(docs,'worker')['containers'][0]); assert 'KAFKA_SASL_PASSWORD' not in worker_env and 'JWT_SECRET' not in worker_env
    publisher_env=env(workload(docs,'publisher')['containers'][0]); assert 'CELERY_BROKER_URL' not in publisher_env
    assert publisher_env['KAFKA_BOOTSTRAP_SERVERS']['value']==('instamaps-kafka:9092' if local else 'kafka.example.invalid:9094' if multi else 'kafka.example.internal:9092')
    nginx=docs['ConfigMap','instamaps-nginx']['data']['nginx.conf']; assert 'location = /api/v1/messages/ws' in nginx and 'proxy_set_header Upgrade $http_upgrade' in nginx and '$request_uri' not in nginx
    assert 'location = /metrics { return 404; }' in nginx
    assert 'location ~ ^/api/v1/conversations/[0-9]+/video-notes$' in nginx
    assert 'proxy_request_buffering off;' in nginx.split('video-notes$',1)[1].split('}',1)[0]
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
        assert api_env['DB_POOL_MAX']['value']=='10'
        for component in ('backend','frontend','worker'):
            hpa=docs['HorizontalPodAutoscaler','instamaps-'+component]['spec']
            assert hpa['minReplicas']==2 and hpa['maxReplicas']==4
            assert hpa['scaleTargetRef']['name']=='instamaps-'+component
            assert 'replicas' not in docs['Deployment','instamaps-'+component]['spec']
        for component in APP:
            assert docs['PodDisruptionBudget','instamaps-'+component]['spec']['maxUnavailable']==1
        for component in ('publisher','dispatcher'):
            assert docs['Deployment','instamaps-'+component]['spec']['replicas']==2
        assert docs['ServiceMonitor','instamaps-backend']['spec']['jobLabel']=='app.kubernetes.io/component'
        rule=docs['PrometheusRule','instamaps'];assert all('instamaps_release="instamaps"' in r['expr'] and 'instamaps_namespace="insta-test"' in r['expr'] for g in rule['spec']['groups'] for r in g['rules'])
        dashboards=docs['ConfigMap','instamaps-grafana-dashboard']['data']
        assert len([p for p in json.loads(dashboards['overview.json'])['panels'] if p['type']!='row'])==37
        assert len([p for p in json.loads(dashboards['kubernetes.json'])['panels'] if p['type']!='row'])==12
    else:
        assert workload(docs,'worker')['affinity']['podAffinity']['requiredDuringSchedulingIgnoredDuringExecution'][0]['topologyKey']=='kubernetes.io/hostname'
    return len(docs)

def check_dashboard(source,expected,scope_vars):
    dashboard=json.loads(source.read_text())
    assert len({p['id'] for p in dashboard['panels']})==len(dashboard['panels'])
    occupied=set()
    metrics=[p for p in dashboard['panels'] if p['type']!='row']
    assert len(metrics)==expected
    for panel in dashboard['panels']:
        box=panel['gridPos']
        assert 0<=box['x']<24 and box['x']+box['w']<=24 and box['y']>=0 and box['h']>0
        cells={(x,y) for x in range(box['x'],box['x']+box['w']) for y in range(box['y'],box['y']+box['h'])}
        assert not occupied.intersection(cells),panel['title']
        occupied.update(cells)
    for panel in metrics:
        assert panel['type'] in ('stat','timeseries') and panel['description'] and panel['targets']
        for target in panel['targets']:
            assert target['datasource']['uid']=='instamaps-prometheus'
            assert all(var in target['expr'] for var in scope_vars),panel['title']
            assert 'vector(0)' not in target['expr'],'missing telemetry must not be masked as zero'
    return metrics

def main():
    cli=argparse.ArgumentParser();cli.add_argument('--helm',default='helm');args=cli.parse_args()
    for values,local,multi,tracing in ((None,False,False,False),('values-local.yaml',True,False,False),('values-multinode.yaml',False,True,False),('values-tracing.yaml',False,False,True)):
        docs=render(args.helm,values); count=check(docs,local,multi,tracing)
        print(f'PASS: Helm lint/render {values or "default"}: {count} resources, selectors/probes/Secrets/PVCs checked')
    for override,substring in [('backend.replicas=2','RWO media'),('worker.replicas=2','RWO media'),('worker.autoscaling.enabled=true','RWO media'),('backend.wsConnectionLimit=513','8..512'),('backend.nativeClients=garbage','must be a boolean'),('backend.dbPoolMax=65','2..64'),('worker.concurrency=0','1..32'),('database.connectionBudget=22','planned peak connection demand'),('publisher.disruptionBudget.enabled=true','two replicas'),('ingress.enabled=true,ingress.tls.enabled=true','existing certificate Secret'),('frontend.disruptionBudget.enabled=true','two replicas'),('monitoring.prometheusRule.enabled=true','ServiceMonitor'),('monitoring.grafanaDashboard.kubernetesEnabled=true','Grafana dashboard sidecar'),('tracing.enabled=true','explicit HTTP(S)'),('tracing.enabled=true,tracing.otlpEndpoint=http://collector:4318/v1/traces','base URL'),('tracing.enabled=true,tracing.otlpEndpoint=http://collector:4318,tracing.samplerArg=2','between 0 and 1')]:
        message=run(args.helm,['template','instamaps',str(CHART),'--set',override],expect=False)
        assert substring in message, message
        print(f'PASS: rejected invalid deployment {override}')
    native=run(args.helm,['template','instamaps',str(CHART),'--set','backend.nativeClients=true'])
    native_docs={(x['kind'],x['metadata']['name']):x for x in yaml.safe_load_all(native) if x}
    assert env(workload(native_docs,'backend')['containers'][0])['INSTAMAPS_NATIVE_CLIENTS']['value']=='1'
    print('PASS: native origins opt-in reaches the API only')
    # Chart packages a copy of the visual configuration; make drift explicit.
    source=ROOT.parents[1]/'infra/grafana/dashboards/overview.json'
    assert source.read_bytes()==(CHART/'files/overview.json').read_bytes(),'Grafana dashboard copy drift'
    kube_source=ROOT.parents[1]/'infra/grafana/kubernetes-dashboard.json'
    assert kube_source.read_bytes()==(CHART/'files/kubernetes.json').read_bytes(),'Kubernetes dashboard copy drift'
    overview=check_dashboard(source,37,('${namespace:regex}','${release:regex}'))
    check_dashboard(kube_source,12,('${kube_namespace:regex}','${kube_release:regex}'))
    # Shared authoritative gauges must not add the same data once per replica.
    for panel_id in (7,8,11,12,16,35):
        panel=next(p for p in overview if p['id']==panel_id)
        for t in panel['targets']:
            if 'instamaps_worker_active_jobs' not in t['expr']:
                assert 'max' in t['expr'] and 'sum(' not in t['expr'],panel['title']
    print('PASS: identical 37-panel platform and 12-panel Kubernetes dashboard sources, layout/scope/aggregation checked')

if __name__=='__main__':main()

