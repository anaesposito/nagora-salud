import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from credential_privacy_qa import minimize_copy
from domain import connect, initialize, save_movement, today


class CredentialPrivacyQA(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.source=self.root/'demo.sqlite'
        self.output=self.root/'sanitized-copy.sqlite'
        initialize(self.source)
        self.now=1000
        with closing(connect(self.source)) as db, db:
            for owner in (1,2,3):
                db.execute('INSERT INTO account(id,email,name,secret,demo) VALUES(?,?,?,?,1)',
                           (owner,f'fixture{owner}@demo.invalid','Persona ficticia',''))
                expires = self.now+owner-2  # 999 expired, 1000 boundary, 1001 active
                digest=hashlib.sha256(f'fake-recovery-{owner}'.encode()).hexdigest()
                db.execute('INSERT INTO session VALUES(?,?,?)',(f'fictitious-session-{owner}',owner,expires))
                db.execute('INSERT INTO recovery(owner,digest,expires) VALUES(?,?,?)',(owner,digest,expires))
                db.execute('INSERT INTO email_recovery(owner,digest,requested,expires) VALUES(?,?,?,?)',
                           (owner,digest,990,expires))
                save_movement(db,owner,dict(kind='income',source='Particular',concept='Prestación ficticia',amount='12,34',day=today().isoformat()))
            db.execute("INSERT INTO auth_attempt VALUES('synthetic-bucket',100,1)")
        self.before=self.read_all(self.source)
        self.raw=self.source.read_bytes()

    def tearDown(self):
        self.tmp.cleanup()

    def read_all(self,path):
        with closing(connect(path)) as db:
            tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            return {t:[tuple(r) for r in db.execute(f'SELECT * FROM "{t}" ORDER BY rowid')] for t in tables}

    def test_exact_expiry_boundary_and_immutable_source_and_ledger(self):
        result=minimize_copy(self.source,self.output,confirm_synthetic=True,now=self.now)
        self.assertEqual(result,{'session':2,'recovery':2,'email_recovery':2})
        self.assertEqual(self.source.read_bytes(),self.raw)
        self.assertEqual(self.read_all(self.source),self.before)
        after=self.read_all(self.output)
        for name,rows in self.before.items():
            if name in result:
                self.assertEqual(after[name], [rows[-1]])
            else:
                self.assertEqual(after[name],rows,name)
        self.assertTrue(self.output.is_file())

    def test_repeat_on_new_copy_is_idempotent(self):
        minimize_copy(self.source,self.output,confirm_synthetic=True,now=self.now)
        second=self.root/'second.sqlite'
        self.assertEqual(minimize_copy(self.output,second,confirm_synthetic=True,now=self.now),
                         {'session':0,'recovery':0,'email_recovery':0})
        self.assertEqual(self.read_all(second),self.read_all(self.output))

    def test_requires_explicit_confirmation_and_new_destination(self):
        with self.assertRaises(ValueError):
            minimize_copy(self.source,self.output,now=self.now)
        self.assertFalse(self.output.exists())
        with self.assertRaises(ValueError):
            minimize_copy(self.source,self.source,confirm_synthetic=True,now=self.now)
        self.output.write_bytes(b'existing unrelated file')
        with self.assertRaises(ValueError):
            minimize_copy(self.source,self.output,confirm_synthetic=True,now=self.now)
        self.assertEqual(self.output.read_bytes(),b'existing unrelated file')
        self.assertEqual(self.source.read_bytes(),self.raw)

    def test_existing_output_sidecars_are_never_used_or_overwritten(self):
        sidecar=Path(str(self.output)+'-wal')
        sidecar.write_bytes(b'unrelated file')
        with self.assertRaises(ValueError):
            minimize_copy(self.source,self.output,confirm_synthetic=True,now=self.now)
        self.assertFalse(self.output.exists())
        self.assertEqual(sidecar.read_bytes(),b'unrelated file')

    def test_any_real_mode_account_rejects_entire_copy(self):
        # Mode test only, all values are synthetic.
        with closing(connect(self.source)) as db, db:
            db.execute("INSERT INTO account(email,name,secret,demo) VALUES('fake@example.test','Fixture','',0)")
        before=self.read_all(self.source)
        with self.assertRaises(ValueError):
            minimize_copy(self.source,self.output,confirm_synthetic=True,now=self.now)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.read_all(self.source),before)

    def test_unknown_or_incomplete_schema_has_no_published_copy(self):
        incomplete=self.root/'incomplete.sqlite'
        with closing(sqlite3.connect(incomplete)) as db,db:
            db.execute('CREATE TABLE account(demo INTEGER)')
        with self.assertRaises(sqlite3.Error):
            minimize_copy(incomplete,self.output,confirm_synthetic=True,now=self.now)
        self.assertFalse(self.output.exists())

    def test_invalid_cutoff_refuses_to_operate(self):
        for value in (True,-1,'1000'):
            with self.assertRaises(ValueError):
                minimize_copy(self.source,self.output,confirm_synthetic=True,now=value)
        self.assertFalse(self.output.exists())
