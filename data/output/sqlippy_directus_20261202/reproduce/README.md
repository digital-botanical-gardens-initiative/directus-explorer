# Reproduce the Directus schema audit

Run from this directory with authorized read access to the production database container, Docker, a Rust toolchain and the PostgreSQL client development libraries. The only production command is `pg_dump` with a read-only session and a bounded lock wait. It reads the `public` schema without table contents, ownership or grants. Avoid sharing the dump, which can contain private schema definitions. The lint runs only against the temporary database.

```bash
set -euo pipefail
umask 077
scratch=$(mktemp -d)
container=sqlippy-directus-$(basename "$scratch" | tr -dc '[:alnum:]')
export POSTGRES_PASSWORD=$(openssl rand -hex 24)
trap 'docker stop "$container" >/dev/null 2>&1 || true; rm -rf -- "$scratch"' EXIT

docker exec directus-prod-database-1 sh -ec 'PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=15000" pg_dump --schema-only --no-owner --no-acl --schema=public --lock-wait-timeout=4s -U "$POSTGRES_USER" -d directus' > "$scratch/public.sql"
docker run -d --rm --name "$container" -e POSTGRES_PASSWORD -e POSTGRES_DB=audit -p 127.0.0.1::5432 postgis/postgis@sha256:01a6a70e41e6c4467c8f55f6063555ed72db2d6662cd0d571040d42eadaeb6f6 >/dev/null
export PGHOST=127.0.0.1 PGUSER=postgres PGDATABASE=audit PGPASSWORD="$POSTGRES_PASSWORD"
export PGPORT=$(docker port "$container" 5432/tcp | cut -d: -f2)
timeout 60 bash -c 'until psql -XAtqc "SELECT 1" >/dev/null 2>&1; do sleep 0.5; done'
# The image already owns the public namespace.
grep -vx 'CREATE SCHEMA public;' "$scratch/public.sql" | psql -Xq -1 -v ON_ERROR_STOP=1
# Isolate application tables from extension-owned routines and metadata in the copy.
psql -Xq -1 -v ON_ERROR_STOP=1 <<'SQL'
CREATE SCHEMA directus_app;
SELECT format('ALTER TABLE %s SET SCHEMA directus_app', c.oid::regclass)
FROM pg_class c WHERE c.relnamespace='public'::regnamespace AND c.relkind IN ('r','p')
AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.deptype='e') \gexec
SQL
export DATABASE_URL="host=$PGHOST port=$PGPORT user=$PGUSER password=$PGPASSWORD dbname=$PGDATABASE connect_timeout=5 options='-c default_transaction_read_only=on -c statement_timeout=30000'"
export CARGO_TARGET_DIR="$scratch/target"
cargo build -j 3 --locked
# No arguments selects default schema rules except per-function checks on server routines.
timeout 180 "$CARGO_TARGET_DIR/debug/directus-schema-lint" > findings.jsonl
```

The snapshot contained 62 application and Directus system tables, 44 owned sequences and no application views or standalone routines. Moving the tables inside the copy keeps their constraints, indexes and owned sequences together. A future snapshot with views or routines needs an expanded scope. The process does not reproduce access privileges, grants, extension objects, production statistics, application queries or row contents. The saved dependency lock identifies the revisions used for this audit.
