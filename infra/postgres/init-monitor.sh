#!/bin/sh
set -eu
# Run only when the dedicated v3 volume initializes. No changes to original volumes.
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=ON_ERROR_STOP=1 --set=monitor_password="$PG_MONITOR_PASSWORD" <<'SQL'
CREATE ROLE instamaps_monitor LOGIN PASSWORD :'monitor_password';
GRANT pg_monitor TO instamaps_monitor;
GRANT CONNECT ON DATABASE instamaps TO instamaps_monitor;
SQL
