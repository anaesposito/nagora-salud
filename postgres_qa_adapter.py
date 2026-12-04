"""Experimental QA-only adapter for the existing application SQL contract.

Not wired to server.py or environment settings. Only a disposable loopback
PostgreSQL database may be used. No credentials are logged.
"""
import re
import sqlite3
from decimal import Decimal
from urllib.parse import urlsplit

# Static application SQL uses qmark parameters, no literal question marks.
# Identity inserts are the only statements requiring generated IDs.
IDENTITIES = frozenset(('account','payer','movement','settlement','reminder',
                       'audit','liquidation','payer_agreement','administrative_contact'))
WRITE_LOCK = 173237041
UPSERT_RECOVERY = ('INSERT INTO recovery(owner,digest,expires) VALUES(?,?,?) '
                   'ON CONFLICT(owner) DO UPDATE SET digest=excluded.digest, expires=excluded.expires')


def translate(sql):
    sql = sql.strip()
    if sql.upper() == 'BEGIN IMMEDIATE':
        return ('BEGIN', True, False)
    if sql.upper() == 'BEGIN':
        return ('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY', False, False)
    if sql.upper().startswith('INSERT OR REPLACE INTO RECOVERY('):
        sql = UPSERT_RECOVERY
    if 'payer IS ?' in sql:
        sql = sql.replace('payer IS ?', 'payer IS NOT DISTINCT FROM CAST(? AS BIGINT)')
        sql = sql.replace('? IS NOT NULL','CAST(? AS TEXT) IS NOT NULL').replace('? IS NULL','CAST(? AS TEXT) IS NULL')
    if sql.startswith('INSERT INTO auth_attempt VALUES'):
        sql = sql.replace('attempts=attempts+1','attempts=auth_attempt.attempts+1')
    if 'INSERT OR ' in sql.upper():
        raise ValueError('SQL dialect not supported')
    match = re.match(r'INSERT INTO ([a-z_]+)\s*\(', sql, re.I)
    identity = bool(match and match.group(1).lower() in IDENTITIES)
    if identity:
        sql += ' RETURNING id'
    # No interpolated user text: statements are application source constants.
    return sql.replace('%','%%').replace('?','%s'), False, identity


def _value(value):
    # PostgreSQL SUM(bigint) yields Decimal. Never round or use floats.
    if isinstance(value, Decimal):
        if value != value.to_integral_value():
            raise ValueError('Unexpected fractional database value')
        return int(value)
    return value


class Row:
    def __init__(self, columns, values):
        self._columns = tuple(columns)
        self._values = tuple(_value(v) for v in values)
    def keys(self):
        return self._columns
    def __getitem__(self, key):
        return self._values[self._columns.index(key) if isinstance(key,str) else key]
    def __iter__(self):
        return iter(self._values)
    def __len__(self):
        return len(self._values)


class Cursor:
    def __init__(self, raw, identity=False):
        self.raw = raw
        self.rowcount = raw.rowcount
        self.columns = tuple(c.name for c in raw.description) if raw.description else ()
        self.lastrowid = raw.fetchone()[0] if identity else None
    def fetchone(self):
        record = self.raw.fetchone()
        return None if record is None else Row(self.columns,record)
    def fetchall(self):
        return [Row(self.columns,r) for r in self.raw.fetchall()]
    def __iter__(self):
        return iter(self.fetchall())


class Connection:
    def __init__(self, raw, integrity_error):
        self.raw = raw
        self.integrity_error = integrity_error
    @property
    def in_transaction(self):
        # psycopg/libpq transaction status INTRANS = 2.
        return self.raw.info.transaction_status == 2
    def execute(self, sql, params=()):
        statement, lock, identity = translate(sql)
        if re.match(r'^(INSERT|UPDATE|DELETE)\b', statement,re.I) and self.raw.info.transaction_status == 0:
            raise RuntimeError('QA writes require an explicit transaction')
        try:
            cursor = self.raw.execute(statement, tuple(int(p) if type(p) is bool else p for p in params))
            if lock:
                self.raw.execute('SELECT pg_advisory_xact_lock(%s)',(WRITE_LOCK,))
            return Cursor(cursor,identity)
        except self.integrity_error as error:
            # Preserve only the two application-specific validation messages.
            # Do not reflect DB diagnostics or data in API responses.
            constraint = getattr(error.diag,'constraint_name','')
            if constraint == 'account_email_key':
                message = 'UNIQUE constraint failed: account.email'
            elif constraint == 'payer_agreement_no_overlap':
                message = 'Payer agreement period overlap'
            else:
                message = 'Database constraint rejected'
            raise sqlite3.IntegrityError(message) from None
    def __enter__(self):
        return self
    def __exit__(self, typ, value, traceback):
        if self.raw.info.transaction_status != 0:
            self.raw.execute('COMMIT' if typ is None else 'ROLLBACK')
        return False
    def close(self):
        self.raw.close()


def connect_disposable(dsn):
    parsed = urlsplit(dsn)
    if parsed.scheme not in ('postgresql','postgres') or parsed.hostname != '127.0.0.1' or parsed.path != '/nagora_qa' or parsed.query or parsed.fragment:
        raise ValueError('Only isolated loopback nagora_qa PostgreSQL is supported')
    import psycopg
    # Autocommit prevents implicit BEGIN before explicit locking/read mode.
    # Every application write path must explicitly begin a transaction.
    raw = psycopg.connect(dsn,autocommit=True)
    return Connection(raw,psycopg.IntegrityError)
