# Record Versioning and Idempotency

**Status:** Accepted

## Context

The Coordinator selects the highest valid version returned by a read quorum. Kafka may redeliver an event after a retry or restart, while concurrent client mutations can reach a shard leader together. The system needs a version rule that survives replay and does not confuse Kafka offsets with record versions.

## Alternatives Considered

### Version source

- **Per-key integer counter:** Simple comparison for each record, independent of clocks and Kafka partitions; requires controlled allocation.
- **Per-shard counter:** Orders unrelated records but couples versions to shard placement.
- **Kafka offset:** Gives a log position but ties a record's version to one topic and partition, complicating migration.
- **Timestamp or vector clock:** Adds clock assumptions or multi-writer conflict machinery unnecessary for one leader.

### Duplicate detection

- **Registry of all processed event IDs:** Detects historical repeats but grows continuously.
- **Stored version plus current event ID:** Uses existing record metadata and avoids a separate registry, while requiring an explicit rule for same-version conflicts.

## Decision

Each **(table_name, key)** has a monotonically increasing integer version assigned by its shard leader. The first mutation receives version **1**; each later distinct published mutation increments it by one, including DELETE and recreation after DELETE. Internal retries of the *same* mutation reuse its event ID, version, and payload. Version allocation uses the latest authoritative state after any necessary Kafka reconciliation; a version must not be reused for a different mutation of the same record.

The leader's shard-level write lock, defined in [Log Structure and Ordering Guarantees](log-structure-and-ordering-guarantees.md), prevents concurrent writes from allocating the same version. The leader must resolve uncertain publication and replay outstanding events before assigning another version. Versions of unrelated records are not compared.

Each stored active record or tombstone retains its latest version and event ID. Apply incoming events as follows:

| Incoming event | Action |
| --- | --- |
| Higher version | Apply the full-state mutation |
| Same version, same event ID and same logical content | Ignore as a duplicate |
| Lower version | Ignore as outdated |
| Same version with a different identity or conflicting content | Report an invariant violation and stop normal processing of the affected stream |

A higher version may replace a lower one even if their difference exceeds one, but an unexpected gap during normal sequential replay must be investigated. Offset-based recovery still determines which events need processing. Duplicate and outdated log entries advance the local checkpoint without changing the record; a conflicting same-version entry does not advance it and makes the replica unavailable for normal routing until resolved. There is no permanent registry of every historical event ID.

**Replication event idempotency is separate from client request idempotency.** A new client request after a timeout is evaluated under the API's normal rules and may not be the same logical mutation. Milestone 3 does not add a persistent client Idempotency-Key guarantee or promise exactly-once client execution.

This design uses the single leader as the version authority while keeping versions independent of Kafka offsets and physical clocks.

## Consequences

- Replicas can safely replay duplicates and reject outdated state.
- Conflicting same-version events are surfaced rather than resolved arbitrarily.
- The leader and replica stores must preserve versions and current event IDs across restart and deletion.
- Client retries after an uncertain result may receive a conflict or execute as a new permitted operation; callers cannot infer rollback from a timeout.
- [Permanent tombstones](deletion-and-tombstone-strategy.md) preserve the version sequence after deletion.
