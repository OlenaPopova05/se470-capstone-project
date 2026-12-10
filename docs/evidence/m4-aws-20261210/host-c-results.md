# Host C outage and recovery

The [Grafana capture](m4-03-grafana-host-c-recovery.png) and [Prometheus JSON](host-c-fault-prometheus-range.json) use 17:00:45–17:09:50 Kyiv time, with a five-second query step for the [CSV export](host-c-fault-prometheus-range.csv).

| Observed event | Kyiv time |
| --- | --- |
| EC2 stop requested | 17:02:48.453 |
| Both strict reads returned 503 | 17:02:53.682 |
| CREATE returned 201 during the outage | 17:02:53.953 |
| First Prometheus rule activation (`pending`) | 17:02:57.263 |
| First sampled Prometheus `firing` and Slack counter advance | 17:03:09.701 |
| Slack `FIRING` visible | 17:03 |
| EC2 stopped state confirmed | 17:03:19.257 |
| EC2 restart requested after visual evidence capture | 17:07:08.817 |
| Both strict reads returned 200 again | 17:07:41.027 |
| The record written during the outage was read back with the expected value | 17:07:41.272 |
| Slack counter advance for resolved notifications | 17:07:42.310 |
| Both followers reported zero backlog and lag | 17:07:45.107 |
| Prometheus node-down and quorum rules confirmed inactive | 17:07:45.347 |
| Slack `RESOLVED` visible in the capture | By 17:08:25 |

The external availability probe spanned the healthy, outage and recovery phases. It recorded 252/526 contract-correct reads and 526/526 contract-correct creates. Combined with the measured YCSB phases, the sampled read availability was 24,722/24,996 (98.90%, below the 99% objective), and sampled create availability was 16,056/16,056 (100%). The outage was held while the operator collected the `FIRING` screenshot. See the [probe JSONL](host-c-availability.jsonl), [SLO totals](availability-summary.json), [structured experiment log](host-c-fault.jsonl) and [Slack capture](m4-07-slack-node-down.png).
