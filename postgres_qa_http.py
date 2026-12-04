"""Synthetic HTTP parity smoke. Run only with fresh ephemeral QA schema."""
import os
import threading
import time
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4
from domain import today
import server
from test_app import Client
from postgres_qa_storage import Storage
from qa.postgres_recovery_http import PostgresRecoveryDispatch
from qa.recovery_dispatch import SyntheticMemoryTransport,claim_one,acknowledge,code_for,LEASE_SECONDS
from concurrent.futures import ThreadPoolExecutor

def run(dsn):
    storage=Storage(dsn)
    storage.initialize()
    with closing(storage.connect(None)) as db:
        assert db.execute('SELECT COUNT(*) FROM account').fetchone()[0] == 0, 'Fresh synthetic QA only'
    env = dict(NAGORA_DEMO_ONLY='0',RENDER='false',RENDER_EXTERNAL_URL='',NAGORA_ORIGIN='')
    now=[int(time.time())]
    keys={'test-v1':b'\xa5'*32}
    class VerifyUnlocked(SyntheticMemoryTransport):
        def send_code(self,*args,**kwargs):
            # Independent writer can acquire the application's shared lock
            # while the fake delivery runs; fail quickly if regression.
            with closing(storage.connect(None)) as db, db:
                db.execute("SET lock_timeout TO '250ms'")
                db.execute('BEGIN IMMEDIATE')
                db.execute("UPDATE account SET name=name WHERE email='qa-b@example.test'")
            super().send_code(*args,**kwargs)
    transport=VerifyUnlocked()
    def service():
        return PostgresRecoveryDispatch(storage,transport,keys,'test-v1',clock=lambda:now[0])
    with patch.dict(os.environ,env):
        for phase in (0,1):
            dispatch=service()
            with server.make_server(None,port=0,qa_storage=storage,qa_recovery_dispatch=dispatch) as app:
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
                        # Queue before app restart; do not tick until next service instance.
                        first=Client(app).call('/api/recovery/email/request',dict(email='unknown@example.test'))
                        second=Client(app).call('/api/recovery/email/request',dict(email=creds['email']))
                        assert first==second and not transport.messages
                        with closing(dispatch.connect()) as db:
                            pending=db.execute('SELECT job FROM qa_recovery_dispatch').fetchone()[0]
                            assert db.execute('SELECT COUNT(*) FROM email_recovery').fetchone()[0]==0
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
                        assert anonymous.call('/api/config')['emailRecovery']
                        assert anonymous.call('/api/recovery/email/request',dict(email=creds['email']))==second
                        assert not transport.messages
                        # Recover the durable queue across restart and fail first
                        # attempt, preserving no active recovery credential.
                        with closing(dispatch.connect()) as db:
                            assert db.execute('SELECT job FROM qa_recovery_dispatch').fetchone()[0]==pending
                        transport.fail=True
                        assert dispatch.tick()=='retry'
                        assert not transport.messages and dispatch.tick()=='idle'
                        transport.fail=False
                        now[0]+=30
                        # Simulate worker crash after fake transport has accepted
                        # but before database acknowledgement.
                        claim=claim_one(dispatch.connect,now=now[0])
                        code=code_for(claim['job'],claim['key_id'],keys)
                        transport.send_code(creds['email'],code,claim['expires'],delivery_id=claim['job'])
                        assert dispatch.tick()=='idle'
                        anonymous.call('/api/recovery/email/reset',
                            dict(email=creds['email'],code=code,password='phantom password'),expected=400)
                        now[0]+=LEASE_SECONDS
                        assert dispatch.tick()=='accepted' and len(transport.messages)==1
                        assert acknowledge(dispatch.connect,claim,accepted=True,now=now[0])=='stale'
                        assert transport.messages[pending][1]==code
                        anonymous.call('/api/recovery/email/reset',
                            dict(email='qa-b@example.test',code=code,password='other phantom password'),expected=400)
                        # The accepted prior code is still active while a later
                        # request is queued. An email reset must cancel its lease
                        # atomically, not let a stale worker revive credentials.
                        anonymous.call('/api/recovery/email/request',dict(email=creds['email']))
                        email_pending=claim_one(dispatch.connect,now=now[0])
                        reset=dict(email=creds['email'],code=code,password='synthetic replacement passphrase')
                        anonymous.call('/api/recovery/email/reset',reset)
                        assert acknowledge(dispatch.connect,email_pending,accepted=True,now=now[0])=='stale'
                        assert dispatch.tick()=='idle'
                        a.call('/api/state',expected=401)
                        anonymous.call('/api/recovery/email/reset',reset,expected=400)
                        anonymous.call('/api/login',dict(creds,password=reset['password']))
                        assert anonymous.call('/api/state')['totals']==before['totals']
                        # Offline reset must cancel a leased-but-not-delivered
                        # job even if dispatcher is absent on a restarted app.
                        now[0]+=100
                        anonymous.call('/api/recovery/email/request',dict(email=creds['email']))
                        pending2=claim_one(dispatch.connect,now=now[0])
                        offline=anonymous.call('/api/recovery',dict(password=reset['password']))['code']
                        # Worker disabled; one isolated loopback app on same QA DB.
                        with server.make_server(None,port=0,qa_storage=storage) as no_worker:
                            no_worker_thread=threading.Thread(target=no_worker.serve_forever,daemon=True)
                            no_worker_thread.start()
                            try:
                                off=Client(no_worker)
                                assert not off.call('/api/config')['emailRecovery']
                                off.call('/api/recovery/email/request',dict(email=creds['email']),expected=404)
                                final_password='synthetic final passphrase'
                                off.call('/api/reset',dict(email=creds['email'],code=offline,password=final_password))
                                off.call('/api/login',dict(creds,password=final_password))
                                assert off.call('/api/state')['totals']==before['totals']
                            finally:
                                no_worker.shutdown(); no_worker_thread.join(timeout=5)
                        assert acknowledge(dispatch.connect,pending2,accepted=True,now=now[0])=='stale'
                        assert dispatch.tick()=='idle'
                        assert len(transport.messages)==1
                        print('PASS HTTP queued recovery: neutral before worker, restart persists, independent write, retry/crash same code, activation/redeem, owner isolation, email cancellation and offline cancellation without worker')
                finally:
                    app.shutdown();t.join(timeout=5)
    print('PASS PostgreSQL HTTP: registration, exact cents, projection, idempotency, payment reversal/recollection, contact isolation, restart, concurrent agreements, liquidation, expense and simulated email reset')

if __name__=='__main__':
    run(os.environ['NAGORA_QA_POSTGRES_DSN'])
