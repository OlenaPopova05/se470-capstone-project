# Milestone 4 monitoring delivery

This stack provisions Prometheus, Grafana, a broker health probe and Alertmanager. Application and broker listeners and calibration belong to later tasks. Until those listeners exist, Prometheus shows the application targets as down. The local broker probe can already measure TCP reachability.

## Local startup

From `infra/monitoring`, set `M4_RECEIVER_FILE` to the absolute path of a file outside the repository containing the Slack Incoming Webhook URL. The container must be able to read the file as UID 65534. Authorize the production webhook for `#capstone-alerts` in Slack. The webhook's channel is selected at authorization time. Use a separate test-channel webhook for local development, since Alertmanager can send notifications as soon as it observes down targets.

```sh
python3 write-targets.py targets
docker compose config --quiet
docker compose up -d
```

Open Grafana at `http://127.0.0.1:3000` and change its initial admin password. Prometheus is on loopback port 9090 and Alertmanager on loopback port 9093. The local target inventory uses `host.docker.internal`. Coordinator metrics are planned on port 9180, and replica metrics on ports 9181–9186 in shard and replica order. On Linux, the services must listen on an address reachable from the Docker bridge. A Kafka listener bound only to host loopback may need a bridge-reachable address for the TCP probe.

## AWS Academy

Dispatch **Deploy Milestone 3 to AWS Academy** with `enable_m4_monitoring`, an existing `monitoring_key_name` in `us-east-1`, and the operator's IPv4 CIDR. Set the repository secret `M4_RECEIVER_URL` to the Slack Incoming Webhook URL authorized for `#capstone-alerts`. Use the existing temporary Academy credentials and M3 repair-token secret. CI copies the monitoring images and configuration through the existing private artifact bucket. The monitoring host uses the existing `myS3Role` instance profile to read those objects.

Once the stack deploys, use its `MonitoringPublicIp` output for an SSH tunnel:

```sh
ssh -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 -L 9093:127.0.0.1:9093 ec2-user@MONITORING_IP
```

The monitoring security group grants the operator SSH. The application security groups grant the monitoring host access to the Coordinator metrics port (9180), replica metrics ports (9181–9182), and the broker health port (9183). The broker health endpoint will report whether its local Kafka listener is reachable. The host uses public-subnet egress for package installation and HTTPS notification delivery. Check bootstrap with `sudo journalctl -u kvstore-monitoring-refresh`.

The template adds one `t3.small`, 12 GiB of gp2 and one public IPv4. This yields six instances, against the documented cap of nine. Using the unit rates from the M3 feasibility estimate, monitoring adds about $0.028/hour ($0.11 for four hours) and the combined six-host deployment is about $0.54 for four hours. These are planning figures before artifact storage, transfer and request charges. In a live lab, check remaining credit, available EC2 capacity, S3 access, private scrapes and HTTPS webhook receipt before recording successful verification.

## Metrics contract for instrumentation

The dashboard and rules refer to the metric names in `rules.yml` and `grafana/dashboards/store.json`. Request series use bounded `operation` and `outcome` labels. Discovery supplies `component` and replica identity labels. The Coordinator supplies `shard_id` for routed operations. The latency rule becomes active when calibration publishes per-operation threshold and sample-count series. Its one-minute rate window is an initial expression to revisit with the instrumented workload. Verify firing and resolved notifications at the configured receiver after instrumentation. Before instrumentation, node-down notifications can exercise the delivery path.
