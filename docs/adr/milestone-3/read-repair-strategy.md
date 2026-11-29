# Read Repair Strategy

**Status:** Accepted

## Context

With single-leader asynchronous replication, followers can temporarily hold older record versions. A successful read comparing multiple replicas already identifies the highest valid version and any stale responders. Read Repair can accelerate convergence while Kafka remains the authoritative mutation and recovery path.

## Alternatives Considered

### When to repair

- **No repair:** Simplest, but detected stale records wait for Kafka catch-up.
- **Synchronous repair:** Can fix a detected discrepancy before returning, but makes read latency and availability depend on repair.
- **Asynchronous repair:** Returns the selected value immediately and repairs in the background, at the cost of extra work and best-effort completion.

### How to repair

- **Wait for Kafka catch-up:** Preserves one update path but does little beyond normal follower consumption.
- **Publish a new Kafka mutation:** Adds traffic and risks treating repair as a new versioned client operation.
- **Direct internal HTTP state transfer:** Updates the specific stale record without a new mutation, but needs safe concurrent SQLite writes.

### Repair scheduling

Unbounded tasks can create a repair storm. A persistent queue adds another delivery system. A bounded in-memory queue limits work while Kafka still supplies the original event.

## Decision

Use **asynchronous, best-effort Read Repair**. After a successful read has collected its requested valid responses, the Coordinator chooses the highest valid record or tombstone version and returns the client response **without waiting for repair**. It may enqueue a repair for a responding, ready follower with a lower version or no known state. A missing response alone is not evidence of staleness. An equal-version conflict is an invariant violation, not a repair opportunity.

Only followers accept direct repairs; the leader recovers or reconciles through Kafka. The newest state may have come from the leader or another follower. Use an internal Coordinator-authorized HTTP endpoint, such as **POST /internal/repair**, carrying table name, key, value, version, original event ID, and deletion flag. A repair copies existing state: it creates no new version or event ID, publishes no Kafka mutation, and changes no shard ownership.

The follower performs version comparison and conditional persistence in **one SQLite write transaction**, coordinated with its Kafka consumer's local writes:

| Incoming repair | Action |
| --- | --- |
| Higher version or no local state | Apply the supplied state |
| Lower version | Ignore as outdated |
| Same version and identical mutation | Ignore as duplicate |
| Same version with conflicting identity or content | Reject and report an invariant violation |

Versioned tombstones follow the same rule. A newer tombstone may replace an older active value; an outdated active repair cannot resurrect a deletion. A newer active value may replace an older tombstone.

**Direct repair never advances the Kafka checkpoint.** It updates one record, not a contiguous prefix of the shard log. Later Kafka delivery may re-encounter the repaired or older event; ordinary version-based idempotency handles it and advances the checkpoint through the normal log-processing path.

Use a **bounded in-memory Coordinator queue** with configurable capacity and limited background workers, initially one. Enqueueing never waits for queue space on the client read path. A full queue may drop the repair and records a diagnostic count; worker requests have finite timeouts and retries are bounded. Network or follower failure does not invalidate a successful read. Tasks need not survive Coordinator restart because Kafka remains responsible for eventual replication.

R = 3 reads can compare all responding replicas, and R = 2 reads can compare their selected pair even though R = 2 is a weaker mode with W = 1. An R = 1 read lacks version comparison evidence and does not trigger this repair mechanism.

Read Repair uses the same Kafka-first visibility semantics as ordinary reads. It may copy a locally applied version before the originating client receives write success. It adds no committed-only reads, extra write acknowledgements, linearizability, or bound on staleness. Track stale detections, scheduled/applied/ignored/failed/dropped repairs, queue depth, latency, and same-version conflicts to assess its cost.

## Consequences

- Frequently read stale records may converge sooner without delaying a successful read.
- Direct repair adds internal HTTP traffic and follower SQLite writes; those writes must remain atomic with version comparison.
- Queue overflow, restart, or repair failure can leave a record stale until Kafka catches up.
- Tombstone repair prevents an older value from winning a version-aware read.
- Kafka checkpoints remain a measure of processed log progress, not of the freshest individual repaired record.
