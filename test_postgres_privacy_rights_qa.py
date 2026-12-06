import os
import json
import sqlite3
import unittest

from postgres_privacy_rights_qa import (synthetic_lab,run_proof,_snapshot_tables,REDACTED_NAME)
from contacts import get_contact, search_contacts


@unittest.skipUnless(os.getenv("NAGORA_QA_RIGHTS_TEST")=="1", "dedicated PostgreSQL rights QA only")
class PrivacyRightsQATests(unittest.TestCase):
    def setUp(self):
        self.ctx=synthetic_lab()
        self.lab=self.ctx.__enter__()
        self.before=_snapshot_tables(self.lab.db)
        self.raw=self.lab.source.logical_bytes()
    def tearDown(self):
        self.ctx.__exit__(None,None,None)
    def approved(self,operation):
        ident=self.lab.request(1,1,operation)
        self.lab.approve(ident,1,simulation_identity_verified=True)
        return ident
    def untouched(self,except_tables=()):
        after=_snapshot_tables(self.lab.db)
        for table,rows in self.before.items():
            if table not in except_tables:
                self.assertEqual(after[table],rows,table)
        self.assertEqual(self.lab.source.logical_bytes(),self.raw)
        # PostgreSQL FK checks occur at commit.
    def test_explicit_request_and_owner_authorization(self):
        with self.assertRaises(LookupError):
            self.lab.request(1,2,'access')
        with self.assertRaises(ValueError):
            self.lab.request(True,1,'access')
        ident=self.lab.request(1,1,'access')
        with self.assertRaises(PermissionError):
            self.lab.execute(ident,1)
        with self.assertRaises(PermissionError):
            self.lab.approve(ident,1,simulation_identity_verified=1)
        with self.assertRaises(LookupError):
            self.lab.approve(ident,2,simulation_identity_verified=True)
        self.lab.approve(ident,1,simulation_identity_verified=True)
        with self.assertRaises(LookupError):
            self.lab.execute(ident,2)
        self.lab.execute(ident,1)
        with self.assertRaises(PermissionError):
            self.lab.execute(ident,1)
        self.assertEqual([r['status'] for r in self.lab.journal],['pending','approved','completed'])
        self.untouched()
    def test_access_only_linked_records_and_minimal_fields(self):
        result=self.lab.execute(self.approved('access'),1)
        self.assertEqual(set(result),{'contact','movements','pending'})
        self.assertEqual(result['contact'],dict(id=1,name='Ficha ficticia Alfa',contact='alfa@example.test',archived=0))
        self.assertEqual(len(result['movements']),1)
        record=result['movements'][0]
        self.assertEqual((record['id'],record['cash'],record['balance']),(1,2499,7502))
        self.assertEqual(record['payment_history'],[
            dict(payment=1,amount=2500,day='2020-01-15',version=0),
            dict(payment=1,amount=2499,day='2020-01-15',version=1)])
        self.assertEqual(result['pending'],dict(particular=7502,financiador=0,otro=0))
        serialized=json.dumps(result)
        for value in ('Beta','secret','concept','note','payer','owner2','Ingreso ficticio no vinculado'):
            self.assertNotIn(value,serialized)
        self.untouched()
    def test_rectification_exact_existing_fields_and_atomic_retry(self):
        ident=self.approved('rectify')
        for invalid in ({'name':'Nueva','contact':None,'diagnosis':'prohibido'},
                        {'name':None,'contact':'   '},{'name':'Nueva'},
                        {'name':REDACTED_NAME,'contact':None}):
            with self.assertRaises(ValueError):
                self.lab.execute(ident,1,replacement=invalid)
            self.untouched()
        self.assertEqual(self.lab.execute(ident,1,replacement={'name':'Corregida Ñ','contact':None}),{'rectified':True})
        self.assertEqual(get_contact(self.lab.db,1,1),dict(id=1,name='Corregida Ñ',contact=None,archived=0))
        self.assertEqual(get_contact(self.lab.db,2,2)['name'],'Ficha ficticia Beta')
        self.untouched(('administrative_contact',))
    def test_redaction_copy_preserves_links_and_all_other_tables(self):
        ident=self.approved('redact')
        result=self.lab.execute(ident,1)
        self.assertEqual(result,dict(direct_identifiers_redacted=True,residual_text_fields=0,
            linked_identifier_retained=True,anonymization_certified=False))
        self.assertEqual(get_contact(self.lab.db,1,1),dict(id=1,name=REDACTED_NAME,contact=None,archived=1))
        self.assertEqual(search_contacts(self.lab.db,1),[])
        self.assertEqual(get_contact(self.lab.db,2,2)['contact'],'beta@example.test')
        self.assertEqual(self.lab.journal[-1]['status'],'review_required')
        self.untouched(('administrative_contact',))
        with self.assertRaises(PermissionError):
            self.lab.execute(ident,1)
        with self.assertRaises(ValueError):
            self.lab.execute(self.approved('rectify'),1,replacement={'name':'No restaurar','contact':None})
        self.untouched(('administrative_contact',))
    def test_residual_free_text_flag_never_claims_anonymization(self):
        with synthetic_lab(residual=True) as lab:
            before=_snapshot_tables(lab.db); raw=lab.source.logical_bytes()
            ident=lab.request(1,1,'redact'); lab.approve(ident,1,simulation_identity_verified=True)
            result=lab.execute(ident,1)
            self.assertEqual(result['residual_text_fields'],2)
            self.assertFalse(result['anonymization_certified'])
            self.assertEqual(lab.journal[-1]['status'],'review_required')
            after=_snapshot_tables(lab.db)
            self.assertEqual({t:r for t,r in before.items() if t!='administrative_contact'},
                             {t:r for t,r in after.items() if t!='administrative_contact'})
            self.assertEqual(lab.source.logical_bytes(),raw)
            self.assertNotIn('alfa@example.test',json.dumps(result))
    def test_copy_schema_rejects_cross_owner_link_and_source_is_read_only(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with self.lab.db:
                self.lab.db.execute('BEGIN IMMEDIATE')
                self.lab.db.execute('UPDATE administrative_contact_movement SET contact_id=? WHERE owner=? AND movement_id=?',(2,1,1))
        self.assertEqual(self.lab.source.db.raw.execute('SHOW default_transaction_read_only').fetchone()[0],'on')
        self.untouched()
    def test_journal_contains_only_ids_state_and_operation(self):
        ident=self.approved('rectify')
        self.lab.execute(ident,1,replacement={'name':'Dato de prueba cambiado','contact':'test@example.test'})
        for event in self.lab.journal:
            self.assertEqual(set(event),{'id','owner','contact_id','operation','status'})
        joined=json.dumps(self.lab.journal)
        for forbidden in ('alfa@example.test','test@example.test','Dato de prueba cambiado','Ficha ficticia Alfa'):
            self.assertNotIn(forbidden,joined)
        external=self.lab.journal
        external[0]['status']='tampered'
        self.assertEqual(self.lab.journal[0]['status'],'pending')
    def test_real_mode_guard_fails_closed_even_with_fictional_values(self):
        ident=self.approved('redact')
        with self.lab.db:
            self.lab.db.execute("BEGIN IMMEDIATE")
            self.lab.db.execute("INSERT INTO account(email,name,secret,demo) VALUES('mode@example.test','Fixture','',0)")
        with self.assertRaises(PermissionError):
            self.lab.execute(ident,1)
        self.assertEqual(get_contact(self.lab.db,1,1)['contact'],'alfa@example.test')
    def test_proof_has_no_external_input_and_only_aggregate_output(self):
        with self.assertRaises(TypeError):
            synthetic_lab(source='arbitrary.sqlite')
        result=run_proof()
        self.assertEqual(result['requests'],3)
        self.assertTrue(result['all_non_contact_tables_identical'])
        self.assertTrue(result['source_unchanged'])
        self.assertFalse(result['anonymization_certified'])
        self.assertNotIn('@',json.dumps(result))
