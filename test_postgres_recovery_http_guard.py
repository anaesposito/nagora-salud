"""Defensive guard for explicit simulated PostgreSQL dispatch injection."""
import os
import unittest
from unittest.mock import Mock,patch
from postgres_qa_storage import Storage
from qa.postgres_recovery_http import PostgresRecoveryDispatch
from qa.recovery_dispatch import SyntheticMemoryTransport
from server import make_server


class DispatchGuardTests(unittest.TestCase):
    def setUp(self):
        self.storage=Storage('postgresql://qa:synthetic@127.0.0.1:5432/nagora_qa')
        self.transport=SyntheticMemoryTransport()
        self.keys={'test':b'x'*32}
        self.dispatch=PostgresRecoveryDispatch(self.storage,self.transport,self.keys,'test')

    def test_memory_transport_and_key_are_required(self):
        with self.assertRaises(TypeError):
            PostgresRecoveryDispatch(self.storage,object(),self.keys,'test')
        with self.assertRaises(TypeError):
            PostgresRecoveryDispatch(Mock(),self.transport,self.keys,'test')
        with self.assertRaises(ValueError):
            PostgresRecoveryDispatch(self.storage,self.transport,{},'test')
        with self.assertRaises(ValueError):
            PostgresRecoveryDispatch(self.storage,self.transport,{'test':b'short'},'test')

    def test_public_and_nonexplicit_bindings_reject_before_connect(self):
        for host,env in [('0.0.0.0',{'NAGORA_DEMO_ONLY':'0'}),
                         ('127.0.0.1',{}),
                         ('127.0.0.1',{'NAGORA_DEMO_ONLY':'0','RENDER':'true'}),
                         ('127.0.0.1',{'NAGORA_DEMO_ONLY':'0','NAGORA_ORIGIN':'https://outside.example.test'})]:
            with self.subTest(host=host,env=env),patch.dict(os.environ,env,clear=True):
                with patch.object(self.dispatch,'initialize') as initialize:
                    with self.assertRaises(ValueError):
                        make_server(None,host=host,port=0,qa_storage=self.storage,qa_recovery_dispatch=self.dispatch)
                    initialize.assert_not_called()

    def test_reject_sqlite_mixed_and_legacy_synchronous_pg(self):
        with patch.dict(os.environ,{'NAGORA_DEMO_ONLY':'0'},clear=True):
            with patch.object(self.dispatch,'initialize') as initialize:
                with self.assertRaises(ValueError):
                    make_server(None,port=0,qa_recovery_dispatch=self.dispatch)
                with self.assertRaises(ValueError):
                    make_server(None,port=0,qa_storage=self.storage,
                                qa_recovery_dispatch=self.dispatch,recovery_transport=self.transport)
                with self.assertRaises(ValueError):
                    make_server(None,port=0,qa_storage=self.storage,recovery_transport=self.transport)
                with self.assertRaises(ValueError):
                    make_server(None,port=0,qa_storage=Mock(),qa_recovery_dispatch=self.dispatch)
                initialize.assert_not_called()

    def test_only_matching_isolated_dispatch_can_be_injected(self):
        with patch.dict(os.environ,{'NAGORA_DEMO_ONLY':'0'},clear=True):
            with patch.object(self.dispatch,'initialize') as initialize:
                with make_server(None,port=0,qa_storage=self.storage,qa_recovery_dispatch=self.dispatch) as app:
                    self.assertFalse(app.demo_only)
                    self.assertIs(app.recovery_dispatch,self.dispatch)
                    self.assertIsNone(app.recovery_transport)
                    initialize.assert_called_once()
