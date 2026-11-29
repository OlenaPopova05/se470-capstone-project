# Replication Factor and Quorum Configuration

**Status:** Accepted

## Context

Milestone 3 adds replication to the sharded key-value store. Each logical shard needs at least three replicas. We must choose a replication strategy and values for the replication factor N, write quorum W, and read quorum R.

The milestone describes W = 1 for single-leader replication and W > 1 for leaderless replication. The choice must also account for consistency, availability, latency, durability, cost, and implementation complexity.

## Alternatives Considered

### 1. Replication strategy

- **Single leader:** One leader accepts and orders writes; followers replicate them asynchronously. This simplifies version assignment but makes writes dependent on the leader.
- **Multiple leaders:** More than one replica accepts writes. This can improve write availability but requires resolving concurrent updates.
- **Leaderless:** Replicas accept writes without a designated leader. This needs more coordination and conflict resolution than planned for this milestone.

### 2. Replication factor

- **N = 3:** Meets the minimum requirement with one leader and two followers per logical shard.
- **N > 3:** Adds redundancy but also increases storage, traffic, infrastructure cost, and operational work.

### 3. Quorum configuration

- **N = 3, W = 1, R = 3:** A write does not wait for followers, while a strict read requires all three replicas.
- **N = 3, W = 2, R = 2:** Reads can tolerate one unavailable replica, but each write must wait for a follower's durable acknowledgement.
- **N = 3, W = 3, R = 1:** Reads require one response, but writes depend on every replica.

## Decision

Use **single-leader replication with N = 3, W = 1, and R = 3** by default. Each logical shard has one leader and two followers. The Coordinator routes client writes only to that shard's leader. Followers receive and apply mutations asynchronously. A successful write requires durable persistence on the leader; it does not require a follower acknowledgement. The Kafka publication prerequisite for a successful write is specified in [Replica Synchronization](replica-synchronization.md).

The default strict read queries all three replicas in parallel. The Coordinator waits for three valid responses, compares their record versions, and returns the highest valid version even if it comes from a follower. Delete tombstones participate in the same comparison. The leader is not automatically treated as the newest replica.

The selected values satisfy the strict quorum intersection condition: **R + W = 3 + 1 = 4 > N = 3**. A strict read therefore includes the leader that durably stored a successfully acknowledged write. This does not, by itself, guarantee linearizability: an asynchronously applied version may become visible before its writer receives success.

The system will also support configurable **R = 1** and **R = 2** read modes for load distribution and consistency experiments. The Coordinator distributes these requests across eligible replicas in round-robin order; for R = 2 it rotates the selected pair. R = 3 queries all three replicas in parallel. With W = 1, neither weaker mode satisfies R + W > N; either may return stale data. R = 3 remains the default strict mode.

The Coordinator must not silently reduce the requested read quorum. If it cannot obtain the required number of valid responses before the operation deadline, it returns an explicit error. Automatic leader election and failover are outside the initial implementation.

This choice follows the milestone's single-leader W = 1 guidance and keeps follower acknowledgements off the synchronous write path. We accept the greater read cost and will measure its impact against the Milestone 2 YCSB baseline.

## Consequences

- Strict reads need all three replicas. One unavailable replica prevents an R = 3 read, and the slowest response affects latency.
- Every strict read sends work to all three replicas. Replication does not divide the work of an individual R = 3 read among them.
- Writes can continue when a follower is unavailable if the leader, Kafka, and the leader's durable storage remain available.
- A newly acknowledged write may have only one application-level durable copy until a follower catches up.
- R = 1 and R = 2 can reduce read work and improve availability but may return stale values.
- A leader failure stops new writes until recovery. There is no automatic failover.
- Quorum intersection ensures overlap of replica sets but does not guarantee linearizability or committed-only reads.
