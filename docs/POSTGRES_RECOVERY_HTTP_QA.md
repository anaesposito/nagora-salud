# #36 — PostgreSQL HTTP queued recovery (synthetic-only)

Extends #77 with #76's queue bridge. A POST to the existing email request
route, after #77 Origin/rate controls, commits one queued metadata row and
returns the same neutral response. No transport is called by the request
handler. The test-only explicit worker tick `PostgresRecoveryDispatch.tick()`
claims a lease and commits before simulated delivery, then acknowledges in
a separate transaction. There is no HTTP worker endpoint or background
service, real provider or production toggle.

The existing PostgreSQL HTTP runner uses this bridge rather than the old
synchronous test transport. A manually injected legacy transport is rejected
for PostgreSQL QA; the existing SQLite synthetic tests retain their prior
path. Only an exact `Storage` instance, identical to that passed to
`make_server`, a memory transport, and a 32-byte injected synthetic key are
accepted; public/no-explicit-QA bind fails before DB access. Delivery only
targets @example.test; other syntactically valid addresses return neutral
without enqueue. The queue schema remains
`nagora_dispatch_qa.qa_recovery_dispatch`, unchanged from #76. The public
#70 schema marker is unchanged. Initial lab creation requires a fresh DB;
reopening checks table/column shape, not a cryptographic schema attestation.

Successful email or offline reset cancels pending dispatch in the same
transaction as password/session revocation, including when the bridge is
disabled. A pending lease may be stale after cancellation but cannot promote
its digest. No network work under the app's write lock. The external worker
must use the same synthetic keyring across restarts; missing/wrong keys
fail closed with bounded attempts, as tested in #76.

The PostgreSQL HTTP runner proves: request neutral with no fake delivery
yet; durable queue through app/service restart; independent writer during
fake delivery; retry and simulated crash after acceptance using same
delivery id/code; wrong-owner/early redemption rejected; successful reset,
one-time consumption, old session revoked, new session preserves finance
totals; and offline reset cancels pending work even while bridge is disabled.
The physical backup/purge test is a separate carril (#79), not changed here.

**Role QA integration:** the fresh schema bootstrap requires a provisioner
role. The #78 separate role test must provision the lab table with that role
before starting the runtime role; grant only schema USAGE and narrowly
scoped DML as necessary (SELECT/INSERT/UPDATE/DELETE) for the synthetic
queue. Do not grant the application CREATE SCHEMA, owner role, global DDL,
or weaken the existing role proof. Re-run #78 on the integrated branch.
The one-role ephemeral CI here does not verify those grants.

Still pending: reviewed production versioned migration and storage,
worker lifecycle/timeout/idempotency, secret management, anti-enumeration
latency and abuse load testing, operational rights/purge, provider/sender
verification and explicit gate #37 approval. No real account/data, external
mail, secrets, production, merge or cost.
