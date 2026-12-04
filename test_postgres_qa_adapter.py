import unittest
from decimal import Decimal
from postgres_qa_adapter import translate,Row,connect_disposable,Connection
from unittest.mock import Mock

class AdapterTests(unittest.TestCase):
    def test_dialect(self):
        self.assertEqual(translate('BEGIN IMMEDIATE'),('BEGIN',True,False))
        self.assertEqual(translate('BEGIN'),('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY',False,False))
        self.assertEqual(translate('SELECT * FROM movement WHERE owner=?'),('SELECT * FROM movement WHERE owner=%s',False,False))
        self.assertEqual(translate('INSERT INTO movement(owner,amount) VALUES(?,?)'),('INSERT INTO movement(owner,amount) VALUES(%s,%s) RETURNING id',False,True))
        self.assertIn('ON CONFLICT(owner)',translate('INSERT OR REPLACE INTO recovery(owner,digest,expires) VALUES(?,?,?)')[0])
        self.assertIn('payer IS NOT DISTINCT FROM CAST(%s AS BIGINT)',translate('SELECT id FROM movement WHERE payer IS ? AND (%s = 1 OR ? IS NULL)')[0])
        self.assertIn('CAST(%s AS TEXT) IS NULL',translate('SELECT id FROM movement WHERE payer IS ? AND ? IS NULL')[0])
        with self.assertRaises(ValueError): translate('INSERT OR IGNORE INTO request VALUES(?,?)')
    def test_exact_row(self):
        row=Row(('id','cash'),(42,Decimal('9999999999999')))
        self.assertEqual(tuple(row),(42,9999999999999))
        self.assertEqual(dict(row),{'id':42,'cash':9999999999999})
        self.assertIs(type(row['cash']),int)
        with self.assertRaises(ValueError): Row(('cash',),(Decimal('0.01'),))
    def test_reject_provider(self):
        for dsn in ('postgresql://user:pw@example.test/nagora_qa','postgresql://127.0.0.1/prod','postgresql://127.0.0.1/nagora_qa?host=example.test'):
            with self.assertRaises(ValueError): connect_disposable(dsn)
    def test_write_lock_and_rollback(self):
        raw=Mock(); cursor=Mock(); cursor.description=None; cursor.rowcount=-1
        raw.execute.return_value=cursor
        raw.info.transaction_status=2
        with self.assertRaises(RuntimeError):
            with Connection(raw,RuntimeError) as db:
                db.execute('BEGIN IMMEDIATE')
                self.assertTrue(db.in_transaction)
                raise RuntimeError('synthetic')
        self.assertEqual(raw.execute.call_args_list[0].args[0],'BEGIN')
        self.assertIn('pg_advisory_xact_lock',raw.execute.call_args_list[1].args[0])
        self.assertEqual(raw.execute.call_args_list[-1].args[0],'ROLLBACK')
