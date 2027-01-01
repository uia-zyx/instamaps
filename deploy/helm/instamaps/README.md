# InstaMaps Helm chart

Deploy the web gateway, Rust API, Kafka publisher/dispatcher and Python Celery worker independently on Kubernetes 1.27+. The default chart **does not create PostgreSQL, Redis, Kafka, a public load balancer, credentials, or a monitoring stack**. It references infrastructure and a Secret you already provisioned. The optional local profile instead creates single-node dev dependencies and their own PVCs. No external service is created by `helm template`.

## Local kind/minikube (single node, Linux/WSL shell)

Build the repository's real images first; use locally loaded names, not an imaginary public registry. Run from the repository root:

```sh
docker build -t instamaps-api:local ./backend/rust-api
docker build -t instamaps-worker:local ./worker
docker build -t instamaps-web:local ./frontend
# Choose one local cluster approach.
kind create cluster --name instamaps
kind load docker-image --name instamaps instamaps-api:local instamaps-worker:local instamaps-web:local
# OR: minikube start --cpus=4 --memory=6144
# minikube image load instamaps-api:local
# minikube image load instamaps-worker:local
# minikube image load instamaps-web:local
```

A single-node cluster needs a dynamic default storage provisioner (kind/minikube standard configuration). Prefer at least 4 CPUs and 6 GiB RAM. Create a namespace and a local-only Secret before Helm installation (do not replace an existing Secret or rotate an initialized database password without a migration):

```sh
kubectl create namespace instamaps
umask 077
secret_file=$(mktemp)
trap 'rm -f "$secret_file"' EXIT
pg_password=$(openssl rand -hex 24)
cat > "$secret_file" <<SECRET
POSTGRES_PASSWORD=$pg_password
DATABASE_URL=postgresql://instamaps:$pg_password@instamaps-postgres:5432/instamaps
JWT_SECRET=$(openssl rand -hex 48)
CELERY_BROKER_URL=redis://instamaps-redis-broker:6379/0
CACHE_REDIS_URL=redis://instamaps-redis-cache:6379/0
SECRET
kubectl -n instamaps create secret generic instamaps-env --from-env-file="$secret_file"
rm -f "$secret_file"
unset pg_password
trap - EXIT

helm upgrade --install instamaps deploy/helm/instamaps -n instamaps \
  -f deploy/helm/instamaps/ci/values-local.yaml --wait --wait-for-jobs --timeout 15m
kubectl -n instamaps get pods,svc,pvc,jobs
kubectl -n instamaps port-forward svc/instamaps-frontend 8080:80
```

Open `http://127.0.0.1:8080`. PostgreSQL/PostGIS, the durable Redis Celery broker, a distinct bounded ephemeral Redis cache, and a single KRaft Kafka broker are private ClusterIP services. The dev topic job waits for Kafka and creates the configured topic idempotently. Database/Kafka/broker/media PVCs use `ReadWriteOnce` with a keep-on-uninstall annotation. Uninstalling the release intentionally retains them; remove retained claims only after explicit backup/data-loss decisions. This is not a database or broker HA cluster.

Names use the Helm release name (truncated to 40 characters). If changing the example release `instamaps`, adjust all service names in the Secret accordingly. For a `kind` cluster with several nodes, use a matching `media.nodeSelector` pointing to one node or use a genuine RWX storage class with external dependencies. A single-node RWO volume cannot be treated as shared storage across nodes.

## External infrastructure mode

Create a private namespace with a pre-existing Secret containing the configured keys:

| key | purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL with PostGIS and schema migration privileges; SQLx TLS mode can be configured in DSN |
| `JWT_SECRET` | random secret, at least 32 bytes |
| `CELERY_BROKER_URL` | durable Redis broker, separate from evictable cache (Celery Redis TLS settings depend on deployment) |
| `CACHE_REDIS_URL` | optional disposable application Redis; disable with `backend.cacheEnabled=false` |
| `KAFKA_SASL_USERNAME`, `KAFKA_SASL_PASSWORD` | only when `external.kafkaSecurityProtocol=SASL_SSL` |

Pre-create `external.kafkaTopic` on your Kafka cluster with partitions/replication/retention selected for your environment. Supported Kafka transports: `PLAINTEXT` for an explicitly trusted private network, `SSL` with server certificate/hostname verification, and `SASL_SSL` with PLAIN or SCRAM-SHA-256/512. For a private CA, mount an existing `external.kafkaCASecretName` containing `ca.crt`; no trust-all setting. AWS IAM/OAuth and client-certificate mTLS aren't implemented by this chart. Restrict PostgreSQL/Redis/Kafka at their actual network and IAM boundary. Existing Compose one-node endpoints and data aren't promoted into a real cluster automatically.

Configure image repository/tag (or digest), optional `imagePullSecrets`, trusted proxy ranges, storage class/claim, release's Secret name, ingress/TLS cert and optional scaling. `ci/values-multinode.yaml` is a **render-test example with deliberately non-routable `.invalid` hosts**; replace them before a real install. Default frontend Service is `ClusterIP`; `NodePort`, `LoadBalancer` and Ingress are explicit opt-ins. The chart doesn't issue certificates or install an ingress controller. TLS requires an existing certificate Secret. Ingress sets the Rust application's exact public Origin (or override `backend.publicOrigin`), preserving authenticated same-origin WebSocket handshakes. Auth rate limits are per frontend pod and per direct client IP, not a global distributed limit; behind an ingress configure actual trusted proxy CIDRs or rate-limit at your ingress tier, never trust arbitrary `X-Forwarded-For`.

## Storage, health, scaling

- API stages uploads in the private media claim at `/data/media`. Worker requires write access to this same claim to publish verified derivatives and remove raw staging objects; the application container root filesystem remains read-only. Default RWO mode permits **one backend and one worker only**, with worker required same-node affinity, Recreate updates and optional node selector. Multi-node use requires `media.accessMode=ReadWriteMany`, `media.singleNode=false`, an RWX volume provisioner or valid existing claim. Helm rejects RWO + multiple media replicas/HPA. Validate actual provisioner capabilities and permissions for UID/GID 10001, including NFS root-squash/fsGroup behavior.
- SQLx default migration locking runs migrations before API bind. During initial rollouts, other API pods serialize migrations; workers retry via Kubernetes restarts until schema exists. Do not remove locking or silently recreate the database. The DB role needs appropriate extension/schema privileges; a production operator should separate migration and application permissions through a controlled migration job before rollout. Adjust the PostgreSQL connection allocation before scaling. The optional `database.connectionBudget` rejects a chart where the planned API pools, worker task concurrency and publisher/dispatcher connections exceed the chosen release-wide ceiling. It includes a one-pod surge per rolling workload, but not every possible concurrent monitoring scrape or slowly terminating pod; reserve DB headroom separately. It is not a runtime hard quota. API pools already include the LISTEN connection. The plan is also exposed as the backend Deployment annotation `instamaps.io/planned-db-connections`.
- Every application component has resource requests/limits, startup/liveness/readiness probes, nonroot containers, read-only root FS, seccomp and no mounted service-account token. API liveness does not depend on database; readiness does. Frontend health validates its own Nginx process so UI can show API outage instead of disappearing. Worker readiness checks Celery ping; publisher/dispatcher readiness tests actual loop freshness by selecting only the heartbeat gauge from the local Prometheus endpoint, avoiding global database and Redis queue scrapes on each probe. Development database/broker images have needed writable paths.
- Optional CPU HPA on API, frontend and Celery worker (`autoscaling/v2`, requires metrics-server); backend and worker HPA require RWX. WebSocket connections remain on their selected pod, reconnect safely through PostgreSQL notification state. PDBs are only rendered when explicitly enabled and at least 2 replicas are configured. Single replicas and local deps are not HA. Workers scale by configurable CPU HPA or explicit replicas/concurrency; queue-depth autoscaling (KEDA etc.) is not installed or claimed. CPU cannot infer external queue backlog, so review queue latency and scale manually where needed. Publisher and dispatcher may independently have multiple replicas and PDBs. Kafka topic partitions must be at least the number of active dispatcher consumers to exploit that parallelism. Same-release workers share the consumer group; do not share the Kafka topic across unrelated releases without deliberate tenancy planning. Actual CPU/memory settings need workload measurements; none are performance claims.
- NetworkPolicy limits API ingress to frontend pods and the explicitly configured monitor namespace, worker metrics to monitoring, and local dependency ports to this release. Frontend is the intended entry point. Enforcement requires a NetworkPolicy-capable CNI; many local clusters don't enforce policy. Egress remains open to support external DNS/DB/brokers; add explicit infrastructure-specific egress rules, TLS, backups and private networking before public use.

### Multi-replica rollout and acceptance

The multi-node template demonstrates API/frontend/worker HPA 2–4, two publisher and two dispatcher replicas, five PDBs, shared RWX media and soft per-component hostname topology spread. The database planning estimate is 77 connections against an illustrative allocation of 96, not load-test evidence. Choose limits for your database after reserving maintenance, other clients, monitoring and terminating pods. Backend/frontend preStop hooks allow five seconds for endpoint propagation before graceful shutdown; existing long-lived WebSockets may still reconnect during a rollout. For static frontend updates, preserve previous hashed assets on a versioned CDN or deploy using a coordinated release because old and new pods can serve different bundle versions during rolling updates. Do not equate PDB with protection from node failure.

`backend.wsConnectionLimit` sets the existing per-pod admission limit (8–512, default 128); it does not guarantee simultaneous active users or performance. Native mobile enablement is explicitly opt-in: `backend.nativeClients=true` sets the API's native-client origin allowlist flag. The default retains web-only cross-origin behavior. Use real TLS and do not weaken the origin allowlist.

For a read-only bounded check against your own deployed test gateway:

```sh
python tests/load_smoke.py --base http://127.0.0.1:8080 --concurrency 1 4 8 16 32 64 --requests 256
```

To verify state really crosses two replicas (not merely load-balanced traffic), port-forward two distinct API pods from a disposable test namespace in separate terminals:

```sh
kubectl -n instamaps-test get pods -l app.kubernetes.io/component=backend
kubectl -n instamaps-test port-forward pod/<first-backend-pod> 8001:8000
kubectl -n instamaps-test port-forward pod/<second-backend-pod> 8002:8000
# A third terminal, repository root:
python tests/multireplica_smoke.py --a http://127.0.0.1:8001 --b http://127.0.0.1:8002 --disposable
```

If `backend.publicOrigin` is configured, pass its exact value as `--origin`.
The opt-in test creates synthetic accounts/media/messages, checks JWT reuse,
authenticated shared media, cross-pod feed visibility and likes, WebSocket signal
delivery to a different pod, and durable message replay deduplication. Use an
isolated deployment only; the two direct ports must forward to distinct pods,
not two Services. It deliberately refuses non-loopback target addresses and
without the explicit disposable flag.

The check reports actual completed/failed requests, error classes and successful latency p50/p95/max, failing by default on any request error. It does not measure large-media, messaging, Kafka or database performance by itself. A capacity claim needs representative data, concurrent writes and media, sustained load, queue lag, saturation, rolling update and replica failure tests on the target cluster.

## Map styles and 3D relief

The frontend is a static Vue bundle. Map style and optional raster DEM terrain
settings (`VITE_MAP_STYLE_URL`, `VITE_MAP_TERRAIN_URL`, `VITE_MAP_TERRAIN_ATTRIBUTION`,
`VITE_MAP_TERRAIN_ENCODING`, `VITE_MAP_TERRAIN_MAXZOOM`, `VITE_MAP_TERRAIN_TILE_SIZE`)
are Docker build arguments; rebuild and publish the frontend image with your public
CORS-enabled, licensed provider and set `images.frontend.repository` and `images.frontend.tag` in the chart. Runtime pod
environment variables do not alter the built bundle. Do not insert secret keys into
the public frontend. Globe works without DEM; configured relief uses a separate
native pitched Mercator mode. The chart does not host or download DEM data.

## Metrics and logs

The optional `monitoring.serviceMonitor.enabled` creates four Prometheus Operator ServiceMonitors; configure your existing Operator selector/monitor namespace to pick them up. `monitoring.prometheusRule.enabled` adds release-scoped application alerts (requires ServiceMonitor). `monitoring.grafanaDashboard.enabled` creates a dashboard ConfigMap for a configured Grafana sidecar, with data source UID `instamaps-prometheus`; the chart does not install Grafana, Prometheus, CRDs or external exporters. The platform dashboard includes 37 meaningful metric panels (including six KPI cards), grouped into API, messaging, cache, event pipeline and dependencies. DB/Redis/Kafka exporter panels show No data until those exporters are configured and scoped in the monitoring cluster. For default local full metrics use the Docker Compose monitoring profile, which provisions all four dependency exporters. Where several releases share Grafana/Prometheus, select namespace and release before comparing values; shared-table gauges use max rather than summing each replica's identical database observation. All matches unlabelled Compose metrics too. Relabel external exporter targets to the same namespace/release if you want to view them alongside an individual release.

Enable the separately provisioned Kubernetes dashboard using
`monitoring.grafanaDashboard.kubernetesEnabled=true` if your existing Prometheus
scrapes kube-state-metrics. It displays 12 actual metric panels for deployment
availability, desired/updated replicas, HPA bounds, PDB headroom, pod spread and
restarts. In its header, specify the namespace and actual Helm deployment prefix
(release truncated to 40 characters). It is not provisioned on the local Compose
dashboard folder because that environment has no Kubernetes state exporter.
Neither dashboard installs paid or community plugins: built-in Grafana Stat and
time-series panels, Prometheus datasource, thresholds and dashboard rows are used.

References: [Grafana Stat panels](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/stat/),
[Prometheus variables](https://grafana.com/docs/grafana/latest/datasources/prometheus/template-variables/),
[kube-state-metrics deployment metrics](https://github.com/kubernetes/kube-state-metrics/blob/main/docs/metrics/workload/deployment-metrics.md),
[HPA metrics](https://github.com/kubernetes/kube-state-metrics/blob/main/docs/metrics/workload/horizontalpodautoscaler-metrics.md)
and [PDB metrics](https://github.com/kubernetes/kube-state-metrics/blob/main/docs/metrics/policy/poddisruptionbudget-metrics.md).

Nginx emits JSON access logs (request ID, method, URI path, status, duration), deliberately omitting query strings, Authorization headers, message bodies and tokens. It issues/replaces request IDs and forwards them to the backend. Rust uses structured JSON logging; infrastructure/worker errors remain local logs and Prometheus counters. WebSocket authentication is a first protocol frame, never a URL token. Request IDs are **not** distributed tracing. Application OTLP exporters are disabled by default; the chart can opt into an existing trusted collector by explicitly setting the tracing values below. The chart does not provision a collector or Tempo, and the local Docker Compose monitoring profile supplies the verified local tracing topology.

## Optional OpenTelemetry tracing

`tracing.enabled=false` by default, with no OTLP endpoint injected. To use infrastructure you already operate, select an explicit base HTTP(S) collector URL and a sampling policy:

```yaml
tracing:
  enabled: true
  otlpEndpoint: https://otel-collector.monitoring.your-domain.example:4318
  sampler: parentbased_traceidratio
  samplerArg: "0.1"
```

The chart injects OTLP/HTTP protobuf configuration and fixed resource service names into the API, publisher, dispatcher and worker only; frontend is not instrumented. The SDK appends `/v1/traces` to the base endpoint. Empty endpoints, URL userinfo/query/fragment, explicit `/v1/traces` paths and invalid sample ratios are rejected during rendering. TLS hostname/certificate verification belongs to the SDK/endpoint. No external credentials, collector, public query service or billed external cluster is created by the chart. Route trace egress only to the actual trusted collector; configure its sanitization, storage, authentication and retention separately. The local Compose collector config is an example of a private allowlisted trace pipeline, not a production authentication boundary. To view traces, provision an existing Grafana Tempo datasource (or another compatible trace backend) in your monitoring cluster. Helm rendering is not a claim that external collection or live Kubernetes export has been deployed.

## Reproducible template checks

```sh
helm lint deploy/helm/instamaps
helm lint deploy/helm/instamaps -f deploy/helm/instamaps/ci/values-local.yaml
helm lint deploy/helm/instamaps -f deploy/helm/instamaps/ci/values-multinode.yaml
helm lint deploy/helm/instamaps -f deploy/helm/instamaps/ci/values-tracing.yaml
helm template instamaps deploy/helm/instamaps -n instamaps
python deploy/helm/check_render.py --helm helm
```

The structural checker requires PyYAML (`python -m pip install PyYAML==6.0.2`). Template checks verify selectors, role-specific secret references, media volumes and scaling constraints. They do not prove a cluster rollout. For live cluster acceptance, use the local instructions and exercise API registration, feed/post/media, real Kafka/Celery events and authenticated WebSocket reconnect. A cloud cluster is not required for local validation.


### Private media stores

`media.defaultStore` defaults to `local`; existing local files remain valid and continue to use the PVC. To place new uploads on operator-managed private S3-compatible servers, set `media.stores` to a map of stable IDs with `endpoint`, `bucket`, `region`, `access_key_env`, `secret_key_env` (optional `token_env`, `virtual_hosted_style`, `allow_http`) and set `media.credentialsSecretName` to a pre-existing Secret with the referenced `MEDIA_*` keys. Only backend/worker receive the secret. No credentials in values or object URLs in API responses. HTTPS is required outside explicit local development. Keep previously referenced stores configured when switching defaults; do not delete their buckets. The chart does not provision external S3 or migrate historical objects. Local PVC access-mode restrictions still apply. See repository `docs/media-storage.md` for deployment, example, CI test and backup notes.

