# Milestone 5 Local Scaling and Ops Verification

## Policy and agent replay

The [test suite](../../tests/test_scaling.py) evaluates the real policy using five-second observations. For overload it takes READ p99 and the estimated successful request count from the [M4 high-p99 export](m4-aws-20261210/high-p99-load-prometheus-range.csv), with healthy baseline context for the other metrics. For Host C it uses loss of read quorum from the [M4 fault export](m4-aws-20261210/host-c-fault-prometheus-range.csv). The pending handoff and cooldown use controlled measurements. Alertmanager label fixtures accompany the cases, including an untrusted annotation that requests execution.

| Case | Proposal | Evidence returned |
| --- | --- | --- |
| M4 overload | `scale_up` | Shard-1 READ p99 was 332.91 ms against 158 ms at the end of the 45-second qualifying interval. Prometheus estimated 9,465.82 successes in the trailing minute. |
| M4 Host C loss | `hold` | Restore strict quorum and leader readiness on shard-1 before a capacity change. |
| Ready target awaiting transfer | `rebalance` | The current ring has two shards and the target has three ready replica sets. Data movement is pending. |
| Controlled cooling | `scale_down` | Three shards stayed eligible for 600 seconds. The fixture supplies 30 requests/minute against a test budget of 120 requests/minute. |

Additional tests suppress scaling for a short p99 spike, an interruption in sampling, missing calibrated thresholds, a sparse high-p99 series and missing counters during cooling. They verify the metrics for idle, copy, fence, cleanup and waiting phases. The 120 requests/minute test budget is a fixture. Set the operational budget from a healthy fixed two-shard run using the intended mix.

## Running the checks

```bash
.venv/bin/python -m unittest discover -s tests -p test_scaling.py
```

Start the local broker and monitoring stack with the [M5 inventory instructions](../../infra/monitoring/README.md#local-milestone-5-scaling) before running the live check. Use a fresh test broker for the fixed shard topic names. The test owns the Coordinator on port 18080, replica ports 8081–8089 and the broker health check on port 9190.

```bash
M5_LIVE_SCALING=1 M5_TEST_KAFKA=127.0.0.1:9092 .venv/bin/python -m unittest discover -s tests
```

The live check verifies HTTP, Kafka replay, SQLite ownership, build revision, real Prometheus queries and local process lifecycle. Replay observations drive scale-out and controlled cooldown observations drive scale-in. The gradual, spike and sustained-load YCSB trials and the AWS comparison are separate work.

The full local suite passed seven tests with Kafka 4.3.2 and Prometheus 3.5.0. The joined shard served the moved value and reported the expected build revision. Prometheus recorded two, then three, then two serving shards, and eight, then eleven, then eight reachable processes and broker. The local controller stopped the third replica set after reverse handoff completed. Promtool accepted the configuration and passed the M4 alert rule tests.
