# Last-Write-Wins Conflict Resolution

**Status:** Accepted

## Context

The [M3 versioning ADR](../milestone-3/record-versioning-and-idempotency.md) gives each key a leader-assigned integer version. The [event schema](../milestone-3/replication-event-schema.md) already carries a UTC timestamp and UUID. SQLite rows and internal read/repair responses omit the timestamp. M3 stops replay or fails a quorum read when distinct mutations claim one version. M4 needs a deterministic winner that every replica can reproduce.

## Alternatives Considered

| Ordering | Trade-off |
| --- | --- |
| Physical timestamp first | Simple, but a backward clock adjustment could make a later leader mutation lose to an earlier one. |
| Vector clocks | Identify concurrent writers but still need a resolution rule. Each shard has a single legitimate writer. |
| Leader version, then timestamp and event ID | Preserves the existing per-key order and resolves competing mutations without coordination. One full state wins and the other value is discarded. |

## Decision

For states of the **same key**, choose the maximum tuple **(integer version, leader UTC instant, canonical event UUID)** in that order. Compare normalized instants chronologically, and UUIDs in canonical lexical order. Both CREATE and DELETE use the tuple. Unknown state ranks below any mutation. A later-arriving older PUT cannot revive a newer tombstone. Recreation still receives a higher version.

Use one comparison rule for SQLite log application, quorum selection, stale-follower detection and atomic follower repair. Preserve the winner's original timestamp and identity through retries, reads and repairs. An identical mutation is a duplicate. If compared representations reuse one identity with conflicting immutable fields or content, report an integrity error. A valid losing log entry advances its checkpoint, an invalid entry cannot advance it, and direct repair never moves it.

This decision revises the equal-version rules in [M3 versioning](../milestone-3/record-versioning-and-idempotency.md) and [read repair](../milestone-3/read-repair-strategy.md), and gives the existing event timestamp an ordering role. Keep the M3 single writer, permanent tombstones, write acknowledgements and quorum settings. Exercise the conflict path with controlled inputs in both arrival orders. The public create-only API does not require a second writer or an overwrite operation.

## Consequences

Each Academy session starts with a fresh M4 deployment. New SQLite records and tombstones store the original event timestamp from the first mutation. Within that deployment, a replica restart preserves its durable state and resumes replay at its saved Kafka checkpoint. Detection of identity corruption applies to states available for comparison and requires no permanent registry of historical event IDs.
