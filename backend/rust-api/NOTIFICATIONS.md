# Social notification center

The notification inbox is intentionally separate from public feeds, Redis, direct
messages, and Kafka. It is an authenticated, persistent PostgreSQL read model.
Follows, likes and comments insert notifications within their source transaction;
a transaction rolled back leaves no notification. Idempotent actions generate
one row only. Unfollow, unlike, and deletion remove the affected notification.
Notifications about hidden/archived posts or inactive actors/recipients are
excluded from the list and unread counter. Existing rows are not retroactively
backfilled. There are no external deliveries or private message previews.

- `GET /api/v1/notifications?before=<id>&limit=20` returns descending IDs,
  `notifications`, `has_more` and total visible `unread_count`. Continue with
  the final returned ID. Page size 1–100. Each item contains `id`, `kind`
  (follow/like/comment), public `actor` (id, username, optional avatar_url),
  nullable `post_id` and `comment_id`, `created_at`, and nullable `read_at`.
- `POST /api/v1/notifications/read` accepts `{"through_id":id}` to mark the
  recipient's visible unread items with IDs <= the supplied ID. Passing `{}`
  marks all currently visible unread items. Returns `marked_count` and
  remaining `unread_count`. Repeating a read is idempotent.
- Both endpoints require bearer authentication and return private/no-store.
  There is no notification WebSocket; clients may refresh while visible.
  Send the latest rendered notification ID to avoid marking newer unseen events.
