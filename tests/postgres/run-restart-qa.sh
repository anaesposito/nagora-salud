#!/usr/bin/env bash
# Abrupt restart using only a container and a volume created by this test.
set -euo pipefail
cd "$(dirname "$0")/../.."

volume=$(docker volume create)
container=
session=
tmp=$(mktemp -d)
cleanup() {
    if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null; fi
    if [[ -n "$session" ]]; then wait "$session" 2>/dev/null || true; fi
    docker volume rm "$volume" >/dev/null
    rm -r -- "$tmp"
}
trap cleanup EXIT
container=$(docker run -d --network none -e POSTGRES_HOST_AUTH_METHOD=trust \
    -e POSTGRES_DB=nagora_qa -v "$volume:/var/lib/postgresql/data" postgres:16 \
    -c listen_addresses=)

query() {
    docker exec -i "$container" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d nagora_qa "$@"
}

wait_for_postgres() {
    for _ in {1..60}; do
        # The TCP socket is disabled. Check that the final postmaster is PID 1
        # so the init process's temporary Unix socket cannot pass this check.
        if docker exec "$container" sh -ec \
            'test "$(cat /proc/1/comm)" = postgres && pg_isready -q -U postgres -d nagora_qa'; then
            return
        fi
        sleep 1
    done
    return 1
}

wait_for_postgres
query --single-transaction -f - < migrations_postgres/001_schema.sql
query --single-transaction -f - < tests/postgres/backup-fixture.sql >/dev/null
query -c "SELECT setval(pg_get_serial_sequence('audit','id'),max(id)) FROM audit;" >/dev/null

write_payment="
WITH reserved AS (
    INSERT INTO request VALUES(1,'restart-retry')
    ON CONFLICT DO NOTHING RETURNING owner
), payment AS (
    INSERT INTO settlement(owner,movement,day,amount,reason)
    SELECT owner,1,'2026-12-04',12345,'cash' FROM reserved RETURNING owner
)
INSERT INTO audit(owner,action,details)
SELECT owner,'payment','synthetic restart' FROM payment;"

snapshot() {
    query -c "
        SELECT count(*),sum(amount) FROM effective_settlement WHERE owner=1;
        SELECT count(*) FROM effective_settlement WHERE owner=2;
        SELECT count(*) FROM request WHERE owner=1 AND key='restart-retry';
        SELECT count(*) FROM audit WHERE owner=1;"
}

[[ "$(snapshot)" == $'1|250001\n0\n0\n1' ]]
query >"$tmp/transaction" 2>&1 <<SQL &
BEGIN;
$write_payment
SELECT 'pending_commit';
SELECT pg_sleep(120);
COMMIT;
SQL
session=$!
for _ in {1..20}; do
    if grep -qx pending_commit "$tmp/transaction"; then break; fi
    kill -0 "$session"
    sleep 1
done
grep -qx pending_commit "$tmp/transaction"
docker kill "$container" >/dev/null
if wait "$session"; then
    echo 'Expected interruption before commit' >&2
    exit 1
fi
session=
docker start "$container" >/dev/null
wait_for_postgres
[[ "$(snapshot)" == $'1|250001\n0\n0\n1' ]]

query -c "$write_payment"
query -c "$write_payment"
[[ "$(snapshot)" == $'2|262346\n0\n1\n2' ]]
echo 'PASS PostgreSQL restart: committed cents survived, interrupted payment rolled back, retry recorded once'
