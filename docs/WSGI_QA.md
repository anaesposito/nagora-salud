# Runnable WSGI synthetic QA

Gunicorn 27.0.1 (MIT, https://pypi.org/project/gunicorn/27.0.1/)
is an optional pinned QA dependency, not added to the existing deployment.

Install in an isolated Python environment, then launch:
```sh
python -m pip install -r requirements.txt -r requirements-wsgi-qa.txt
python -m wsgi_qa --port 8123
```
Open http://127.0.0.1:8123. A fresh temporary SQLite file is created internally;
it is removed when the launcher exits. The existing route, response policies,
transaction and domain methods are reused by both transports. Only the body
read primitive differs (raw socket vs WSGI input).
The application permanently fixes demoOnly=true and emailRecovery=false,
rejects production markers, unknown origin/host/forwarded scheme and
external DB paths; the localhost cookie is not Secure because QA is HTTP.

Gunicorn uses 2 synchronous workers, bounded backlog, request line/header
sizes and 5-second worker timeout. No access log with URLs. The absolute
deadline behavior of Gunicorn's process timeout is not a substitute for
ingress-level request/body limits, TLS, safe error logs or graceful capacity
testing. These are not production settings. Do not bind publicly.

Dedicated GitHub-hosted disposable PostgreSQL 16 QA additionally provisions
the existing reduced role, starts Gunicorn with that role and a precreated
schema, checks the same HTTP financial case, role restrictions and account
isolation; this option is not a general PostgreSQL launch or public
deployment path.

CI: test_wsgi_qa checks a real Gunicorn subprocess against the existing
ThreadingHTTPServer demo, including origin/gates, cookies/security headers,
record movement, partial receipt, exact ledger deltas, second-account
isolation and logout. The ordinary launcher and deployment configuration
are untouched. No real email, dataset, exposure, or gate #37 approval.
