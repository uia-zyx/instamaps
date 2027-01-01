# Local event infrastructure and monitoring

The default stack is a local, single-node development/portfolio deployment. Only Nginx (127.0.0.1:8080) is published. With the optional monitoring profile, Grafana (127.0.0.1:3000) and Prometheus (127.0.0.1:9090) are also published. PostgreSQL, Redis, Kafka, exporters, and the raw Rust API have no host port bindings. No public image, database, broker, or account is provisioned. The old Compose PostgreSQL 15 and MinIO volumes are not mounted or removed; the v3 stack uses separately named volumes and PostgreSQL/PostGIS 16. Existing content needs an explicit export/import; starting v3 does not migrate it or destroy it.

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

The same-origin Nginx route `/api/v1/messages/ws` forwards the WebSocket Upgrade and preserves Host/port. Use first-frame authentication; URL query tokens must not be used. The gateway logs structured JSON access metadata with request IDs, not request bodies, query strings, credentials or message contents. For an external TLS reverse proxy, set exact `INSTAMAPS_PUBLIC_ORIGIN` so the backend checks WebSocket Origin against the intended website. The dashboards report actual WebSocket connection, authenticated count, PostgreSQL listener, event, resync and rejection metrics. Prometheus/Grafana do not provide distributed tracing by themselves; no OpenTelemetry exporter is claimed.

For Kubernetes deployment (external managed DB/broker/cache or optional local kind/minikube dependencies), see [the Helm chart](../deploy/helm/instamaps/README.md). Chart rendering and linting are offline; no public cluster or paid infrastructure is provisioned.
