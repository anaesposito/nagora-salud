# HTTP resource boundary — isolated QA

The existing standard-library ThreadingHTTPServer starts a thread for each
accepted connection; the existing POST body timeout starts only after parsing
the request line and headers. This proof uses no additional dependency and
does not change server.py, the regular launcher, or application routes.

Explicit NAGORA_QA_HTTP_BOUNDARY=1 and loopback non-TLS are required; deployment
markers and duplicate installations are rejected. install_boundary must be
called before serving. It limits active worker slots, declines excess sockets
before parsing and applies an absolute header deadline (including slow-drip
bytes), not merely inactivity; expiration does not dispatch a route. Existing
body restrictions and demo-only gate remain. This is not a production server:
overload closes sockets instead of returning HTTP 503, active workers are daemon
threads, disconnects may produce existing application error logs and slow body
drips, CPU time and graceful shutdown require separate production controls.

Production still requires authorized ingress/TLS and trusted forwarding policy,
absolute body/request deadlines, capacity sizing and load/shutdown tests,
sanitized errors/logs, health/observability and secure durable storage.
No production binding, traffic, deployment or provider exercised.

Run python -m unittest -v test_http_boundary_qa on a local synthetic fixture.
