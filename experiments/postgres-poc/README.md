# PostgreSQL proof of concept (synthetic only) — #14/#40

Base reviewed: integrated QA commit `10b4445705d4e1e9a31707492f23afa460fc11e6`.
This is a separate toy schema, **not a schema migration, application adapter or production candidate**. It cannot touch the existing SQLite data or be started by Nagora's server. No external DB signup or deployment, no credentials from the repository, no data outside a GitHub-hosted disposable runner. Docker containers publish no ports and use `--network none`; a temporary generated initialization password is not logged. The Docker image uses PostgreSQL 16 (`postgres:16-alpine`; actual patch printed in workflow). All named resources are per-run and removed at exit. No backup artifact is uploaded.

## Scope and executable acceptance

The workflow runs `run.sh`, which intentionally refuses non-GitHub-hosted execution. It creates only a synthetic two-tenant model; the SQL demonstrates a subset of contracts in the existing `domain.py` and migrations. It verifies:

- `BIGINT` cents with the app upper bound 9,999,999,999,999; $2.500 paid and $8.500 pending on a synthetic $11.000 movement; $100,01 exact, maximum accepted, overflow bound rejected. This verifies integer arithmetic, not the full projection, expenses, retentions or month logic. The app would still have to reject noninteger/implicitly rounded input before SQL.
- A write transaction takes the movement row lock (`SELECT ... FOR UPDATE`) before checking current paid balance. Two independent concurrent sessions attempting payments over total capacity yield exactly one commit; two equal idempotency keys both complete with one request/settlement/audit. Conflicting payloads and overpayments roll back. Explicit ROLLBACK leaves no request, settlement or audit.
- Composite tenant FKs reject cross-owner links. RLS restricts read/write to transaction-local owner, missing owner denies all, same key allowed per account, and the role cannot modify existing settlement. RLS is additive defense for a trusted application role, not authentication: a role with direct SQL credentials can change the custom owner variable. Future architecture must keep credentials server-side, bind context to authenticated session, use SET LOCAL in every transaction, restrict rights, and independently test pooling/error paths.
- A named data volume is distinct from container writable filesystem: abrupt removal and replacement on the same volume retains all fixture rows and tenant policies. A deterministic row fingerprint and exact assertions match before/after. This does not model physical runner/host loss or a paid/free cloud SLA.
- `pg_dump` custom format and `pg_restore` restore to a fresh PostgreSQL container with a different named volume. The test recreates the global role (not included in database-level dump) and rechecks exact rows, totals, RLS. The local lab elapsed seconds are printed; not RTO or backup retention in hosting. No artifact with database contents leaves the runner.

Reference documentation: [PostgreSQL row locking](https://www.postgresql.org/docs/16/explicit-locking.html), [RLS](https://www.postgresql.org/docs/16/ddl-rowsecurity.html), [numeric types](https://www.postgresql.org/docs/16/datatype-numeric.html), [pg_dump](https://www.postgresql.org/docs/16/app-pgdump.html), [Docker volumes](https://docs.docker.com/engine/storage/volumes/).

## Complexity vs SQLite (not a completed port)

| Concern | Existing SQLite | PostgreSQL implications |
|---|---|---|
| Persistence | file + WAL and protected durable volume | managed/durable PostgreSQL; volume semantics proven only in this lab |
| Concurrency | `BEGIN IMMEDIATE` serializes writes | per-owner/movement row locking, lock ordering for liquidations and revisions, transaction isolation/retry/deadlocks |
| Money | Python integer parser and SQLite constraints | BIGINT per column, exact numeric aggregates, adapt result types and bound JSON/JS safe integers; reject fractional input before SQL |
| SQL/adapter | sqlite3.Row, `?`, `lastrowid`, PRAGMA, SQLite exception strings | DB adapter, parameterized driver placeholders, `RETURNING`, typed date values, SQLSTATE, pool hygiene; port every query and API contract |
| Schema and audit | migrations 001–006 and SQLite triggers/views | equivalent PK/FK/check/partial constraints, immutable audit/revision triggers and effective settlement views; validate data conversion and migrations |
| Authorization | owner-scoped application queries/composite FK | preserve owner scoping and add RLS where justified; verify real auth/pool/recovery paths |
| Backup | SQLite backup API, local rotation/status | `pg_dump`/restore or provider-native backup, roles/config outside database dump, external encryption/rotation/monitor and measured restore |

Remaining: full adapter/schema migrations, exact regression for the integrated app (including recobro, liquidations/clients/payers/CSV/auth), migration and rollback of synthetic fixture data, isolation review, concurrent multi-movement updates, hosting and cloud contract, external encrypted backups, 30-day retention and RPO/RTO on authorized infrastructure. `#37` remains closed to real accounts. No provider is chosen and the PoC must not be merged/deployed as a migration.
