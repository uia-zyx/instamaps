# Social API (v1)

All endpoints are under `/api/v1`. Use a normal `Authorization: Bearer …` header for authenticated requests. There is no client-supplied actor identifier; the verified bearer subject determines ownership.

## Follow graph

- `GET /users/{id}/social` → `{followers_count,following_count,following_by_me}`. Public, optionally authenticated for viewer state. Inactive/missing profiles are `404`.
- `POST /users/{id}/follow`, `DELETE /users/{id}/follow` → the same counters; authentication required; repeat calls are idempotent. Self-follow is rejected (`400`).
- `GET /users/{id}/followers` and `/following?after=ID&limit=20` → `{users,has_more,next_cursor}` sorted by ascending user ID; no email or private fields. Limit 1–100. Copy `next_cursor` into `after` while `has_more=true`.

## Saved posts

- `GET /posts/{id}/bookmark`, `POST /posts/{id}/bookmark`, `DELETE /posts/{id}/bookmark` → `{bookmarked_by_me}`; auth required. Only public, active-author posts may be added or queried; removal is idempotent even if the post has since become hidden.
- `GET /users/me/bookmarks?offset=0&limit=20` → `{posts,total_count,total_pages}`, newest saved first. The list excludes drafts/archives and posts by inactive authors. It returns only the caller's saved posts; no public endpoint lists other users' bookmarks.
- `post_json` now includes `bookmarked_by_me` (always false anonymously), `comments_count`, and nullable `comments[].editedAt`.

## Comments

- `PATCH /posts/{post_id}/comments/{comment_id}` with `{text}` → the existing comment shape and `editedAt` timestamp (nullable if unchanged). Trims and validates 1–2000 characters.
- `DELETE /posts/{post_id}/comments/{comment_id}` → `204` once removed, `404` thereafter. Only the comment's own author may modify or delete it; visible post and same-post membership are checked transactionally. Private posts remain accessible only under the existing owner visibility rules.
- Reads return deleted comments no longer; counts reflect persisted rows, not display previews. Original comment history is not promised (the single edited timestamp indicates an edit). Exact comment text is treated as normal user data and not included in logs/events.

The SQL migration adds follows and bookmarks with unique constraints, a self-follow guard, foreign keys with cascades, indexes for graph traversals/newest bookmarks, and an additive nullable comment edit timestamp. Existing user, post and comment rows are preserved.

## Verification

`python3 tests/social_smoke.py` against the real locally-running Compose test instance creates new synthetic accounts/posts and checks authorization, pagination, duplicate follows/bookmarks, private bookmark isolation, owner-only edits/deletes, and exclusion of archived posts. Run it only on an isolated development/test instance. It reuses helpers in `tests/integration_smoke.py`. Rust unit tests cover bounded inputs and comment validation.
