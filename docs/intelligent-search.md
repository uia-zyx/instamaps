# Intelligent public discovery

The search UI uses `POST /api/v1/search` with a JSON body. This is a read-only
operation, but POST keeps user-entered text out of browser history, request
URLs and ordinary reverse-proxy access logs. The endpoint does not persist
search history, call an external model, send search terms to third parties,
or cache personalized results. Normal post/feed filters and their existing
Redis cache are unchanged.

Example:

```json
{
  "q": "озёра",
  "type": "posts",
  "media": "image",
  "tags": ["путешествия"],
  "bbox": [37, 54, 40, 58],
  "from": "2025-01-01",
  "to": "2025-12-31",
  "sort": "relevance",
  "offset": 0,
  "limit": 20
}
```

- `type`: `posts` (default), `users`, `albums`. Empty `q` browses newest items.
- `sort`: `relevance` (default) or `recent` (newest first). Stable ties use
  descending creation timestamp then immutable numeric ID.
- Optional post-only filters: `media` = `image` or `video` (at least one such
  associated asset); `tags` = up to ten case-insensitive exact tags (all must
  match); `category` = case-insensitive exact category; bbox = WGS84
  [west,south,east,north] with antimeridian support; dates YYYY-MM-DD inclusive,
  UTC creation date. Unsupported filters for profiles/albums are rejected.
- `q` max 160 characters; `limit` 1–50, default 20; `offset` 0–2000.
  Response: `{"type":"posts","results":[...],"total_count":N,"has_more":true}`.
  Posts reuse the public post read model with viewer's own like/bookmark flags.
  Profiles expose only ID, username, bio, avatar URL. Albums expose public
  metadata and count of published posts, never private content.
- Public-only results: published posts from active authors, active public
  profiles, public albums from active owners. Even an authenticated owner
  cannot use discovery to return their own drafts or private albums.
  Private messages are outside this search. Their existing in-chat search
  is separate, authenticated, and permission-scoped.

## Ranking and storage

Migration 0014 creates stored, transactionally maintained full-text vectors
using explicit Russian and English PostgreSQL dictionaries. Posts weight
title/place A, tags/category B, description D. Profiles weight username A,
bio D; albums title A, description D. Searches combine both dictionaries to
match morphological variants, with escaped literal matching (no SQL wildcard
interpretation) and bounded typo recovery on title/location/category/tags,
username and album title using `pg_trgm` word similarity. Typo matching is
enabled for a query with at least one alphanumeric word of four characters,
and limits query length to 80 chars. Exact title dominates relevance, followed
by title/metadata literal and linguistic matches; description and typo matches
are lower signals. Results use deterministic metadata/timestamp/ID ranking,
not a popularity score or private profile.

Partial GIN indexes on discoverable rows serve full-text and typo candidates;
existing post-document trigram and spatial/tag indexes remain reusable.
Separate new indexes are feature-specific (the old literal feed indexes remain
unchanged). Rich JSON read models are produced only for the selected page, and
its exact count is from the same SQL snapshot. Search has a five-second
local statement budget; gateway rate limiting and PostgreSQL pool bounds still
apply. Public broad exact counts can remain costly on very large datasets;
do not infer production-scale latency from a small fixture. Monitor the
normalized route's latency and status; don't label telemetry with query text.

This is hybrid **lexical** search, not semantic AI, image recognition, or an
embedding model. A future optional local semantic service could add vector
candidate IDs, but must first prove retrieval quality, enforce the same
visibility constraints at read time, combine lexical and semantic rank,
support deletion/re-indexation and avoid sending user/search content externally.
No semantic model or separate service is required for this feature.

## Reproducible checks

After a successful disposable Compose deployment with migrations 0001–0014:

```sh
python3 tests/intelligent_search_smoke.py
```

This real API + PostgreSQL test creates synthetic tagged rows (including media
metadata but no upload bytes), checks weighted ranking and RU/EN stem/typo,
literal escaping, query validation, image/video/category/tags/date and
antimeridian filtering, stable pagination/counts, private/inactive exclusion,
user fields and album public post counts for anonymous/authenticated callers,
and transactionally updated search after edit/unpublish. Fixture rows are
removed in its finally block. The test should run only on a disposable CI
database. No external websites or private existing content are involved.
