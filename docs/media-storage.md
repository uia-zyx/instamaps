# Private multi-store media

PostgreSQL stores the authorization relationship, media type and immutable `storage_id` of each uploaded asset. The Rust API is the only public media gateway; remote object credentials and bucket URLs are never returned to browsers. New originals and generated thumbnails/previews are stored under canonical UUID filenames in the selected store. Existing rows get `storage_id='local'` through the additive migration; the existing media volume is retained. The API reads the recorded store, not today's default. Celery resolves the same record; remote image/preview downloads are bounded and temporary, and video jobs sample the sanitized poster rather than claiming to analyze an entire clip.

```
Browser → authenticated API → PostgreSQL media row + transactional outbox
                         ├── local shared volume (existing/default)
                         ├── private S3-compatible store A
                         └── private S3-compatible store B
                            ↓
                     Kafka → Celery → authorized storage read → job result
```

## Local default

No additional services or credentials are required. `MEDIA_DEFAULT_STORE=local` and an empty `MEDIA_STORES_JSON` use the existing `media_v3_data` volume. Local copies are staged atomically. The API validates UUID object names and serves bounded byte ranges; video clients can seek through the authenticated route. The storage adapter has a 512 MiB upper bound per object; public upload policy may be lower. Remote uploads over 8 MiB use bounded sequential multipart parts and abort on an observed error; configure an S3 lifecycle policy to expire incomplete multipart uploads after a crash. Files are immutable after successful publication. An interrupted write between object storage and SQL commit can leave an orphan; operators should audit orphaned UUID objects against media rows, not delete automatically. Back up the SQL database, media volume and every configured bucket together.

## Additional servers (S3-compatible HTTPS)

Configure each store under a stable lowercase ID, at most 16. The following is an illustrative configuration; use your private endpoints and dedicated bucket credentials, not real secrets in JSON.

```dotenv
MEDIA_DEFAULT_STORE=archive
MEDIA_STORES_JSON='{"archive":{"endpoint":"https://objects.example.net","bucket":"instamaps-media","region":"us-east-1","access_key_env":"MEDIA_ARCHIVE_ACCESS_KEY","secret_key_env":"MEDIA_ARCHIVE_SECRET_KEY"},"secondary":{"endpoint":"https://objects2.example.net","bucket":"instamaps-media-2","region":"us-east-1","access_key_env":"MEDIA_SECONDARY_ACCESS_KEY","secret_key_env":"MEDIA_SECONDARY_SECRET_KEY"}}'
MEDIA_STORE_ENV_FILE=.env.media
```

Create the separate ignored `.env.media` file with those four credential variable names; restrict permissions (0600 on Linux). The app and worker only receive these credentials. Set `token_env` to an optional session-token variable name if required. The `virtual_hosted_style` boolean defaults false (path addressing, typical for Ceph/MinIO); configure an appropriate bucket-specific endpoint when using virtual-hosted addressing. HTTPS certificate verification is enabled. `allow_http=true` is only for explicitly configured isolated development services, not production. Bucket names, endpoints and credential references cannot be selected by ordinary app users. Configure a dedicated principal with only required read/write/delete/multipart permissions on the assigned private bucket, deny anonymous access and use encryption/backup according to your storage provider. No cloud account, role, bucket or paid server is created automatically.

Apply the registry/default to API and worker together:

```sh
docker compose up -d --force-recreate backend worker
```

Switch defaults to direct *future* uploads to a different server. Keep all previously referenced store IDs and their accessible buckets configured: `SELECT storage_id, count(*) FROM instamaps_v3.media GROUP BY 1;`. Changing an ID's bucket/endpoint is not a migration. This registry is placement, not automatic striping, cross-bucket replication, failover or distributed HA. External storage performance depends on network and provider; do not assume speed gains without benchmarks. Old MinIO volumes from earlier versions are not deleted or imported implicitly—the current application first needs an audited UUID/object mapping before any migration.

## Optional private S3 integration fixture

The development profile is intentionally single-server, private-network-only with no published ports. The default fixture uses the official SeaweedFS 4.60 multiarch image, pinned by its registry digest, with generated S3 credentials and no published ports. It is a disposable single-server compatibility fixture, not an internet-facing production service. For production configure your own maintained, hardened S3-compatible deployment. No object-store image download is required for default local startup.

```sh
python infra/setup-env.py
python infra/setup-media-store.py  # leaves existing file untouched
# Start only the local test storage, then create its private bucket.
docker compose --profile object-storage up -d s3-test
docker compose --profile object-storage run --rm s3-test-init
```

Add these settings to the local untracked `.env`, keeping `.env.media` as credential-only:

```dotenv
MEDIA_DEFAULT_STORE=dev
MEDIA_STORES_JSON='{"dev":{"endpoint":"http://s3-test:8333","bucket":"instamaps-media","region":"us-east-1","access_key_env":"MEDIA_DEV_ACCESS_KEY","secret_key_env":"MEDIA_DEV_SECRET_KEY","allow_http":true}}'
```

Run `docker compose --profile object-storage up -d` to activate the stack. The init container never installs an anonymous policy or replaces an existing nonempty policy. The separate `seaweed_v3_media_data` volume must not be deleted while rows reference its store ID.

For existing installations referencing the previous `http://minio:9000` endpoint, continue using the `legacy-minio` profile and its unchanged `minio_v3_media_data` volume. The historical MinIO image may no longer be publicly pullable: configure `MEDIA_DEV_MINIO_IMAGE` with an operator-verified compatible image or use an existing local image. Never repoint an existing store ID at the new empty fixture; that is not a migration. The old volume is not copied, recreated, or deleted by this change.

For disposable CI, on an initially local-only stack (no pre-existing `.env.media`), run `INSTAMAPS_STORAGE_SMOKE=1 python tests/media_storage_smoke.py`. It starts the real profile, generates local credentials, checks two independent named bucket placements, authenticated API read, denied anonymous/other-user read, exact S3 bytes, background analysis, and preservation of old reads through default switches. It changes container settings and makes test data, so never run it on production. CI teardown may remove its isolated volumes; this script never deletes user data.

## Kubernetes

The Helm chart references external S3 services rather than claiming to install a distributed object storage cluster. `media.stores` takes the same mapping, `media.defaultStore` selects the placement, and `media.credentialsSecretName` references an existing Secret whose keys match the `*_env` values. It is injected only into the API and worker. `media.stagingSizeLimit` controls API temporary video/image processing capacity, `media.workerStagingSizeLimit` controls temporary worker downloads. Existing local media **still needs** its shared PVC and existing RWO/RWX topology: using S3 for new uploads alone does not migrate local objects or guarantee safe multi-node access. Use RWX for multiple nodes or colocate workloads under documented RWO constraints. Protect external bucket endpoints on your private network, enforce TLS and configure scoped network egress.

For the durable asynchronous upload API and explicit panorama projection, see [async-media.md](async-media.md). Raw staging uses the configured private destination store and a dedicated non-servable suffix; the Celery worker writes only normalized derivatives and removes staging objects after terminal completion. Keep all referenced stores configured until cleanup completes.
