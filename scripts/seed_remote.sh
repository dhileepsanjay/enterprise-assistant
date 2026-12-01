#!/usr/bin/env sh
# Load seed/ (store schema + data) into a hosted Postgres such as Neon or Supabase.
# Uses psql from the postgres:16 Docker image, so nothing needs to be installed locally.
#
#   ./scripts/seed_remote.sh "postgresql://USER:PASSWORD@HOST/DB?sslmode=require"
#
# Run it once on an empty database. Tables added by the app (users, documents, chunks) and the
# read-only role are created by the API itself on first start.
set -eu
URL="${1:?usage: $0 <postgres connection url>}"
DIR="$(cd "$(dirname "$0")/.." && pwd)/seed"
docker run --rm -v "$DIR:/seed:ro" postgres:16 sh -c '
  psql "$0" -v ON_ERROR_STOP=1 -q -f /seed/01_schema.sql &&
  psql "$0" -v ON_ERROR_STOP=1 -q -f /seed/02_data.sql &&
  psql "$0" -At -c "SELECT '"'"'customers='"'"' || (SELECT count(*) FROM customers) || '"'"' orders='"'"' || (SELECT count(*) FROM orders)"
' "$URL"
