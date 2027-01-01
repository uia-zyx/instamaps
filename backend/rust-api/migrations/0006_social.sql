-- Social relations: unique rows, cascading references, and a DB-level self-follow guard.
-- Additive migration; no previously stored user/post/comment rows are removed.
CREATE TABLE IF NOT EXISTS instamaps_v3.follows (
    follower_id bigint NOT NULL REFERENCES instamaps_v3.users(id) ON DELETE CASCADE,
    following_id bigint NOT NULL REFERENCES instamaps_v3.users(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (follower_id, following_id),
    CHECK (follower_id <> following_id)
);
CREATE INDEX IF NOT EXISTS instamaps_v3_follows_reverse
    ON instamaps_v3.follows(following_id, follower_id);

CREATE TABLE IF NOT EXISTS instamaps_v3.bookmarks (
    user_id bigint NOT NULL REFERENCES instamaps_v3.users(id) ON DELETE CASCADE,
    post_id bigint NOT NULL REFERENCES instamaps_v3.posts(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, post_id)
);
CREATE INDEX IF NOT EXISTS instamaps_v3_bookmarks_recent
    ON instamaps_v3.bookmarks(user_id, created_at DESC, post_id DESC);
CREATE INDEX IF NOT EXISTS instamaps_v3_bookmarks_post
    ON instamaps_v3.bookmarks(post_id);

ALTER TABLE instamaps_v3.comments ADD COLUMN IF NOT EXISTS edited_at timestamptz;

-- Extend the existing bounded public read model. Bookmark state is strictly scoped to the viewer;
-- anonymous viewer key 0 cannot reference a valid user and always yields false.
CREATE OR REPLACE FUNCTION instamaps_v3.post_json(post_key bigint, viewer_key bigint)
RETURNS jsonb LANGUAGE sql STABLE AS $$
 SELECT jsonb_build_object(
   'id', p.id,
   'title', p.title,
   'description', p.description,
   'status', p.status,
   'author_id', p.author_id,
   'author', jsonb_build_object('id', u.id, 'username', u.username, 'avatar_url', u.avatar_url),
   'location', CASE WHEN p.location IS NULL THEN NULL ELSE ST_AsGeoJSON(p.location)::jsonb END,
   'place_name', p.place_name,
   'category', p.category,
   'tags', to_jsonb(p.tags),
   'views', p.views,
   'is_edited', p.is_edited,
   'created_at', p.created_at,
   'updated_at', p.updated_at,
   'likes_count', (SELECT count(*) FROM instamaps_v3.likes l WHERE l.post_id=p.id),
   'liked_by_me', EXISTS(SELECT 1 FROM instamaps_v3.likes l WHERE l.post_id=p.id AND l.user_id=viewer_key),
   'bookmarked_by_me', EXISTS(SELECT 1 FROM instamaps_v3.bookmarks b WHERE b.post_id=p.id AND b.user_id=viewer_key),
   'comments_count', (SELECT count(*) FROM instamaps_v3.comments c WHERE c.post_id=p.id),
   'images', (SELECT coalesce(jsonb_agg(jsonb_build_object(
       'id', m.id, 'thumb_url', '/media/' || m.id || '-thumb.jpg',
       'preview_url', '/media/' || m.id || '-preview.jpg', 'full_url', '/media/' || m.id || '.jpg'
       ) ORDER BY pi.position), '[]'::jsonb)
       FROM instamaps_v3.post_images pi JOIN instamaps_v3.media m ON m.id=pi.media_id
       WHERE pi.post_id=p.id),
   'comments', (SELECT coalesce(jsonb_agg(row_to_json(c) ORDER BY c."createdAt",c.id),'[]'::jsonb)
       FROM (SELECT x.id::text AS id, x.user_id::text AS "userId", cu.username AS "user",
                x.text, x.created_at AS "createdAt", x.edited_at AS "editedAt"
             FROM instamaps_v3.comments x JOIN instamaps_v3.users cu ON cu.id=x.user_id
             WHERE x.post_id=p.id ORDER BY x.created_at DESC,x.id DESC LIMIT 20) c)
 )
 FROM instamaps_v3.posts p JOIN instamaps_v3.users u ON u.id=p.author_id WHERE p.id=post_key
$$;
