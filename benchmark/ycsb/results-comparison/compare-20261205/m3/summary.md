# M3 four-scenario YCSB results

Experiment ID: `compare-20261205`. 1 run(s) per scenario.
Each number is the single observed value.
Preload and warm-up operations are excluded. The old M2/M3 baseline is excluded.

| Scenario | Throughput (ops/s) | Error rate |
| --- | ---: | ---: |
| insert-only | 28.49 | 0% |
| read-only | 30.99 | 0% |
| read-heavy | 31.16 | 0% |
| balanced | 29.79 | 0% |

| Scenario | Operation | Average (ms) | p50 (ms) | p95 (ms) | p99 (ms) |
| --- | --- | ---: | ---: | ---: | ---: |
| insert-only | INSERT | 140.12 | 137.73 | 151.17 | 170.24 |
| read-only | READ | 128.85 | 127.23 | 135.94 | 160.51 |
| read-heavy | READ | 126.08 | 124.42 | 132.86 | 158.34 |
| read-heavy | INSERT | 141.16 | 137.98 | 148.22 | 185.34 |
| balanced | READ | 126.01 | 124.22 | 137.60 | 157.57 |
| balanced | INSERT | 140.12 | 137.34 | 154.62 | 180.61 |

The READ/INSERT proportions in mixed scenarios are probabilities; actual operation counts are in each run's `summary.json`.
These are single-run observations, so they do not measure run-to-run variability.
