# Milestone 4 monitoring delivery

This stack provisions Prometheus, Grafana, a broker health probe and Alertmanager. Prometheus scrapes the Coordinator and replica metrics listeners. The local broker probe checks TCP reachability, and the AWS probe checks the broker's private HTTP health listener.

## Local startup

From `infra/monitoring`, set `M4_RECEIVER_FILE` to the absolute path of a file outside the repository containing the Slack Incoming Webhook URL. The container must be able to read the file as UID 65534. Authorize the production webhook for `#capstone-alerts` in Slack. The webhook's channel is selected at authorization time. Use a separate test-channel webhook for local development, since Alertmanager can send notifications as soon as it observes down targets.

```sh
python3 write-targets.py targets
docker compose config --quiet
docker compose up -d
```

Open Grafana at `http://127.0.0.1:3000` and change its initial admin password. Prometheus is on loopback port 9090 and Alertmanager on loopback port 9093. The local target inventory uses `host.docker.internal`. Set the Coordinator metrics port to 9180 and each replica metrics port to its application port plus 1100. On Linux, the services must listen on an address reachable from the Docker bridge. A Kafka listener bound only to host loopback may need a bridge-reachable address for the TCP probe.

### Local Milestone 5 scaling

From the repository root, prepare an unused local state directory and set `REPAIR_SHARED_TOKEN` in the Coordinator and controller shells. Set `ARTIFACT_REVISION` to the revision of the local build. Start the existing local Kafka broker and create the three topics.

```bash
docker compose -f docker-compose.m3.yml up -d broker
bash scripts/create_m3_topics.sh docker-compose.m3.yml shard-1 shard-2 shard-3
run_dir="$(mktemp -d)"
python3 infra/monitoring/write-targets.py "$run_dir/targets" \
  --local-topology config/m5-topology.local.example.json
MONITORING_TARGETS_DIR="$run_dir/targets" ALERTMANAGER_CONFIG=./alertmanager.local.yml \
  M4_RECEIVER_FILE=./alertmanager.local.yml docker compose -f infra/monitoring/compose.yaml up -d
```

Run the Coordinator with `STORAGE_MODE=replicated`, `COORDINATOR_DB_PATH` pointing into the state directory, `REPLICA_TOPOLOGY_FILE=config/m5-topology.local.example.json`, `METRICS_HOST=0.0.0.0` and `METRICS_PORT=9180`. The local Alertmanager receiver keeps active alerts available through its HTTP API.

Start the existing broker health adapter in a separate local process with `BROKER_HEALTH_PORT=9190 .venv/bin/python -m kvstore.broker_health`. Prometheus probes the adapter from Docker. The adapter checks Kafka through the host's loopback listener on port 9092.

The controller owns the local replica processes and puts their SQLite files and logs in its state directory. Run one controller for the inventory. Supply `--low-requests-per-minute` with a safe measured two-shard request rate for the load mix, expressed per minute. Measure it during a fixed two-shard control using completed READ, CREATE, EXISTS and DELETE outcomes. Start with the same demand mix for the scale-in trial. The controller starts the third replica set after the scale-out decision. It keeps the set running until the Coordinator has completed reverse handoff and cleanup. Stopping the local controller ends its replica processes.

```bash
.venv/bin/python -m kvstore.local_scaling --state-dir "$run_dir/replicas" \
  --low-requests-per-minute "$low_requests_per_minute"
```

In a separate shell, give the read-only agent the same measured budget. It reads the last ten minutes and emits one JSON recommendation.

```bash
env -u REPAIR_SHARED_TOKEN .venv/bin/python -m kvstore.ops_agent \
  --low-requests-per-minute "$low_requests_per_minute"
```

The report includes the problem, likely cause, recommended action, rationale and verification step. It correlates active alert labels against current metrics in the same scope. It compares shard throughput, per-operation request shares and p99, 5xx rates, follower lag and leader key counts. A traffic concentration is reported when the shard sees at least 100 attempts in the trailing minute and its share is at least 1.5 times the equal-share baseline. Missing data appear as null. The report omits key shares during a handoff because leader counts can include copies on both ends.

The scaling dashboard plots serving shards, ready serving replicas, reachable local processes and broker, and migration phase. A full local join changes the reachable process count from 8 to 11. The separate EC2 count belongs to the final AWS test.

## AWS Academy

Dispatch **Deploy replicated store to AWS Academy** with `enable_m4_monitoring`, an existing `monitoring_key_name` in `us-east-1`, and the operator's IPv4 CIDR. Set the repository secret `M4_RECEIVER_URL` to the Slack Incoming Webhook URL authorized for `#capstone-alerts`. Use the existing temporary Academy credentials and M3 repair-token secret. CI copies the monitoring images and configuration through the existing private artifact bucket. The monitoring host uses the existing `myS3Role` instance profile to read those objects.

Once the stack deploys, use its `MonitoringPublicIp` output for an SSH tunnel:

```sh
ssh -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 -L 9093:127.0.0.1:9093 ec2-user@MONITORING_IP
```

The monitoring security group grants the operator SSH. The application security groups grant the monitoring host access to the Coordinator metrics port (9180), replica metrics ports (9181–9182), and the broker health port (9183). The broker health endpoint reports whether its local Kafka listener is reachable. The host uses public-subnet egress for package installation and HTTPS notification delivery. Check bootstrap with `sudo journalctl -u kvstore-monitoring-refresh`.

The template adds one `t3.small`, 12 GiB of gp2 and one public IPv4. This yields six instances, against the documented cap of nine. Using the unit rates from the M3 feasibility estimate, monitoring adds about $0.028/hour ($0.11 for four hours) and the combined six-host deployment is about $0.54 for four hours. These are planning figures before artifact storage, transfer and request charges. In a live lab, check remaining credit, available EC2 capacity, S3 access, private scrapes and HTTPS webhook receipt before recording successful verification.

## Metrics contract for instrumentation

The dashboard and rules refer to the metric names in `rules.yml` and `grafana/dashboards/store.json`. Request series use bounded `operation` and `outcome` labels. Discovery supplies `component` and replica identity labels. The Coordinator supplies `shard_id` for routed operations. The latency rule becomes active when calibration publishes per-operation threshold and sample-count series. Its one-minute rate window is an initial expression to revisit with the instrumented workload. Verify firing and resolved notifications at the configured receiver after instrumentation. Before instrumentation, node-down notifications can exercise the delivery path.

The 5xx panel divides the error request rate by the total request rate over the same minute. It shows 0% when requests were observed and none were 5xx. An idle group has a gap. The axis uses a fraction from 0 to 1 and displays it as 0–100%.

**Coordinator latency** shows successful READ and CREATE p50, p95 and p99 by shard, in milliseconds. Each READ/CREATE pair uses the same soft axis maximum so spikes can extend the scale. The p99 panels plot the calibrated server threshold from Prometheus whenever a threshold sample exists. The general latency panel includes Coordinator and replica operations across all recorded outcomes. Replication lag shows the 10-second condition used by its alert. Alert evaluation still uses the configured request, duration and backlog conditions.

**Coordinator throughput** groups the Coordinator's request rate by shard and operation. **Replica throughput** groups replica request rates by replica and operation. Both include all outcomes and use the same colors and line styles for the same operation. Their legends identify the shard or replica.

## Section 3 verification in one deployment

Use `METRICS_HOST=0.0.0.0` in the isolated development environment so Docker can scrape the metrics listeners. For the AWS deployment, the startup scripts set the metrics host and port. The application API and the metrics listener use different ports. The response header `X-Trace-ID` links Coordinator and replica JSON logs. Find the leader's `kafka_published` event with that trace ID, then use its `event_id` to find the follower's `kafka_apply` event and checkpoint position. Look for `repair_delivery` and `repair_applied` when a repair occurs.

### Baseline and calibration

With the Coordinator and the Prometheus SSH tunnel reachable, run the same four YCSB workloads used for M3. Use an isolated measurement interval for each run so the server counters describe the same traffic as the YCSB client.

```sh
python3 benchmark/ycsb/run_comparison_suite.py --milestone 4 \
  --url http://COORDINATOR:8080 --prometheus-url http://127.0.0.1:9090 \
  --experiment-id M4_SESSION_ID
```

The runner stores client outcomes, p50/p95/p99 and SLO results alongside before/after Prometheus counters, per-shard server percentiles and one-minute calibration windows. Keep the YAML/JSON output, benchmark workload files and the active session interval. To measure client availability during a separate fault exercise, run `benchmark/ycsb/availability_probe.py --url http://COORDINATOR:8080 --seconds 180 --output availability.jsonl` from outside the Coordinator before injecting the fault. Its final read and write totals include timeouts and connection failures. Keep the probe interval and fault timestamps with the JSONL. Pause independent probing during the YCSB measured phases.

Run `python3 infra/monitoring/calibrate-latency.py --output /tmp/latency-thresholds.yml PATH_TO_SERVER_MEASUREMENTS.json ...` using the healthy baseline runs. The calibration uses the highest measured p99 per operation among one-minute per-shard windows with at least 100 successful requests, plus 25% headroom rounded up to a millisecond. The high-p99 condition must persist for 15 seconds. Record the thresholds and the evidence files used. Install the generated file as `/opt/kvstore-monitoring/latency-thresholds.yml` on the monitoring host and recreate the Prometheus container to reload the bind mount, using the same receiver-file environment setting as bootstrap. Retain the baseline values when increasing the load to exercise the alert. Confirm firing and recovery at the receiver.

### Fault exercise and alert receipt

- Stop replica host C during the active session and record when the fault was injected, Prometheus marked the target down, quorum became unavailable and Slack received the notification. Verify strict reads return 503 and CREATE can succeed while both leaders and Kafka are reachable. Restart C and check follower catch-up, restored strict reads and the resolved notification before tearing down the stack.
- To exercise replication lag independently, create `/run/kvstore-pause-shard-1-follower-2` on host C, write to shard 1, then watch backlog and the age of the oldest unapplied event. The marker pauses continuous application while the metrics listener stays alive. Leave it in place until the lag rule fires, then remove it and verify backlog and lag return to zero and Slack receives the resolution.
- Save the notification times for node loss, high server p99 and follower lag in `#capstone-alerts`. All three exercises run against the current deployment.

Use one absolute range for the related Grafana panels in each exercise. Start before injection and include the confirmed recovery. Archive the Prometheus range responses and the UTC event timestamps. The session's dashboard export can carry those timestamps as annotations so the version used in the report remains reproducible.

Run the deterministic rule checks locally with `promtool test rules infra/monitoring/rules.test.yml`. They exercise firing and recovery, including an unavailable lag sample and a sparse high-p99 series.
