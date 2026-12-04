"""Synthetic-only durable dispatch prototype; never imported by the application.

The caller explicitly creates its test schema and supplies an in-memory transport
and a transient external keyring. Nothing here enables real delivery.
"""
import base64
import hashlib
import hmac
import re
import secrets
from contextlib import closing, contextmanager

from domain import connect
from email_recovery import (DeliveryUnavailable, EMAIL_LIFETIME, NEUTRAL,
                            REQUEST_COOLDOWN, normalized_email)

MAX_ATTEMPTS = 3
LEASE_SECONDS = 45


def install_test_schema(db):
    """Manual in disposable test DB only; not part of production migrations."""
    db.execute("""CREATE TABLE IF NOT EXISTS qa_recovery_dispatch (
        owner BIGINT NOT NULL PRIMARY KEY REFERENCES account(id) ON DELETE CASCADE,
        job TEXT NOT NULL UNIQUE CHECK(length(job)=64),
        key_id TEXT NOT NULL,
        digest TEXT NOT NULL CHECK(length(digest)=64),
        requested BIGINT NOT NULL,
        expires BIGINT NOT NULL CHECK(expires>requested),
        due BIGINT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 3),
        lease_token TEXT,
        lease_until BIGINT,
        CHECK((lease_token IS NULL) = (lease_until IS NULL))
    )""")


def open_connection(database):
    """Path for SQLite or an explicit disposable QA connection factory."""
    return database() if callable(database) else connect(database)


@contextmanager
def transaction(path):
    with closing(open_connection(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        yield db


def code_for(job, key_id, keys):
    key = keys.get(key_id)
    if not isinstance(key, bytes) or len(key) < 32:
        raise DeliveryUnavailable()
    # Stable across worker retry/restart with same externally managed key.
    # A database-only compromise yields neither key material nor the code.
    raw = hmac.digest(key, b'nagora:password-reset:dispatch:v1\x00' + bytes.fromhex(job), 'sha256')
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def digest_code(code):
    return hashlib.sha256(code.encode()).hexdigest()


def enqueue(db, email, active_key, keys, *, now):
    """Enqueue and return neutral response. No transport or I/O occurs here."""
    if not db.in_transaction:
        raise RuntimeError('Recovery enqueue requires a transaction.')
    email = normalized_email(email)
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,32}', active_key):
        raise DeliveryUnavailable()
    # Do comparable generation work regardless of account existence.
    job = secrets.token_hex(32)
    digest = digest_code(code_for(job, active_key, keys))
    neutral = {'ok': True, 'message': NEUTRAL}
    row = db.execute('SELECT id FROM account WHERE email=? AND demo=0', (email,)).fetchone()
    if not row:
        return neutral
    owner = row['id']
    db.execute('DELETE FROM qa_recovery_dispatch WHERE owner=? AND expires<=?', (owner, now))
    previous = db.execute('SELECT requested FROM email_recovery WHERE owner=?', (owner,)).fetchone()
    if previous and previous['requested'] > now - REQUEST_COOLDOWN:
        return neutral
    # At most one live pending job per account, including while a retry is leased.
    db.execute("""INSERT INTO qa_recovery_dispatch(owner,job,key_id,digest,requested,expires,due)
                  VALUES(?,?,?,?,?,?,?) ON CONFLICT(owner) DO NOTHING""",
               (owner, job, active_key, digest, now, now + EMAIL_LIFETIME, now))
    return neutral


def claim_one(path, *, now):
    """Persist a lease and attempt before returning any metadata to worker."""
    with transaction(path) as db:
        db.execute("""DELETE FROM qa_recovery_dispatch WHERE expires<=? OR
                      (attempts>=? AND (lease_until IS NULL OR lease_until<=?))""",
                   (now, MAX_ATTEMPTS, now))
        row = db.execute("""SELECT q.*,a.email FROM qa_recovery_dispatch q JOIN account a
                              ON a.id=q.owner AND a.demo=0
                            WHERE q.due<=? AND q.expires>? AND q.attempts<?
                              AND (q.lease_until IS NULL OR q.lease_until<=?)
                            ORDER BY q.due,q.job LIMIT 1""",
                         (now, now, MAX_ATTEMPTS, now)).fetchone()
        if row is None:
            return None
        token = secrets.token_hex(32)
        db.execute("""UPDATE qa_recovery_dispatch SET attempts=attempts+1,
                      lease_token=?,lease_until=? WHERE job=?""",
                   (token, now + LEASE_SECONDS, row['job']))
        result = dict(row)
        result.update(lease_token=token, lease_until=now + LEASE_SECONDS, attempts=row['attempts'] + 1)
    return result


def acknowledge(path, item, *, accepted, now):
    """Only a currently leased job can promote its credential; never revive stale jobs."""
    with transaction(path) as db:
        row = db.execute("""SELECT q.*,a.demo FROM qa_recovery_dispatch q JOIN account a
                             ON a.id=q.owner WHERE q.job=? AND q.lease_token=?""",
                         (item['job'], item['lease_token'])).fetchone()
        if not row:
            return 'stale'
        if row['expires'] <= now or row['lease_until'] <= now or row['demo']:
            if row['expires'] <= now or row['demo']:
                db.execute('DELETE FROM qa_recovery_dispatch WHERE job=?', (row['job'],))
            return 'stale'
        if accepted:
            db.execute("""INSERT INTO email_recovery(owner,digest,requested,expires)
                          VALUES(?,?,?,?) ON CONFLICT(owner) DO UPDATE SET
                          digest=excluded.digest,requested=excluded.requested,expires=excluded.expires""",
                       (row['owner'], row['digest'], row['requested'], row['expires']))
            db.execute('DELETE FROM qa_recovery_dispatch WHERE job=?', (row['job'],))
            return 'accepted'
        delay = 30 * 2 ** (row['attempts'] - 1)
        if row['attempts'] >= MAX_ATTEMPTS or now + delay >= row['expires']:
            db.execute('DELETE FROM qa_recovery_dispatch WHERE job=?', (row['job'],))
            return 'discarded'
        db.execute("""UPDATE qa_recovery_dispatch SET due=?,lease_token=NULL,lease_until=NULL
                       WHERE job=?""", (now + delay, row['job']))
        return 'retry'


class SyntheticMemoryTransport:
    """A fake local mailbox. No network, real addresses or credentials."""
    def __init__(self):
        self.messages = {}
        self.fail = False

    def send_code(self, recipient, code, expires, *, delivery_id):
        if not recipient.endswith('@example.test'):
            raise DeliveryUnavailable()
        if self.fail:
            raise DeliveryUnavailable()
        # Model an idempotent provider without granting that property to any
        # actual unselected provider.
        self.messages.setdefault(delivery_id, (recipient, code, expires))


def dispatch_one(path, transport, keys, *, clock):
    if not isinstance(transport, SyntheticMemoryTransport):
        raise TypeError('Only the synthetic memory transport is supported.')
    item = claim_one(path, now=clock())
    if not item:
        return 'idle'
    accepted = False
    try:
        code = code_for(item['job'], item['key_id'], keys)
        if not hmac.compare_digest(digest_code(code), item['digest']):
            raise DeliveryUnavailable()
        # The prior transaction has committed and its connection is closed.
        if clock() < min(item['expires'], item['lease_until']):
            transport.send_code(item['email'], code, item['expires'], delivery_id=item['job'])
            accepted = True
    except DeliveryUnavailable:
        # A sanitized state transition, no provider details or secrets.
        pass
    return acknowledge(path, item, accepted=accepted, now=clock())


def cancel_owner(db, owner):
    """Mandatory integration hook for any successful password/reset/delete path."""
    if not db.in_transaction:
        raise RuntimeError('Cancellation must be part of the same transaction.')
    db.execute('DELETE FROM qa_recovery_dispatch WHERE owner=?', (owner,))


def clear_restored_dispatch(db):
    """Mandatory hook before a restored database begins serving or dispatching."""
    if not db.in_transaction:
        raise RuntimeError('Restore clearing requires a transaction.')
    db.execute('DELETE FROM qa_recovery_dispatch')
