# Direct messages

Durable one-to-one messages are stored in the dedicated PostgreSQL schema, with a unique
sorted pair of users per conversation. Conversations and history require an authenticated
participant. Unauthorized direct access to someone else's conversation is not distinguishable
from a nonexistent conversation. Public user search requires authentication, returns only
profile fields (never email/password) and matches a bounded literal username.

## REST

| Method | Path | Payload/response |
|--|--|--|
| GET | /api/v1/users/search?q=... | `{users:[{id,username,bio,avatar_url}]}` (max 20, query 2–64 chars) |
| POST | /api/v1/conversations | `{user_id}` returns the conversation; idempotent per sorted user pair |
| GET | /api/v1/conversations?offset=0&limit=100 | `{conversations:[...],has_more}`, most recently updated first, max 100 |
| GET | /api/v1/conversations/{id}/messages?before=&after=&limit= | `{messages:[...],has_more}`, ascending IDs; one exclusive cursor only, 1–100 per page |
| POST | /api/v1/conversations/{id}/messages | `{body,client_id,reply_to_id?}` → Message |
| PATCH | /api/v1/conversations/{id}/messages/{message_id} | `{body}` → Message (author only) |
| DELETE | /api/v1/conversations/{id}/messages/{message_id} | Author-only soft deletion returning tombstone Message |
| POST | /api/v1/conversations/{id}/read | `{message_id}` → `{message_id}` (actual monotonic own read cursor) |

A conversation contains `{id,peer,last_message,unread_count,updated_at,peer_read_message_id}`.
`last_message` is null before the first send. Message fields:
`{id,conversation_id,sender_id,body,client_id,created_at,edited_at,deleted_at,reply_to_id}`.
IDs are integral numbers (JavaScript-safe range); `client_id` is a non-nil client-generated UUID.
Messages contain 1–4000 valid characters, max 16KiB UTF-8. Retrying the same UUID as the same
sender in the same conversation returns the existing message, including any later edit/delete,
without a duplicate row or notification. First accepted body wins. Replies must reference an
existing message in that conversation. Edits and soft deletions preserve its ID; deletion clears
body bytes from the current table and retains the tombstone so reply/read cursors remain stable.

The access check and mutations run in a transaction. The conversation row lock serializes
sends, edits/deletes and monotonic read updates across backend replicas. Indexes support
conversation history, unread counts, recent peer conversations and literal username search.
Direct SQL imports cannot insert a sender outside the two participants or a cross-thread reply.

## WebSocket

Connect to `/api/v1/messages/ws` on the same origin. The first client text frame within five seconds:

```json
{"type":"auth","token":"<existing bearer JWT>"}
```

The server validates the REST JWT and active user, then sends `{"type":"authenticated"}`.
Do not put the JWT in URLs, query strings, subprotocols or logs. The endpoint rejects all query
parameters and a missing/foreign/null Origin. The gateway must preserve the original Host and
scheme; use `INSTAMAPS_PUBLIC_ORIGIN=https://photos.example` behind a configured TLS ingress if
the observed Host/proto differ from the browser's external origin.

After authentication, messages are only invalidation hints, not message content:

```json
{"type":"message.created","conversation_id":42,"message_id":51}
```

Other types are `message.updated`, `message.deleted`, `conversation.read`. All writes and reads
of durable message content use REST. Typing indicators, online presence claims, file attachments
in chat and group conversations are not part of this release. The server sends a protocol Ping
every 25 seconds; standard WebSocket clients reply Pong automatically. Session expires with the
original JWT. Frame/message max 8192 bytes and write buffer max65536; global connection slots
default 128 per backend replica (`WS_CONNECTION_LIMIT`, 8–512), max four per user per replica.
No second auth frame or arbitrary client data after the handshake.

The PostgreSQL `LISTEN/NOTIFY` signal is written inside the same transaction, contains only two
participant IDs/conversation ID/message ID/type, and becomes visible on commit. One PgListener
per API process (one pool connection) relays to bounded local broadcast receivers. Each socket
filters by the authenticated participant and emits only type/conversation/message ID; message
body stays in PostgreSQL. Cross-replica delivery works via the shared DB, not in-process memory.
A listener disconnect, buffer lag or missed event can never erase a durable message; the client
gets a `{"type":"resync"}` hint and re-reads REST history/inbox. Reconnect/poll as fallback.

Metrics: `instamaps_ws_connections`, `instamaps_ws_authenticated_connections`,
`instamaps_ws_listener_connected`, `instamaps_ws_events_sent_total`,
`instamaps_ws_resync_total`, `instamaps_ws_rejected_total`. No user/peer/conversation labels.
All metrics and DB remain internal. This is access-controlled communication, not end-to-end
encryption: PostgreSQL and authorized server operators can read active message bodies. Use HTTPS
for network confidentiality and deployment-specific encrypted storage/backup retention policies.
Soft deletion does not guarantee historical WAL/backup erasure.

## Tests

DB-independent Rust unit tests validate length/character limits, valid IDs, escaped search,
strict Origin/port checks and public notification fields. The repository-level integration smoke
must confirm real PostgreSQL persistence, repeat requests, participant checks, cursor order,
edits/tombstones/read receipts, and actual WebSocket behavior. The optional standard-library
`tests/messaging_ws_smoke.py` exports `check_ws(owner_token,peer_token,stranger_token,conversation_id)`
for the Docker integration suite; no additional account registration or Python dependency needed.
