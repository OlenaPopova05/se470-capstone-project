# Follower pause and catch-up

The operator paused consumption on `shard-1-follower-2`. Eight writes were acknowledged on shard 1 while its follower stayed reachable. The follower reported a backlog of eight and the oldest unapplied event crossed the 10-second threshold. Prometheus fired for the affected follower. The operator held the pause until the [Prometheus screenshot](m4-06-prometheus-replication-lag-firing.png) was captured.

| Observed event | Kyiv time |
| --- | --- |
| Follower paused | 17:11:31.327 |
| Prometheus rule activation (`pending`) | 17:11:47.263 |
| Experiment first observed `firing` | 17:12:02.997 |
| First sampled Slack counter advance | 17:12:07.354 |
| Follower resumed | 17:13:23.463 |
| Prometheus inactive and Slack counter advanced again | 17:13:34.736 |
| Zero lag and zero backlog confirmed | 17:13:34.982 |
| Temporary private SSH rule removed | 17:13:36.781 |

The follower applied eight consecutive Kafka offsets, 26,506 through 26,513, after resuming. See the [experiment JSONL](replication-lag-fault.jsonl), [follower apply logs](follower-kafka-apply.jsonl) and [alert transitions](prometheus-alert-transitions.csv).

The shared Grafana and Prometheus range is 17:09:30–17:15:35 Kyiv time. The five-second Prometheus export recorded a peak lag of 110.37 seconds before it returned to zero. The [Grafana screenshot](m4-04-grafana-replication-lag.png), [Slack FIRING and RESOLVED](m4-09-slack-replication-lag.png), [range JSON](replication-lag-fault-prometheus-range.json) and [range CSV](replication-lag-fault-prometheus-range.csv) preserve the observations.
