# Optional distributed tracing

Prometheus metrics and existing JSON logs remain independent of OpenTelemetry.
With no opt-in environment variable the API exports no trace data and writes a NULL
outbox traceparent. There is no requirement to run a collector for normal operation.

To enable the actual OpenTelemetry Rust SDK and OTLP/HTTP protobuf exporter:

```dotenv
OTEL_TRACES_ENABLED=1
OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318
OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
OTEL_TRACES_SAMPLER=parentbased_traceidratio
OTEL_TRACES_SAMPLER_ARG=0.1
```

The generic OTLP endpoint is a base URL; `/v1/traces` is appended. The optional
`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` is an exact signal-specific override.
If omitted when enabled, the standard local HTTP endpoint is used. HTTP(S) only,
no URL userinfo/query; the HTTP client does not follow redirects or use proxy
environment variables. Invalid configuration disables trace export without
preventing API startup. Collector/network outages do not block requests: a
background batch processor has a fixed queue of 1024 spans, batch size 128,
2-second scheduling delay and 3-second HTTP timeout (2-second connection
timeout). When saturated, telemetry may be dropped; canonical database writes
and application responses do not depend on export success.

Sampler names: `parentbased_traceidratio` (default), `parentbased_always_on`,
`parentbased_always_off`, `traceidratio`, `always_on`, `always_off`.
The ratio is between 0 and 1 (default 0.1). The default parent-based sampler
honors a sampled upstream context. Use a public gateway policy to reject or
strip untrusted incoming trace context if external senders must not be able to
request sampling. Force sampling only in bounded diagnostic environments.

## Privacy and propagation

Resource name: `instamaps-api` (no arbitrary environment resource attributes).
Only explicitly instrumented HTTP request server spans are exported.
Names use the static route template, e.g. `POST /api/v1/posts` or
`GET /api/v1/posts/{id}`; unmatched requests use a fixed `unmatched` label.
Method, route, HTTP status code, and a static `http_5xx` error type are the
only application span attributes. Health/readiness and internal Prometheus
scrapes are not traced. Raw URLs, query strings, bodies, headers, credentials,
emails, usernames, database IDs, arbitrary library spans and error messages
are never sent by the API tracing layer.

The incoming W3C header is accepted only when there is exactly one canonical
version-00 ASCII value:

```
00-0123456789abcdef0123456789abcdef-0123456789abcdef-01
```

Trace/span IDs must be nonzero lowercase hex, flags only `00` or `01`. Invalid
or duplicate values are ignored and a new root context is used. No baggage or
tracestate is extracted. The gateway's bounded hex/UUID request ID is logged
only for correlation (invalid/missing IDs are replaced with a generated ID);
it is not a trace attribute or metric label. The API returns `X-Request-ID`
and can use the trace ID in its debug/failure log without leaking request content.

Migration `0007_outbox_trace.sql` adds nullable
`public.instamaps_outbox.traceparent` with the same canonical check. The Rust
server inserts the active request's context with the event row transactionally;
the existing JSON event payload does not change. The publisher and consumers
may continue that trace via the standard Kafka/Celery `traceparent` header.
Neither trace nor header is required for delivery. Unsampled valid contexts
can be carried without exporting spans; no context is synthesized when
instrumentation is disabled.

On graceful shutdown, the API attempts a bounded four-second trace provider
shutdown. Abrupt process termination or an unavailable collector may lose
unsent telemetry, not database events. Keep collector/Tempo private and
configure appropriate network/retention policies.

## Verification

Rust unit tests check canonical W3C parsing/formatting, rejection of duplicate
headers, ignored tracestate/baggage, bounded request IDs and a real SDK +
tracing bridge parent-context/sampling test without a collector. The repository
integration suite with actual Collector and Tempo is responsible for proving
that a sampled HTTP trace reaches the transactional publisher, dispatcher and
worker, and that no private fields appear in the resulting trace.
