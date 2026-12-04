"""Explicit PostgreSQL loopback QA bridge for #76's simulated outbox.

No worker scheduler, network provider, environment toggle or production storage.
"""
import time

from postgres_qa_storage import Storage
from email_recovery import NEUTRAL,normalized_email
from qa.recovery_dispatch import (SyntheticMemoryTransport,
    dispatch_one, enqueue, install_test_schema, transaction)

SCHEMA = 'nagora_dispatch_qa'
TABLE = 'nagora_dispatch_qa.qa_recovery_dispatch'
COLUMNS = {
    'owner':'bigint','job':'text','key_id':'text','digest':'text',
    'requested':'bigint','expires':'bigint','due':'bigint','attempts':'integer',
    'lease_token':'text','lease_until':'bigint',
}


def cancel_pending_if_present(db, owner):
    """Atomic even for offline reset while the simulated worker is disabled."""
    if not db.in_transaction:
        raise RuntimeError('Recovery cancellation requires a transaction')
    if db.execute("SELECT to_regclass('nagora_dispatch_qa.qa_recovery_dispatch')").fetchone()[0]:
        db.execute('DELETE FROM nagora_dispatch_qa.qa_recovery_dispatch WHERE owner=?',(owner,))


class PostgresRecoveryDispatch:
    def __init__(self, storage, transport, keys, active_key, *, clock=None):
        if type(storage) is not Storage or not isinstance(transport,SyntheticMemoryTransport):
            raise TypeError('Recovery requires isolated PostgreSQL QA and memory transport')
        if not isinstance(keys,dict) or not isinstance(keys.get(active_key),bytes) or len(keys[active_key])<32:
            raise ValueError('Missing synthetic recovery key')
        self.storage=storage
        self.transport=transport
        self.keys=dict(keys)
        self.active_key=active_key
        self.clock=clock or (lambda:int(time.time()))

    def initialize(self):
        self.storage.initialize()
        with transaction(lambda:self.storage.connect(None)) as db:
            schema_present=db.execute("SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='nagora_dispatch_qa')").fetchone()[0]
            if not schema_present:
                if db.execute('SELECT COUNT(*) FROM public.account').fetchone()[0]:
                    raise RuntimeError('Fresh synthetic database required for dispatch initialization')
                db.execute('CREATE SCHEMA nagora_dispatch_qa')
                db.execute('SET LOCAL search_path TO nagora_dispatch_qa, public')
                install_test_schema(db)
            # Reopening after a process restart must not overwrite a queue.
            tables={r[0] for r in db.execute("SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname='nagora_dispatch_qa'")}
            columns={r[0]:r[1] for r in db.execute("""SELECT column_name,data_type FROM information_schema.columns
                    WHERE table_schema='nagora_dispatch_qa' AND table_name='qa_recovery_dispatch'""")}
            if tables!={'qa_recovery_dispatch'} or columns!=COLUMNS:
                raise RuntimeError('Unrecognized dispatch laboratory schema')

    def connect(self):
        db=self.storage.connect(None)
        try:
            db.execute('SET search_path TO nagora_dispatch_qa, public')
            return db
        except Exception:
            db.close()
            raise

    def enqueue(self, db, email):
        # Request transaction owns the lock and commit; no transport call here.
        if not db.in_transaction:
            raise RuntimeError('Recovery request requires a transaction')
        email=normalized_email(email)
        if not email.endswith('@example.test'):
            return {'ok':True,'message':NEUTRAL}
        db.execute('SET LOCAL search_path TO nagora_dispatch_qa, public')
        return enqueue(db,email,self.active_key,self.keys,now=self.clock())

    def tick(self):
        # Explicit test worker tick, deliberately not callable by HTTP routes.
        return dispatch_one(self.connect,self.transport,self.keys,clock=self.clock)
