# Durable asynchronous media and panoramas

The existing synchronous `POST /api/v1/media` remains compatible. New clients
can instead use `POST /api/v1/media/jobs` with multipart form data:

- `file`: required JPEG, PNG, WebP, MP4/MOV-family or WebM, at most 64 MiB total;
  flat photos retain the 16 MiB limit, videos retain the 120 second, 60 fps input
  and Full HD pixel limits.
- `projection`: optional `flat` (default) or `equirectangular`. The latter
  is explicitly author-selected, photo-only, and must have verified 2:1 full
  projection geometry after applying EXIF orientation. Panorama rendition
  retains up to 8192×4096 pixels and never upscales. Wide ordinary photos remain flat.
- `client_id`: optional UUID for request deduplication. Retrying the same
  content and projection returns the same committed job; reusing the ID for
  different content returns 409. A still-staging receipt may be retried shortly.
  A terminal failure requires a new UUID if the user chooses to retry.

The submission returns HTTP 202 after the private original is durable and
the database job + outbox event commit, not after transcoding:

```json
{"id":"4f9c09c0-3677-47a2-8eb9-2bf3fd2f03e0","status":"queued","media":null,"error":null}
```

Authenticated owner-only `GET /api/v1/media/jobs/{id}` returns the same shape.
Status is queued, processing, ready or failed. A ready job returns the normal
media metadata (ID, kind, MIME type, dimensions, duration, projection, full/
preview/thumb/video URLs). Only then can that ID be passed to the existing
post `image_ids` field. Failed jobs expose only `invalid_media` or
`processing_failed`. Another account receives 404; anonymous receives 401.
Closing the UI or stopping polling does not cancel a server job.

## Worker and storage

One short reservation transaction limits raw uploads to four per owner,
64 pending/cleanup receipts globally, and 1 GiB of reserved raw bytes
(including terminal jobs awaiting successful cleanup). Upload streaming uses
the existing bounded API semaphore; the worker, not the HTTP request,
performs compression. Original bytes are stored in the configured private
local/S3 store under a generated UUID raw suffix that public media filename
parsing rejects. Kafka receives only the durable job ID and event type.
The existing publisher, dispatcher, Celery receipt row lock and stale-job
recovery deliver/retry a single logical processing event.

Each worker replica admits one expensive transcode at a time; a saturated
replica requeues without consuming processing attempts. Pillow re-encodes
photos and previews as metadata-free JPEG, applies EXIF orientation, and
rejects decompression/dimension/format violations. FFprobe/FFmpeg are invoked
without shell or network access, with local protocol/demuxer whitelists,
bounded memory and pixels, 180-second transcode timeout and 64 MiB output
limit. Video is normalized to broadly compatible H.264/AAC MP4 with
fast-start, and has JPEG preview/thumb. These are bounded first-party
processors, not a third-party upload service. Hierarchical equirectangular
viewers can use the projection field and full 2:1 source; no private EXIF/GPS
or arbitrary source metadata is retained.

All derivative writes must succeed before the worker inserts the usual
media row and commits job readiness and a normal media.uploaded event for
the existing analysis pipeline. Failed or pending media IDs are not attachable
to posts. Retry uses the same durable job ID and generated derivative paths,
never publishing partial output. Storage failures retry at most five processing
attempts; malformed media is rejected without repeatedly decoding it.
No remote URL or storage credentials are provided by clients.

Terminal cleanup removes the private raw original and incomplete derivatives
only when no committed media row exists. Cleanup is itself tracked by a
durable pending flag, retried by a bounded periodic Celery task; abandoned
staging reservations older than 20 minutes are marked failed and swept.
Do not delete or deconfigure a referenced private store while jobs/cleanup
remain pending. Configure private staging/object backup and multipart/old
version lifecycle policies for operator-managed versioned buckets.

Docker and Helm keep the worker root filesystem read-only, with private scratch
and write access to the shared media volume only where needed. Existing RWO/RWX
validation and object-store credentials remain unchanged. The worker image now
includes FFmpeg. For normal S3/local media, API authorization remains unchanged;
the v4 Redis read-model namespace validates exact projection metadata and
retains previous image/video and anonymous reaction checks.

## Verification

Run the worker fixture tests and real disposable integration:

```sh
docker compose run --rm --no-deps worker python -m unittest -v test_media_processor
python3 tests/async_media_smoke.py
INSTAMAPS_STORAGE_SMOKE=1 python3 tests/media_storage_smoke.py
```

The first suite uses real Pillow/FFmpeg and synthetic media: maximum resolution
8192×4096 preservation, actual video normalization, metadata stripping,
wrong projection rejection, canonical private keys and bounded admission.
The API suite stops the worker temporarily, proves 202 receipt and no premature
publication, restarts it, polls real processing, validates idempotency, privacy,
raw cleanup, panorama, video ranges and Redis hit. The S3 suite also exercises
real asynchronous panorama derivatives and staging object cleanup in the
private disposable SeaweedFS S3 store. Never run these destructive fixture operations
against production data.
