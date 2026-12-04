#!/usr/bin/env bash
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]] || exit 2
prefix="nagora-pg-backup-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
backup_dir=$(mktemp -d "$RUNNER_TEMP/nagora-pg-archive.XXXXXX")
cleanup() {
  for role in source verify restore; do docker rm -fv "$prefix-$role" >/dev/null 2>&1 || true; done
  rm -rf -- "$backup_dir"
}
trap cleanup EXIT
for role in source verify restore; do
  docker run -d --name "$prefix-$role" --network none -e POSTGRES_PASSWORD="$(openssl rand -hex 24)" postgres:16-alpine >/dev/null
  for attempt in {1..60}; do
    if docker exec "$prefix-$role" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1; then break; fi
    sleep 1
  done
  docker exec "$prefix-$role" pg_isready -h 127.0.0.1 -U postgres >/dev/null
done
docker exec "$prefix-source" createdb -U postgres nagora_qa
# Exact QA storage initialization marker from the schema's UTF-8 SQL digest.
digest=$(python -c 'import hashlib;from pathlib import Path; print(hashlib.sha256(Path("migrations_postgres/001_schema.sql").read_text(encoding="utf-8").encode()).hexdigest())')
{
 cat migrations_postgres/001_schema.sql
 printf "\nCREATE TABLE nagora_qa_schema_version(version INTEGER PRIMARY KEY, digest TEXT NOT NULL);\nINSERT INTO nagora_qa_schema_version VALUES(1,'%s');\n" "$digest"
} | docker exec -i "$prefix-source" psql -q -v ON_ERROR_STOP=1 -U postgres -d nagora_qa --single-transaction
docker exec -i "$prefix-source" psql -q -v ON_ERROR_STOP=1 -U postgres -d nagora_qa < tests/postgres/backup-fixture.sql
python - "$backup_dir" <<'PY'
from pathlib import Path
import sys,time
from postgres_backup_qa import backup,restore,status,sql,fingerprint,verify_schema
directory=Path(sys.argv[1]); now=time.time()
assert status(directory,now)=='missing'
marker=sql('source','SELECT digest FROM nagora_qa_schema_version;')
sql('source',"UPDATE nagora_qa_schema_version SET digest='altered';")
try:
    backup(directory,now)
except ValueError:
    pass
else:
    raise AssertionError('unknown schema marker accepted')
assert status(directory,now)=='missing'
sql('source',f"UPDATE nagora_qa_schema_version SET digest='{marker}';")
verify_schema('source')
path=backup(directory,now)
assert status(directory,now+1)=='healthy'
assert status(directory,now+7200)=='stale'
assert status(directory,now-60)=='clock_error'
restore(path)
assert fingerprint('restore',include_credentials=False)==fingerprint('source',include_credentials=False)
assert sql('restore','SELECT digest FROM nagora_qa_schema_version;')==marker
assert sql('restore',"SELECT sum(amount) FROM effective_settlement WHERE owner=1;")=='250001'
assert sql('restore',"SELECT m.amount-sum(s.amount) FROM movement m JOIN effective_settlement s ON s.owner=m.owner AND s.movement=m.id WHERE m.owner=1 GROUP BY m.amount;")=='849999'
assert sql('restore',"SELECT count(*) FROM audit WHERE owner=1 AND details='preserve exact audit';")=='1'
for table in ('session','recovery','email_recovery'):
    assert sql('restore',f'SELECT count(*) FROM {table};')=='0'
    assert sql('source',f'SELECT count(*) FROM {table};')=='1'
assert sql('restore',"INSERT INTO account(email,name,secret) VALUES('new@example.invalid','New synthetic','fake') RETURNING id;")=='3'
# Reject overwriting an existing destination, and detect modified archive with no silent fallback.
try:
    restore(path)
except Exception:
    pass
else:
    raise AssertionError('existing destination overwritten')
with path.open('ab') as f:
    f.write(b'corruption')
assert status(directory,now+1)=='invalid'
try:
    restore(path)
except ValueError:
    pass
else:
    raise AssertionError('corrupt backup accepted')
assert not list(directory.glob('*.partial'))
print('PASS full-schema independently verified archive, fresh/stale/missing/clock/corrupt, exact totals and audit, credential revocation and restore destination/identity safety')
PY
