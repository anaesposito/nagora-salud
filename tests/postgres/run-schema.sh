#!/usr/bin/env bash
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]] || exit 2
ct="nagora-pg-schema-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
trap 'docker rm -fv "$ct" >/dev/null 2>&1 || true' EXIT
docker run -d --name "$ct" --network none -e POSTGRES_PASSWORD="$(openssl rand -hex 24)" -e POSTGRES_DB=nagora_schema postgres:16-alpine >/dev/null
for attempt in {1..60}; do
 if docker exec "$ct" pg_isready -h 127.0.0.1 -U postgres -d nagora_schema >/dev/null 2>&1; then break; fi
 sleep 1
done
docker exec -i "$ct" psql -X -v ON_ERROR_STOP=1 -U postgres -d nagora_schema --single-transaction < migrations_postgres/001_schema.sql
docker exec -i "$ct" psql -X -v ON_ERROR_STOP=1 -U postgres -d nagora_schema < tests/postgres/schema.sql
