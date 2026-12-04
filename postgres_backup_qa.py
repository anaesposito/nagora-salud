"""Synthetic-only PostgreSQL archive operations in ephemeral hosted GitHub Actions.

No production connector, remote destination, credentials, or data. The target
must be the distinct disposable runner container. Use a protected local
directory, never upload archives or expose subprocess output.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import time
from uuid import uuid4

INTERVAL = 3600
SCHEMA = Path(__file__).resolve().parent / 'migrations_postgres' / '001_schema.sql'
MARKER = 'nagora_qa_schema_version'
NAME = re.compile(r'^nagora-(\d{8}T\d{6}Z)-([a-f0-9]{32})-([a-f0-9]{64})\.pgdump$')
TABLES = ('account','session','payer','movement','settlement','reminder','audit','request',
          'recovery','auth_attempt','payment_revision','liquidation','liquidation_revision',
          'liquidation_allocation','liquidation_entry','payer_agreement','payer_agreement_request',
          'administrative_contact','administrative_contact_movement','email_recovery',MARKER)
REVOKE = ('session','recovery','email_recovery')
QUEUE = 'qa_recovery_dispatch'
QUEUE_SCHEMA = 'nagora_dispatch_qa'
QUEUE_COLUMNS = frozenset(('owner','job','key_id','digest','requested','expires','due',
                           'attempts','lease_token','lease_until'))


def dispatch_queue(role):
    # Only the known test table is optional. Reject duplicate queue placements
    # and an unknown table in the dedicated dispatch namespace.
    rows = sql(role, "SELECT schemaname||'.'||tablename FROM pg_tables "
                     "WHERE schemaname='nagora_dispatch_qa' OR "
                     "(schemaname='public' AND tablename='qa_recovery_dispatch');").splitlines()
    if not rows:
        return None
    if len(rows) != 1 or rows[0] not in ('public.'+QUEUE, QUEUE_SCHEMA+'.'+QUEUE):
        raise ValueError('unexpected QA dispatch schema')
    location, name = rows[0].split('.')
    columns = set(sql(role, "SELECT column_name FROM information_schema.columns "
                     f"WHERE table_schema='{location}' AND table_name='{name}';").splitlines())
    if columns != QUEUE_COLUMNS:
        raise ValueError('unexpected QA dispatch columns')
    return rows[0]


def runner_container(role):
    if os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('RUNNER_ENVIRONMENT') != 'github-hosted':
        raise ValueError('synthetic hosted runner only')
    run, attempt = os.environ['GITHUB_RUN_ID'], os.environ['GITHUB_RUN_ATTEMPT']
    if not run.isdecimal() or not attempt.isdecimal() or role not in ('source','verify','restore'):
        raise ValueError('invalid isolated target')
    return f'nagora-pg-backup-{run}-{attempt}-{role}'


def command(role, *args, input=None, stdin=None, stdout=subprocess.PIPE):
    return subprocess.run(['docker','exec','-i',runner_container(role),*args],
                          input=input, stdin=stdin, stdout=stdout,
                          stderr=subprocess.DEVNULL, check=True).stdout


def sql(role, query, db='nagora_qa'):
    return command(role,'psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U','postgres','-d',db,
                   input=query.encode()).decode().strip()


def verify_schema(role):
    names = set(sql(role,"SELECT tablename FROM pg_tables WHERE schemaname='public';").splitlines())
    queue = dispatch_queue(role)
    expected = set(TABLES) | ({QUEUE} if queue == 'public.'+QUEUE else set())
    if names != expected:
        raise ValueError('unexpected restored schema')
    digest = hashlib.sha256(SCHEMA.read_text(encoding='utf-8').encode()).hexdigest()
    if sql(role, f"SELECT version,digest FROM {MARKER};") != f'1|{digest}':
        raise ValueError('schema version or digest mismatch')
    if sql(role,"SELECT count(*) FROM pg_constraint WHERE connamespace IN (SELECT oid FROM pg_namespace WHERE nspname IN ('public','nagora_dispatch_qa')) AND NOT convalidated;") != '0':
        raise ValueError('unvalidated constraints')
    if sql(role,"SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgenabled='D';") != '0':
        raise ValueError('disabled triggers')
    if sql(role,"SELECT count(*) FROM pg_views WHERE schemaname='public' AND viewname='effective_settlement';") != '1':
        raise ValueError('missing financial view')
    # Exercise all table reads and the live effective view, independently of archive metadata.
    for name in (*TABLES,'effective_settlement', *((queue,) if queue else ())):
        sql(role,f'SELECT count(*) FROM {name};')


def fingerprint(role, *, include_credentials):
    # Canonical per-table row data, not count-only. Never print the digest or raw rows.
    names = (*TABLES,'effective_settlement') if include_credentials else tuple(n for n in TABLES if n not in REVOKE)+('effective_settlement',)
    queue = dispatch_queue(role)
    if include_credentials and queue:
        names += (queue,)
    query = 'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n' + '\n'.join(
        f"SELECT md5(COALESCE(string_agg(to_jsonb(t)::text, E'\\n' ORDER BY to_jsonb(t)::text),'')) FROM {n} t;"
        for n in names
    ) + '\nCOMMIT;'
    return sql(role,query)


def sha256(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def safe_directory(directory):
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir() or stat.S_IMODE(directory.stat().st_mode) & 0o077:
        raise ValueError('protected directory required')
    return directory


def validate_file(path):
    match = NAME.fullmatch(path.name)
    if not match or path.is_symlink() or not path.is_file() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError('invalid archive path')
    if sha256(path) != match[3]:
        raise ValueError('archive checksum mismatch')
    return match


def load_new_archive(role, path):
    # Creation rejects pre-existing destination; never use --clean or overwrite.
    sql(role,'CREATE DATABASE nagora_qa;',db='postgres')
    with path.open('rb') as f:
        command(role,'pg_restore','--exit-on-error','--single-transaction','--no-owner','-U','postgres','-d','nagora_qa',stdin=f)
    verify_schema(role)


def backup(directory, now=None):
    directory = safe_directory(directory)
    source = 'source'
    verify_schema(source)
    # QA source is intentionally quiescent. Production would need a synchronized
    # snapshot manifest using the same exported snapshot as pg_dump.
    before = fingerprint(source,include_credentials=True)
    staging = directory / f'.{uuid4().hex}.partial'
    fd = os.open(staging,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,'wb') as f:
            command(source,'pg_dump','-U','postgres','-d','nagora_qa','--format=custom',stdout=f)
            f.flush()
            os.fsync(f.fileno())
        if not staging.stat().st_size:
            raise ValueError('empty archive')
        load_new_archive('verify',staging)
        if before != fingerprint('verify',include_credentials=True) or before != fingerprint(source,include_credentials=True):
            raise ValueError('restore mismatch or source changed')
        stamp = datetime.fromtimestamp(time.time() if now is None else now,timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        target = directory / f'nagora-{stamp}-{uuid4().hex}-{sha256(staging)}.pgdump'
        os.link(staging,target)  # publish atomically, no replacement
        return target
    finally:
        staging.unlink(missing_ok=True)


def revoke_credentials(role):
    # The restore container is offline, no worker connected. All four deletes
    # commit together, or none; never release an unsanitized destination.
    queue = dispatch_queue(role)
    tables = REVOKE + ((queue,) if queue else ())
    sql(role,'BEGIN; '+''.join(f'DELETE FROM {n}; ' for n in tables)+'COMMIT;')
    if any(sql(role,f'SELECT count(*) FROM {n};') != '0' for n in tables):
        raise ValueError('credential or dispatch revocation failed')


def restore(path):
    path = Path(path)
    safe_directory(path.parent)
    validate_file(path)
    load_new_archive('restore',path)
    before = fingerprint('restore',include_credentials=False)
    revoke_credentials('restore')
    if before != fingerprint('restore',include_credentials=False):
        raise ValueError('non-credential data changed')
    verify_schema('restore')


def status(directory, now=None, max_age=INTERVAL):
    if max_age <= 0:
        raise ValueError('positive max age required')
    now = time.time() if now is None else now
    try:
        directory = safe_directory(directory)
        candidates = [p for p in directory.iterdir() if NAME.fullmatch(p.name)]
        if not candidates:
            return 'missing'
        path = max(candidates,key=lambda p:p.name)
        match = validate_file(path)
        stamp = datetime.strptime(match[1],'%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).timestamp()
        if stamp > now:
            return 'clock_error'
        if now-stamp > max_age:
            return 'stale'
        return 'healthy'
    except (ValueError,OSError):
        return 'invalid'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['backup','restore','status'])
    parser.add_argument('path')
    parser.add_argument('--max-age',type=int,default=INTERVAL)
    args=parser.parse_args()
    try:
        runner_container('source')  # all CLI operations are explicitly QA-only
        if args.operation=='status':
            result=status(args.path,max_age=args.max_age)
            print(f'postgres_backup_status {result}')
            return 0 if result=='healthy' else 1
        if args.operation=='backup':
            backup(args.path)
        else:
            restore(args.path)
        print(f'postgres_{args.operation}_verified')
        return 0
    except Exception:
        print(f'postgres_{args.operation}_failed')  # no raw SQL, secrets or file paths
        return 1

if __name__=='__main__':
    raise SystemExit(main())

