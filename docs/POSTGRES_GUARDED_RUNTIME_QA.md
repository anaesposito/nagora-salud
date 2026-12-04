# PostgreSQL guarded runtime QA
No production storage selection is exposed. Normal server.py still uses SQLite.
A separate QA launcher uses an explicit Storage instance and only permits
127.0.0.1, explicit NAGORA_DEMO_ONLY=0, no Render/external origin and no TLS.
Do not expose QA through a tunnel or proxy. A loopback-only DSN for the
discardable database nagora_qa is required; never supply real data or credentials.
The initializer opens a PostgreSQL transaction, locks initialization, rejects
unknown nonempty databases, creates schema 001 and a version/hash marker
atomically, and validates marker and table names on restart. This is initial
schema version tracking, not a generic upgrade engine or schema attestation.
The existing API receives the connection factory; rate limit transactions and
financial writes retain the same conservative advisory lock from #67.
The full legacy unit suite remains SQLite; the separate remote PostgreSQL
contract test exercises application HTTP routes and restart, not the full suite.
No provider, production security configuration, scaling, real data or deployment.
