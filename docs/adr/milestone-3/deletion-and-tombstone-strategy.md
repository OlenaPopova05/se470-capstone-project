# Deletion and Tombstone Strategy

**Status:** Accepted

## Context

Followers can lag behind a DELETE. If deletion removes all version metadata, a quorum read or later replay could mistake an older surviving value for the newest state. Deletion must preserve enough information to prevent this data resurrection and to continue version numbering when a record is recreated.

## Alternatives Considered

- **Physical removal:** Reclaims space but loses the deletion version and makes stale values hard to identify.
- **Temporary versioned tombstone:** Preserves ordering for a time, but a replica absent longer than the retention period can still resurrect a value.
- **Permanent versioned tombstone:** Keeps the latest deletion version without coordinating cleanup, at the cost of persistent metadata.
- **Coordinated garbage collection:** Could reclaim space safely after proving no old value can return, but requires replica progress tracking and more recovery logic.

## Decision

Use **permanent versioned tombstones**. DELETE receives the next per-key version and is published as a normal JSON DELETE event before the leader applies it locally, following the accepted Kafka-first write order. Applying it replaces the active value with a deletion marker and retains the record identity, version, and event ID. Local storage distinguishes deleted from active state with an **is_deleted** flag.

| Mutation | Value | Version | is_deleted |
| --- | --- | ---: | --- |
| CREATE | 100 | 1 | false |
| Later PUT | 200 | 2 | false |
| DELETE | null | 3 | true |
| CREATE again | 500 | 4 | false |

A recreated record continues the previous version sequence. Tombstones remain until replaced by a newer valid mutation; they have no automatic TTL. The event's JSON value may be null, but DELETE is identified by its **operation** field. It is **not** represented as a Kafka-native null-valued compaction tombstone.

The M2 external DELETE remains idempotent in its response: it returns 204 for an already absent record in an existing table. Each accepted DELETE request still publishes a new versioned tombstone, so a repeated request may advance the version without changing the externally visible absent state.

Quorum reads compare tombstones and active records by version. If the highest valid version is a tombstone, READ returns record-not-found and EXISTS is false. The internal replica response must distinguish an active version, a tombstone version, and a key with no known local state. It must not turn a tombstone into an unversioned 404 before the Coordinator compares versions. Same-version conflicting states are invariant violations.

Permanent tombstones are the simplest way to retain deletion order while followers are asynchronous and Kafka history is replayable.

## Consequences

- Stale values cannot outrank a newer deletion during version-aware quorum reads.
- Deleted records can be recreated without resetting version numbers.
- Tombstones and historical Kafka values consume storage; logical DELETE is not physical erasure.
- TTL cleanup and coordinated tombstone garbage collection are outside Milestone 3.
- Repeated DELETE requests can add tombstones to the Kafka history and advance the version while preserving the external 204 response.
