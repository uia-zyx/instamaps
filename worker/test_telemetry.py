"""Pure context tests plus a real SDK in-memory parent-link test (no external collector)."""
import os
import unittest
from unittest.mock import patch

import telemetry as t

PARENT='00-0123456789abcdef0123456789abcdef-0123456789abcdef-01'
UNSAMPLED=PARENT[:-2]+'00'


class TelemetryTests(unittest.TestCase):
    def test_strict_traceparent(self):
        self.assertEqual(t.canonical_traceparent(PARENT),PARENT)
        self.assertEqual(t.canonical_traceparent(PARENT.encode('ascii')),PARENT)
        self.assertEqual(t.canonical_traceparent(UNSAMPLED),UNSAMPLED)
        for bad in [None,123,'',PARENT+'\n',' '+PARENT,PARENT.upper(),PARENT[:-2]+'02',
                    PARENT[:-2]+'ff','01'+PARENT[2:],'00-'+'0'*32+PARENT[35:],
                    PARENT[:36]+'0'*16+PARENT[52:],b'x'*54+b'\xff',PARENT+'-00']:
            with self.subTest(value=bad):
                self.assertIsNone(t.canonical_traceparent(bad))

    def test_headers_are_single_and_only_canonical_context_is_forwarded(self):
        self.assertEqual(t.traceparent_from_headers([('traceparent',PARENT.encode()),('baggage',b'ignore')]),PARENT)
        self.assertEqual(t.traceparent_from_headers({'traceparent':PARENT,'authorization':'ignore'}),PARENT)
        for bad in [[('traceparent',PARENT),('traceparent',PARENT)],
                    {'Traceparent':PARENT}, [('TraceParent',PARENT),('traceparent',PARENT)],
                    [('traceparent','invalid')], [('traceparent',PARENT)]+[('other','ignore')]*64,
                    ['wrong shape'],None,123]:
            with self.subTest(value=bad):
                self.assertIsNone(t.traceparent_from_headers(bad))
        self.assertEqual(t.kafka_trace_headers(PARENT),[('traceparent',PARENT.encode('ascii'))])
        self.assertEqual(t.celery_trace_headers(PARENT),{'traceparent':PARENT})
        self.assertEqual(t.kafka_trace_headers('invalid'),[])
        self.assertEqual(t.celery_trace_headers('invalid'),{})

    def test_endpoint_validation(self):
        self.assertEqual(t._otlp_endpoint('http://otel-collector:4318'),'http://otel-collector:4318/v1/traces')
        self.assertEqual(t._otlp_endpoint('https://otel.example/otlp/'),'https://otel.example/otlp/v1/traces')
        self.assertEqual(t._otlp_endpoint('http://otel-collector:4318/v1/traces'),'http://otel-collector:4318/v1/traces')
        for bad in ['', 'ftp://collector','http://name:secret@collector:4318','http://collector?token=secret','http://collector#secret','http://collector:bad','http:///',' http://collector','http://collector\n']:
            self.assertIsNone(t._otlp_endpoint(bad))

    def test_disabled_and_invalid_config_never_blocks(self):
        with patch.object(t,'_configured',False),patch.object(t,'_tracer',None),patch.dict(os.environ,{},clear=True):
            self.assertFalse(t.configure_tracing('instamaps-worker'))
            self.assertIsNone(t._tracer)
        with patch.object(t,'_configured',False),patch.object(t,'_tracer',None),patch.dict(os.environ,{'OTEL_TRACES_ENABLED':'1','OTEL_EXPORTER_OTLP_ENDPOINT':'http://name:secret@collector'},clear=True):
            with self.assertLogs('telemetry',level='WARNING') as logs:
                self.assertFalse(t.configure_tracing('instamaps-worker'))
            self.assertNotIn('secret',str(logs.output))
            self.assertNotIn('collector:4318',str(logs.output))

    def test_disabled_and_instrumentation_failure_are_transparent(self):
        with patch.object(t,'_tracer',None):
            with t.trace_span('outbox.publish',PARENT,'post.created') as span:
                self.assertEqual(span.traceparent,PARENT)
                span.outcome('success')
            with t.trace_span('outbox.publish','invalid') as span:
                self.assertIsNone(span.traceparent)
            with self.assertRaisesRegex(ValueError,'business exception'):
                with t.trace_span('celery.process',PARENT):
                    raise ValueError('business exception')
        from unittest.mock import Mock
        tracer=Mock(); tracer.start_span.side_effect=RuntimeError('private exception')
        with patch.object(t,'_tracer',tracer):
            with t.trace_span('outbox.publish',PARENT) as span:
                self.assertEqual(span.traceparent,PARENT)

    def test_real_sdk_keeps_trace_and_parent_links_without_private_attributes(self):
        try:
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import SimpleSpanProcessor
            from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        except ImportError:
            self.skipTest('SDK absent in this lightweight local environment; Docker requirements install it')
        trace_id=int(PARENT.split('-')[1],16)
        remote_span_id=int(PARENT.split('-')[2],16)
        exported=[]
        previous=PARENT
        for service,name in [('instamaps-publisher','outbox.publish'),('instamaps-dispatcher','kafka.dispatch'),('instamaps-worker','celery.process')]:
            exporter=InMemorySpanExporter()
            provider=TracerProvider(resource=Resource({'service.name':service}),shutdown_on_exit=False)
            provider.add_span_processor(SimpleSpanProcessor(exporter))
            with patch.object(t,'_tracer',provider.get_tracer('test')):
                with t.trace_span(name,previous,'post.created') as span:
                    own=span.traceparent
                    span.outcome('success')
                    # Even unknown future values are bounded instead of emitted verbatim.
                    span.event_type('private-event-body')
                    span.outcome('private-exception')
            finished=exporter.get_finished_spans()
            self.assertEqual(len(finished),1)
            item=finished[0]
            self.assertEqual(item.context.trace_id,trace_id)
            self.assertEqual(item.parent.span_id,remote_span_id)
            self.assertEqual(item.resource.attributes,{'service.name':service})
            self.assertEqual(item.name,name)
            self.assertEqual(item.attributes['instamaps.event_type'],'unknown')
            self.assertEqual(item.attributes['instamaps.outcome'],'error')
            self.assertEqual(set(item.attributes),{'instamaps.operation','messaging.system','messaging.operation.type','instamaps.event_type','instamaps.outcome'})
            self.assertFalse(item.events)
            self.assertIsNone(item.status.description)
            self.assertNotIn('private',repr(item.attributes))
            self.assertEqual(t.canonical_traceparent(own),own)
            self.assertEqual(int(own.split('-')[2],16),item.context.span_id)
            exported.append(item)
            remote_span_id=item.context.span_id
            previous=own
            provider.shutdown()
        self.assertEqual(len(exported),3)


if __name__=='__main__':unittest.main()
