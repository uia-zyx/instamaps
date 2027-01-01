# Photo/video albums

Albums are persistent, owner-managed ordered references to posts, without
copying files or altering the photo/video storage system. New albums default
to private; owners explicitly choose public. Owners may group their own
draft/archived posts, but external visitors see only currently published posts
of the active album owner; counts and returned media follow that predicate.
Other users' posts cannot be added. Delete an album to remove only its
membership records, not its posts or files. Deleting a post automatically
removes its album memberships.

- `GET /api/v1/users/{id}/albums?before=<id>&limit=20`: descending album IDs,
  `{albums,has_more,next_cursor}`. A summary has id, owner_id, title,
  description, visibility, created_at, updated_at, posts_count.
- `GET /api/v1/albums/{id}?before=<cursor>&limit=20`:
  `{album,posts,has_more,next_cursor}`. Most recently added post first;
  cursor is opaque numeric membership position, not post ID. Limit 1–100.
  Private albums return 404 for non-owners.
- `POST /api/v1/albums` with `{title,description?,visibility?}` creates an
  album; returns its summary with 201. `PATCH /api/v1/albums/{id}` updates
  these optional fields; `DELETE` removes the album (204).
- `PUT /api/v1/albums/{album_id}/posts/{post_id}` (no body) adds an owned
  post. Repeating it is idempotent and preserves its order.
  `DELETE` removes just that membership. Both return
  `{album_id,post_id,added}` (200).
- All modifications require bearer authentication. Public reads may use
  anonymous or authenticated access; responses are private/no-store so
  personalized fields and draft/private data never enter shared caches.
