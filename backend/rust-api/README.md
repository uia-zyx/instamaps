# InstaMaps Rust API

An Axum JSON API backed by SQLx, PostgreSQL and PostGIS. The API is the source of truth
for authentication, profiles, posts, permissions, likes/comments, spatial selection and
media ownership. Kafka/Celery consume a transactional outbox; they do not hold the
canonical record or decide access permissions.

## Runtime
- `DATABASE_URL`: PostgreSQL connection string (required).
- `JWT_SECRET`: high-entropy secret, minimum 32 bytes (required).
- `MEDIA_DIR`: local shared volume, default `/data/media`.
- `LISTEN_ADDR`: default `0.0.0.0:8000`; `DB_POOL_MAX`: default 12, bounded 2–64.
- `RUST_LOG`: tracing filter; JSON logs do not include request bodies or URLs.

Build with Rust 1.89+ and the checked-in lockfile. Start only after PostgreSQL/PostGIS
is reachable and the media directory is writable. SQLx applies embedded forward migrations
into `instamaps_v3` (plus a shared public outbox); previous Alembic tables are not destroyed.

## REST contract
| Method | Path | Purpose |
| --- | --- | --- |
| POST | /api/v1/auth/register | JSON `{email,username,password}`, returns JWT and private profile |
| POST | /api/v1/auth/login | JSON email/password, also OAuth-style multipart/form-urlencoded username/password |
| GET | /api/v1/auth/users/me | Authenticated private profile |
| GET | /api/v1/users/{id} | Public profile; email only to its owner |
| PATCH / PUT | /api/v1/users/me | Username, bio, owned media avatar URL; empty avatar string clears |
| GET | /api/v1/posts?title=&bbox=&author_id=&offset=&limit= | Paginated search |
| POST | /api/v1/posts | Authenticated post creation |
| GET / PATCH / PUT / DELETE | /api/v1/posts/{id} | Retrieve or edit/delete own post |
| POST / DELETE | /api/v1/posts/{id}/like | Idempotent like/unlike |
| GET / POST | /api/v1/posts/{id}/comments | Paginated comments; add with JSON `{text}` |
| POST | /api/v1/media | Authenticated multipart one `file` |
| GET | /media/{filename} | Authorized JPEG original/preview/thumbnail |
| GET | /health/live, /health/ready, /health | Liveness and database readiness |
| GET | /metrics | Prometheus metrics; keep on internal monitoring network |

Authenticated requests use `Authorization: Bearer <JWT>`. Tokens expire in one hour;
they are not refreshed or revoked server-side in this first version. A production
deployment must use HTTPS and enforce rate limits on registration/login at its reverse
proxy. Password hashing (Argon2id) and legacy bcrypt verification are off the async
executor, with a bounded semaphore. Imported bcrypt hashes are upgraded on successful
login where unambiguous (password ≤72 bytes). No email verification/SMTP or password
recovery flow is claimed in this release.

Post input: `{title,description,location,place_name,category,tags,image_ids,status}`.
Location is a GeoJSON Point `{"type":"Point","coordinates":[longitude,latitude]}`.
Only a published post is public; owners may see their own drafts/archives. Publishing
requires at least one uploaded image. Each uploaded UUID is checked against the caller's
ownership; PATCH with location/place_name null explicitly clears it. Details return
up to 20 latest comments; full comments endpoint supports offset/limit.
Public profiles include at most 50 recent visible posts; use the list API for pagination.

Search `title` (or `q`) is case-insensitive literal text across title, description,
place name and tags. `category` is a string; `tags` is comma-separated text (all
requested tags), case-insensitive. Legacy v2 numeric category IDs/tag IDs must be mapped
during data migration, not guessed; those legacy numeric filters return a clear 400.
WGS84 bbox is west,south,east,north; west > east represents an antimeridian crossing.
Optional `polygon_wkt` accepts valid bounded polygons/multipolygons, and
`longitude,latitude,distance` requests a radius in metres. Limits: 1–200 posts/page,
offset ≤100000, text query ≤120 chars, 20 tags; malformed bounds return 400.
The GIN trigram/generated text + normalized tag indexes and GiST geometry/geography
indexes accelerate canonical queries. Very short search strings can still require
a scan. Asynchronous worker projections are not necessary for immediate search;
this is actual text/tag search, not a purported trained visual embedding model.

Media input accepts JPEG, PNG, WebP only; max 16 MiB, 24 million pixels, 8192 side.
The Rust API decodes bounded inputs, strips all original metadata by re-encoding
pixels into JPEG, generates full (max4096), preview (1280), thumb (400) and returns URLs.
It does not read or publish hidden EXIF GPS tags. Draft files require owner authentication;
public media must belong to a published post or be the explicitly selected public avatar
thumbnail. The HTTP handler validates the canonical UUID filename and serves via
streaming after authorization; the shared volume must NOT be exposed by Nginx.
No-store headers prevent a cached private image remaining accessible after unpublish.
Orphaned files can remain after abrupt shutdown/cancellation; they are not served
without a committed media row. Operational retention/cleanup must be offline or
implemented against the DB after a safe grace period.

## Durable jobs and telemetry

Every media upload and post mutation inserts the UUID-keyed event into
`public.instamaps_outbox` inside the same transaction. Event names: `media.uploaded`,
`post.created`, `post.updated`, `post.deleted`. Payload contains only event ID/type,
media ID and sanitized filename or numeric post ID; never an email, password, JWT
or draft text. Downstream events may arrive more than once, so consumers deduplicate
and query the canonical current row when constructing projections.

Prometheus:
- `instamaps_http_requests_total{method,route,status}`
- `instamaps_http_request_duration_seconds_{bucket,sum,count}`
- `instamaps_db_pool_connections`, `instamaps_db_pool_idle_connections`
- `instamaps_media_slots_available`, `instamaps_password_slots_available`
- `instamaps_outbox_pending` (omitted if the DB query fails)

Route labels are matched route templates, never concrete user IDs or search strings.
Metrics/readiness are intended for internal scraping, not public internet exposure.

Run `cargo test --locked` for field, password, geometry and media unit tests.
Repository-level Docker integration tests verify real DB, API and background work.
