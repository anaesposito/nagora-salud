"""Local tests of the generated synthetic source and parity oracle."""
import copy
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from domain import initialize,connect
from experiments.postgres_parity.verify import (
    TABLES,fixture,source_tables,source_fks,import_sql,assert_same,BALANCES_SQL,IDENTITIES
)


class PostgresParityFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'fixture.sqlite'
        initialize(self.path)
        self.db=connect(self.path)
        fixture(self.db)
        self.columns,self.rows=source_tables(self.db)
    def tearDown(self):
        self.db.close();self.tmp.cleanup()
    def test_all_tables_and_source_fk_inventory(self):
        self.assertEqual(set(self.rows),set(TABLES))
        self.assertEqual(len(TABLES),20)
        self.assertEqual(len(source_fks(self.db)),25)
        self.assertIn(('payment_revision','settlement',('owner','movement','payment'),('owner','movement','id')),
                      source_fks(self.db))
        self.assertTrue(all(rows for rows in self.rows.values()))
        self.assertTrue(all(row['demo']==1 for row in self.rows['account']))
    def test_financial_history_and_exact_limit(self):
        self.assertEqual(max(r['amount'] for r in self.rows['movement']),9999999999999)
        self.assertEqual([r['amount'] for r in self.rows['payment_revision']],[102,None])
        self.assertEqual([r['received'] for r in self.rows['liquidation_revision']],[21002,21003])
        balances=[dict(r) for r in self.db.execute(BALANCES_SQL)]
        self.assertEqual(balances,[{'owner':1,'id':1,'balance':9999999999897,'cash':102},
            {'owner':1,'id':2,'balance':499,'cash':8002},{'owner':1,'id':3,'balance':7001,'cash':13001},
            {'owner':1,'id':4,'balance':0,'cash':999},{'owner':2,'id':5,'balance':10001,'cash':0}])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM effective_settlement').fetchone()[0],6)
    def test_oracle_detects_cent_loss_type_change_owner_swap_missing_history(self):
        expected=self.rows['movement']
        for key,value in (('amount',expected[0]['amount']-1),('amount',float(expected[0]['amount'])),('owner',2)):
            altered=copy.deepcopy(expected);altered[0][key]=value
            with self.assertRaises(AssertionError):
                assert_same('movement',expected,altered)
        with self.assertRaises(AssertionError):
            assert_same('payment_revision',self.rows['payment_revision'],self.rows['payment_revision'][:-1])
        assert_same('movement',expected,list(reversed(expected)))
    def test_export_escapes_and_uses_transaction_and_sequences(self):
        sql=import_sql(self.columns,self.rows,sorted(IDENTITIES))
        self.assertTrue(sql.startswith('BEGIN;'))
        self.assertTrue(sql.endswith('COMMIT;'))
        self.assertIn("O''Connor",sql)
        self.assertIn('9999999999999',sql)
        self.assertIn('NULL',sql)
        self.assertEqual(sql.count('SELECT setval(pg_get_serial_sequence('),9)
        self.assertNotIn('DELETE FROM',sql)
        self.assertNotIn('TRUNCATE',sql)
