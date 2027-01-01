-- A durable, private upload receipt is separate from published media. No
-- instamaps_v3.media row exists until all normalized derivatives are durable.
ALTER TABLE instamaps_v3.media
 ADD COLUMN projection text NOT NULL DEFAULT 'flat' CHECK (projection IN ('flat','equirectangular')),
 DROP CONSTRAINT media_width_check,
 ADD CONSTRAINT media_width_by_projection CHECK (width BETWEEN 1 AND CASE WHEN projection='equirectangular' THEN 8192 ELSE 4096 END),
 ADD CONSTRAINT media_equirectangular_geometry CHECK (projection='flat' OR
    (kind='image' AND width=height*2 AND chat_conversation_id IS NULL));

CREATE TABLE instamaps_v3.media_upload_jobs (
 id uuid PRIMARY KEY,
 owner_id bigint REFERENCES instamaps_v3.users(id) ON DELETE SET NULL,
 client_id uuid,
 store_id text NOT NULL CHECK(store_id ~ '^[a-z0-9_-]{1,32}$'),
 raw_bytes bigint NOT NULL CHECK(raw_bytes BETWEEN 1 AND 67108864),
 raw_sha256 text NOT NULL CHECK(raw_sha256 ~ '^[0-9a-f]{64}$'),
 projection text NOT NULL CHECK(projection IN ('flat','equirectangular')),
 status text NOT NULL DEFAULT 'staging' CHECK(status IN ('staging','queued','processing','ready','failed')),
 error_code text CHECK(error_code IN ('invalid_media','processing_failed')),
 cleanup_pending boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(owner_id,client_id),
 CHECK((status='failed')=(error_code IS NOT NULL))
);
CREATE INDEX media_upload_jobs_pending_owner ON instamaps_v3.media_upload_jobs(owner_id)
 WHERE cleanup_pending;
CREATE INDEX media_upload_jobs_cleanup ON instamaps_v3.media_upload_jobs(updated_at)
 WHERE cleanup_pending;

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
       'kind', m.kind, 'projection', m.projection, 'mime_type', m.mime_type, 'width', m.width, 'height', m.height,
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

-- Fence old projection-less read models even in an empty installation.
UPDATE instamaps_v3.public_cache_revision SET revision=gen_random_uuid() WHERE singleton;
