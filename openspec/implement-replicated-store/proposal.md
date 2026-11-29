# Proposal: Implement the Milestone 3 Replicated Store

## Why

Milestone 2 routes each record to one in-memory shard. A shard restart loses its records, and reads have no replica to consult. Milestone 3 requires at least three replicas per logical shard, an ordered mutation log, follower replay, quorum reads, and a YCSB comparison with the saved Milestone 2 baseline. The accepted Milestone 3 ADRs define the architecture before implementation; this change specifies its observable behavior and delivery work.

## What Changes

- Keep the existing external table and record API. Persist table definitions in the Coordinator and records in independent SQLite databases for one leader and two followers per logical shard.
- Keep logical shard ownership stable using the existing SHA-256 ring and 100 virtual nodes per shard. Deliver static shard and replica topology through deployment configuration; discover replica endpoints through periodic registration and readiness checks.
- Use one Kafka topic and partition per logical shard. The leader serializes writes, publishes a versioned JSON mutation before applying it locally, and returns success after Kafka publication and durable leader persistence. Followers consume independently with at-least-once delivery and atomic local checkpoints.
- Use N = 3, W = 1, R = 3 by default. The Coordinator queries all three replicas in parallel, compares versions and tombstones, and never silently lowers the requested quorum. Configurable R = 1 and R = 2 modes distribute read requests but may return stale state.
- Support incremental replay after a process restart, full replay when local replica state is lost and Kafka retains the required history, and best-effort asynchronous repair of stale followers after successful multi-replica reads.
- Extend the local and AWS deployment, CI/CD path, documentation, and YCSB measurements for the replicated system.

## Capabilities

### New Capabilities

- `replica-topology`: Stable logical-shard ownership, replica roles, registration, readiness, and persistent Coordinator table metadata.
- `replication-log`: Kafka mutation format, ordering, publication, consumption, versioning, and idempotency.
- `replica-recovery`: Durable SQLite state, tombstones, checkpoints, startup replay, and explicit recovery failures.
- `quorum-reads`: Version-aware reads, configurable read quorums, balanced selection, and asynchronous read repair.
- `replicated-delivery`: Reproducible local and AWS deployment, verification, and M3 versus M2 YCSB comparison.

## Impact

- The existing `kvstore` Coordinator and shard services, internal HTTP contract, `openapi.yaml`, CloudFormation application stack, deployment workflow, benchmark scripts, and README will change during implementation.
- The existing Milestone 2 external CREATE, READ, EXISTS, and DELETE behavior remains the client contract. CREATE remains create-only; a stored JSON `null` remains distinct from an absent record.
- Kafka becomes necessary for successful writes and recovery. Strict R = 3 reads need all three replicas. A single Kafka broker and the leader are acknowledged availability limits; no automatic failover or linearizability is promised.
- The saved [Milestone 2 YCSB baseline](../../benchmark/ycsb/results/20261120T001527Z-81647/summary.md) is the comparison point. Results must identify workload, environment, throughput, latency, and p99.
- The Milestone 3 hand-in will include a working demo, updated README, and an AI architecture critique with reasoned responses.

## Scope Boundary

This change does not implement leader election, online resharding, a multi-broker Kafka cluster, snapshots, bounded Kafka retention, tombstone garbage collection, client exactly-once execution, or a linearizable read guarantee. Optional Merkle-tree anti-entropy is deferred. Any change to the accepted guarantees requires updating this OpenSpec and the relevant ADR before implementation.
