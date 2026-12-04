"""Actual Gunicorn HTTP parity against the existing demo transport."""
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from domain import today
from server import make_server


def call(port, path, data=None, cookie='', expected=200, **extra):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        headers = {'Cookie':cookie, **extra}
        if data is not None:
            headers.setdefault('Origin',f'http://127.0.0.1:{port}')
            headers.setdefault('Content-Type','application/json')
            data = json.dumps({'key':str(uuid4()), **data})
        c.request('GET' if data is None else 'POST',path,data,headers)
        r = c.getresponse()
        raw = r.read()
        if r.status != expected:
            raise AssertionError((path,r.status,raw[:200]))
        assert r.getheader('Cache-Control')=='no-store'
        assert r.getheader('X-Content-Type-Options')=='nosniff'
        assert "frame-ancestors 'none'" in r.getheader('Content-Security-Policy')
        result = json.loads(raw) if 'application/json' in r.getheader('Content-Type') else raw
        return result, r.getheader('Set-Cookie')
    finally:
        c.close()


def scenario(port):
    config,_ = call(port,'/api/config')
    assert config == {'demoOnly':True,'emailRecovery':False}
    call(port,'/api/register',{},expected=404)
    call(port,'/api/login',{},expected=404)
    call(port,'/api/recovery/email/request',{},expected=404)
    call(port,'/api/state',expected=401)
    call(port,'/api/demo',{},expected=403,Origin='https://wrong.example.test')
    index,_ = call(port,'/')
    assert b'Nagora Salud' in index
    _, cookie = call(port,'/api/demo',{})
    assert 'HttpOnly' in cookie and 'SameSite=Strict' in cookie
    cookie = cookie.split(';')[0]
    before,_ = call(port,'/api/state',cookie=cookie)
    when = today().isoformat()
    data=dict(kind='income',source='Particular',concept='Ingreso ficticio WSGI',amount='11000',day=when)
    call(port,'/api/movements',data,cookie)
    after,_ = call(port,'/api/state',cookie=cookie)
    ident=next(r['id'] for r in after['records'] if r['concept']==data['concept'])
    call(port,f'/api/movements/{ident}/settle',dict(amount='2500',day=when,reason='Pago'),cookie)
    final,_=call(port,'/api/state',cookie=cookie)
    _, other = call(port,'/api/demo',{})
    other_state,_ = call(port,'/api/state',cookie=other.split(';')[0])
    assert not any(r['concept']==data['concept'] for r in other_state['records'])
    call(port,'/api/logout',{},cookie)
    call(port,'/api/state',cookie=cookie,expected=401)
    delta = {k: final['totals'][k]-before['totals'][k] for k in ('received','pending')}
    assert delta=={'received':250000,'pending':850000},delta
    return delta


@unittest.skipUnless(os.environ.get('NAGORA_WSGI_QA_TEST')=='1','actual Gunicorn dedicated QA')
class GunicornQATests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env=patch.dict(os.environ,{'NAGORA_DEMO_ONLY':'1','RENDER':'false',
            'RENDER_EXTERNAL_URL':'','NAGORA_ORIGIN':'','GUNICORN_CMD_ARGS':''})
        self.env.start()
        self.addCleanup(self.env.stop)

    def baseline(self):
        with make_server(Path(self.temp.name)/'reference.sqlite',port=0) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                return scenario(server.server_port)
            finally:
                server.shutdown()
                thread.join(2)

    def launch(self, pg=None):
        with socket.socket() as s:
            s.bind(('127.0.0.1',0))
            port=s.getsockname()[1]
        argv=[sys.executable,'-m','wsgi_qa','--port',str(port)]
        env=dict(os.environ)
        if pg:
            argv.append('--postgres-qa')
            env['NAGORA_WSGI_QA_PG']=pg
        log=tempfile.TemporaryFile()
        self.addCleanup(log.close)
        process=subprocess.Popen(argv,stdout=log,stderr=log,env=env)
        def stop():
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(12)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        self.addCleanup(stop)
        end=time.monotonic()+15
        while time.monotonic()<end:
            if process.poll() is not None:
                log.seek(0)
                self.fail(log.read().decode(errors='replace')[:2000])
            try:
                call(port,'/api/config')
                return port
            except (OSError,http.client.HTTPException):
                time.sleep(.1)
        self.fail('Gunicorn did not become ready')

    def test_sqlite_http_parity(self):
        expected=self.baseline()
        port=self.launch()
        self.assertEqual(scenario(port),expected)
        # Gunicorn parser must reject ambiguous duplicate Content-Length.
        with socket.create_connection(('127.0.0.1',port),timeout=5) as s:
            s.sendall((f'POST /api/demo HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 2\r\nContent-Length: 3\r\nContent-Type: application/json\r\n\r\n{{}}').encode())
            self.assertIn(b'400',s.recv(4096).split(b'\r\n',1)[0])
        # Ordinary endpoint still healthy after parser rejection.
        call(port,'/api/config')

    def test_postgres_reduced_role_http_parity(self):
        from postgres_role_qa import provision, forbidden
        pg = provision(os.environ['NAGORA_QA_POSTGRES_DSN'])
        forbidden(pg)
        self.assertEqual(scenario(self.launch(pg)),self.baseline())
        forbidden(pg)

    def test_launcher_rejects_real_mode_and_external_db(self):
        for changed in ({'NAGORA_DEMO_ONLY':'0'},{'NAGORA_WSGI_QA_DB':'outside.sqlite'},
                        {'RENDER':'true'},{'GUNICORN_CMD_ARGS':'--bind 0.0.0.0:8123'}):
            result=subprocess.run([sys.executable,'-m','wsgi_qa'],env={**os.environ,**changed},
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=5)
            self.assertNotEqual(result.returncode,0)
