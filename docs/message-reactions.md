# Message reactions

Only the two authenticated participants of a direct conversation may react.
Each participant can choose one of six supported emoji (👍 ❤️ 😂 😮 😢 🔥).
Repeating the same selection or removing an absent reaction is idempotent.

| Method | Route | Request |
|---|---|---|
| PUT | `/api/v1/conversations/{cid}/messages/{mid}/reaction` | `{"emoji":"👍"}` |
| DELETE | `/api/v1/conversations/{cid}/messages/{mid}/reaction` | No body |

Both return the full current message, including `reactions: [{emoji,user_id}]`
limited to the two authorized participants. The frontend aggregates counts and
indicates the current account's selection. Reactions are stored in PostgreSQL
and synchronized across sessions through the existing participant-only
`message.updated` WebSocket hint. The hint contains IDs, not reaction data or
message bodies. No fake optimistic count is accepted after an API failure.

Deleted messages cannot receive reactions; related rows are physically removed
on soft deletion. The database guard validates membership and live message
state. Reaction changes do not alter chat ordering, read cursors or unread
counts. Anonymous users and outsiders cannot retrieve or modify reactions.
See `tests/messaging_ws_smoke.py` and the real two-user browser regression.
