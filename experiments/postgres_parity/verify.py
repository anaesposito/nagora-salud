"""Synthetic-only SQLite -> PostgreSQL row/relationship parity laboratory.

No input database is accepted. All data is generated in a temporary SQLite file
through the current Nagora domain, supplemented only with synthetic auth rows.
PostgreSQL is an empty, labeled, ephemeral Docker container without public ports.
"""
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

from contacts import archive_contact, link_movement, save_contact
from domain import (connect, get_movement, initialize, revise_payment,
                    save_movement, settle)
from liquidations import current, save_liquidation
from payer_agreements import write_agreement

# Parent tables first. The exact table set is checked before any target writes.
TABLES = (
    'account', 'auth_attempt', 'session', 'recovery', 'email_recovery', 'payer',
    'movement', 'settlement', 'request', 'reminder', 'audit', 'payment_revision',
    'payer_agreement', 'payer_agreement_request', 'administrative_contact',
    'administrative_contact_movement', 'liquidation', 'liquidation_revision',
    'liquidation_allocation', 'liquidation_entry',
)
IDENTITIES = {(table,'id') for table in ('account','payer','movement','settlement','reminder','audit',
    'payer_agreement','administrative_contact','liquidation')}
CENTS = {
    'movement': ('amount',), 'settlement': ('amount',),
    'payment_revision': ('amount',), 'payer_agreement': ('discount_fixed_cents',),
    'liquidation_revision': ('received',),
    'liquidation_allocation': ('generated','allocated','cash','discount','retained','difference'),
}
BALANCES_SQL = """SELECT m.owner,m.id,m.amount-COALESCE(SUM(s.amount),0) AS balance,
    COALESCE(SUM(CASE WHEN s.reason='Pago' THEN s.amount ELSE 0 END),0) AS cash
    FROM movement m LEFT JOIN effective_settlement s ON s.owner=m.owner AND s.movement=m.id
    GROUP BY m.owner,m.id,m.amount"""

def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def fixture(db):
    """Only fictional, deterministic-domain inputs; all twenty tables populated."""
    when='2020-01-15'
    with db:
        db.execute('BEGIN IMMEDIATE')
        for owner in (1,2):
            db.execute('INSERT INTO account(id,email,name,secret,demo) VALUES(?,?,?,?,1)',
                       (owner,f'fixture{owner}@demo.invalid','Persona ficticia',''))
            digest=_digest(f'fictional-code-{owner}')
            db.execute('INSERT INTO session VALUES(?,?,?)',
                       (_digest(f'fictional-session-{owner}'),owner,2000+owner))
            db.execute('INSERT INTO recovery(owner,digest,expires) VALUES(?,?,?)',(owner,digest,3000))
            db.execute('INSERT INTO email_recovery(owner,digest,requested,expires) VALUES(?,?,?,?)',
                       (owner,digest,1000,3000))
            db.execute('INSERT INTO payer(id,owner,kind,name,days,terms) VALUES(?,?,?,?,?,?)',
                       (owner,owner,'Obra social','Pagador ficticio Ñ',15,"Acuerdo O'Connor\nLínea \\ literal"))
            write_agreement(db,owner,owner,dict(key='agreement',valid_from='2020-01-01',
                valid_until=None,days='25',discount_percent='1,25',discount_fixed='12,34'))
        db.execute('INSERT INTO auth_attempt VALUES(?,?,?)',(_digest('fictional-bucket'),1000,2))
        # Largest supported amount plus minor cent payment/correction/reversal.
        private=save_movement(db,1,dict(kind='income',source='Particular',
             concept="Particular ficticio O'Connor",amount='99999999999,99',day=when,due=None))
        for cents in (101,202):
            settle(db,1,get_movement(db,1,private),cents,when,'Pago')
        payments=[r[0] for r in db.execute('SELECT id FROM settlement WHERE owner=1 AND movement=? ORDER BY id',(private,))]
        revise_payment(db,1,private,payments[0],'correct',dict(key='correct',version=0,
            note='Corrección ficticia de un centavo',amount='1,02',day=when))
        revise_payment(db,1,private,payments[1],'reverse',dict(key='reverse',version=0,note='Reversión ficticia'))
        service=save_movement(db,1,dict(kind='income',source='Obra social',payer=1,
             concept='Prestación ficticia',amount='100,01',day=when,due='2020-01-31'))
        other_service=save_movement(db,1,dict(kind='income',source='Obra social',payer=1,
             concept='Prestación ficticia 2',amount='200,02',day=when))
        def allocation(movement,allocated,cash,discount,retained,difference):
            return dict(movement=movement,allocated=allocated,cash=cash,discount=discount,
                retained=retained,difference=difference,discount_kind='Comisión aceptada',
                retention_kind='Tributaria',note='Diferencia ficticia')
        first=dict(key='liq-1',payer=1,reference='FICT-001',day=when,received='210,02',
             method='Transferencia',allocations=[
                allocation(service,'100,01','80,01','5,00','10,00','5,00'),
                allocation(other_service,'150,02','130,01','0','0','20,01')])
        result=save_liquidation(db,1,first)
        before=current(db,1,result['id'])
        second=dict(first,key='liq-2',version=1,token=before['token'],note='Corrección ficticia',
                    received='210,03',allocations=[
                allocation(service,'100,01','80,02','5,00','10,00','4,99'),
                allocation(other_service,'150,02','130,01','0','0','20,01')])
        save_liquidation(db,1,second,result['id'])
        contact=save_contact(db,1,dict(name='Ficha ficticia Ñ',contact=None))
        link_movement(db,1,contact,private)
        link_movement(db,1,contact,service)
        archive_contact(db,1,contact)
        save_contact(db,2,dict(name=None,contact='ficha2@example.test'))
        expense=save_movement(db,1,dict(kind='expense',source='Alquiler',concept='Gasto ficticio',
            amount='9,99',day=when,paid=True,paid_day=when))
        other=save_movement(db,2,dict(kind='income',source='Obra social',payer=2,
             concept='Prestación ficticia misma cuenta ajena',amount='100,01',day=when))
        # Owner 2 uses same request key and references safely.
        db.execute('INSERT INTO request VALUES(?,?)',(2,'correct'))
        db.execute('INSERT INTO reminder(owner,movement,day,note) VALUES(?,?,?,?)',
                   (1,private,'2020-01-20','Recordatorio ficticio'))
        db.execute('INSERT INTO reminder(owner,movement,day,note,done) VALUES(?,?,?,?,?)',
                   (2,other,'2020-01-20','Recordatorio resuelto',1))
    assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert db.execute('PRAGMA foreign_key_check').fetchone() is None


def ident(name):
    # SQL identifier quoting for names from our fixed table plan / SQLite schema.
    return '"'+name.replace('"','""')+'"'


def literal(value):
    if value is None:
        return 'NULL'
    if type(value) is int:
        return str(value)
    if type(value) is str and '\x00' not in value:
        return "'"+value.replace("'","''")+"'"
    raise ValueError('Unexpected fixture value type')


def source_tables(db):
    present={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    if present!=set(TABLES):
        raise AssertionError('SQLite table inventory changed; review the migration map')
    columns={}
    rows={}
    for table in TABLES:
        columns[table]={r[1]:r[2] for r in db.execute(f'PRAGMA table_info({ident(table)})')}
        rows[table]=[dict(r) for r in db.execute(f'SELECT * FROM {ident(table)}')]
        if not rows[table]:
            raise AssertionError('Fixture did not cover '+table)
        for row in rows[table]:
            for key, value in row.items():
                if value is not None and type(value) is not (int if columns[table][key]=='INTEGER' else str):
                    raise AssertionError('Unexpected source type '+table+'.'+key)
    return columns,rows


def source_fks(db):
    result=set()
    for table in TABLES:
        groups={}
        for row in db.execute(f'PRAGMA foreign_key_list({ident(table)})'):
            groups.setdefault(row[0],[]).append(row)
        for entries in groups.values():
            entries.sort(key=lambda row:row[1])
            result.add((table,entries[0][2],tuple(r[3] for r in entries),tuple(r[4] for r in entries)))
    return result


def import_sql(columns,rows,identities):
    # No truncation or update; fresh DB required on caller side.
    lines=['BEGIN;','SET LOCAL standard_conforming_strings=on;']
    for table in TABLES:
        cols=list(columns[table])
        prefix=f'INSERT INTO {ident(table)} ({",".join(ident(c) for c in cols)}) VALUES '
        for row in rows[table]:
            lines.append(prefix+'('+','.join(literal(row[c]) for c in cols)+');')
    # Explicit IDs copied from SQLite must never leave sequences behind.
    for table,column in identities:
        lines.append(f"SELECT setval(pg_get_serial_sequence({literal(table)},{literal(column)}),"
                     f"COALESCE(MAX({ident(column)}),1),COUNT(*)>0) FROM {ident(table)};")
    return '\n'.join(lines+['COMMIT;'])


def canonical(rows):
    # Serialize exact JSON types; Python equality alone conflates bool/int and
    # int/float. Multiset ordering does not depend on database collation.
    return sorted(json.dumps(row,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)
                  for row in rows)


def assert_same(label, expected, actual):
    if canonical(expected)!=canonical(actual):
        # Counts/table names only. Never print row values, hashes, credentials.
        raise AssertionError(f'Parity divergence in {label}: expected {len(expected)}, observed {len(actual)} rows')


class PostgresSandbox:
    def __init__(self, container):
        if not re.fullmatch(r'nagora-parity-qa-[a-z0-9-]+',container):
            raise ValueError('Only dedicated synthetic parity containers are accepted')
        inspected=json.loads(subprocess.check_output(['docker','inspect',container],text=True))[0]
        cfg=inspected['Config']
        if cfg.get('Labels',{}).get('nagora.synthetic-parity')!='true':
            raise ValueError('Container lacks explicit synthetic parity label')
        # No published ports. Docker exec is the only transport.
        if inspected['HostConfig'].get('PortBindings') or inspected['HostConfig'].get('NetworkMode')!='none':
            raise ValueError('Parity container must not publish ports')
        self.command=['docker','exec','-i',container,'psql','-X','-q','-A','-t',
                      '--no-password','-v','ON_ERROR_STOP=1','-U','postgres','-d','nagora_parity_qa']
        if self.rows('SELECT current_database() AS name')!=[{'name':'nagora_parity_qa'}]:
            raise ValueError('Unexpected target database')
    def exec(self,sql):
        result=subprocess.run(self.command,input=sql,text=True,capture_output=True)
        if result.returncode:
            raise RuntimeError('PostgreSQL command failed; inspect isolated fixture runner')
        return result.stdout
    def rows(self,sql):
        output=self.exec(f'SELECT row_to_json(parity_row) FROM ({sql}) AS parity_row;')
        return [json.loads(line) for line in output.splitlines() if line.strip()]


def run(target=None):
    with tempfile.TemporaryDirectory(prefix='nagora-parity-data-') as folder:
        source=Path(folder)/'fixture.sqlite'
        initialize(source)
        with closing(connect(source)) as db:
            fixture(db)
            columns,rows=source_tables(db)
            fk=source_fks(db)
            effective=[dict(r) for r in db.execute('SELECT * FROM effective_settlement')]
            balances=[dict(r) for r in db.execute(BALANCES_SQL)]
            report={'tables':{t:len(rows[t]) for t in TABLES},'foreign_keys':len(fk),
                    'effective_settlements':len(effective),'movement_balances':len(balances)}
            if target is None:
                return report
            pgcols=target.rows("SELECT table_name,column_name,data_type,is_identity FROM information_schema.columns "
                "WHERE table_schema=current_schema() AND table_name<>'effective_settlement' ORDER BY table_name,ordinal_position")
            targetcols={}
            identities=[]
            for row in pgcols:
                t,c,kind=row['table_name'],row['column_name'],row['data_type']
                targetcols.setdefault(t,{})[c]=kind
                if row['is_identity']=='YES':
                    identities.append((t,c))
            if set(targetcols)!=set(TABLES):
                raise AssertionError('PostgreSQL table inventory differs from source')
            if set(identities)!=IDENTITIES:
                raise AssertionError('PostgreSQL identity inventory differs from source')
            for table in TABLES:
                if set(targetcols[table])!=set(columns[table]):
                    raise AssertionError('PostgreSQL column inventory differs: '+table)
                for c,kind in columns[table].items():
                    allowed=('bigint','integer','smallint') if kind=='INTEGER' else ('text','character varying')
                    if targetcols[table][c] not in allowed:
                        raise AssertionError('Unexpected PostgreSQL type '+table+'.'+c)
                for c in CENTS.get(table,()):
                    if targetcols[table][c]!='bigint':
                        raise AssertionError('Money must use bigint cents: '+table+'.'+c)
                if target.rows(f'SELECT COUNT(*) AS count FROM {ident(table)}')!=[{'count':0}]:
                    raise ValueError('PostgreSQL target must be empty')
            # Compare FK definitions (ordered components, including owner).
            actual_fks=target.rows("""SELECT c.relname AS table_name,r.relname AS ref_table,
                array_agg(a.attname ORDER BY k.ordinality) AS columns,
                array_agg(b.attname ORDER BY k.ordinality) AS ref_columns
                FROM pg_constraint co JOIN pg_class c ON c.oid=co.conrelid
                JOIN pg_class r ON r.oid=co.confrelid
                JOIN pg_namespace ns ON ns.oid=c.relnamespace
                JOIN LATERAL unnest(co.conkey,co.confkey) WITH ORDINALITY AS k(lkey,rkey,ordinality) ON TRUE
                JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.lkey
                JOIN pg_attribute b ON b.attrelid=r.oid AND b.attnum=k.rkey
                WHERE co.contype='f' AND ns.nspname=current_schema()
                GROUP BY co.oid,c.relname,r.relname""")
            pgfks={(r['table_name'],r['ref_table'],tuple(r['columns']),tuple(r['ref_columns'])) for r in actual_fks}
            if not fk<=pgfks:
                raise AssertionError('PostgreSQL is missing source foreign keys')
            target.exec(import_sql(columns,rows,identities))
            for table in TABLES:
                assert_same(table,rows[table],target.rows(f'SELECT * FROM {ident(table)}'))
            assert_same('effective_settlement',effective,target.rows('SELECT * FROM effective_settlement'))
            assert_same('movement balances',balances,target.rows(BALANCES_SQL))
            for table,column in identities:
                maximum=max(row[column] for row in rows[table])
                value=target.rows(f"SELECT nextval(pg_get_serial_sequence({literal(table)},{literal(column)})) AS n")[0]['n']
                if value<=maximum:
                    raise AssertionError('Identity sequence not above migrated IDs: '+table)
            report['identities_checked']=len(identities)
            report['postgres_parity']='PASS'
            return report


def main():
    parser=argparse.ArgumentParser(description='Generate fictional fixture and verify parity; no input DB accepted')
    parser.add_argument('--container',help='Dedicated labeled synthetic PostgreSQL Docker container')
    args=parser.parse_args()
    print(json.dumps(run(PostgresSandbox(args.container) if args.container else None),sort_keys=True))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
