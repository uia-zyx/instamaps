"""Optional, bounded OpenTelemetry spans. The durable event pipeline never depends on OTLP.

Only canonical W3C version-00 traceparent is accepted and forwarded; event bodies,
account/event IDs, arbitrary headers, URLs, exception messages and baggage are never
added to spans. No automatic instrumentation or environment resource detection.
"""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
import logging
import os
import re
from urllib.parse import urlsplit

from domain import EVENT_TYPES

_LOG = logging.getLogger('telemetry')
_TRACEPARENT = re.compile(r'00-([0-9a-f]{32})-([0-9a-f]{16})-(00|01)\Z')
_SERVICES = frozenset({'instamaps-publisher','instamaps-dispatcher','instamaps-worker'})
_SPANS = {
    'outbox.publish': ('kafka','send'),
    'outbox.replay': ('kafka','send'),
    'kafka.dispatch': ('kafka','process'),
    'celery.recover': ('celery','send'),
    'celery.process': ('celery','process'),
}
_OUTCOMES = frozenset({'success','invalid','duplicate','succeeded','retrying','failed','infrastructure_retry','error'})
_provider = None
_tracer = None
_configured = False


def canonical_traceparent(raw: object) -> str | None:
    """Strictly validate one version-00 lower-case trace context; no zero IDs/reserved flags."""
    if isinstance(raw,bytes):
        if len(raw)!=55:
            return None
        try:
            raw=raw.decode('ascii')
        except UnicodeError:
            return None
    if not isinstance(raw,str) or len(raw)!=55:
        return None
    match=_TRACEPARENT.fullmatch(raw)
    if match is None or match[1]=='0'*32 or match[2]=='0'*16:
        return None
    return raw


def traceparent_from_headers(headers: object) -> str | None:
    """Read Kafka lists or Celery mappings without accepting ambiguous duplicate keys."""
    if headers is None:
        return None
    try:
        pairs = headers.items() if isinstance(headers,Mapping) else iter(headers)
        found=None
        seen=False
        for index,pair in enumerate(pairs):
            if index>=64 or not isinstance(pair,(tuple,list)) or len(pair)!=2:
                return None
            name,value=pair
            if not isinstance(name,str) or name.lower()!='traceparent':
                continue
            if seen or name!='traceparent':
                return None
            seen=True
            found=canonical_traceparent(value)
            if found is None:
                return None
        return found
    except Exception:
        # Tracing is optional; unusual broker metadata must never poison delivery.
        return None


def kafka_trace_headers(traceparent: object) -> list[tuple[str,bytes]]:
    valid=canonical_traceparent(traceparent)
    return [('traceparent',valid.encode('ascii'))] if valid else []


def celery_trace_headers(traceparent: object) -> dict[str,str]:
    valid=canonical_traceparent(traceparent)
    return {'traceparent':valid} if valid else {}


def _otlp_endpoint(raw: str) -> str | None:
    # Endpoint is administrator configuration, never a request/event value. No embedded
    # credentials or query/fragment; standard OTLP HTTP/protobuf suffix only.
    if not raw or any(c.isspace() or ord(c)<32 for c in raw):
        return None
    try:
        parts=urlsplit(raw)
        if parts.scheme not in ('http','https') or not parts.hostname or parts.username is not None or parts.password is not None or parts.query or parts.fragment:
            return None
        _=parts.port
    except ValueError:
        return None
    base=raw.rstrip('/')
    return base if base.endswith('/v1/traces') else base+'/v1/traces'


def configure_tracing(service_name: str) -> bool:
    """Called once at service startup; create only an explicit, local trace provider.

    Export work is by a bounded daemon BatchSpanProcessor, not by the event thread.
    No blocking flush/shutdown is attached to processing or process termination. Telemetry
    loss, unavailable dependencies and collector failures do not affect Kafka/SQL/Celery.
    """
    global _provider,_tracer,_configured
    if _configured:
        return _tracer is not None
    _configured=True
    if os.environ.get('OTEL_TRACES_ENABLED')!='1':
        return False
    if service_name not in _SERVICES or os.environ.get('OTEL_EXPORTER_OTLP_PROTOCOL','http/protobuf')!='http/protobuf':
        _LOG.warning('OpenTelemetry disabled: unsupported service or protocol')
        return False
    endpoint=_otlp_endpoint(os.environ.get('OTEL_EXPORTER_OTLP_ENDPOINT',''))
    if endpoint is None:
        _LOG.warning('OpenTelemetry disabled: invalid collector endpoint')
        return False
    try:
        # Suppress third-party transport diagnostics (some contain URLs or response text).
        for name in ('opentelemetry','urllib3.connectionpool','requests'):
            logger=logging.getLogger(name)
            logger.addHandler(logging.NullHandler())
            logger.propagate=False
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.sampling import ALWAYS_ON, ParentBased
        # Resource constructor does not run process/cloud/environment detectors; credentials,
        # hostnames, arguments and arbitrary resource attributes do not enter telemetry.
        provider=TracerProvider(resource=Resource({'service.name':service_name}),
                                sampler=ParentBased(ALWAYS_ON),shutdown_on_exit=False)
        provider.add_span_processor(BatchSpanProcessor(
            OTLPSpanExporter(endpoint=endpoint,timeout=2),max_queue_size=256,
            max_export_batch_size=32,schedule_delay_millis=500,export_timeout_millis=2000))
        tracer=provider.get_tracer('instamaps.pipeline')
        _provider=provider
        _tracer=tracer
        return True
    except Exception:
        _LOG.warning('OpenTelemetry unavailable; processing continues')
        return False


class PipelineSpan:
    """Limited interface prevents callers from accidentally adding arbitrary attributes."""
    def __init__(self,parent: str | None):
        self.traceparent=canonical_traceparent(parent)
        self._span=None

    def _attribute(self,name:str,value:str) -> None:
        if self._span is not None:
            try:
                self._span.set_attribute(name,value)
            except Exception:
                pass

    def event_type(self,value:object) -> None:
        self._attribute('instamaps.event_type',value if isinstance(value,str) and value in EVENT_TYPES else 'unknown')

    def outcome(self,value:object) -> None:
        outcome=value if isinstance(value,str) and value in _OUTCOMES else 'error'
        self._attribute('instamaps.outcome',outcome)
        if outcome in ('failed','infrastructure_retry','error') and self._span is not None:
            try:
                from opentelemetry.trace import Status, StatusCode
                self._span.set_status(Status(StatusCode.ERROR))
            except Exception:
                pass


@contextmanager
def trace_span(name:str,parent:object=None,event_type:object=None):
    """Never record_exception or attach ambient context; skip failed instrumentation.

    On disabled/unavailable SDK, preserve a validated incoming traceparent without
    creating or exporting a span. Context propagation itself is just broker metadata.
    """
    handle=PipelineSpan(canonical_traceparent(parent))
    if _tracer is not None and name in _SPANS:
        try:
            from opentelemetry import trace
            from opentelemetry.context import Context
            context=Context()
            if handle.traceparent:
                _,trace_id,span_id,flags=handle.traceparent.split('-')
                remote=trace.SpanContext(trace_id=int(trace_id,16),span_id=int(span_id,16),
                                         is_remote=True,trace_flags=trace.TraceFlags(int(flags,16)),
                                         trace_state=trace.TraceState())
                context=trace.set_span_in_context(trace.NonRecordingSpan(remote),context)
            kind=trace.SpanKind.PRODUCER if _SPANS[name][1]=='send' else trace.SpanKind.CONSUMER
            handle._span=_tracer.start_span(name,context=context,kind=kind)
            handle._attribute('instamaps.operation',name)
            handle._attribute('messaging.system',_SPANS[name][0])
            handle._attribute('messaging.operation.type',_SPANS[name][1])
            context=handle._span.get_span_context()
            if context.is_valid:
                own=canonical_traceparent(f'00-{context.trace_id:032x}-{context.span_id:016x}-{int(context.trace_flags)&1:02x}')
                if own:
                    handle.traceparent=own
        except Exception:
            # Keep original context and continue even if the SDK partially failed.
            pass
    if event_type is not None:
        handle.event_type(event_type)
    try:
        yield handle
    finally:
        if handle._span is not None:
            try:
                handle._span.end()
            except Exception:
                pass
