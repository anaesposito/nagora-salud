"""Ephemeral PostgreSQL application-role proof; not production provisioning."""
import os
import secrets
from contextlib import closing
from urllib.parse import urlsplit

from postgres_qa_adapter import connect_disposable
from postgres_qa_storage import Storage
from postgres_qa_http import run
from qa.postgres_recovery_http import PostgresRecoveryDispatch
from qa.recovery_dispatch import SyntheticMemoryTransport

ROLE = 'nagora_qa_app'
APPEND = ('audit','request','settlement','payment_revision','liquidation','liquidation_revision',
          'liquidation_allocation','liquidation_entry','payer_agreement_request')
UPDATE = ('account','movement','reminder','payer_agreement','administrative_contact')
MUTATE = ('session','recovery','auth_attempt','email_recovery','administrative_contact_movement')


def provision(dsn):
    storage = Storage(dsn)
    PostgresRecoveryDispatch(storage, SyntheticMemoryTransport(), {'qa-provision': secrets.token_bytes(32)}, 'qa-provision').initialize()
    from psycopg import sql
    pwd = secrets.token_hex(24)
    with closing(connect_disposable(dsn)) as admin:
        raw = admin.raw
        with raw.transaction():
            if raw.execute('SELECT count(*) FROM account').fetchone()[0]:
                raise RuntimeError('Fresh synthetic database required')
            raw.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS').format(sql.Identifier(ROLE),sql.Literal(pwd)))
            raw.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
            raw.execute('REVOKE TEMPORARY ON DATABASE nagora_qa FROM PUBLIC')
            raw.execute(f'GRANT USAGE ON SCHEMA public TO {ROLE}')
            raw.execute(f'GRANT USAGE ON SCHEMA nagora_dispatch_qa TO {ROLE}')
            raw.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON nagora_dispatch_qa.qa_recovery_dispatch TO {ROLE}')
            raw.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA public TO {ROLE}')
            raw.execute(f'GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {ROLE}')
            for tables, permissions in ((APPEND,'INSERT'),(UPDATE,'INSERT, UPDATE'),
                    (MUTATE,'INSERT, UPDATE, DELETE'),(('payer',),'INSERT')):
                raw.execute(f'GRANT {permissions} ON {",".join(tables)} TO {ROLE}')
    port = urlsplit(dsn).port or 5432
    return f'postgresql://{ROLE}:{pwd}@127.0.0.1:{port}/nagora_qa'


def forbidden(dsn):
    import psycopg
    with closing(connect_disposable(dsn)) as db:
        raw=db.raw
        assert raw.execute('SELECT current_user').fetchone()[0]==ROLE
        for statement in (
            "UPDATE audit SET details='tampered'",
            'DELETE FROM audit',
            'TRUNCATE audit',
            'DELETE FROM settlement',
            'UPDATE payment_revision SET version=99',
            'DELETE FROM liquidation_revision',
            'UPDATE nagora_qa_schema_version SET version=99',
            'DROP TABLE audit',
            'DROP TABLE nagora_dispatch_qa.qa_recovery_dispatch',
            'TRUNCATE nagora_dispatch_qa.qa_recovery_dispatch',
            'CREATE TABLE nagora_dispatch_qa.forbidden_test(id bigint)',
            'CREATE TABLE public.forbidden_test(id bigint)',
            'CREATE TEMP TABLE forbidden_temp(id bigint)',
            'CREATE ROLE forbidden_role',
        ):
            try:
                with raw.transaction():
                    raw.execute(statement)
                    raise AssertionError('Forbidden operation succeeded')
            except psycopg.errors.InsufficientPrivilege:
                pass
    print('PASS role boundary: append-only ledger and audit, schema marker read-only, DDL and role escalation denied')


if __name__=='__main__':
    admin=os.environ['NAGORA_QA_POSTGRES_DSN']
    if os.getenv('GITHUB_ACTIONS')!='true' or os.getenv('RUNNER_ENVIRONMENT')!='github-hosted':
        raise SystemExit('Disposable hosted QA runner only')
    app=provision(admin)
    forbidden(app)
    run(app)
    forbidden(app)
    print('PASS full application HTTP proof with non-owner role; tenant isolation remains application-enforced')
