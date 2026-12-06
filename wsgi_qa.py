"""Gunicorn WSGI transport using the existing application handler and routes.

Only launched by the local synthetic QA CLI, which creates a fresh database.
Not a production entrypoint; deliberately no external database or recovery.
"""
import argparse
import io
import logging
import os
import signal
import subprocess
import sys
import tempfile
from contextlib import closing
from email.message import Message
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace

from domain import argentina_timezone, connect, initialize
from server import App

LOG = logging.getLogger('nagora.qa')
ROOT = Path(__file__).resolve().parent


class WSGIRequest(App):
    """Transport primitives only; App owns routing and response policies."""
    def __init__(self, env, state):
        self.server = state
        self.command = env['REQUEST_METHOD']
        self.path = env.get('RAW_URI', '')
        self.client_address = (env['REMOTE_ADDR'], 0)
        self.rfile = env['wsgi.input']
        self.wfile = io.BytesIO()
        self.headers = Message()
        self.response_headers = []
        self.response_status = None
        for key in ('CONTENT_LENGTH', 'CONTENT_TYPE'):
            if env.get(key):
                self.headers[key.replace('_', '-')] = env[key]
        for key, value in env.items():
            if key.startswith('HTTP_'):
                self.headers[key[5:].replace('_', '-')] = value

    def read_body(self, length):
        # Gunicorn sync worker timeout bounds stalled reads; no raw socket in WSGI.
        return self.rfile.read(length)

    def send_response(self, code, message=None):
        self.response_status = f'{code} {HTTPStatus(code).phrase}'

    def send_header(self, keyword, value):
        self.response_headers.append((keyword, value))

    def end_headers(self):
        pass

    def log_error(self, fmt, *args):
        # App passes fixed format and exception class only.
        LOG.warning(fmt, *args)


def _guard():
    if (os.environ.get('NAGORA_WSGI_QA') != '1'
            or os.environ.get('NAGORA_DEMO_ONLY') != '1'
            or os.environ.get('RENDER') == 'true'
            or os.environ.get('RENDER_EXTERNAL_URL')
            or os.environ.get('NAGORA_ORIGIN')
            or os.environ.get('GUNICORN_CMD_ARGS')):
        raise RuntimeError('Explicit synthetic loopback WSGI only')


def create_app():
    _guard()
    port = int(os.environ['NAGORA_WSGI_QA_PORT'])
    if not 1024 <= port <= 65535:
        raise ValueError('Dedicated synthetic port required')
    postgres = os.environ.get('NAGORA_WSGI_QA_PG')
    if postgres:
        if os.getenv('GITHUB_ACTIONS')!='true' or os.getenv('RUNNER_ENVIRONMENT')!='github-hosted':
            raise RuntimeError('PostgreSQL WSGI QA requires a disposable hosted runner')
        from postgres_qa_adapter import connect_disposable
        from postgres_role_qa import ROLE
        path = None
        def factory(_):
            return connect_disposable(postgres)
        with closing(factory(None)) as check:
            if check.raw.execute('SELECT current_user').fetchone()[0]!=ROLE:
                raise RuntimeError('Reduced PostgreSQL role required')
    else:
        path = Path(os.environ['NAGORA_WSGI_QA_DB'])
        if (path.name != 'synthetic.sqlite' or not path.parent.name.startswith('nagora-wsgi-qa-')
                or not path.is_file()):
            raise ValueError('Dedicated synthetic database required')
        factory = connect
    argentina_timezone()
    with closing(factory(path)) as db:
        if db.execute('SELECT COUNT(*) FROM account WHERE demo<>1 OR demo IS NULL').fetchone()[0]:
            raise RuntimeError('Non-demo records prohibited')
    state = SimpleNamespace(database=path, connection_factory=factory,
                            recovery_transport=None, recovery_dispatch=None,
                            qa_recovery_cancel=None, secure=False, demo_only=True,
                            origin=f'http://127.0.0.1:{port}')

    def application(env, start_response):
        req = WSGIRequest(env, state)
        # No forwarded trust; require origin-form request target and exact host.
        if (env.get('REMOTE_ADDR') != '127.0.0.1'
                or env.get('wsgi.url_scheme') != 'http'
                or env.get('HTTP_HOST') != f'127.0.0.1:{port}'
                or not req.path.startswith('/')
                or req.path.startswith('//')
                or any(ord(c)<32 or ord(c)>126 for c in req.path)):
            req.respond(400, {'error':'Solicitud inválida.'})
        elif req.command not in ('GET','POST'):
            req.respond(405, {'error':'Método no permitido.'})
        elif req.headers.get_all('Transfer-Encoding') or env.get('HTTP_TRANSFER_ENCODING'):
            req.respond(400, {'error':'La solicitud tiene un formato o tamaño inválido.'})
        else:
            try:
                req.handle_route(req.command=='POST')
            except ValueError:
                # Invalid request-target parser input: never reflect raw URI.
                req.respond(400, {'error':'Solicitud inválida.'})
        start_response(req.response_status, req.response_headers)
        return [req.wfile.getvalue()]

    return application


def main():
    parser = argparse.ArgumentParser(description='Gunicorn QA con datos ficticios nuevos, solo loopback.')
    parser.add_argument('--port', type=int, default=8123)
    parser.add_argument('--postgres-qa', action='store_true', help='Solo runner hospedado desechable y rol reducido preprovisionado.')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Usá un puerto entre 1024 y 65535.')
    if any(os.getenv(k) for k in ('NAGORA_WSGI_QA_DB','NAGORA_ORIGIN','RENDER_EXTERNAL_URL','GUNICORN_CMD_ARGS')) or os.getenv('RENDER')=='true' or os.getenv('NAGORA_DEMO_ONLY')=='0':
        parser.error('No se admite configuración externa ni modo real.')
    pg = os.getenv('NAGORA_WSGI_QA_PG')
    if bool(pg)!=args.postgres_qa or (pg and (os.getenv('GITHUB_ACTIONS')!='true' or os.getenv('RUNNER_ENVIRONMENT')!='github-hosted')):
        parser.error('PostgreSQL requiere runner desechable y opt-in explícito.')
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix='nagora-wsgi-qa-') as folder:
        database = Path(folder)/'synthetic.sqlite'
        if not pg:
            initialize(database)
        env = dict(os.environ, NAGORA_WSGI_QA='1', NAGORA_DEMO_ONLY='1',
                   NAGORA_WSGI_QA_DB=str(database), NAGORA_WSGI_QA_PORT=str(args.port))
        process = subprocess.Popen([sys.executable, '-m', 'gunicorn', '-c',
                                    str(ROOT/'gunicorn_qa.conf.py'), 'wsgi_qa:create_app()'],
                                   cwd=ROOT, env=env)
        previous = {}
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous[sig] = signal.signal(sig, lambda signum, _: process.send_signal(signum) if process.poll() is None else None)
        try:
            return process.wait()
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == '__main__':
    raise SystemExit(main())
