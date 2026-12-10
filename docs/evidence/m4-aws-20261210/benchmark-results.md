# M4 YCSB and latency calibration

One run per scenario completed on 2026-12-10, with 40,000 correct responses in 40,000 measured attempts. Warm-up and preload are excluded. See the [benchmark conditions](benchmark-conditions.md), [client CSV](benchmark-client-slo.csv) and [per-shard server CSV](benchmark-server-latency.csv).

| Workload | M3 ops/s | M4 ops/s | M4 READ p99 | M4 CREATE p99 |
| --- | ---: | ---: | ---: | ---: |
| Insert-only | 28.49 | 24.36 | No samples | 384.26 ms · miss |
| Read-only | 30.99 | 27.57 | 295.68 ms · miss | No samples |
| Read-heavy | 31.16 | 30.15 | 218.62 ms · miss | 228.86 ms · pass |
| Balanced | 29.79 | 28.46 | 260.99 ms · miss | 252.93 ms · miss |

Client p99 targets are 200 ms for READ and 250 ms for CREATE. The M4 client p99 exceeded the objective in five of the six populated scenario and operation pairs. See the [M3 reference results](../../../benchmark/ycsb/results-comparison/compare-20261205/m3/summary.md).

Calibration used one-minute windows with at least 100 successful Coordinator requests per shard and operation. The highest observed eligible server p99 was 125.7 ms for READ and 87.0 ms for CREATE. With 25% headroom and rounding up to a millisecond, the loaded server alert thresholds were 158 ms for READ and 109 ms for CREATE. The alert requires the configured request floor and 15 seconds of sustained excess. See the [calibration record](latency-calibration.json) and [generated rules](latency-thresholds.yml).
