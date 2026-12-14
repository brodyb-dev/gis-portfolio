#!/usr/bin/env bash
# Load data/dumps/stl_gis.dump (made by scripts/dump-db.ps1) into the server's database and set
# up the two read-only web roles. Run it on the server, from the deploy/ folder:
#
#     docker compose exec db bash /restore/restore.sh
#     docker compose restart tiles api
#
# It is safe to rerun: each run drops stl_gis and builds it again from the dump, so the result
# is the same every time. The tile server and API lose their connections while it runs; the
# restart afterwards also clears the API's cached statistics.
#
# Steps:
#   1. create or update tiles_reader and api_reader (passwords from deploy/.env)
#   2. drop and recreate stl_gis, with the postgis and pgrouting extensions
#   3. pg_restore the dump (tables, indexes, functions; not owners or grants)
#   4. apply db/serving/02_tile_functions.sql and 01_web_roles.sql, the same grant files the
#      Windows setup uses (etl/09_web_roles.py), so the published layers match
#   5. VACUUM ANALYZE, so the planner has statistics (pg_restore doesn't gather them, and
#      isochrones are much slower without them)
set -euo pipefail

DUMP=/dumps/stl_gis.dump
DB=stl_gis
ADMIN="${POSTGRES_USER:-postgres}"

# Fail early, with a clear message, if an input is missing.
: "${TILES_DB_PASSWORD:?TILES_DB_PASSWORD is not set; add it to deploy/.env and run docker compose up -d}"
: "${API_DB_PASSWORD:?API_DB_PASSWORD is not set; add it to deploy/.env and run docker compose up -d}"
if [ ! -f "$DUMP" ]; then
    echo "No dump at $DUMP. Copy stl_gis.dump into data/dumps/ in the repo on the server." >&2
    exit 1
fi

# psql as the admin user over the container's local socket. ON_ERROR_STOP makes any SQL error
# stop the script instead of carrying on.
run_psql() { psql -X -q -v ON_ERROR_STOP=1 --username "$ADMIN" "$@"; }

echo "1/5  Web roles"
# \getenv copies an environment variable into a psql variable, and :'name' pastes it in as a
# quoted SQL literal. The passwords never appear in the command line or the SQL text.
run_psql --dbname postgres <<'SQL'
\getenv tiles_pw TILES_DB_PASSWORD
\getenv api_pw API_DB_PASSWORD
SELECT 'CREATE ROLE tiles_reader' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tiles_reader')
\gexec
SELECT 'CREATE ROLE api_reader' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'api_reader')
\gexec
ALTER ROLE tiles_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'tiles_pw';
ALTER ROLE api_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'api_pw';
SQL

echo "2/5  Fresh $DB database with PostGIS and pgRouting"
run_psql --dbname postgres <<SQL
DROP DATABASE IF EXISTS $DB WITH (FORCE);
CREATE DATABASE $DB;
SQL
run_psql --dbname "$DB" <<SQL
CREATE EXTENSION postgis;
CREATE EXTENSION pgrouting;
GRANT CONNECT ON DATABASE $DB TO tiles_reader, api_reader;
SQL

echo "3/5  Restoring $DUMP (a few minutes)"
# --no-owner: everything belongs to the admin user here. --no-privileges: grants come from
# 01_web_roles.sql in the next step, the one place they are defined.
pg_restore --username "$ADMIN" --dbname "$DB" --no-owner --no-privileges \
    --jobs 2 --exit-on-error "$DUMP"

echo "4/5  Tile functions and read-only grants"
run_psql --dbname "$DB" -f /serving/02_tile_functions.sql -f /serving/01_web_roles.sql

echo "5/5  VACUUM ANALYZE"
vacuumdb --username "$ADMIN" --dbname "$DB" --analyze --jobs 2 --quiet

echo
echo "Done. Versions and published layers:"
run_psql --dbname "$DB" -At <<'SQL'
SELECT 'PostgreSQL ' || current_setting('server_version');
SELECT extname || ' ' || extversion FROM pg_extension WHERE extname IN ('postgis', 'pgrouting');
SELECT 'tables tiles_reader can read: ' || count(*) FROM information_schema.role_table_grants
WHERE grantee = 'tiles_reader' AND privilege_type = 'SELECT';
SELECT 'database size: ' || pg_size_pretty(pg_database_size(current_database()));
SQL
echo
echo "Next: docker compose restart tiles api"
