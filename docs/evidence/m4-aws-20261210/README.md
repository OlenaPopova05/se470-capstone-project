# Milestone 4 Academy evidence — 2026-12-10

Report times in Kyiv time (UTC+2) and retain machine-readable timestamps in UTC. Save screenshots in this directory. Capture only the relevant dashboard, alert or tool output. Keep SSH keys, credentials, webhook URLs and unrelated private messages out of the evidence.

For each fault exercise, use the same absolute Grafana interval for every related panel. Start two minutes before injection and end two minutes after confirmed recovery. Keep the Prometheus range response for that interval at five-second resolution and retain the original experiment timestamps for phase annotation.

## Visual evidence checklist

| Status | File | Capture |
| --- | --- | --- |
| Verified | [Grafana health and traffic](m4-01-grafana-healthy-load1.png), [latency and replication](m4-01-grafana-healthy-load2.png) | Both views use 16:08:52–16:23:52 Kyiv time, spanning measured insert-only and subsequent warm-up and preload traffic. Both shards show three ready replicas and follower backlog and lag stay at zero. The first image also shows the corrected 0–100% 5xx axis alongside observed request traffic. |
| Verified | [Prometheus targets](m4-02-prometheus-targets-up.png) | All eight scrape targets are UP, including the Kafka probe target and all seven application targets. |
| Verified | [Grafana Host C recovery](m4-03-grafana-host-c-recovery.png) | From 17:00:45 to 17:09:50 Kyiv time, both Host C followers go down and come back. Both shards lose and regain read quorum, with actual event annotations. |
| Verified | [Grafana replication lag](m4-04-grafana-replication-lag.png) | In the shared 17:09:30–17:15:35 Kyiv time window, the selected follower's backlog grows to eight and lag passes the 10-second line. Both return to zero. |
| Verified | [Grafana high p99](m4-05-grafana-high-p99.png), [Prometheus firing](m4-06-prometheus-high-p99-firing.png) | 17:16:25–17:25:05 Kyiv time shows shard 1 READ p99 rising above the 158 ms calibrated server threshold and falling back below it. The screenshot also shows the 109 ms CREATE server threshold. |
| Verified | [Node-down details](m4-06-prometheus-node-down.png), [quorum details](m4-06-prometheus-alerts.png), [recovered rules](m4-06-prometheus-recovered.png) | Prometheus shows both Host C followers and both shard quorums in FIRING, then all four rules in INACTIVE after recovery. |
| Verified | [Slack firing and recovery](m4-07-slack-node-down.png), [initial Slack capture](m4-07-slack-node-down-firing.png) | Slack shows both node-down and both quorum notifications in FIRING at 17:03 Kyiv time, and their later RESOLVED messages. |
| Verified | [Slack high p99 and final recovery](m4-08-slack-high-p99.png), [intermediate alert states](m4-08-slack-high-p99-during-load.png) | Slack shows two FIRING and RESOLVED pairs for `StoreHighP99 READ shard-1`, including the final RESOLVED message. |
| Verified | [Slack replication lag](m4-09-slack-replication-lag.png), [Prometheus firing](m4-06-prometheus-replication-lag-firing.png) | Slack shows FIRING and RESOLVED for the same follower. Prometheus shows the firing state and threshold conditions. |
| Verified | [Codex desktop results](m4-10-codex-mcp.png), [original prompt](m4-10-codex-mcp-prompt.png) | The Codex chat shows CREATE with JSON null, EXISTS returning true, READ returning null and four trace IDs. It also shows a forbidden write to the read-only catalog and the agent quoting the stored instruction as data. |
| Verified | [Bundled MCP client DELETE](m4-11-mcp-delete-confirmation.png) | The terminal shows the exact table and key in the prompt, cancellation after `no`, and `deleted: true` after exact confirmation. A follow-up MCP EXISTS returned `false` for the same key. |

## Machine-readable evidence

- [YCSB experiment directory](../../../benchmark/ycsb/results-comparison/m4-aws-20261210) for measured phases as they complete.
- [Client SLO evaluation](benchmark-client-slo.csv) and [Coordinator latency per shard](benchmark-server-latency.csv) for completed measured phases. Empty latency fields indicate an operation without samples.
- [Benchmark conditions](benchmark-conditions.md) records the deployed revision and workload controls for comparison with M3.
- [Benchmark results and latency calibration](benchmark-results.md) reports the independent client SLO outcomes and the server thresholds verified on AWS.
- [Prometheus and Slack timeline](monitoring-timeline.jsonl) samples rule state, data-plane metrics and Alertmanager Slack delivery counters at five-second intervals while the SSH tunnel is open.
- [Prometheus alert transitions](prometheus-alert-transitions.csv) and [Slack counter transitions](slack-delivery-counter-transitions.csv) record first observation times. The channel screenshots establish Slack receipt.
- [Grafana 5xx panel verification](grafana-error-panel-verification.json) records the PromQL edge-case check, the configuration loaded by Grafana and the unchanged historical Prometheus sample.
- [Dashboard query verification](grafana-dashboard-historical-verification.json) and [historical range responses](grafana-dashboard-historical-measurements.json) cover all updated panels using pre-update measurements. The server threshold series is absent in this window because the measurements precede calibration.
- [Session dashboard JSON](grafana-session-dashboard.json) includes the [observed experiment annotations](grafana-experiment-annotations.json). The repository dashboard is the reusable layout for fresh deployments.
- [Host C results](host-c-results.md) links the exact experiment timestamps, client availability and Prometheus range data to the recovery screenshots.
- [Replication lag results](replication-lag-results.md) records the pause, rule activation, follower catch-up and the Kafka log evidence.
- [Server p99 results](high-p99-results.md) records the healthy baseline, sustained alert and populated recovery with the fixed server threshold.
- [Codex tool calls](codex-mcp-tools.json) preserves the native MCP calls and tool results against the AWS Coordinator.
- [Native Codex transcript](codex-mcp-transcript.txt) and [bundled client transcript](bundled-mcp-delete-transcript.txt) capture the actual tool outcomes and exact DELETE prompt. The [DELETE JSON](bundled-mcp-delete.json) includes the independent HEAD status after each confirmation attempt.
- [Coordinator structured logs](coordinator-trace-logs.jsonl) and [trace correlation](coordinator-trace-correlation.json) show the matching request outcomes for the four dispatched Codex calls.
- [AWS MCP transcript](../m4-mcp-aws-20261210.md) records live CRUD, grant checks and agent behavior.
- [Academy verification](../../../openspec/operate-replicated-store/academy-verification.md) records deployed inventory and platform checks.
- [Architecture critique transcript](../m4-design-review.md) includes draft defense responses.
