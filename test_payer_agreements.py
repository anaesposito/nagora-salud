import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from domain import initialize, connect, snapshot, save_movement, today
from payer_agreements import list_agreements, save_agreement

class PayerAgreementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'synthetic.sqlite'
        initialize(self.path)
        self.db = connect(self.path)
        with self.db:
            for owner in (1,2):
                self.db.execute('INSERT INTO account(id,email,name,secret) VALUES(?,?,?,?)',(owner,f'example{owner}@example.test','Cuenta ficticia','unused'))
                self.db.execute('INSERT INTO payer(owner,id,kind,name,days,terms) VALUES(?,?,?,?,?,?)',(owner,owner,'Obra social','Entidad ficticia',30,'Acuerdo anterior'))
    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()
    def save(self, **changes):
        return save_agreement(self.db, 1, 1, dict(valid_from='2026-12-01',valid_until='2026-12-31',days='45',**changes))
    def test_exact_discounts_and_no_ledger_effect(self):
        with self.db:
            day = today().isoformat()
            save_movement(self.db,1,dict(kind='income',source='Obra social',payer=1,concept='Prueba ficticia',amount='100,01',day=day))
            before = snapshot(self.db,1,day[:7])
            record = self.save(discount_percent='1,25',discount_fixed='1.234,56')
            self.assertEqual((record['discount_basis_points'],record['discount_fixed_cents']),(125,123456))
            self.assertEqual(snapshot(self.db,1,day[:7]),before)
            self.assertEqual(self.db.execute('SELECT days FROM payer WHERE id=1').fetchone()[0],30)
    def test_no_defaults_and_periods(self):
        with self.db:
            first=self.save()
            self.assertIsNone(first['discount_basis_points'])
            self.assertIsNone(first['discount_fixed_cents'])
            with self.assertRaises(ValueError):
                save_agreement(self.db,1,1,dict(valid_from='2026-12-31',days='10'))
            second=save_agreement(self.db,1,1,dict(valid_from='2027-01-01',days='0',discount_percent='0'))
            self.assertEqual(second['discount_basis_points'],0)
            self.assertEqual(len(list_agreements(self.db,1,1)),2)
            with self.assertRaises(ValueError):
                save_agreement(self.db,1,1,dict(valid_from='2026-12-01',days='0'),first['id'])
    def test_edit_own_agreement_keeps_audit_history(self):
        with self.db:
            first=self.save(discount_percent="1,25")
            after=save_agreement(self.db,1,1,dict(valid_from="2026-12-01",valid_until="2026-12-30",days="20",discount_percent="2,50"),first["id"])
            self.assertEqual((after["id"],after["days"],after["discount_basis_points"]),(first["id"],20,250))
            self.assertEqual(list_agreements(self.db,1,1),[after])
            self.assertEqual(self.db.execute("SELECT COUNT(*) FROM audit WHERE action LIKE 'payer_agreement_%'").fetchone()[0],2)
    def test_isolation(self):
        with self.db:
            record=self.save()
            with self.assertRaises(LookupError):
                list_agreements(self.db,2,1)
            with self.assertRaises(LookupError):
                save_agreement(self.db,2,1,{})
            with self.assertRaises(LookupError):
                save_agreement(self.db,2,2,{},record['id'])
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute("INSERT INTO payer_agreement(owner,payer,valid_from,days) VALUES(2,1,'2020-01-01',1)")
    def test_validation(self):
        for changes in ({'days':True},{'days':'731'},{'discount_percent':'100,01'},{'discount_percent':1.2},{'discount_fixed':'-1'},{'valid_until':'2026-11-30'}):
            data=dict(valid_from='2026-12-01',valid_until='2026-12-31',days='45')
            data.update(changes)
            with self.assertRaises(ValueError):
                save_agreement(self.db,1,1,data)
        self.assertEqual(list_agreements(self.db,1,1),[])
    def test_persists_after_restart_and_migration_replay(self):
        with self.db:
            record=self.save(discount_percent='100')
        self.db.close()
        initialize(self.path)
        self.db=connect(self.path)
        self.assertEqual(list_agreements(self.db,1,1),[record])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM audit WHERE action='payer_agreement_create'").fetchone()[0],1)

from concurrent.futures import ThreadPoolExecutor
import os
import threading
from unittest.mock import patch
from server import make_server
from test_app import Client

class AgreementHTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'http.sqlite'
        with patch.dict(os.environ,{'NAGORA_DEMO_ONLY':'0','NAGORA_ORIGIN':'','RENDER':'false','RENDER_EXTERNAL_URL':''}):
            self.server=make_server(self.path,port=0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.client=Client(self.server)
        self.other=Client(self.server)
        for i,client in enumerate((self.client,self.other)):
            client.call('/api/register',dict(email=f'ficticia{i}@example.test',password='prueba segura 123',name='Usuario ficticio'))
            client.call('/api/payers',dict(kind='Prepaga',name='Pagador ficticio',days='25'))
        self.payer=self.client.call('/api/state')['payers'][0]['id']
        self.other_payer=self.other.call('/api/state')['payers'][0]['id']
        self.route=f'/api/payers/{self.payer}/agreements'
        self.payload=dict(valid_from='2026-12-01',valid_until='2026-12-31',days='35',discount_percent='2,25',discount_fixed='12,34')
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()
    def test_http_create_edit_and_ledger(self):
        day=today().isoformat()
        self.client.call('/api/movements',dict(kind='income',source='Prepaga',payer=self.payer,concept='Prestación ficticia',amount='100,01',day=day))
        initial=self.client.call('/api/state')
        result=self.client.call(self.route,self.payload)
        state=self.client.call('/api/state')
        a=state['payers'][0]['agreements'][0]
        self.assertEqual((a['discount_basis_points'],a['discount_fixed_cents'],a['days']),(225,1234,35))
        self.assertEqual((state['records'],state['totals']),(initial['records'],initial['totals']))
        self.client.call(self.route+'/'+str(result['id'])+'/edit',{**self.payload,'days':'40'})
        state=self.client.call('/api/state')
        self.assertEqual(state['payers'][0]['agreements'][0]['days'],40)
        self.assertEqual((state['records'],state['totals']),(initial['records'],initial['totals']))
    def test_http_idempotent_parallel_and_collision(self):
        data={**self.payload,'key':'same-key'}
        def write(_):
            c=Client(self.server);c.cookie=self.client.cookie
            return c.call(self.route,data)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(write,range(4)))
        self.assertTrue(all(result==results[0] for result in results))
        self.assertEqual(len(self.client.call('/api/state')['payers'][0]['agreements']),1)
        self.client.call(self.route,{**data,'days':'60'},409)
        self.client.call('/api/profile',dict(key='same-key',name='No debe guardar'),409)
        self.client.call(self.route,{**self.payload,'key':'other-key'},400)
    def test_http_account_csrf_and_validation(self):
        result=self.client.call(self.route,self.payload)
        self.other.call(self.route,self.payload,404)
        self.other.call(f'/api/payers/{self.other_payer}/agreements/{result["id"]}/edit',self.payload,404)
        self.assertEqual(self.other.call('/api/state')['payers'][0]['agreements'],[])
        Client(self.server).call(self.route,self.payload,401)
        self.client.call(self.route,self.payload,403,origin='https://example.test')
        self.client.call('/api/payers',dict(kind='Prepaga',name='Sin plazo'),400)
