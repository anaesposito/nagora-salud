# PostgreSQL HTTP parity — isolated QA
This experiment does not change app startup, SQLite, deployment or provider.
The test injects a disposable loopback PostgreSQL connection into the existing
HTTP handler. The adapter is deliberately not a general SQL translator.
It handles the current static SQL parameter syntax, identity inserts, recovery
upsert, exact bigint aggregates, rows and transaction boundaries. The advisory
transaction lock serializes all writer transactions, like SQLite BEGIN IMMEDIATE;
this is a conservative single-writer parity strategy, not a production scaling
design. Read-only contact transactions use repeatable read. Integrity errors
are mapped to fixed existing application messages without raw database details.
The hard-coded only-local DSN and fresh database check are QA constraints,
not a security boundary for deploying arbitrary connections or forwarded ports.
No data migration or RLS is claimed; the schema and application scope queries
need tests against independent tenants. A fresh isolated GitHub runner uses
synthetic credentials and an ephemeral Postgres service. No provider signup.
