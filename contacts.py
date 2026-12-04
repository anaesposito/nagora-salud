"""Administrative contacts; no clinical fields or independent financial ledger.

Call write operations inside the existing authorized account transaction.
No communication or consent to communication is implied by a contact value.
"""
from domain import audit, get_movement, label, snapshot, today


def _id(value):
    if type(value) is not int or not 0 < value < 2**53:
        raise ValueError('Elegí una ficha o un movimiento válido.')
    return value


def _optional_text(value, limit):
    if value is None or isinstance(value, str) and not value.strip():
        return None
    return label(value, limit)


def get_contact(db, owner, ident):
    row = db.execute(
        'SELECT id,name,contact,archived FROM administrative_contact WHERE owner=? AND id=?',
        (owner, _id(ident)),
    ).fetchone()
    if row is None:
        raise LookupError('No encontramos esa ficha.')
    return dict(row)


def save_contact(db, owner, data, ident=None):
    if set(data) - {'name', 'contact'}:
        raise ValueError('La ficha admite únicamente nombre y contacto.')
    name = _optional_text(data.get('name'), 120)
    contact = _optional_text(data.get('contact'), 160)
    if name is None and contact is None:
        raise ValueError('Completá al menos el nombre o un contacto.')
    if ident is None:
        ident = db.execute(
            'INSERT INTO administrative_contact(owner,name,contact) VALUES(?,?,?)',
            (owner, name, contact),
        ).lastrowid
        action = 'contact_create'
    else:
        get_contact(db, owner, ident)
        db.execute(
            'UPDATE administrative_contact SET name=?,contact=? WHERE owner=? AND id=?',
            (name, contact, owner, ident),
        )
        action = 'contact_edit'
    # Do not retain name/contact in the immutable financial audit.
    audit(db, owner, action, {'contact': ident})
    return ident


def search_contacts(db, owner, query='', include_archived=False):
    if not isinstance(query, str) or len(query) > 160:
        raise ValueError('Ingresá hasta 160 caracteres para buscar.')
    if type(include_archived) is not bool:
        raise ValueError('Elegí una opción válida.')
    # SQLite NOCASE is ASCII-only. Python casefold supports Spanish and searches
    # literal text, with no wildcard/SQL interpretation.
    rows = db.execute(
        'SELECT id,name,contact,archived FROM administrative_contact '
        'WHERE owner=? AND (?=1 OR archived=0) ORDER BY id',
        (owner, include_archived),
    )
    needle = query.strip().casefold()
    items = [dict(r) for r in rows if not needle or
             needle in (r['name'] or '').casefold() or needle in (r['contact'] or '').casefold()]
    return sorted(items, key=lambda r: ((r['name'] or '').casefold(), r['id']))


def archive_contact(db, owner, ident, archived=True):
    if type(archived) is not bool:
        raise ValueError('Elegí una opción válida.')
    record = get_contact(db, owner, ident)
    if bool(record['archived']) != archived:
        db.execute('UPDATE administrative_contact SET archived=? WHERE owner=? AND id=?',
                   (archived, owner, ident))
        audit(db, owner, 'contact_archive' if archived else 'contact_restore', {'contact': ident})


def link_movement(db, owner, contact, movement):
    target = get_contact(db, owner, contact)
    record = get_movement(db, owner, _id(movement))
    if target['archived']:
        raise ValueError('Restaurá la ficha antes de vincular movimientos.')
    if record['kind'] != 'income' or record['void']:
        raise ValueError('Solo podés vincular ingresos no anulados.')
    previous = db.execute(
        'SELECT contact_id FROM administrative_contact_movement WHERE owner=? AND movement_id=?',
        (owner, movement),
    ).fetchone()
    before = previous['contact_id'] if previous else None
    if before == contact:
        return
    db.execute('''INSERT INTO administrative_contact_movement(owner,contact_id,movement_id)
        VALUES(?,?,?) ON CONFLICT(owner,movement_id) DO UPDATE SET contact_id=excluded.contact_id''',
        (owner, contact, movement))
    audit(db, owner, 'contact_link', {'movement': movement, 'before': before, 'after': contact})


def unlink_movement(db, owner, contact, movement):
    get_contact(db, owner, contact)
    get_movement(db, owner, _id(movement))
    cursor = db.execute(
        'DELETE FROM administrative_contact_movement WHERE owner=? AND contact_id=? AND movement_id=?',
        (owner, contact, movement),
    )
    if cursor.rowcount:
        audit(db, owner, 'contact_unlink', {'movement': movement, 'before': contact, 'after': None})


def contact_history(db, owner, ident):
    profile = get_contact(db, owner, ident)
    ids = {r['movement_id'] for r in db.execute(
        'SELECT movement_id FROM administrative_contact_movement WHERE owner=? AND contact_id=?',
        (owner, ident),
    )}
    # Reuse snapshot's balances, current payments and correction history.
    # Month selection has no bearing on the records; no new sums are persisted.
    records, _ = snapshot(db, owner, today().isoformat()[:7])
    movements = [r for r in records if r['id'] in ids]
    pending = {'particular': 0, 'financiador': 0, 'otro': 0}
    for record in movements:
        if record['void']:
            continue
        source = record['source']
        key = ('particular' if source == 'Particular' else
               'financiador' if source in ('Obra social', 'Prepaga') else 'otro')
        pending[key] += record['balance']
    return {'contact': profile, 'movements': movements, 'pending': pending}
