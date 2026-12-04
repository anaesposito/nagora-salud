"""Administrative settings only. Do not apply these values to the ledger automatically."""
import re
import sqlite3

from domain import audit, day, money


def _number(value, maximum, name):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(name)
    value = str(value)
    if not re.fullmatch(r'[0-9]{1,5}', value) or int(value) > maximum:
        raise ValueError(name)
    return int(value)


def _discount(data, field, fixed=False):
    value = data.get(field)
    if value in (None, ''):
        return None
    if fixed:
        if not isinstance(value, str):
            raise ValueError('Ingresá el descuento en pesos.')
        if value in ('0', '0,0', '0,00'):
            return 0
        return money(value)
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,3}(?:,[0-9]{1,2})?', value):
        raise ValueError('Ingresá un porcentaje entre 0 y 100.')
    whole, _, cents = value.partition(',')
    bp = int(whole)*100 + int(cents.ljust(2, '0'))
    if not 0 <= bp <= 10000:
        raise ValueError('Ingresá un porcentaje entre 0 y 100.')
    return bp


def _payer(db, owner, payer):
    if type(payer) is not int or not db.execute('SELECT 1 FROM payer WHERE owner=? AND id=?',(owner,payer)).fetchone():
        raise LookupError('No encontramos esa entidad.')


def list_agreements(db, owner, payer):
    _payer(db, owner, payer)
    return [dict(row) for row in db.execute(
        'SELECT * FROM payer_agreement WHERE owner=? AND payer=? ORDER BY valid_from DESC,id DESC',(owner,payer))]


def save_agreement(db, owner, payer, data, ident=None):
    """Call within the application's write transaction; overlap triggers guard concurrent writes."""
    _payer(db, owner, payer)
    before = None
    if ident is not None:
        if type(ident) is not int:
            raise LookupError('No encontramos ese convenio.')
        before = db.execute('SELECT * FROM payer_agreement WHERE owner=? AND payer=? AND id=?',(owner,payer,ident)).fetchone()
        if not before:
            raise LookupError('No encontramos ese convenio.')
    start, end = day(data.get('valid_from')), day(data.get('valid_until'), True)
    if end and end < start:
        raise ValueError('La vigencia hasta debe ser posterior o igual a la vigencia desde.')
    days = _number(data.get('days'), 730, 'Ingresá un plazo entre 0 y 730 días.')
    percent = _discount(data, 'discount_percent')
    fixed = _discount(data, 'discount_fixed', fixed=True)
    values = (start,end,days,percent,fixed)
    try:
        if before:
            db.execute('UPDATE payer_agreement SET valid_from=?,valid_until=?,days=?,discount_basis_points=?,discount_fixed_cents=? WHERE owner=? AND payer=? AND id=?',(*values,owner,payer,ident))
        else:
            ident = db.execute('INSERT INTO payer_agreement(valid_from,valid_until,days,discount_basis_points,discount_fixed_cents,owner,payer) VALUES(?,?,?,?,?,?,?)',(*values,owner,payer)).lastrowid
    except sqlite3.IntegrityError as error:
        if str(error) == 'Payer agreement period overlap':
            raise ValueError('Ya hay un convenio vigente en esas fechas. Revisá los períodos.') from None
        raise
    after = dict(db.execute('SELECT * FROM payer_agreement WHERE owner=? AND payer=? AND id=?',(owner,payer,ident)).fetchone())
    audit(db,owner,'payer_agreement_edit' if before else 'payer_agreement_create',dict(before=dict(before) if before else None,after=after))
    return after
