# Shard Scaling Metric and Thresholds

**Status:** Accepted

## Context

M4 measures successful Coordinator requests by operation and logical shard. Healthy one-minute windows with at least 100 samples peaked at 125.7 ms for READ and 87.0 ms for CREATE. The [calibration](../../evidence/m4-aws-20261210/latency-calibration.json) added 25% headroom and rounded up. Under 48 READ workers on shard 1, the [five-second samples](../../evidence/m4-aws-20261210/high-p99-load-prometheus-range.csv) include qualifying excursions spanning 50 and 45 seconds. The [read-only YCSB run](../../evidence/m4-aws-20261210/benchmark-results.md) measured 295.68 ms client p99 over the public network.

## Alternatives Considered

| Option | Trade-off |
| --- | --- |
| Client p99 or cluster-wide p99 | Useful for evaluating the service as a whole. Public network delay can trigger unnecessary capacity changes, and a busy shard can disappear in a cluster-wide percentile. |
| EC2 CPU or request rate | Easy to collect. Neither measures the tail of a strict quorum read or a Kafka-backed write. M5 requires a latency trigger. |
| Coordinator p99 by shard and operation | Reuses calibrated histograms and identifies the affected path. Success-only samples require independent error, health and traffic checks. |

## Decision

Use a deterministic controller with two allowed serving configurations, two or three logical shards. Use the existing Prometheus evaluation cadence of five seconds. Load the measured M4 threshold rules from the [AWS session](../../evidence/m4-aws-20261210/latency-thresholds.yml). The repository's default rule file starts empty.

| Transition | Policy |
| --- | --- |
| Add shard 3 | For the same active shard and operation, successful server p99 exceeds 158 ms for READ or 109 ms for CREATE continuously for 45 seconds. Each evaluation requires at least 100 successes in its trailing minute. The M4 alert retains its own 15-second firing delay. |
| Remove shard 3 | All active shards stay under 110 ms READ and 75 ms CREATE for ten continuous minutes of low traffic. Evaluate populated series separately. Accept a sparse operation only with fresh counters confirming low demand throughout the interval. Check offered traffic against a healthy two-shard load demonstrated with the same workload mix before enabling scale-in. |

Hold when required telemetry is missing, a serving leader or strict quorum is unavailable, the broker is unhealthy, or a follower has critical lag under the M4 rule. Check failures alongside success latency. Allow one transition at a time. Start a fresh observation interval after migration and stable health. The 45-second delay and the scale-in settings are initial policy choices for verification. The client SLOs remain 200 ms READ and 250 ms CREATE.

Reuse CloudFormation to prepare a seventh, private EC2 host D for the third leader. Start it automatically on scale-out. Place the two new followers on distinct existing replica hosts. Stop D only after the reverse handoff completes. Three extra EC2 instances would consume all nine Academy slots. Putting all three new processes on existing hosts would add no physical capacity. A general Auto Scaling Group would also need a safe termination protocol for stateful ownership.

## Consequences

Starting a prepared host preserves its root volume and bounds the running footprint at six or seven EC2 instances. Provisioned EBS still consumes budget while D is stopped. Shared follower hosts, a single Coordinator, a single Kafka broker and a hot individual key can limit the benefit. Measure the result against a two-shard control. Confirm the course interpretation of starting prepared capacity, the executor's start/stop permissions and the current credit balance before the Academy exercise. See the [M4 Academy evidence](../../../openspec/operate-replicated-store/academy-verification.md).
