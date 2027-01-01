-- One canonical, bounded emoji per reactor/post. Likes remain independent.
CREATE TABLE instamaps_v3.post_reactions (
    post_id bigint NOT NULL REFERENCES instamaps_v3.posts(id) ON DELETE CASCADE,
    user_id bigint NOT NULL REFERENCES instamaps_v3.users(id) ON DELETE CASCADE,
    emoji text NOT NULL CHECK(emoji IN ('👍','❤️','😂','😮','😢','🔥')),
    PRIMARY KEY (post_id,user_id)
);
-- Supports the existing user deletion cascade; post_id already leads the PK.
CREATE INDEX post_reactions_user ON instamaps_v3.post_reactions(user_id);

-- Only aggregate counts and the viewer's own choice. Visibility and active
-- users are checked defensively even when callers already authorize a post.
-- No reaction user IDs, timestamps or individual activity leave the DB view.
CREATE FUNCTION instamaps_v3.post_reaction_summary(post_key bigint, viewer_key bigint)
RETURNS jsonb LANGUAGE sql STABLE AS $$
 SELECT jsonb_build_object(
   'reactions', coalesce(jsonb_agg(jsonb_build_object('emoji',g.emoji,'count',g.total)
     ORDER BY array_position(ARRAY['👍','❤️','😂','😮','😢','🔥']::text[],g.emoji)), '[]'::jsonb),
   'my_reaction', max(g.emoji) FILTER (WHERE g.mine)
 )
 FROM (
   SELECT r.emoji,count(*) AS total,bool_or(viewer_key>0 AND r.user_id=viewer_key) AS mine
   FROM instamaps_v3.post_reactions r
   JOIN instamaps_v3.users actor ON actor.id=r.user_id AND actor.is_active
   JOIN instamaps_v3.posts p ON p.id=r.post_id AND p.status='published'
   JOIN instamaps_v3.users owner ON owner.id=p.author_id AND owner.is_active
   WHERE r.post_id=post_key
   GROUP BY r.emoji
 ) g
$$;

-- Empty transition tables from repeated idempotent PUT/DELETE requests must
-- not invalidate warm anonymous Redis entries. Real writes, cascades and
-- direct authorized SQL all rotate the existing transactional revision.
CREATE FUNCTION instamaps_v3.invalidate_public_feed_post_reactions()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, instamaps_v3 AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM affected_reactions) THEN
        INSERT INTO instamaps_v3.public_cache_revision(singleton,revision)
        VALUES(true,gen_random_uuid()) ON CONFLICT(singleton) DO UPDATE SET revision=EXCLUDED.revision;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER public_feed_revision_post_reactions_insert
AFTER INSERT ON instamaps_v3.post_reactions REFERENCING NEW TABLE AS affected_reactions
FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_post_reactions();
CREATE TRIGGER public_feed_revision_post_reactions_update
AFTER UPDATE ON instamaps_v3.post_reactions REFERENCING NEW TABLE AS affected_reactions
FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_post_reactions();
CREATE TRIGGER public_feed_revision_post_reactions_delete
AFTER DELETE ON instamaps_v3.post_reactions REFERENCING OLD TABLE AS affected_reactions
FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_post_reactions();
CREATE TRIGGER public_feed_revision_post_reactions_truncate
AFTER TRUNCATE ON instamaps_v3.post_reactions
FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_cache();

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
       'preview_url', '/media/' || m.id || '-preview.jpg', 'full_url', '/media/' || m.relative_path,
       'kind', m.kind, 'mime_type', m.mime_type, 'width', m.width, 'height', m.height,
       'duration_ms', m.duration_ms, 'video_url', CASE WHEN m.kind='video' THEN '/media/' || m.relative_path ELSE NULL END
       ) ORDER BY pi.position), '[]'::jsonb)
       FROM instamaps_v3.post_images pi JOIN instamaps_v3.media m ON m.id=pi.media_id
       WHERE pi.post_id=p.id),
   'comments', (SELECT coalesce(jsonb_agg(row_to_json(c) ORDER BY c."createdAt",c.id),'[]'::jsonb)
       FROM (SELECT x.id::text AS id, x.user_id::text AS "userId", cu.username AS "user",
                x.text, x.created_at AS "createdAt", x.edited_at AS "editedAt"
             FROM instamaps_v3.comments x JOIN instamaps_v3.users cu ON cu.id=x.user_id
             WHERE x.post_id=p.id ORDER BY x.created_at DESC,x.id DESC LIMIT 20) c)
 ) || instamaps_v3.post_reaction_summary(p.id,viewer_key)
 FROM instamaps_v3.posts p JOIN instamaps_v3.users u ON u.id=p.author_id WHERE p.id=post_key
$$;

-- Old cached payloads lack reaction fields; fence them even with no reactions.
UPDATE instamaps_v3.public_cache_revision SET revision=gen_random_uuid() WHERE singleton;
