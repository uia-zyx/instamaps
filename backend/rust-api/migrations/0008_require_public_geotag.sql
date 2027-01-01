-- New publication must have a valid WGS84 geotag.
-- No data rewrite or validation scan of historical published posts.
CREATE OR REPLACE FUNCTION instamaps_v3.require_public_geotag()
RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF NEW.status <> 'published' THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        -- Preserve any legacy published post if neither publication nor location changes.
        IF OLD.status = 'published' AND OLD.location IS NOT DISTINCT FROM NEW.location THEN
            RETURN NEW;
        END IF;
    END IF;
    IF NEW.location IS NULL OR ST_IsEmpty(NEW.location)
       OR NOT coalesce(ST_X(NEW.location) BETWEEN -180 AND 180
                       AND ST_Y(NEW.location) BETWEEN -90 AND 90, false) THEN
        RAISE EXCEPTION 'Published posts require a valid WGS84 geotag'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER require_public_geotag
BEFORE INSERT OR UPDATE OF status, location ON instamaps_v3.posts
FOR EACH ROW EXECUTE FUNCTION instamaps_v3.require_public_geotag();
