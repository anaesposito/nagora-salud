#!/usr/bin/env bash
# Only execute inside the isolated hosted GitHub Actions runner (Docker required).
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ "${GITHUB_ACTIONS:-}" != true || "${RUNNER_ENVIRONMENT:-}" != github-hosted ]]; then
  echo 'Run only inside GitHub-hosted ephemeral runner'; exit 2
fi
prefix="nagora-pg-poc-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
source_ct="${prefix}-source"; replacement_ct="${prefix}-replacement"; restore_ct="${prefix}-restore"
source_vol="${prefix}-source-data"; restore_vol="${prefix}-restore-data"
work=$(mktemp -d "${RUNNER_TEMP}/nagora-pg-poc.XXXXXX")
password=$(openssl rand -hex 24)
image=postgres:16-alpine
cleanup() {
  for container in "$source_ct" "$replacement_ct" "$restore_ct"; do
    docker rm -f "$container" >/dev/null 2>&1 || true
  done
  docker volume rm "$source_vol" "$restore_vol" >/dev/null 2>&1 || true
  rm -rf -- "$work"
}
trap cleanup EXIT
psql_db() { docker exec -i "$1" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d nagora_poc; }
start() {
  local container=$1 volume=$2
  docker run --detach --name "$container" --network none \
    --mount "type=volume,source=$volume,target=/var/lib/postgresql/data" \
    -e POSTGRES_DB=nagora_poc -e POSTGRES_PASSWORD="$password" "$image" >/dev/null
  for ((attempt=0; attempt<60; attempt++)); do
    if docker exec "$container" pg_isready -h 127.0.0.1 -U postgres -d nagora_poc >/dev/null 2>&1; then
      return
    fi
    sleep 1
  done
  echo 'PostgreSQL failed readiness'; exit 1
}
transaction() {
  local container=$1 movement=$2 key=$3 cents=$4
  psql_db "$container" <<SQL
BEGIN;
SET LOCAL statement_timeout='15s';
SET LOCAL ROLE nagora_poc_app;
SET LOCAL nagora.owner='1';
SELECT poc.record_payment(1,$movement,'$key',$cents,'2026-12-04');
SELECT pg_sleep(1);
COMMIT;
SQL
}
# All resources belong solely to this run. No ports or external service credentials.
docker pull "$image" >/dev/null
docker volume create "$source_vol" >/dev/null
docker volume create "$restore_vol" >/dev/null
start "$source_ct" "$source_vol"
psql_db "$source_ct" <<< 'SHOW server_version;'
psql_db "$source_ct" < schema.sql
psql_db "$source_ct" < test.sql
# Two concurrent attempts against the same pending balance; exactly one succeeds.
set +e
transaction "$source_ct" 200 race-a 7000 > "$work/race-a.log" 2>&1 & first=$!
transaction "$source_ct" 200 race-b 7000 > "$work/race-b.log" 2>&1 & second=$!
wait "$first"; status_first=$?
wait "$second"; status_second=$?
set -e
[[ $(( (status_first == 0) + (status_second == 0) )) == 1 ]]
grep -q 'over capacity' "$work/race-a.log" "$work/race-b.log"
echo 'PASS competing payments: one commit, one rejected'
# Equal idempotency keys in concurrent retries must both return without duplication.
transaction "$source_ct" 300 same-key 1234 > "$work/replay-a.log" 2>&1 & first=$!
transaction "$source_ct" 300 same-key 1234 > "$work/replay-b.log" 2>&1 & second=$!
wait "$first"; wait "$second"
grep -qx 'inserted' "$work/replay-a.log" "$work/replay-b.log"
grep -qx 'replay' "$work/replay-a.log" "$work/replay-b.log"
echo 'PASS concurrent equal-key replay'
psql_db "$source_ct" < verify.sql
before=$(psql_db "$source_ct" < fingerprint.sql)
[[ ${#before} = 32 ]]
# Remove the old container abruptly; mount the same independent data volume in a new container.
docker rm -f "$source_ct" >/dev/null
start "$replacement_ct" "$source_vol"
psql_db "$replacement_ct" < verify.sql
[[ "$(psql_db "$replacement_ct" < fingerprint.sql)" == "$before" ]]
echo 'PASS replacement container on independent volume, identical committed data'
# Restore into another volume, not the source. Global role is intentionally recreated,
# because pg_dump only covers a database. The dump is local disposable runner data.
dump="$work/synthetic.dump"
docker exec "$replacement_ct" pg_dump -U postgres -d nagora_poc --format=custom > "$dump"
test -s "$dump"
restore_start=$SECONDS
start "$restore_ct" "$restore_vol"
psql_db "$restore_ct" <<< 'CREATE ROLE nagora_poc_app NOLOGIN NOSUPERUSER NOBYPASSRLS;'
docker exec -i "$restore_ct" pg_restore -U postgres -d nagora_poc --exit-on-error --no-owner < "$dump"
psql_db "$restore_ct" < verify.sql
[[ "$(psql_db "$restore_ct" < fingerprint.sql)" == "$before" ]]
echo "PASS independent logical restore with exact data and policies; lab restore_seconds=$((SECONDS-restore_start))"
echo 'PASS PostgreSQL synthetic proof of concept (not application migration or hosting certification)'
