#!/bin/sh
# Runs once, when the database volume is first created.
# Creates the restricted role the API logs in with. It owns nothing and cannot bypass RLS.
set -e
psql -v ON_ERROR_STOP=1 -v pw="$APP_DB_PASSWORD" -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<'SQL'
CREATE ROLE docai_app LOGIN PASSWORD :'pw'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
SQL
