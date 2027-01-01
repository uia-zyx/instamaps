CREATE EXTENSION IF NOT EXISTS pg_trgm;
-- The inputs are text/text[] only: deterministic lower/string join, so the generated
-- columns stay in sync for Rust writes and carefully controlled legacy imports.
CREATE OR REPLACE FUNCTION instamaps_v3.search_document(t text, d text, place text, tags text[])
RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
 SELECT lower(t || E'\n' || d || E'\n' || coalesce(place,'') || E'\n' || array_to_string(tags, E'\n'))
$$;
CREATE OR REPLACE FUNCTION instamaps_v3.normalized_tags(tags text[])
RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
 SELECT ARRAY(SELECT lower(x) FROM unnest(tags) AS x)
$$;
ALTER TABLE instamaps_v3.posts ADD COLUMN search_text text
    GENERATED ALWAYS AS (instamaps_v3.search_document(title,description,place_name,tags)) STORED;
ALTER TABLE instamaps_v3.posts ADD COLUMN tags_ci text[]
    GENERATED ALWAYS AS (instamaps_v3.normalized_tags(tags)) STORED;
CREATE INDEX instamaps_v3_posts_search_trgm ON instamaps_v3.posts USING gin(search_text gin_trgm_ops);
CREATE INDEX instamaps_v3_posts_tags_ci ON instamaps_v3.posts USING gin(tags_ci);
CREATE INDEX instamaps_v3_posts_geography ON instamaps_v3.posts USING gist((location::geography)) WHERE location IS NOT NULL;
