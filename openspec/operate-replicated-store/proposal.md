# Proposal for Milestone 4 — Operate the Replicated Store

## Why

M3 can recover a follower and report a failed read quorum. Its current endpoints, logs and client benchmarks cannot show the oldest pending event, locate a slow replica or explain an individual client failure across processes. Equal-version divergence also interrupts normal recovery. M4 adds the measurements, alerts, conflict rule and agent interface needed to observe and recover the deployed store.

## What Changes

- Instrument the Coordinator and replicas, deploy Prometheus, Grafana and Alertmanager, and connect request logs across synchronous and asynchronous work.
- Measure client objectives during active sessions and calibrate server latency alarms from the instrumented M3 workload.
- Use the leader's version, UTC timestamp and event ID to resolve competing record states consistently during replay, quorum reads and repair.
- Provide four schema-validated MCP record tools over stdio with exact per-table permissions and human confirmation for DELETE.
- Configure an Alertmanager receiver and demonstrate delivery of firing and resolved notifications.

## Capabilities

| Capability | Observable outcome |
| --- | --- |
| [Store observability](specs/store-observability/spec.md) | Operators can inspect request metrics, quorum, follower lag, shard distribution, correlated logs and alerts. |
| [Service objectives](specs/service-objectives/spec.md) | A reproducible client run reports latency and availability against the accepted objectives. |
| [Record conflict resolution](specs/record-conflicts/spec.md) | Replay, quorum reads and read repair converge on the same active value or tombstone. This revises the equal-version behavior in the M3 replication-log, replica-recovery and quorum-reads capabilities. |
| [MCP record access](specs/mcp-record-access/spec.md) | A trusted MCP client operates only on granted table/operation pairs through the Coordinator. |

## Impact and Scope

Implementation will extend the existing FastAPI services, SQLite state, internal read and repair contract, CloudFormation delivery and CI/CD. Preserve the M2 public record API and the M3 default of N=3, W=1, R=3. The four accepted decisions are recorded in the [ADR index](../../docs/adr/README.md). The [design](design.md) describes integration and recovery boundaries. The [tasks](tasks.md) identify evidence required for hand-in.

Each Academy session provisions a fresh M4 store with empty SQLite databases and Kafka logs. Application data lasts for the deployment. Crash recovery, replay and repair are verified before teardown.

M4 uses LWW as its sole conflict resolution strategy. Autoscaling, ring changes, shard rebalancing and an infrastructure operations agent belong to M5. The dashboard will expose their inputs.
