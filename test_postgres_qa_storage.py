import os
import unittest
from unittest.mock import Mock,patch
from server import make_server

class StorageGuardTests(unittest.TestCase):
    def test_blocks_before_database_connection(self):
        for host,env in [('0.0.0.0',{'NAGORA_DEMO_ONLY':'0'}),
                         ('127.0.0.1',{}),
                         ('127.0.0.1',{'NAGORA_DEMO_ONLY':'0','RENDER':'true'}),
                         ('127.0.0.1',{'NAGORA_DEMO_ONLY':'0','NAGORA_ORIGIN':'https://example.test'})]:
            with self.subTest(host=host,env=env),patch.dict(os.environ,env,clear=True):
                storage=Mock()
                with self.assertRaises(ValueError):
                    make_server(None,host=host,port=0,qa_storage=storage)
                storage.initialize.assert_not_called()
    def test_opt_in_loopback(self):
        with patch.dict(os.environ,{'NAGORA_DEMO_ONLY':'0'},clear=True):
            storage=Mock()
            with make_server(None,port=0,qa_storage=storage) as app:
                self.assertFalse(app.demo_only)
                self.assertEqual(app.connection_factory,storage.connect)
                storage.initialize.assert_called_once_with()
