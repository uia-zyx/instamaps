# Local event infrastructure and monitoring

The default stack is a local, single-node development/portfolio deployment. Only Nginx (127.0.0.1:8080) is published. With the optional monitoring profile, Grafana (127.0.0.1:3000), Prometheus (127.0.0.1:9090), and Tempo query (127.0.0.1:3200) are also published. PostgreSQL, Redis, Kafka, exporters, and the raw Rust API have no host port bindings. No public image, database, broker, or account is provisioned. The old Compose PostgreSQL 15 and MinIO volumes are not mounted or removed; the v3 stack uses separately named volumes and PostgreSQL/PostGIS 16. Existing content needs an explicit export/import; starting v3 does not migrate it or destroy it.

## Start

```sh
python infra/setup-env.py
# Existing .env is never overwritten. Fill missing values according to .env.example.
docker compose up -d --build --wait --wait-timeout 240
# Optional observability stack (can also be enabled at initial startup):
docker compose --profile monitoring up -d --wait --wait-timeout 240
```

Open `http://127.0.0.1:8080`. Grafana login is `admin`, password is `GRAFANA_ADMIN_PASSWORD` in the generated local `.env`. The dashboard **InstaMaps · Platform overview** is provisioned automatically. The 29 charts scrape real values; missing values before traffic/consumer assignment are not fabricated. Prometheus evaluates local alert rules for availability, API 5xx, outbox age, queued/replayed jobs, durable failures, dead letters and Kafka lag, cache errors and messaging listener availability. Rules appear in the Prometheus alerts page; no external alert-delivery integration or full host/container profiler is included.

## Event delivery and failure modes

* The Rust API persists the event UUID and sanitized payload with the business operation in the same PostgreSQL transaction (`public.instamaps_outbox`). Allowed event types: `media.uploaded`, `post.created`, `post.updated`, `post.deleted`. No user passwords, tokens, private text, or raw image bytes go into Kafka. The publisher validates its row id, topic and payload, strips unexpected fields, and only sets `published_at` after acknowledged Kafka delivery.
* Topic `instamaps.events.v1`: 3 partitions, aggregate id as key, one local KRaft broker. The dispatcher group is `instamaps-celery-v1`; it persists an idempotent SQL receipt before sending a Celery task to Redis, then commits the Kafka offset only after successful handoff. Invalid or conflicting Kafka messages are quarantined using only their broker coordinates, payload hash and error class; malformed outbox rows are quarantined without sending them.
* Celery uses JSON and a bounded thread pool (default 2), late acknowledgement, low prefetch, durable Redis AOF, and retries with backoff. Each task row is locked until the result and side effect commit together. Terminal rows are no-ops on duplicate delivery. Media analysis reads an authorized, already-sanitized JPEG from a read-only shared volume, records width, height, file bytes and sampled mean RGB. Post processing builds a PostgreSQL full-text/tag projection of **current published** rows, removing rows when the post is hidden or deleted and never replaying stale text. Any future API reading the asynchronous search projection must still join/check current post publication and ownership rules, since events are eventually consistent.
* This is **at-least-once delivery with idempotent database effects**, not a cross-broker exactly-once protocol. Kafka can replay before `published_at` commits, and Redis AOF every second can lose an acknowledged task during power loss. A reconciliation loop re-enqueues stale nonterminal durable receipts after 10 minutes (up to 10 per 30-second pass; running locked rows skipped). The publisher also replays missing receipts after ten minutes, at most three times per event (one replay per 15-second pass); exhausted recovery is visible in metrics, not silently reported as a successful job. Deterministic processing errors transition to durable `failed` after five recorded attempts. Transient DB/broker problems retry with bounded delays.
* The SQL event receipt table and Kafka log are not cleaned by a destructive default job: PostgreSQL receipts/outbox/projection persist across restarts. Kafka retention is 7 days and 256 MiB per partition; capacity planning, archiving, backup and recovery policy are required for long-running production use.

## Inspect / test

```sh
docker compose ps
docker compose logs --tail=100 backend publisher dispatcher worker
docker compose run --rm --no-deps worker python -m unittest -v test_domain test_pipeline
docker compose exec postgres psql -U instamaps -d instamaps -c \
  'SELECT status,event_type,count(*) FROM public.instamaps_event_jobs GROUP BY status,event_type;'
docker compose exec postgres psql -U instamaps -d instamaps -c \
  'SELECT count(*) FROM public.instamaps_outbox WHERE published_at IS NULL;'
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --describe --group instamaps-celery-v1
```

API health: `http://127.0.0.1:8080/health/live`, `/health/ready`; raw `/metrics` is internal. Metrics endpoints: backend `:8000/metrics`, publisher `:9100/metrics`, dispatcher `:9101/metrics`, worker `:9102/metrics`. Prometheus also scrapes PostgreSQL, Redis and Kafka exporters internally. Password generation is create-only with random hex values, and the dedicated exporter role has `pg_monitor` rather than database administrator credentials. Do not rotate credentials in `.env` alone once a database volume has initialized. The PostgreSQL user used by the local API can initialize its schema; a public deployment should split schema migration and runtime roles, use a TLS-enabled authenticated gateway/broker/Redis, durable backups and secret management rather than this local topology. Nginx limits login/register requests per client IP and keeps other feed/map queries unrestricted; configured public ingress must supply trusted client-IP information separately.

Stopping with `docker compose down` preserves data. Do not use `down -v` unless you explicitly intend to delete these v3 volumes.

References for pinned configuration: [Apache Kafka 3.9 Docker](https://kafka.apache.org/39/getting-started/docker/), [Celery configuration](https://docs.celeryq.dev/en/stable/userguide/configuration.html), [PostGIS Docker](https://github.com/postgis/docker-postgis), [Prometheus PostgreSQL exporter](https://github.com/prometheus-community/postgres_exporter), [Kafka exporter](https://github.com/danielqsj/kafka_exporter), and [Redis exporter](https://github.com/oliver006/redis_exporter).

## Application cache and realtime messages

The `cache` Redis container is separate from the durable Celery `redis` broker. It has no persistent queue/volume, a bounded `CACHE_MAXMEMORY` (default 128mb), `allkeys-lru`, no AOF and no snapshots. API `CACHE_REDIS_URL` defaults to this local instance; set an explicit empty value in `.env` to disable the application cache. `CACHE_TTL_SECONDS` defaults to 30. A cache outage falls back to SQL; no broker task can be evicted by application caching. The `cache-exporter` scrapes this instance separately. Prometheus and Grafana expose active cache operation results, latency, hit fraction, storage outcomes and cache Redis memory/eviction rates, not fabricated zero values during outages.

The same-origin Nginx route `/api/v1/messages/ws` forwards the WebSocket Upgrade and preserves Host/port. Use first-frame authentication; URL query tokens must not be used. The gateway logs structured JSON access metadata with request IDs, not request bodies, query strings, credentials or message contents. For an external TLS reverse proxy, set exact `INSTAMAPS_PUBLIC_ORIGIN` so the backend checks WebSocket Origin against the intended website. The dashboards report actual WebSocket connection, authenticated count, PostgreSQL listener, event, resync and rejection metrics. Prometheus/Grafana metrics and request IDs alone are not distributed tracing. The optional OpenTelemetry path below exports actual spans.

For Kubernetes deployment (external managed DB/broker/cache or optional local kind/minikube dependencies), see [the Helm chart](../deploy/helm/instamaps/README.md). Chart rendering and linting are offline; no public cluster or paid infrastructure is provisioned.

## Distributed traces (opt-in, local monitoring profile)

The `monitoring` profile includes pinned OpenTelemetry Collector Contrib 0.126.0 and Grafana Tempo 2.7.2. The normal stack and monitoring stack both keep the application SDK exporters **disabled unless `OTEL_TRACES_ENABLED=1` is explicit**. To enable them for local diagnosis, run from the repository root:

```sh
OTEL_TRACES_ENABLED=1 docker compose --profile monitoring up -d --build --wait --wait-timeout 240
# In PowerShell: $env:OTEL_TRACES_ENABLED='1'; docker compose --profile monitoring up -d --build --wait --wait-timeout 240
curl -f http://127.0.0.1:3200/ready
```

Rust API (`instamaps-api`), outbox publisher (`instamaps-publisher`), Kafka dispatcher (`instamaps-dispatcher`) and Celery worker (`instamaps-worker`) emit sampled spans using HTTP/protobuf OTLP to the private Compose service `http://otel-collector:4318/v1/traces`. The collector batches and sanitizes traces, and sends them only to the local Tempo receiver `tempo:4317`. Ingest, collector health and metrics ports remain private; the only additional host port is **127.0.0.1:3200** for Tempo queries. Grafana provisions the `InstaMaps Tempo` datasource (UID `instamaps-tempo`), so Explore can open trace IDs; the `Trace pipeline health` dashboard adds six real collector/Tempo metric panels alongside the existing 29-panel platform dashboard. Query and pipeline metrics are available after actual traffic/scrape, not simulated data.

The W3C `traceparent` is stored in a separate nullable column of the transactional SQL outbox, not the business JSON. Publisher spans (`outbox.publish`/`outbox.replay`) forward only the canonical new `traceparent` in the Kafka header. The dispatcher records the first validated context in the durable job receipt and adds it to Celery task headers; worker spans (`celery.process`) and recovered jobs (`celery.recover`) preserve the trace relationship. No baggage or raw request information accompanies events; Celery's task body remains only the event UUID. Disabled tracing preserves valid context without exporting spans, and retry/replay processing semantics are unchanged.

The application samples root traces at 10% by default (`OTEL_TRACES_SAMPLER=parentbased_traceidratio`, `OTEL_TRACES_SAMPLER_ARG=0.1`), respecting an upstream sampled W3C parent. For a local controlled capture, send a valid sampled trace context on a public endpoint, then query that exact ID (the SDK and collector export asynchronously):

```sh
trace_id=$(openssl rand -hex 16)
parent_id=$(openssl rand -hex 8)
curl -fsS -o /dev/null -H "traceparent: 00-$trace_id-$parent_id-01" \
  'http://127.0.0.1:8080/api/v1/posts?limit=1'
# Wait briefly for batching, then:
curl -fsS "http://127.0.0.1:3200/api/traces/$trace_id"
```

SDK attributes are deliberately limited to normalized method/route/status and bounded event type/outcome/operation names. No raw URL, search query, credentials, personal IDs, message body, SQL statement, or trace baggage is exported. Collector allowlisting, safe span-name normalization and status/event sanitization are defense in depth; do not treat an OTLP receiver as a generally authenticated public data ingestion endpoint. Trace IDs/parent IDs correlate work; do not put a token or a user identifier in them. A public deployment should enforce sampling and transport security at its own trusted boundary. An unavailable collector drops/bounds diagnostic telemetry asynchronously rather than blocking the business path or the durable Kafka/Celery pipeline.

Tempo persists WAL/blocks in its own named volume `tempo_v3_data` with 24-hour time retention, 64 KiB/s ingestion rate, 1 MiB burst cap, 512 KiB per-trace limit and 2000 active traces per tenant. The Collector has bounded receiver body, memory limiter (192 MiB), batches, sending queue and retry window; container memory limits are 384 MiB Collector and 1 GiB Tempo. Time/rate limits are not a hard disk quota: keep watch on volume capacity and compaction overhead. Tempo phone-home reporting is disabled. `docker compose down` preserves the trace volume; `down -v` deletes it together with the other selected volumes and should never be used casually. This single-process local setup is not trace-storage HA, a production multi-tenant backend, or an external cloud export. Metrics/logs are not sent through OTLP by this pipeline.

Reproducible config validation:

```sh
python infra/check_tracing_config.py       # topology and privacy invariants (requires PyYAML)
python infra/check_tracing_config.py --docker  # also native pinned-image validators
# Equivalently, after generating .env:
docker compose --profile monitoring run --rm --no-deps otel-collector validate --config=/etc/otelcol-contrib/config.yml
docker compose --profile monitoring run --rm --no-deps tempo -config.file=/etc/tempo.yml -config.verify=true
```

The native validators check configuration, not end-to-end span delivery. The integration CI separately exercises a real API request, correlated asynchronous event spans and Tempo lookup. See [Collector configuration](https://opentelemetry.io/docs/collector/configuration/), [Tempo v2.7.2 local configuration](https://github.com/grafana/tempo/blob/v2.7.2/example/docker-compose/local/tempo.yaml) and [Tempo trace API](https://grafana.com/docs/tempo/latest/api_docs/).
