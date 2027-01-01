-- A repeated idempotent POST/DELETE like affects no rows. The old statement
-- trigger still changed the global public feed revision, invalidating every
-- warm Redis key. Preserve generation only for truly zero-row statements.
-- Likes are narrow rows: transition tables retain statement-level (rather than
-- per-row) invalidation for bulk statements and FK cascades.
CREATE FUNCTION instamaps_v3.invalidate_public_feed_likes_if_rows()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, instamaps_v3 AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM affected_likes) THEN
        -- Same atomic revision update and random UUID as migration 0005.
        INSERT INTO instamaps_v3.public_cache_revision(singleton,revision)
        VALUES(true,gen_random_uuid()) ON CONFLICT(singleton) DO UPDATE SET revision=EXCLUDED.revision;
    END IF;
    RETURN NULL;
END;
$$;

DROP TRIGGER public_feed_revision_likes ON instamaps_v3.likes;

-- PostgreSQL requires one event per statement trigger with transition tables.
-- INSERT ... ON CONFLICT DO NOTHING and DELETE of absent rows have empty sets.
-- UPDATE invalidates conservatively whenever any row is affected (including
-- changed association keys); DELETE includes FK-cascaded rows.
CREATE TRIGGER public_feed_revision_likes_insert
AFTER INSERT ON instamaps_v3.likes
REFERENCING NEW TABLE AS affected_likes
FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_likes_if_rows();
CREATE TRIGGER public_feed_revision_likes_update
AFTER UPDATE ON instamaps_v3.likes
REFERENCING NEW TABLE AS affected_likes
FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_likes_if_rows();
CREATE TRIGGER public_feed_revision_likes_delete
AFTER DELETE ON instamaps_v3.likes
REFERENCING OLD TABLE AS affected_likes
FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_likes_if_rows();
-- TRUNCATE has no transition table and may remove any number of rows.
CREATE TRIGGER public_feed_revision_likes_truncate
AFTER TRUNCATE ON instamaps_v3.likes
FOR EACH STATEMENT EXECUTE FUNCTION instamaps_v3.invalidate_public_feed_cache();
