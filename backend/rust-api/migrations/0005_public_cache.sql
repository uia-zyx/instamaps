-- PostgreSQL authorizes every public feed cache hit against a revision in the same
-- REPEATABLE READ snapshot as the query. A random UUID avoids generation collisions
-- even after the DB is recreated. The Redis cache is always disposable.
CREATE TABLE instamaps_v3.public_cache_revision (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    revision uuid NOT NULL DEFAULT gen_random_uuid()
);
INSERT INTO instamaps_v3.public_cache_revision(singleton) VALUES(true);

CREATE FUNCTION instamaps_v3.invalidate_public_feed_cache()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, instamaps_v3 AS $$
BEGIN
    -- Transactional and independent from Redis or the API. Includes writes made
    -- by workers, migration SQL, cascades or other authorized database clients.
    INSERT INTO instamaps_v3.public_cache_revision(singleton,revision)
    VALUES(true,gen_random_uuid()) ON CONFLICT(singleton) DO UPDATE SET revision=EXCLUDED.revision;
    RETURN NULL;
END;
$$;

-- Statement-level invalidation (not one update for each row in a bulk statement).
-- Cover all source relations used by post_json including username/avatar changes,
-- like counts, comments, visibility/deletion and media link updates.
CREATE TRIGGER public_feed_revision_posts AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
ON instamaps_v3.posts FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_cache();
CREATE TRIGGER public_feed_revision_users AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
ON instamaps_v3.users FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_cache();
CREATE TRIGGER public_feed_revision_media AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
ON instamaps_v3.media FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_cache();
CREATE TRIGGER public_feed_revision_post_images AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
ON instamaps_v3.post_images FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_cache();
CREATE TRIGGER public_feed_revision_likes AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
ON instamaps_v3.likes FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_cache();
CREATE TRIGGER public_feed_revision_comments AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
ON instamaps_v3.comments FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_cache();
