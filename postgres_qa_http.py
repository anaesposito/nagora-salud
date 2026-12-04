"""Synthetic HTTP parity smoke. Run only with fresh ephemeral QA schema."""
import os
import threading
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4
from domain import today
import server
from test_app import Client
from postgres_qa_adapter import connect_disposable

def run(dsn):
    def connect(_):
        return connect_disposable(dsn)
    with closing(connect(None)) as db:
        assert db.execute('SELECT COUNT(*) FROM account').fetchone()[0] == 0, 'Fresh synthetic QA only'
    env = dict(NAGORA_DEMO_ONLY='0',RENDER='false',RENDER_EXTERNAL_URL='',NAGORA_ORIGIN='')
    with patch.dict(os.environ,env), patch.object(server,'connect',connect), patch.object(server,'initialize',lambda _:None):
        for phase in (0,1):
            with server.make_server('unused',port=0) as app:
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
                finally:
                    app.shutdown();t.join(timeout=5)
    print('PASS PostgreSQL HTTP: registration, exact cents, projection, idempotency, payment reversal/recollection, contact isolation and restart')

if __name__=='__main__':
    run(os.environ['NAGORA_QA_POSTGRES_DSN'])
