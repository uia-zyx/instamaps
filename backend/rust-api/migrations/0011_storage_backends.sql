-- Existing assets keep their stable local location. New assets record the operator's selected store.
ALTER TABLE instamaps_v3.media ADD COLUMN storage_id text NOT NULL DEFAULT 'local';
ALTER TABLE instamaps_v3.media ADD CONSTRAINT media_storage_id_valid CHECK (storage_id COLLATE "C" ~ '^[a-z0-9_-]{1,32}$');
