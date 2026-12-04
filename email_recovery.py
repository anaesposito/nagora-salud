"""Isolated password recovery service. There is deliberately no real transport.

The caller must authenticate the deployment mode and enforce per-identifier and
per-address limits before calling these functions. The caller owns a transaction
with BEGIN IMMEDIATE so re-issues and redemptions serialize on SQLite.
"""
import hashlib
import hmac
import re
import secrets
import time

EMAIL_LIFETIME = 15 * 60
REQUEST_COOLDOWN = 60
NEUTRAL = 'Si el correo está registrado, recibirás un código de recuperación.'
INVALID = 'El correo o código de recuperación es incorrecto o venció.'


class DeliveryUnavailable(Exception):
    """The injected transport did not accept this recovery message."""


def normalized_email(value):
    if not isinstance(value, str):
        raise ValueError('Ingresá un correo válido.')
    email = value.strip().lower()
    if len(email) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise ValueError('Ingresá un correo válido.')
    return email


def _digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


def request_code(db, email, transport, *, now=None):
    """Return the same public response for known and unknown syntactic emails.

    Transport is injected explicitly. Without it, no credential is written.
    A failed delivery preserves the previous token. The email code is distinct
    from a previously issued offline code, which is not superseded by requests
    from unauthenticated callers.
    """
    if not db.in_transaction:
        raise RuntimeError('La recuperación requiere una transacción activa.')
    email = normalized_email(email)
    now = int(time.time()) if now is None else now
    result = {'ok': True, 'message': NEUTRAL}
    if transport is None:
        return result
    account = db.execute('SELECT id FROM account WHERE email=? AND demo=0', (email,)).fetchone()
    code = secrets.token_urlsafe(24)
    digest = _digest(code)
    if not account:
        return result
    owner = account['id']
    previous = db.execute('SELECT requested FROM email_recovery WHERE owner=?', (owner,)).fetchone()
    if previous and previous['requested'] > now - REQUEST_COOLDOWN:
        return result
    db.execute('SAVEPOINT request_email_code')
    try:
        expires = now + EMAIL_LIFETIME
        db.execute('''INSERT INTO email_recovery(owner,digest,requested,expires)
                      VALUES(?,?,?,?) ON CONFLICT(owner) DO UPDATE SET
                      digest=excluded.digest,requested=excluded.requested,expires=excluded.expires''',
                   (owner, digest, now, expires))
        transport.send_code(email, code, expires)
    except DeliveryUnavailable:
        db.execute('ROLLBACK TO request_email_code')
    finally:
        db.execute('RELEASE request_email_code')
    return result


def redeem_code(db, email, code, password, encode_password, *, now=None):
    """Atomically replace password, revoke all credentials, and consume code.

    Code plaintext is never returned from this function or persisted.
    """
    if not db.in_transaction:
        raise RuntimeError('La recuperación requiere una transacción activa.')
    email = normalized_email(email)
    now = int(time.time()) if now is None else now
    if not isinstance(password, str) or not 12 <= len(password) <= 128:
        raise ValueError('Usá una contraseña de entre 12 y 128 caracteres.')
    if not isinstance(code, str) or not 1 <= len(code.strip()) <= 64:
        raise ValueError(INVALID)
    row = db.execute('''SELECT a.id,r.digest FROM account a JOIN email_recovery r ON a.id=r.owner
                        WHERE a.email=? AND a.demo=0 AND r.expires>?''', (email, now)).fetchone()
    received = _digest(code.strip())
    matches = hmac.compare_digest(received, row['digest'] if row else '0' * 64)
    if not row or not matches:
        raise ValueError(INVALID)
    owner = row['id']
    db.execute('UPDATE account SET secret=? WHERE id=?', (encode_password(password), owner))
    db.execute('DELETE FROM session WHERE owner=?', (owner,))
    db.execute('DELETE FROM recovery WHERE owner=?', (owner,))
    db.execute('DELETE FROM email_recovery WHERE owner=?', (owner,))
    return {'ok': True}
