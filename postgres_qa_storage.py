"""Versioned, explicit PostgreSQL storage for disposable loopback QA only."""
from pathlib import Path
import hashlib
import os
from contextlib import closing
from postgres_qa_adapter import connect_disposable, WRITE_LOCK

SCHEMA = Path(__file__).resolve().parent / 'migrations_postgres' / '001_schema.sql'
EXPECTED = frozenset(('account','session','payer','movement','settlement','reminder',
    'audit','request','recovery','auth_attempt','payment_revision','liquidation',
    'liquidation_revision','liquidation_allocation','liquidation_entry','payer_agreement',
    'payer_agreement_request','administrative_contact','administrative_contact_movement',
    'email_recovery','nagora_qa_schema_version'))

class Storage:
    def __init__(self, dsn):
        self.dsn = dsn
    def connect(self, _unused):
        return connect_disposable(self.dsn)
    def initialize(self):
        sql = SCHEMA.read_text(encoding='utf-8')
        digest = hashlib.sha256(sql.encode()).hexdigest()
        with closing(self.connect(None)) as db:
            raw = db.raw
            with raw.transaction():
                raw.execute('SELECT pg_advisory_xact_lock(%s)',(WRITE_LOCK,))
                names = {r[0] for r in raw.execute("SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname='public'")}
                if 'nagora_qa_schema_version' in names:
                    row = raw.execute('SELECT version,digest FROM nagora_qa_schema_version').fetchall()
                    if row != [(1,digest)] or names != EXPECTED:
                        raise RuntimeError('Unrecognized QA schema; do not overwrite')
                    return
                if names:
                    raise RuntimeError('QA initialization requires a fresh database')
                raw.execute(sql)
                raw.execute('CREATE TABLE nagora_qa_schema_version(version INTEGER PRIMARY KEY, digest TEXT NOT NULL)')
                raw.execute('INSERT INTO nagora_qa_schema_version VALUES(1,%s)',(digest,))

if __name__ == '__main__':
    # Separate launcher to keep regular server.py SQLite-only.
    import server
    if os.getenv('NAGORA_QA_STORAGE') != 'postgres':
        raise SystemExit('Explicit QA storage selection is required')
    with server.make_server(None, port=int(os.getenv('NAGORA_PORT','8000')),
                            qa_storage=Storage(os.environ['NAGORA_QA_POSTGRES_DSN'])) as app:
        app.serve_forever()
