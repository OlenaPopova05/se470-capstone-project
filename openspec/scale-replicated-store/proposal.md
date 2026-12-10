# Proposal for Milestone 5 — Scale the Replicated Store

## Why

M4 can show which shard is slow and when a replica set loses quorum. It cannot add serving capacity after keys have been written. Replacing the current ring immediately would send some reads to an empty shard. M5 uses the measured latency signal to start capacity and transfers ownership while the old shard still serves its records.

## What Changes

- Automatically scale between two and three logical shards using the M4 Coordinator histograms and a prepared private EC2 host.
- Add and remove a replica set through a resumable background handoff. Keep one owner for client mutations throughout the transition.
- Provide reasoned, read-only ops recommendations based on alerts, metrics and migration progress.
- Expose the deployed build revision and demonstrate scaling, data distribution and client outcomes under YCSB load.

## Capabilities

| Capability | Observable outcome |
| --- | --- |
| [Shard autoscaling](specs/shard-autoscaling/spec.md) | Sustained high p99 starts capacity. Sustained low demand drains it safely. |
| [Online shard rebalancing](specs/online-rebalancing/spec.md) | Only keys with changed owners move. Clients can read them throughout a healthy handoff. This revises the static membership assumption in the M3 replica-topology capability for M5. |
| [Ops recommendations](specs/ops-recommendations/spec.md) | An agent proposes an action and explains the relevant alert, measurements and constraints. |
| [Scaling verification](specs/scaling-verification/spec.md) | Actuator responses identify the running build. A timed benchmark shows the effect of capacity and ownership changes against earlier baselines. |

## Impact and Scope

Extend the replicated deployment, its CloudFormation and CI/CD path, the private monitoring inventory and the existing YCSB runner. Preserve the M2 record API, M3 single-leader writes and strict reads, and M4 conflict resolution, SLOs and table-level MCP grants. The [ADR index](../../docs/adr/README.md), [design](design.md) and [tasks](tasks.md) define the accepted decisions, integration points and future hand-in evidence.
