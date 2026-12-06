# PostgreSQL backup/restore QA only

This branch tests the full schema, not production. It runs only on GitHub-hosted
ephemeral containers named from the run ID and attempt, no network or exposed
ports. There are three separate containers: source, independent verification,
and recovery. Archive files remain on the runner, not Actions artifacts.

The module checks the 20 business tables plus the exact QA schema marker (v1 and SHA256 of the expected migration SQL), effective settlement view, constraint and
trigger state, rejects unknown markers before publication, restores the custom archive independently, and compares canonical
per-table contents. The source is quiescent in this synthetic exercise; before/
after comparisons reject changes. A production implementation should use the same
exported snapshot for dump and verification manifest. It publishes a private
archive atomically only after verification, with SHA-256 in its filename for
accidental-corruption detection (not protection against an attacker with write
access). Status reports healthy, missing, stale, clock error or invalid without
data or secrets. Restore only creates a new database, fails on an existing target,
revokes session and both recovery mechanisms, and checks remaining contents.

This is not a backup service: no scheduling, encrypted remote storage, retention
or deletion policy execution, key management, tamper-proof audit, alert delivery,
RPO/RTO claim, production role provisioning, or production migration. Backups
contain synthetic credential records only; real backups would need explicit
authorization, encryption and access separation. Freshness status is a local
QA signal, not an operational alert. A designated operator must verify the
provider's point-in-time recovery, storage/retention policy, notification route,
regular restoration and downtime targets before release. #37 remains closed.


## Optional synthetic dispatch queue

The archive verifier accepts the exact #76 test queue in public or the isolated
`nagora_dispatch_qa` namespace (never both); it checks the known columns,
includes all queue rows in pre-publication verification, then atomically deletes
the queue together with session and both recovery records in the offline
restoration. It does not alter live records. The isolated runner proves rollback
when the queue delete fails, and verifies both pending and leased jobs are absent
from a successful restore, so they cannot become eligible for resend. No worker
or external transport runs during backup or restore. A production recovery
procedure must likewise keep workers and consumers offline until sanitization
passes and separately authorize reopening.
