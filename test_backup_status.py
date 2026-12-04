"""Operational probe regressions on disposable SQLite copies only."""
from contextlib import closing
import time
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from backup import copy_database
from backup_status import check_backup
from backup_worker import INTERVAL, run_once
from domain import initialize


class BackupStatusTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root/'synthetic.sqlite'
        self.dest = self.root/'external-simulation'
        initialize(self.source)
        self.now = int(time.time())

    def test_absent_and_recent_then_stale(self):
        self.assertEqual(check_backup(self.dest, now=self.now), ('unavailable',None))
        self.dest.mkdir()
        self.assertEqual(check_backup(self.dest, now=self.now), ('missing',None))
        copy = run_once(self.source,self.dest,now=self.now)
        self.assertEqual(check_backup(self.dest, now=self.now+300), ('healthy',300))
        self.assertEqual(check_backup(self.dest, now=self.now+INTERVAL), ('healthy',INTERVAL))
        self.assertEqual(check_backup(self.dest, now=self.now+INTERVAL+1), ('stale',INTERVAL+1))
        self.assertEqual(check_backup(self.dest, now=self.now-1), ('clock_error',None))
        self.assertTrue(copy.is_file())
        self.assertEqual([p for p in self.dest.iterdir() if '.partial' in p.name], [])

    def test_publish_only_after_integrity_verified_and_failed_publish_no_rotation(self):
        self.dest.mkdir()
        def copy_and_observe(source, staging):
            self.assertEqual(check_backup(self.dest, now=self.now), ('missing',None))
            self.assertTrue(staging.name.endswith('.partial'))
            result=copy_database(source,staging)
            self.assertEqual(check_backup(self.dest, now=self.now), ('missing',None))
            return result
        with patch('backup_worker.copy_database',side_effect=copy_and_observe):
            first=run_once(self.source,self.dest,now=self.now)
        self.assertEqual(check_backup(self.dest, now=self.now), ('healthy',0))
        with patch('backup_worker.os.link',side_effect=OSError('synthetic failure')):
            with self.assertRaises(OSError):
                run_once(self.source,self.dest,now=self.now+1)
        self.assertEqual([p.name for p in self.dest.iterdir()], [first.name])
        self.assertEqual(check_backup(self.dest, now=self.now+1), ('healthy',1))

    def test_corruption_newest_does_not_fall_back_to_older_copy(self):
        good = run_once(self.source,self.dest,now=self.now)
        bad = run_once(self.source,self.dest,now=self.now+10)
        bad.write_bytes(b'not a sqlite database')
        self.assertEqual(check_backup(self.dest,now=self.now+15)[0],'corrupt')
        self.assertTrue(good.is_file())

    def test_wrong_schema_or_foreign_key_violations_are_not_healthy(self):
        bad=run_once(self.source,self.dest,now=self.now)
        with closing(sqlite3.connect(bad)) as db, db:
            db.execute("INSERT INTO session VALUES('synthetic',987654,1)")
        self.assertEqual(check_backup(self.dest,now=self.now+1),('invalid_relations',1))
        bad.unlink()
        blank = self.root/'blank.sqlite'
        with closing(sqlite3.connect(blank)) as db, db:
            db.execute('CREATE TABLE wrong (id INTEGER)')
        run_once(blank,self.dest,now=self.now+2)
        self.assertEqual(check_backup(self.dest,now=self.now+3),('invalid_schema',1))

    def test_cli_only_emits_sanitized_status_and_nonzero_on_missing(self):
        self.dest.mkdir()
        script=Path(__file__).with_name('backup_status.py')
        missing=subprocess.run([sys.executable,str(script),str(self.dest)],capture_output=True,text=True)
        self.assertEqual(missing.returncode,1)
        self.assertEqual(missing.stdout.strip(),'backup_status missing')
        recent=run_once(self.source,self.dest)
        before=recent.read_bytes()
        healthy=subprocess.run([sys.executable,str(script),str(self.dest)],capture_output=True,text=True)
        self.assertEqual(healthy.returncode,0)
        self.assertRegex(healthy.stdout.strip(),r'^backup_status healthy age_seconds=\d+$')
        self.assertNotIn(str(self.dest),healthy.stdout+healthy.stderr)
        self.assertEqual(recent.read_bytes(),before)


if __name__ == '__main__':
    unittest.main()
