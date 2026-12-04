"""Explicit local-only Gunicorn configuration, not a deployment config."""
import os

bind = '127.0.0.1:' + os.environ['NAGORA_WSGI_QA_PORT']
workers = 2
worker_class = 'sync'
threads = 1
timeout = 5
graceful_timeout = 5
backlog = 16
limit_request_line = 4094
limit_request_fields = 50
limit_request_field_size = 8190
forwarded_allow_ips = ''
secure_scheme_headers = {}
accesslog = None
errorlog = '-'
umask = 0o077
