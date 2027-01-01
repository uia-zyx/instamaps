# Following feed

Use the existing authenticated feed endpoint with an opt-in scope:

```http
GET /api/v1/posts?following=true&offset=0&limit=20
Authorization: Bearer <session token>
```

The response remains `{posts,total_count,total_pages}`, with the same post
read model and ordering (created time descending, then ID descending). It includes
only **published posts by currently active users the viewer follows**.
It does not include the viewer's own posts, drafts/archives, inactive accounts,
or unrelated authors. An empty following list returns a genuinely empty feed,
not public recommendations or fixture content. Missing/invalid authentication
returns 401. Following is disabled by default; `following=false` is exactly the
ordinary feed. `status=published` may be combined with following;
`status=draft` or `status=archived` returns 400 for that scope.

All existing filters work together: title/query, category, comma-separated tags,
WGS84 bbox, valid polygon WKT, radius, author_id, offset and limit. Count and page
queries use the same predicate in one repeatable-read snapshot. The existing
10,000+ offset path materializes only the selected page IDs before hydrating
post details for both ordinary and following queries.

The following-only query appends a static EXISTS semi-join against
`instamaps_v3.follows(follower_id,following_id)` using the already authenticated
viewer bind value, backed by the existing primary key. Explicit published/self
predicates and the existing active-author join prevent private visibility changes.
No extra SQL parameter, schema, speculative index or query cache key was needed.

Following is personalized and always bypasses the shared public Redis cache.
The next request sees a committed follow/unfollow or author visibility change
directly from PostgreSQL; ordinary public cache keys and transactional invalidation
are unchanged. No persisted search/history or fake UI state is introduced.

The Docker CI integration helper `tests/following_feed_smoke.py` reuses the actual
three synthetic social test accounts; it creates and removes its own fixtures,
tests follow/unfollow, temporarily deactivates and restores only the known generated
outsider account to verify author visibility, checks exact count/order/pagination
(including the deep materialized page branch), verifies geo/tag/category/search/
author filters, rejects anonymous/private-state access, and proves the normal
public feed remains independent.
