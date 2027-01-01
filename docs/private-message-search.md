# Private message search and jump-to-result

Two authenticated read-only endpoints are scoped to a single direct conversation:

| Request | Request data | Response |
|---|---|---|
| POST `/api/v1/conversations/{id}/messages/search` | JSON `{q,before?,limit?}` | `{messages,has_more}`, newest message ID first |
| GET `/api/v1/conversations/{id}/messages/context?message_id=123&limit=50` | Numeric focal ID and optional limit | `{messages,has_older,has_newer}`, ascending IDs |

Search uses **POST** intentionally: private query text never belongs in request
URLs, browser histories, reverse-proxy access/error logs, metric labels or trace
attributes. It is not a new write endpoint and does not mutate conversations.
Search is a case-insensitive literal substring; SQL wildcard characters
`%`, `_` and the escape character `!` are escaped before binding. Query length
1–120 characters (bounded UTF-8 bytes), default page size 30/max50; `before` is an
exclusive numeric ID cursor. Deleted messages are not returned, and edits affect
the current searchable text rather than preserving searchable historical bodies.

The context endpoint jumps to an existing non-deleted hit in the same conversation.
It returns up to 100 nearest messages (default50), fills available space on either
side, and reports older/newer history. If the hit was deleted or does not belong to
that conversation, it returns 404. Neighboring deleted messages are normal empty-
body tombstones, consistent with ordinary history. The caller can continue loading
with existing `GET .../messages?before=...` or `?after=...` independently.

Authentication and active participant membership are checked before the retrieval,
inside a read-only repeatable-read database snapshot with no row lock, so searching
does not block sends/edits with a conversation write lock. Nonparticipants receive
404; no global message search exists. Both endpoints leave read cursors untouched:
the client should explicitly mark messages read only when the user reaches the live
conversation, not when viewing historical search context.

Search uses the existing conversation/ID index and bounded substring scan; there is
no added global body index, cache or stored search history. At most four expensive
searches per backend replica and one per authenticated user are in flight; a
search-specific 2-second SQL deadline returns a retryable 429 if scanning takes
too long. A future index requires representative measured workload evidence.

No query/raw body, IDs or credentials are added to logs, metrics or OpenTelemetry
attributes. The gateway must keep request-body logging disabled; external ingress
and reverse proxies require the same privacy policy. Standard no-store response
headers apply.

The repository integration test `tests/message_search_smoke.py` exports
`check_message_search(owner,friend,stranger,conversation_id,outsider_user_id)`
for the existing actual three-user social smoke. It verifies membership and cross-
conversation isolation, literal wildcard escaping, keyset paging, context
navigation, unchanged database read receipts, editing/deletion and absence of the
private fixture marker in actual logs, Prometheus and a sampled Tempo trace when
monitoring is enabled. The API smoke reuses existing tokens; the separate
private search trace test signs in one of the same isolated fixture accounts after
the browser checks so a trace outage cannot hide functional UI results.
