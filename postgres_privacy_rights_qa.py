"""Closed PostgreSQL copy-only laboratory for #39. No runtime routes or input databases.

Request approval is a simulated identity/authorization decision, not legal
verification. Identifier redaction is not certified anonymization or erasure.
"""
import argparse
import json
import os
from contextlib import closing, contextmanager

from uuid import uuid4

from contacts import contact_history, get_contact, link_movement, save_contact
from domain import get_movement, label, revise_payment, save_movement, settle
from postgres_qa_adapter import connect_disposable
from postgres_qa_storage import SCHEMA

REDACTED_NAME = 'Ficha sin identificación'
OPERATIONS = ('access','rectify','redact')


def _fixture(db,residual=False):
    with db:
        db.execute("BEGIN IMMEDIATE")
        for owner, alias in ((1,'Alfa'),(2,'Beta')):
            db.execute('INSERT INTO account(id,email,name,secret,demo) VALUES(?,?,?,?,1)',
                       (owner,f'owner{owner}@demo.invalid','Profesional ficticio',''))
            contact=save_contact(db,owner,dict(name=f'Ficha ficticia {alias}',contact=f'{alias.lower()}@example.test'))
            movement=save_movement(db,owner,dict(kind='income',source='Particular',
                concept='Prestación ficticia' if not (residual and owner==1) else 'Residual alfa@example.test',
                amount='100,01',day='2020-01-15'))
            link_movement(db,owner,contact,movement)
            settle(db,owner,get_movement(db,owner,movement),2500,'2020-01-15','Pago')
            payment=db.execute('SELECT id FROM settlement WHERE owner=? AND movement=?',(owner,movement)).fetchone()[0]
            revise_payment(db,owner,movement,payment,'correct',dict(key='ficticio',version=0,
                amount='24,99',day='2020-01-15',note='Corrección ficticia'))
        # Unlinked movement of owner 1 must not be disclosed in access package.
        save_movement(db,1,dict(kind='income',source='Particular',concept='Ingreso ficticio no vinculado',
            amount='60,00',day='2020-01-16'))


def _valid_id(value):
    if type(value) is not int or not 0<value<2**53:
        raise ValueError('Identificador de QA inválido.')
    return value


def _optional(value,limit):
    if value is None or isinstance(value,str) and not value.strip():
        return None
    return label(value,limit)


def _snapshot_tables(db):
    """Logical entire database snapshot for the test oracle; never printed."""
    result={}
    for table, in db.raw.execute("SELECT tablename FROM pg_tables WHERE schemaname=current_schema() ORDER BY tablename"):
        quoted='"'+table.replace('"','""')+'"'
        result[table]=sorted(json.dumps(dict(row),sort_keys=True,ensure_ascii=False)
                            for row in db.execute(f'SELECT * FROM {quoted}'))
    return result


def _residual_counts(db,owner,identity):
    """Heuristic for direct name/contact substrings in owner-linked text only.
    No raw text or scanned identifiers leave this function. Not a completeness
    claim: aliases, encoded values, backups, other data stores may remain.
    """
    needles=[v.casefold() for v in identity if isinstance(v,str) and len(v.strip())>=3]
    hits=0
    if not needles:
        return hits
    for table, in db.raw.execute("SELECT tablename FROM pg_tables WHERE schemaname=current_schema()"):
        quoted='"'+table.replace('"','""')+'"'
        columns=dict(db.raw.execute('SELECT column_name,data_type FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=%s',(table,)))
        scope='id' if table=='account' else 'owner'
        if scope not in columns:
            continue
        names=[name for name,kind in columns.items() if kind=='text']
        if not names:
            continue
        selected=','.join('"'+name.replace('"','""')+'"' for name in names)
        for row in db.execute(f'SELECT {selected} FROM {quoted} WHERE "{scope}"=?',(owner,)):
            hits+=sum(1 for value in row if isinstance(value,str) and any(n in value.casefold() for n in needles))
    return hits


class _PrivacyLab:
    """Private helper, constructed by synthetic_lab only."""
    def __init__(self,db,source):
        self.db=db
        self.source=source
        self._requests={}
        self._journal=[]

    @property
    def journal(self):
        return tuple(dict(item) for item in self._journal)

    def _guard(self):
        if self.db.execute('SELECT COUNT(*) FROM account WHERE demo<>1 OR demo IS NULL').fetchone()[0]:
            raise PermissionError('El laboratorio solo admite cuentas ficticias demo.')

    def _event(self,request):
        # Never copy request data, name/contact, reason, or access package.
        self._journal.append({k:request[k] for k in ('id','owner','contact_id','operation','status')})

    def request(self,owner,contact_id,operation):
        self._guard()
        _valid_id(owner); _valid_id(contact_id)
        if operation not in OPERATIONS:
            raise ValueError('Operación de QA inválida.')
        get_contact(self.db,owner,contact_id)
        ident=str(uuid4())
        item=dict(id=ident,owner=owner,contact_id=contact_id,operation=operation,status='pending')
        self._requests[ident]=item
        self._event(item)
        return ident

    def _owned_request(self,ident,owner):
        _valid_id(owner)
        item=self._requests.get(ident)
        if item is None or item['owner']!=owner:
            raise LookupError('No se encontró esa solicitud.')
        return item

    def approve(self,ident,owner,*,simulation_identity_verified=False):
        self._guard()
        item=self._owned_request(ident,owner)
        if item['status']!='pending':
            raise ValueError('La solicitud no está pendiente.')
        if simulation_identity_verified is not True:
            raise PermissionError('Falta autorización simulada del titular.')
        item['status']='approved'
        self._event(item)

    def execute(self,ident,owner,*,replacement=None):
        self._guard()
        item=self._owned_request(ident,owner)
        if item['status']!='approved':
            raise PermissionError('La solicitud requiere aprobación y no puede repetirse.')
        target=item['contact_id']
        operation=item['operation']
        if operation!='rectify' and replacement is not None:
            raise ValueError('La solicitud no admite otros datos.')
        status='completed'
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            original=get_contact(self.db,owner,target)
            if operation=='access':
                history=contact_history(self.db,owner,target)
                # Minimal QA package: linked records only, exclude free text,
                # credentials, payer identities and full account financials.
                moves=[]
                for record in history['movements']:
                    selected={k:record[k] for k in ('id','day','amount','cash','balance','state')}
                    selected['payment_history']=[{k:event[k] for k in ('payment','amount','day','version')}
                        for event in record['payment_history']]
                    moves.append(selected)
                result={'contact':history['contact'],'movements':moves,'pending':history['pending']}
            elif operation=='rectify':
                if not isinstance(replacement,dict) or set(replacement)!={'name','contact'}:
                    raise ValueError('La rectificación debe incluir solo nombre y contacto.')
                name=_optional(replacement['name'],120)
                contact=_optional(replacement['contact'],160)
                if name is None and contact is None:
                    raise ValueError('Completá al menos un dato de identificación.')
                if name==REDACTED_NAME and contact is None:
                    raise ValueError('Etiqueta reservada para minimización controlada.')
                if original['name']==REDACTED_NAME and original['contact'] is None and original['archived']:
                    raise ValueError('Ficha minimizada: requiere revisión antes de cualquier cambio.')
                self.db.execute('UPDATE administrative_contact SET name=?,contact=? WHERE owner=? AND id=?',
                                (name,contact,owner,target))
                result={'rectified':True}
            else:
                if original['name']==REDACTED_NAME and original['contact'] is None and original['archived']:
                    raise ValueError('La ficha ya fue minimizada.')
                self.db.execute('UPDATE administrative_contact SET name=?,contact=NULL,archived=1 WHERE owner=? AND id=?',
                                (REDACTED_NAME,owner,target))
                hits=_residual_counts(self.db,owner,(original['name'],original['contact']))
                # A stable link/ID survives, so anonymization is not asserted
                # even when this simple residual scan finds no known string.
                status='review_required'
                result={'direct_identifiers_redacted':True,'residual_text_fields':hits,
                        'linked_identifier_retained':True,'anonymization_certified':False}
            # PostgreSQL enforces the migrated FK constraints at write/commit.
        item['status']=status
        self._event(item)
        return result


class _SourceSnapshot:
    def __init__(self,db):
        self.db=db
    def logical_bytes(self):
        return json.dumps(_snapshot_tables(self.db),sort_keys=True).encode()


@contextmanager
def synthetic_lab(*,residual=False):
    """Fictitious fixture generated in an isolated, randomized schema;
    copied to a separate schema with all original FK constraints.
    Only the loopback QA DSN accepted by the adapter is available.
    """
    if os.getenv('NAGORA_QA_RIGHTS_TEST')!='1':
        raise PermissionError('Explicit synthetic rights QA required.')
    dsn=os.environ['NAGORA_QA_POSTGRES_DSN']
    source='rights_source_'+uuid4().hex
    output='rights_copy_'+uuid4().hex
    schema=SCHEMA.read_text(encoding='utf-8')
    # Source and copy are created by this proof, never supplied by a caller.
    with closing(connect_disposable(dsn)) as original, closing(connect_disposable(dsn)) as copied:
        raw=original.raw
        if {r[0] for r in raw.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}:
            raise PermissionError('Dedicated empty PostgreSQL QA database required.')
        raw.execute('CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public')
        try:
            for conn,name in ((original,source),(copied,output)):
                conn.raw.execute(f'CREATE SCHEMA "{name}"')
                conn.raw.execute(f'SET search_path TO "{name}", public')
                conn.raw.execute(schema)
            _fixture(original,residual)
            with copied:
                copied.execute('BEGIN IMMEDIATE')
                # Copy only exact generated fixture rows, preserving dependencies.
                tables=('account','payer','movement','settlement','request',
                        'payment_revision','administrative_contact',
                        'administrative_contact_movement','audit')
                for table in tables:
                    copied.raw.execute(f'INSERT INTO "{output}"."{table}" SELECT * FROM "{source}"."{table}"')
                copied.raw.execute("SELECT setval(pg_get_serial_sequence('account','id'), (SELECT max(id) FROM account))")
            # Read-only source connection from this point; compare all logical rows.
            original.raw.execute('SET default_transaction_read_only=on')
            assert _snapshot_tables(original)==_snapshot_tables(copied)
            lab=_PrivacyLab(copied,_SourceSnapshot(original))
            lab._guard()
            yield lab
        finally:
            raw.execute('SET default_transaction_read_only=off')
            raw.execute(f'DROP SCHEMA IF EXISTS "{output}" CASCADE')
            raw.execute(f'DROP SCHEMA IF EXISTS "{source}" CASCADE')


def run_proof(residual=False):
    with synthetic_lab(residual=residual) as lab:
        before=_snapshot_tables(lab.db)
        source_bytes=lab.source.logical_bytes()
        access=lab.request(1,1,'access'); lab.approve(access,1,simulation_identity_verified=True)
        package=lab.execute(access,1)
        rectify=lab.request(1,1,'rectify'); lab.approve(rectify,1,simulation_identity_verified=True)
        lab.execute(rectify,1,replacement={'name':'Ficha ficticia corregida','contact':'alfa@example.test'})
        redact=lab.request(1,1,'redact'); lab.approve(redact,1,simulation_identity_verified=True)
        result=lab.execute(redact,1)
        after=_snapshot_tables(lab.db)
        assert all(after[t]==rows for t,rows in before.items() if t!='administrative_contact')
        assert lab.source.logical_bytes()==source_bytes
        # All writes succeeded under the schema's actual foreign keys.
        return {'access_linked_movements':len(package['movements']),'requests':3,
                'source_unchanged':True,'all_non_contact_tables_identical':True,
                'redaction_status':lab.journal[-1]['status'],**result}


def main():
    parser=argparse.ArgumentParser(description='Laboratorio local con datos generados ficticios; no recibe bases externas.')
    parser.add_argument('--simulate-residual',action='store_true')
    args=parser.parse_args()
    print(json.dumps(run_proof(args.simulate_residual),sort_keys=True))


if __name__=='__main__':
    main()
