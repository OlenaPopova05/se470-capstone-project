# Service-Level Objectives and Alert Thresholds

**Status:** Accepted

## Context

The [December M2/M3 comparison](../../../benchmark/ycsb/results-comparison/compare-20261205/comparison.md) used a public Coordinator, four YCSB threads and 10,000 measured operations per scenario. M3 READ p99 ranged from 157.57 to 160.51 ms and INSERT p99 from 170.24 to 185.34 ms. All four runs completed without errors. An [earlier M3 run](../../../benchmark/ycsb/results/20261203T225652Z-96178/summary.md) observed 167.30 and 184.58 ms respectively. These client measurements include the network. Neither series measured server p99, saturation or steady-state follower lag.

## Alternatives Considered

A pooled latency target hides slower writes in read-heavy traffic. Monthly uptime would include long periods when the entire Academy lab is deliberately off. Separate operation targets over a reproducible workload and availability over active sessions can both be measured during the defense.

## Decision

| Objective | Population and evaluation window |
| --- | --- |
| At least 99% of successful READs complete within 200 ms | Client elapsed time, by operation over a complete measured YCSB phase. |
| At least 99% of successful CREATEs complete within 250 ms | Same client boundary and phase, using YCSB INSERT for create-only PUT. |
| At least 99% contract-correct responses for reads and separately for writes | Valid client attempts over a declared active test session. Group READ/EXISTS and CREATE/DELETE separately. Count timeouts, connection failures and 5xx as failures. An expected absence or create conflict is a correct response. |

For latency, reproduce the M3 workload and client placement, four threads and default R=3. Exclude warm-up and preload. The thresholds give headroom over both M3 measurements. The availability target is a chosen lab error budget. Capture attempts outside the Coordinator so its own outage is counted. Exclude lab-off time and include and annotate injected failures during active sessions. Report counts and mark empty populations as having no observations. Measure EXISTS and DELETE latency before setting targets for them.

Use these initial alert rules:

- Scrape every 5 seconds. Alert when an expected node is unreachable for 10 seconds. Report the affected shard and loss of the configured quorum separately from process liveness. Record elapsed time from fault injection to firing and notification. Scrape timing, evaluation and probe timeouts add delay.
- Alert on sustained high **server** p99 by operation at the Coordinator, with shard context. Set the threshold, evaluation window and minimum request count from the first instrumented YCSB run. Record the values and demonstrate a firing and recovery before M4 hand-in. Keep the client SLOs as end-to-end checks.
- Alert when the oldest unapplied event on a follower is more than 10 seconds old for 15 seconds with positive backlog. Validate this starting threshold by pausing consumption under writes. A missing lag sample must be visible independently.

## Consequences

Throughput, replica readiness and lag help explain the user-facing SLIs. The observed 28–31 ops/s describes this workload and supplies no capacity target. M5 can use calibrated server histograms and shard traffic for scaling experiments. Its scaling policy and thresholds are a separate decision.
