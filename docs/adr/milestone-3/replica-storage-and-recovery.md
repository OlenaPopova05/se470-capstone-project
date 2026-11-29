# Replica Storage and Recovery Strategy

**Status:** Accepted

## Context

Milestone 3 requires durable leader writes and recovery for one leader and two followers per logical shard. M2 keeps records in memory; M3 must persist values, versions, tombstones, event IDs, and each replica's position in the Kafka log. Kafka-first writes can also leave an event published but not yet applied on the leader.

## Alternatives Considered

### Local storage

- **In-memory or custom files:** Simple initially, but memory cannot provide durable acknowledgements and files require custom atomic updates and crash recovery.
- **SQLite:** Provides local transactions and concurrent readers without a database server. Disk writes and connection management add cost.
- **Shared external database:** Could survive instance replacement, but adds infrastructure and weakens replica independence.

### Physical storage and durability

- **Existing EC2 root volume:** Keeps the M2 native-process deployment and survives process restarts and ordinary reboots; replacement may delete the data.
- **Retained EBS volume:** Can survive instance replacement but needs mounting, lifecycle management, and more storage budget.
- **Docker volume:** Preserves data across container recreation but requires changing the current EC2 deployment and does not protect against host loss.
- **SQLite rollback journal or reduced synchronous setting:** Can reduce setup or write cost but is less suitable for concurrent reads or durable write acknowledgement than WAL with FULL synchronization.

### Recovery position

- **Kafka committed offsets alone:** Cannot be updated atomically with local records and can outlive a lost database.
- **Persistent local checkpoint:** Can be committed in the same SQLite transaction as record state.

## Decision

Each leader and follower has an **independent SQLite database**. It stores record identity, JSON value, version, current event ID, permanent deletion tombstone, and replication checkpoint. Replicas never share a database file.

Keep the M2 **native EC2 process deployment**. Store each database in an application data directory on its EC2 root volume; application updates must preserve that directory. M3 adds neither Docker volumes nor retained EBS volumes. Root-volume loss requires recovery from Kafka and cannot be recovered if the required log is also lost.

Use **WAL mode** for concurrent readers and one local writer, and **synchronous=FULL on every writer connection** for durable commits. Normal READ and EXISTS do not take the application-level shard write lock. A leader returns write success only after Kafka publication and its own SQLite transaction commit; FULL synchronization adds latency but supports the W = 1 durability requirement.

Each replica's local checkpoint identifies the Kafka **topic, partition, and next offset to process**. Apply the event, update record metadata, and advance the checkpoint in one SQLite transaction. A valid duplicate or outdated event advances the checkpoint without changing the record. An invalid event or same-version conflict stops that stream, leaves its checkpoint unchanged, and marks the replica unready. Kafka group offsets may be committed for observation but never override the local checkpoint. Direct [Read Repair](read-repair-strategy.md) may update one record but must not advance it.

With intact SQLite state, restart from the local checkpoint and replay only the missing range. If the database is lost or unusable, rebuild from the beginning of the required retained Kafka history; do not reuse an old Kafka consumer offset. Missing history causes an explicit recovery failure. The leader also replays published but locally unapplied events and resolves uncertain publication before allocating new versions or accepting writes.

At startup, capture a **fixed Kafka end offset** as the initial catch-up target. A replica remains RECOVERING until storage validation succeeds and its local checkpoint reaches that target. A follower can then become READY while continuing asynchronous replication; continuous zero lag is not required. The leader must additionally reconcile outstanding writes. Liveness and readiness are separate, and recovering replicas do not serve normal quorum reads.

Snapshots, replica-to-replica state transfer, retained EBS volumes, and automatic leader election are deferred. This keeps recovery within the selected Kafka log and existing EC2 deployment.

## Consequences

- Ordinary process restarts can use incremental replay; root-volume loss needs full replay.
- Strict R = 3 reads may be unavailable while any replica is recovering; leader writes stop during its recovery.
- WAL permits reads during local writes but still allows only one SQLite writer at a time. FULL synchronization increases write latency.
- Full recovery depends on Kafka retaining the complete required history. Recreating all infrastructure is not equivalent to restoring its data.
- Coordinator table metadata and routing state are handled separately in [Coordinator State Management](coordinator-state-management.md).

## References

- [SQLite WAL behavior](https://www.sqlite.org/wal.html)
- [SQLite synchronous and journal mode](https://www.sqlite.org/pragma.html)
