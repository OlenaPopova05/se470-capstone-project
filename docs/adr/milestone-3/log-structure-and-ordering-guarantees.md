# Log Structure and Ordering Guarantees

**Status:** Accepted

## Context

Milestone 3 uses Kafka-first, single-leader replication with one leader and two followers per logical shard. The replication log must route a shard's mutations to its own replicas, preserve an order they can replay, and let the leader assign versions safely under concurrent requests.

## Alternatives Considered

### Topic organization

- **One shared topic:** Uses fewer topics but needs an explicit mapping from logical shards to partitions and couples their recovery.
- **One topic per logical shard:** Makes routing, replay, and troubleshooting shard-specific, at the cost of more topics.

### Partitions and message keys

- **One partition per shard topic:** Provides one ordered log and one primary checkpoint per replica, but limits replication parallelism within a shard.
- **Several partitions per topic:** Allows parallelism, but loses a total shard order and requires checkpointing each partition.
- **No message key or shard ID key:** Works with one partition but does not identify an individual record.
- **Encoded record identity key:** Identifies a record stably and supports possible future partitioning.

### Concurrent writes

- **Shard-level write lock:** Serializes the full Kafka-first mutation path and simplifies version allocation and checkpoint order.
- **Per-key locks or a sequential worker queue:** Can improve parallelism or backpressure, but adds ordering, lifecycle, and failure coordination.

## Decision

Use **one Kafka topic with one partition per logical shard**. The topic name is the existing shard ID followed by **.events**, such as **shard-1.events** and **shard-2.events**. Existing shard IDs already contain the **shard-** prefix.

The Kafka message key is the unambiguous length-prefixed UTF-8 encoding of **(table_name, key)** already used by the consistent hash ring. It identifies the logical record; the Coordinator still chooses the owning shard and topic. A single partition gives a total log order **within** a shard, not across shards. Replicas process their assigned partition sequentially.

Each shard leader uses **one active application writer process and a shard-level write lock**. The lock covers validation, allocation of the event ID and next per-key version, Kafka publication and its confirmed result, durable local SQLite application and checkpoint advancement. It is released after the local transaction completes. Normal READ and EXISTS operations do not acquire this application write lock. Different logical shards can write concurrently.

If publication times out or its outcome is uncertain, internal retries preserve the original event ID, version, and payload. The leader blocks new version allocation until the outstanding producer operation has been resolved and its local state reconciled with Kafka. Merely failing to find the event in the log at one moment is insufficient while an earlier send may still complete. If Kafka accepted an event but local persistence failed, the leader replays the event before continuing writes. It also finishes initial replay before accepting writes after restart. A client timeout does not imply rollback.

To preserve that identity across a process restart, the leader stores at most one unresolved publication event in its SQLite database before sending it. This entry does not change the visible record or make a version readable. Applying the event and clearing the entry happen in the same local transaction. Recovery first replays Kafka; if the event is still unresolved, it republishes the exact same event and replays through its confirmed offset. Duplicate copies are safe under the version and event-ID rule. This single-operation recovery fence is not a general queued transactional outbox.

These rules prioritize a simple, inspectable ordering model over maximum per-shard write throughput. Per-key locks or a queue may be reconsidered after benchmarking.

## Guarantees and Consequences

- Within one logical shard, Kafka records have a total partition order and distinct mutations of a key receive monotonically increasing versions.
- The leader executes mutations sequentially; replica consumers apply events in partition order. Older versions cannot overwrite newer record states.
- Concurrent client requests are ordered by the leader's lock acquisition and processing, not necessarily by network arrival time.
- There is no global order across shards, timestamp order, distributed transaction order, or linearizability guarantee.
- An uncertain publication can temporarily stop writes; lock contention and Kafka latency can raise p95 and p99.
- One partition limits write and replay parallelism within a shard. Changing partition count later requires an explicit ordering and migration plan.

## Related Decisions

- [Replication event schema](replication-event-schema.md) defines the payload; [record versioning](record-versioning-and-idempotency.md) defines per-key versions.
- [Replica storage and recovery](replica-storage-and-recovery.md) defines the durable local checkpoint.
