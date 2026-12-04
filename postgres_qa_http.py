"""Synthetic HTTP parity smoke. Run only with fresh ephemeral QA schema."""
import os
import threading
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4
from domain import today
import server
from test_app import Client
from postgres_qa_storage import Storage
from test_email_recovery import MemoryTransport
from concurrent.futures import ThreadPoolExecutor

def run(dsn):
    storage=Storage(dsn)
    storage.initialize()
    with closing(storage.connect(None)) as db:
        assert db.execute('SELECT COUNT(*) FROM account').fetchone()[0] == 0, 'Fresh synthetic QA only'
    env = dict(NAGORA_DEMO_ONLY='0',RENDER='false',RENDER_EXTERNAL_URL='',NAGORA_ORIGIN='')
    transport=MemoryTransport()
    with patch.dict(os.environ,env):
        for phase in (0,1):
            with server.make_server(None,port=0,qa_storage=storage,recovery_transport=transport) as app:
                t=threading.Thread(target=app.serve_forever,daemon=True);t.start()
                try:
                    a,b=Client(app),Client(app)
                    creds=dict(email='qa-a@example.test',name='Ficticia A',password='synthetic passphrase')
                    if phase==0:
                        a.call('/api/register',creds)
                        b.call('/api/register',dict(creds,email='qa-b@example.test'))
                        when=today().isoformat()
                        a.call('/api/movements',dict(kind='income',source='Particular',concept='Ingreso ficticio',amount='11000,01',day=when,due=when))
                        ident=a.call('/api/state')['records'][0]['id']
                        payment=dict(amount='2500,01',day=when,reason='Pago',key=str(uuid4()))
                        a.call(f'/api/movements/{ident}/settle',payment)
                        a.call(f'/api/movements/{ident}/settle',payment)
                        state=a.call('/api/state');assert state['totals']['received']==250001 and state['totals']['pending']==850000
                        assert state['projection']['estimate']==1100001
                        a.call('/api/contacts',dict(name='Ficha ficticia'))
                        contact=a.call('/api/contacts')['contacts'][0]['id']
                        a.call(f'/api/contacts/{contact}/link',dict(movement=ident))
                        assert a.call(f'/api/contacts/{contact}')['pending']['particular']==850000
                        b.call(f'/api/contacts/{contact}',expected=404)
                        b.call(f'/api/movements/{ident}/void',dict(note='Ficticio'),expected=404)
                        assert b.call('/api/state')['records']==[]
                        payment_id=state['records'][0]['settlements'][0]['id']
                        a.call(f'/api/movements/{ident}/payments/{payment_id}/reverse',dict(version=0,note='Corrección ficticia'))
                        a.call(f'/api/movements/{ident}/settle',dict(amount='2500,01',day=when,reason='Pago'))
                        before=a.call('/api/state')
                        assert before['totals']==state['totals']
                        assert len(before['records'][0]['payment_history'])==3
                        a.call('/api/recovery',dict(password=creds['password']))
                    else:
                        a.call('/api/login',creds)
                        assert a.call('/api/state')==before
                        assert a.call(f'/api/contacts/{contact}')['pending']['particular']==850000
                        c=Client(app)
                        c.call('/api/register',dict(creds,email='qa-c@example.test'))
                        c.call('/api/payers',dict(kind='Obra social',name='Entidad ficticia',days=45))
                        payer=c.call('/api/state')['payers'][0]['id']
                        route=f'/api/payers/{payer}/agreements'
                        agreement=dict(valid_from='2026-01-01',valid_until='2026-12-31',days='35',
                            discount_percent='2,25',discount_fixed='12,34',key=str(uuid4()))
                        def save_agreement(_):
                            clone=Client(app);clone.cookie=c.cookie
                            return clone.call(route,agreement)
                        with ThreadPoolExecutor(max_workers=4) as pool:
                            results=list(pool.map(save_agreement,range(4)))
                        assert all(x==results[0] for x in results)
                        c.call(route,{**agreement,'key':str(uuid4())},expected=400)
                        ids=[]
                        for i,value in enumerate(('100,01','200,02')):
                            c.call('/api/movements',dict(kind='income',source='Obra social',payer=payer,
                                concept=f'Prestación ficticia {i}',amount=value,day=when))
                            ids.append(c.call('/api/state')['records'][0]['id'])
                        payload=dict(payer=payer,reference='L-QA',day=when,method='Transferencia',received='210,02',
                            allocations=[dict(movement=ids[0],allocated='100,01',cash='80,01',discount='5,00',
                                retained='10,00',difference='5,00',discount_kind='Comisión aceptada',
                                retention_kind='Tributaria',note='Diferencia ficticia'),
                            dict(movement=ids[1],allocated='150,02',cash='130,01',discount='0',
                                retained='0',difference='20,01',note='Pago parcial')])
                        c.call('/api/liquidations',payload)
                        totals=c.call('/api/state')['totals']
                        assert (totals['generated'],totals['received'],totals['retained'],totals['pending'])==(30003,21002,1000,7501)
                        c.call('/api/movements',dict(kind='expense',source='Alquiler',concept='Gasto ficticio',
                            amount='100,01',day=when,paid=True,paid_day=when))
                        assert c.call('/api/state')['totals']['net']==11001
                        anonymous=Client(app)
                        first=anonymous.call('/api/recovery/email/request',dict(email='unknown@example.test'))
                        second=anonymous.call('/api/recovery/email/request',dict(email=creds['email']))
                        assert first==second and len(transport.outbox)==1
                        code=transport.outbox[-1][1]
                        reset=dict(email=creds['email'],code=code,password='synthetic replacement passphrase')
                        anonymous.call('/api/recovery/email/reset',reset)
                        a.call('/api/state',expected=401)
                        anonymous.call('/api/recovery/email/reset',reset,expected=400)
                        anonymous.call('/api/login',dict(creds,password=reset['password']))
                        assert anonymous.call('/api/state')['totals']==before['totals']
                finally:
                    app.shutdown();t.join(timeout=5)
    print('PASS PostgreSQL HTTP: registration, exact cents, projection, idempotency, payment reversal/recollection, contact isolation, restart, concurrent agreements, liquidation, expense and simulated email reset')

if __name__=='__main__':
    run(os.environ['NAGORA_QA_POSTGRES_DSN'])
