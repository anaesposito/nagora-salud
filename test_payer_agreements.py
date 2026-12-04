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
