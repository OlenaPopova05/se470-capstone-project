# Architecture Decision Records

ADRs are grouped by the milestone in which the decision was made. The status of each decision is recorded in its file.

## Milestone 1 — AWS foundation

- [Infrastructure as Code tool](milestone-1/iac-tool.md)
- [CloudFormation stack layout](milestone-1/stack-layout.md)
- [CIDR addressing](milestone-1/cidr-addressing.md)

## Milestone 2 — Sharded store

- [API design](milestone-2/api-design.md)
- [Application compute and network placement](milestone-2/application-compute.md)
- [Hash function](milestone-2/hash-func.md)
- [Partition key strategy](milestone-2/partition-key-strategy.md)
- [Ring membership](milestone-2/ring-membership-m2.md)
- [Single-node storage](milestone-2/single-node-storage.md)
- [Number of virtual nodes](milestone-2/virtual-nodes-num.md)

## Milestone 3 — Replication

- [Replication factor and quorum](milestone-3/replication-strategy.md)
- [Asynchronous replica synchronization](milestone-3/replica-synchronization.md)
- [Log structure and ordering](milestone-3/log-structure-and-ordering-guarantees.md)
- [Replication event schema](milestone-3/replication-event-schema.md)
- [Record versioning and idempotency](milestone-3/record-versioning-and-idempotency.md)
- [Deletion and tombstones](milestone-3/deletion-and-tombstone-strategy.md)
- [Replica storage and recovery](milestone-3/replica-storage-and-recovery.md)
- [Coordinator state management](milestone-3/coordinator-state-management.md)
- [Read repair strategy](milestone-3/read-repair-strategy.md)
- [Kafka deployment and durability](milestone-3/kafka-deployment-and-durability.md)

## Milestone 4 — Observability, conflict resolution and agent access

- [Metrics and observability stack](milestone-4/metrics-and-observability.md)
- [Service-level objectives and alert thresholds](milestone-4/service-level-objectives.md)
- [MCP tools and table permissions](milestone-4/mcp-access.md)
- [Last-write-wins conflict resolution](milestone-4/last-write-wins.md)

## Milestone 5 — Autoscaling and rebalancing

- [Shard scaling metric and thresholds](milestone-5/shard-scaling-policy.md)
- [Online shard rebalancing](milestone-5/online-shard-rebalancing.md)
- [Ops agent autonomy](milestone-5/ops-agent-autonomy.md)
