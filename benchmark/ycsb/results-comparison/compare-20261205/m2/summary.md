# M2 four-scenario YCSB results

Experiment ID: `compare-20261205`. 1 run(s) per scenario.
Each number is the single observed value.
Preload and warm-up operations are excluded. The old M2/M3 baseline is excluded.

| Scenario | Throughput (ops/s) | Error rate |
| --- | ---: | ---: |
| insert-only | 31.54 | 0% |
| read-only | 30.56 | 0% |
| read-heavy | 30.44 | 0% |
| balanced | 31.19 | 0% |

| Scenario | Operation | Average (ms) | p50 (ms) | p95 (ms) | p99 (ms) |
| --- | --- | ---: | ---: | ---: | ---: |
| insert-only | INSERT | 124.23 | 122.37 | 135.81 | 160.51 |
| read-only | READ | 130.62 | 125.50 | 151.55 | 208.77 |
| read-heavy | READ | 129.27 | 125.12 | 148.74 | 200.70 |
| read-heavy | INSERT | 131.09 | 126.27 | 153.98 | 208.38 |
| balanced | READ | 125.52 | 119.74 | 155.65 | 218.11 |
| balanced | INSERT | 126.07 | 120.83 | 153.98 | 214.91 |

The READ/INSERT proportions in mixed scenarios are probabilities; actual operation counts are in each run's `summary.json`.
These are single-run observations, so they do not measure run-to-run variability.
