-- Additive ranked public discovery. Old literal /posts search and its indexes stay unchanged.
-- Both dictionary configurations are explicit: generated expressions are deterministic and
-- independent of the database default_text_search_config.
CREATE FUNCTION instamaps_v3.discovery_lexemes(body text)
RETURNS tsvector LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
 SELECT to_tsvector('pg_catalog.russian'::regconfig,coalesce(body,'')) ||
        to_tsvector('pg_catalog.english'::regconfig,coalesce(body,''))
$$;
CREATE FUNCTION instamaps_v3.discovery_lookup(a text,b text,c text,d text[])
RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
 SELECT lower(concat_ws(' ',a,b,c,array_to_string(d,' ')))
$$;
CREATE FUNCTION instamaps_v3.discovery_post_vector(t text,place text,category text,tags text[],body text)
RETURNS tsvector LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
 SELECT setweight(instamaps_v3.discovery_lexemes(t),'A') ||
        setweight(instamaps_v3.discovery_lexemes(place),'A') ||
        setweight(instamaps_v3.discovery_lexemes(array_to_string(tags,' ')),'B') ||
        setweight(instamaps_v3.discovery_lexemes(category),'B') ||
        setweight(instamaps_v3.discovery_lexemes(body),'D')
$$;
CREATE FUNCTION instamaps_v3.discovery_profile_vector(title text,body text)
RETURNS tsvector LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
 SELECT setweight(instamaps_v3.discovery_lexemes(title),'A') ||
        setweight(instamaps_v3.discovery_lexemes(body),'D')
$$;

ALTER TABLE instamaps_v3.posts
 ADD COLUMN discovery_vector tsvector GENERATED ALWAYS AS
   (instamaps_v3.discovery_post_vector(title,place_name,category,tags,description)) STORED,
 ADD COLUMN discovery_lookup text GENERATED ALWAYS AS
   (instamaps_v3.discovery_lookup(title,place_name,category,tags)) STORED;
CREATE INDEX instamaps_v3_posts_discovery_fts ON instamaps_v3.posts
 USING gin(discovery_vector) WHERE status='published';
-- Typo candidates are intentionally restricted to short descriptive metadata; full descriptions
-- use linguistic, existing literal search instead. This prevents a long description dominating.
CREATE INDEX instamaps_v3_posts_discovery_typo ON instamaps_v3.posts
 USING gin(discovery_lookup gin_trgm_ops) WHERE status='published';

ALTER TABLE instamaps_v3.users
 ADD COLUMN discovery_vector tsvector GENERATED ALWAYS AS
   (instamaps_v3.discovery_profile_vector(username,bio)) STORED,
 ADD COLUMN discovery_lookup text GENERATED ALWAYS AS (lower(username)) STORED;
CREATE INDEX instamaps_v3_users_discovery_fts ON instamaps_v3.users
 USING gin(discovery_vector) WHERE is_active;
CREATE INDEX instamaps_v3_users_discovery_typo ON instamaps_v3.users
 USING gin(discovery_lookup gin_trgm_ops) WHERE is_active;

ALTER TABLE instamaps_v3.albums
 ADD COLUMN discovery_vector tsvector GENERATED ALWAYS AS
   (instamaps_v3.discovery_profile_vector(title,description)) STORED,
 ADD COLUMN discovery_lookup text GENERATED ALWAYS AS (lower(title)) STORED;
CREATE INDEX instamaps_v3_albums_discovery_fts ON instamaps_v3.albums
 USING gin(discovery_vector) WHERE visibility='public';
CREATE INDEX instamaps_v3_albums_discovery_typo ON instamaps_v3.albums
 USING gin(discovery_lookup gin_trgm_ops) WHERE visibility='public';
