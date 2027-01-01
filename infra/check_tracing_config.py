#!/usr/bin/env python3
"""Verify local trace topology and safe defaults. Optional native image schema validation."""
from pathlib import Path
import argparse
import json
import re
import subprocess
import yaml

ROOT=Path(__file__).resolve().parent.parent

def load(name):return yaml.safe_load((ROOT/name).read_text())

def check():
    compose=load('docker-compose.yml'); services=compose['services']
    for component in ('backend','publisher','dispatcher','worker'):
        env=services[component]['environment']
        assert env['OTEL_TRACES_ENABLED']=='${OTEL_TRACES_ENABLED:-0}'
        assert env['OTEL_EXPORTER_OTLP_ENDPOINT']=='http://otel-collector:4318'
        assert env['OTEL_EXPORTER_OTLP_PROTOCOL']=='http/protobuf'
        assert env['OTEL_SERVICE_NAME']=='instamaps-'+('api' if component=='backend' else component)
    for component in ('otel-collector','tempo','tempo-init'):
        assert 'monitoring' in services[component]['profiles']
    assert services['otel-collector']['image']=='otel/opentelemetry-collector-contrib:0.126.0@sha256:973747f78266a8ffec428417727e6b704559e9a30e4be8c1cca2899facd68689'
    assert services['tempo-init']['image']==services['tempo']['image']
    assert services['tempo']['image']=='grafana/tempo:2.7.2@sha256:4b0277a9b572a4b1fa43b01468e58911ec214dd69d033f2cd476596d14de9fe3'
    assert 'ports' not in services['otel-collector'] and 'ports' not in services['tempo-init']
    assert services['tempo']['ports']==['127.0.0.1:${TEMPO_PORT:-3200}:3200']
    assert services['tempo']['mem_limit'] and services['otel-collector']['mem_limit']
    v=load('infra/otel/collector.yml'); pipeline=v['service']['pipelines'];assert set(pipeline)=={'traces'}
    assert pipeline['traces']['processors']==['memory_limiter','transform/privacy','batch']
    assert set(v['receivers']['otlp']['protocols'])=={'http'}
    assert v['receivers']['otlp']['protocols']['http']['max_request_body_size']<=2*1024*1024
    assert set(v['exporters'])=={'otlp/tempo'} and v['exporters']['otlp/tempo']['endpoint']=='tempo:4317'
    privacy=v['processors']['transform/privacy'];assert privacy['error_mode']=='propagate'
    allow=next(x for x in privacy['trace_statements'] if x.startswith('keep_keys(span.attributes'))
    assert 'http.route' in allow and 'instamaps.event_type' in allow and 'instamaps.outcome' in allow
    assert not any(k in allow for k in ('url.full','http.target','db.statement','authorization','user.id','messaging.message.id'))
    name_rule=next(x for x in privacy['trace_statements'] if x.startswith('set(span.name'))
    regex=name_rule.split('IsMatch(span.name, "')[1].split('")')[0]
    for name in ('POST /api/v1/posts','GET /api/v1/posts/{id}','outbox.publish','outbox.replay','kafka.dispatch','celery.recover','celery.process'):assert re.match(regex,name)
    for name in ('GET /api/v1/posts/12345','GET /api/v1/posts?q=private','secret message text'):assert not re.match(regex,name)
    t=load('infra/tempo/tempo.yml');assert t['storage']['trace']['backend']=='local' and t['compactor']['compaction']['block_retention']=='24h'
    assert t['usage_report']['reporting_enabled'] is False
    assert t['overrides']['defaults']['global']['max_bytes_per_trace']==524288
    ds=load('infra/grafana/provisioning/datasources/tempo.yml')['datasources'][0];assert ds['uid']=='instamaps-tempo' and ds['url']=='http://tempo:3200'
    dash=json.loads((ROOT/'infra/grafana/dashboards/traces-health.json').read_text());assert len(dash['panels'])==6
    jobs={j['job_name'] for j in load('infra/prometheus/prometheus.yml')['scrape_configs']};assert {'otel-collector','tempo'}<=jobs
    print('PASS: trace topology, disabled defaults, names, bounded config, privacy rules, scrape and datasource wiring')

def native():
    cmd=['docker','compose','--profile','monitoring','run','--rm','--no-deps']
    for args in (['otel-collector','validate','--config=/etc/otelcol-contrib/config.yml'],['tempo','-config.file=/etc/tempo.yml','-config.verify=true']):
        subprocess.run([*cmd,*args],cwd=ROOT,check=True)
    print('PASS: pinned Collector and Tempo native config validation in Docker')

if __name__=='__main__':
    cli=argparse.ArgumentParser();cli.add_argument('--docker',action='store_true',help='also run the actual pinned image configuration validators');args=cli.parse_args();check()
    if args.docker:native()
