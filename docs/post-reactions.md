# Post emoji reactions

Published posts expose aggregate `reactions: [{emoji,count}]` in fixed order (👍 ❤️ 😂 😮 😢 🔥; omit zero counts), plus `my_reaction` (the signed-in viewer's choice or null). Anonymous viewers always receive null. No reactor identifiers are returned. Counts include active users; archived/draft posts expose empty reactions and null. Existing choices are retained while a post is unpublished, but cannot be mutated or read until it is published again.

- PUT /api/v1/posts/{id}/reaction, JSON body `{"emoji":"👍"}`: set or replace one canonical reaction.
- DELETE /api/v1/posts/{id}/reaction: remove the authenticated viewer's reaction.
- Both return just `{reactions,my_reaction}`. Authentication is mandatory, only active published posts are accepted, and unsupported emojis are rejected.
- Likes remain independent. Setting the same emoji or deleting an absent reaction is a true database no-op, preserving the public cache revision. Actual changes, cascades and truncates invalidate public feed cache transactionally.
- The migration preserves every existing post/media/social field. No notification or reaction list of individual users is added.

The focused REST smoke test uses isolated real accounts and a synthetic publication. It verifies replacement, aggregate counts, authenticated viewer selection, anonymous privacy, independent likes, archived/draft visibility, no-op revision, and deletion cascade.
