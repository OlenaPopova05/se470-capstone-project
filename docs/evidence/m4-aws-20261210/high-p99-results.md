# Server READ p99 alert and recovery

The [Grafana capture](m4-05-grafana-high-p99.png) uses 17:16:25–17:25:05 Kyiv time. The [range JSON](high-p99-load-prometheus-range.json) and [range CSV](high-p99-load-prometheus-range.csv) use that same window at five-second resolution and preserve the server p99, calibrated threshold, sample count and alert state. All measured alert values are server-side. The client SLO results are in the [YCSB report](benchmark-results.md).

| Observed event | Kyiv time |
| --- | --- |
| Healthy baseline before load, p99 37.15 ms | 17:18:25.371 |
| 48 READ workers started for shard 1 | 17:18:25.372 |
| Prometheus first activated the p99 rule (`pending`) | 17:20:07.263 |
| First sampled `firing` and Slack delivery counter advance | 17:20:25.862 |
| Last sampled resolve and Slack delivery counter advance | 17:22:56.189 |
| High load stopped | 17:22:59.111 |
| First post-load sample below threshold with sufficient traffic and no firing alert | 17:23:00.103 |
| Stable recovery window completed | 17:25:06.417 |

All 42,688 requests in the high-load interval returned HTTP 200. The five-second export reached 365.25 ms. Server p99 crossed its threshold more than once while load continued. After reducing traffic to one paced worker, p99 stayed below 158 ms throughout the populated recovery window. The last check measured 17.35 ms with about 167 successful requests in the one-minute window. See the [experiment log](high-p99-load.jsonl), [Prometheus FIRING screenshot](m4-06-prometheus-high-p99-firing.png) and [Slack final recovery capture](m4-08-slack-high-p99.png).
