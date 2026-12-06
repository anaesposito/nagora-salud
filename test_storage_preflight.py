import copy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
import io
from storage_preflight import validate,main,CHECKS

TEMPLATE=Path(__file__).resolve().parent/'docs/storage-preflight.pending.json'
TODAY=date(2026,12,4)

class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.pending=json.loads(TEMPLATE.read_text())
        # Hypothetical evidence only; never a claim of actual approval.
        self.complete=copy.deepcopy(self.pending)
        self.complete.update(environment_id='synthetic-environment',evidence_scope='intended_operational_environment',
                             rto_target_seconds=7200,backup_interval_seconds=3600,
                             measured_rpo_seconds=1200,measured_rto_seconds=3000)
        for i,name in enumerate(CHECKS):
            self.complete['checks'][name]={'state':'verified','environment_id':'synthetic-environment',
                'evidence_id':f'fixture-evidence-{i}','observed_on':'2026-12-04','valid_until':'2026-12-31','review_id':f'fixture-review-{i}'}

    def test_pending_is_blocked(self):
        blockers=validate(self.pending,TODAY)
        self.assertIn('rto_target_not_approved',blockers)
        self.assertIn('approved_legal_gate_37_unverified',blockers)
        self.assertIn('persistent_instance_restart_unverified',blockers)

    def test_complete_hypothetical_manifest_for_review(self):
        self.assertEqual(validate(self.complete,TODAY),[])

    def test_missing_evidence_and_other_environment(self):
        for name in CHECKS:
            invalid=copy.deepcopy(self.complete)
            invalid['checks'][name]['environment_id']='other-environment'
            self.assertIn(name+'_unverified',validate(invalid,TODAY))
        self.complete['evidence_scope']='synthetic_runner'
        self.assertIn('intended_environment_evidence_missing',validate(self.complete,TODAY))

    def test_no_invalid_numeric_thresholds(self):
        for field,value,blocker in [
            ('rpo_target_seconds',7200,'rpo_target_mismatch'),('retention_days',31,'retention_target_mismatch'),
            ('backup_interval_seconds',3601,'backup_interval_missing_or_excessive'),
            ('measured_rpo_seconds',3601,'rpo_not_measured_or_exceeded'),
            ('measured_rto_seconds',7201,'rto_not_measured_or_exceeded'),
            ('rto_target_seconds',True,'rto_target_not_approved'),
        ]:
            invalid=copy.deepcopy(self.complete); invalid[field]=value
            self.assertIn(blocker,validate(invalid,TODAY))

    def test_invalid_date_and_evidence_reference(self):
        invalid=copy.deepcopy(self.complete)
        invalid['checks']['persistent_instance_restart']['observed_on']='2026-12-05'
        self.assertIn('persistent_instance_restart_invalid_date',validate(invalid,TODAY))
        invalid['checks']['persistent_instance_restart']['observed_on']='2026-12-01'
        invalid['checks']['persistent_instance_restart']['valid_until']='2026-12-03'
        self.assertIn('persistent_instance_restart_invalid_date',validate(invalid,TODAY))
        invalid['checks']['persistent_instance_restart']['evidence_id']='postgresql://user:secret@host'
        self.assertIn('persistent_instance_restart_unverified',validate(invalid,TODAY))

    def test_cli_duplicate_keys_and_no_sensitive_output(self):
        with tempfile.TemporaryDirectory() as path:
            manifest=Path(path)/'invalid.json'
            manifest.write_text('{"version":1,"version":2,"secret":"not-to-print"}')
            out=io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main([str(manifest)]),1)
            self.assertEqual(out.getvalue(),'storage_preflight blocked invalid_manifest\n')

if __name__=='__main__':
    unittest.main()
