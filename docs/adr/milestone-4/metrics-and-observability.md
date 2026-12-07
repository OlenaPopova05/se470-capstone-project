# Metrics and Observability Stack

**Status:** Accepted

## Context

M3 runs two logical shards on three shared replica hosts, plus one Coordinator and one Kafka broker. A strict READ waits for three replica responses. CREATE waits for Kafka publication and a durable leader commit. In the [host C outage](../../evidence/m3-follower-recovery-20261204.md), both shards lost read quorum while both leaders continued to accept writes. The [Coordinator readiness handler](../../../kvstore/api.py) reports ready independently of cluster state.

## Alternatives Considered

| Option | Trade-off in this deployment |
| --- | --- |
| Prometheus, Grafana and Alertmanager | Private pull-based collection works locally and on EC2. We maintain one monitoring host, its disk usage and alert delivery. |
| CloudWatch metrics, logs and alarms | Managed storage and EC2 integration reduce host maintenance. Application metrics still require instrumentation. The existing private subnets have an S3 gateway endpoint. CloudWatch connectivity and permissions for custom telemetry have yet to be verified in this lab. |
| Hosted Datadog or Sentry | Managed dashboards reduce setup, but require an external account and a delivery path from the private network. A laptop-only collector also needs a route to the private replicas. |

## Decision

Use **Prometheus, Grafana and Alertmanager**. For AWS sessions, run them on a sixth EC2 instance so a Coordinator failure remains observable and monitoring does not compete with its benchmark workload. Use the existing CloudFormation and S3 delivery path, bounded Prometheus metrics retention and private scrape access. A dedicated metrics listener keeps the monitoring host's access separate from replica writes and repair. Restrict dashboard access to the operator. The [Academy review](../../../openspec/implement-replicated-store/feasibility.md) records a nine-instance limit and a $20 credit ceiling.

| Measurement | Reason |
| --- | --- |
| Completed requests, outcomes and duration histograms by operation at the Coordinator and replicas | Derive ops/s, error rate and p50/p95/p99. Separate external operations from internal attempts. A strict READ generates three internal reads. Aggregate histogram buckets before calculating percentiles. |
| Expected and ready replicas per logical shard, leader readiness, read quorum, process and broker reachability | Identify which operation is affected and keep missing targets visible. A reachable broker alone cannot establish write availability. |
| Kafka end offset minus the follower's SQLite next offset, and age of the oldest outstanding event | Measure backlog in events and seconds. Zero backlog has zero age during idle periods. Missing or inconsistent observations are unknown. A repair can refresh a record without advancing replay. |
| Active keys and tombstones from one leader per shard, and external read/write traffic per shard | Show data placement and hot shards separately. M5 can compare shard sizes during rebalancing without counting replicated copies. An unavailable leader leaves the size unknown. |
| Existing repair counts, queue depth and conflict outcomes | Explain divergence, dropped work and the effect of LWW on convergence. |

Use bounded dimensions such as logical shard, replica, role, operation and outcome. Keep table names, keys, event IDs and trace IDs out of metric labels. Emit structured JSON logs to journald. Propagate a trace ID across MCP, Coordinator and replica HTTP calls. Correlate a mutation with asynchronous Kafka replay by its stable event ID and log position. Omit record values and credentials from logs.

## Consequences

The dashboard supports diagnosis during a lab session and provides per-shard inputs for M5. Correlated logs support request reconstruction, with no span store or complete timing breakdown for uninstrumented work. The single monitoring host is a failure domain of its own. Client objectives and alert timing are defined in [Service-Level Objectives](service-level-objectives.md).
