# Design for Milestone 4 — Operate the Replicated Store

## Deployment and measurement

Extend the [M3 application stack](../../infra/application/application-m3.yaml) with one session-scoped monitoring EC2 host. Deliver pinned monitoring artifacts and provisioned dashboard/rules through the existing S3 path. Restrict scrape listeners to the monitoring security group, dashboard access to the operator, and the alert receiver to its sender. Keep administrative and mutation endpoints outside monitoring ingress. Verify that Alertmanager can reach the configured receiver in the Academy lab.

Instrument the Coordinator at the external request boundary, including failed requests. Instrument each replica process at its internal operation boundary. Use route templates and bounded outcome classes. Separate user record operations from health, registration, repair and monitoring traffic. Derive percentiles from histograms with buckets near the thresholds. Supply one traffic and size series per logical shard for M5. Avoid counting all SQLite rows on each request.

Use the configured topology as inventory so an absent process still appears. Sample Kafka watermarks and SQLite checkpoints outside the request path. For a positive backlog, inspect the event at the follower's next offset and compare its original UTC timestamp to observation time. Record sampling or clock anomalies as unknown. Replicas may expose cached observations over their private metrics listener. An idle, caught-up follower has zero lag. The broker reachability check must observe the broker itself.

Propagate a validated trace ID or generate one at ingress. Copy it on HTTP fan-out and asynchronous repair work. Log the link from trace ID to event ID on the write path and from event ID to topic, partition and offset on replay. This keeps existing Kafka event payloads replayable. Alertmanager sends firing and resolved notifications for node loss, high p99 and follower lag to the configured receiver. The [SLO ADR](../../docs/adr/milestone-4/service-level-objectives.md) separates client measurements, initial alert timings and the server threshold to calibrate.

## LWW and recovery within a deployment

Persist the original timestamp beside version, event ID, value and deletion flag. Carry these fields in versioned internal reads and repair requests. Compare the full ordering tuple defined in the [LWW ADR](../../docs/adr/milestone-4/last-write-wins.md) anywhere M3 currently compares only integer versions, including the Coordinator's repair scheduling predicate. Unknown state has no ordering metadata. Use the existing atomic transaction for state plus replay checkpoint. Keep repair conditional and atomic against concurrent replay.

At the start of each Academy session, provision the infrastructure and start the application with an empty Coordinator catalog, fresh replica databases and empty shard logs. Initialize the M4 schema before serving requests. On a restart within this deployment, reopen the existing SQLite state. The Coordinator reloads its catalog, the leader reconciles any pending publication, and each follower resumes at its durable next offset and catches up before becoming ready. A follower that loses its local database can rebuild from the complete retained shard history. Missing required history keeps it unavailable.

## MCP authorization and errors

One trusted local client launches the adapter using stdio and operator-owned configuration. Use a fixed Coordinator base URL and four fixed REST routes/methods derived from the tool and validated path components. A table grant applies to every key in that table. After deployment, the operator registers the demo tables through the Coordinator and seeds the records needed for the access tests. The MCP profile grants different operations on those tables. The adapter has no need for AWS credentials or the internal repair token.

Success and error responses retain useful distinctions from the Coordinator. Surface invalid arguments, forbidden access, missing data, conflicts, unavailable reads and uncertain writes. Return structured data for values, including JSON null. A confirmed deletion applies to one exact tool call. Client approval and server policy are independent requirements. The [MCP ADR](../../docs/adr/milestone-4/mcp-access.md) defines the trust boundary and the existing HEAD limitation.

## Delivery

The [monitoring delivery guide](../../infra/monitoring/README.md) covers local startup and the AWS deployment workflow. Demonstrate monitoring in AWS Academy with the six-host layout and MCP with one actual local client. Capture dashboard, alert delivery, MCP and benchmark evidence during an active session, then tear down session compute. See the [M3 feasibility review](../implement-replicated-store/feasibility.md) and the [M4 tasks](tasks.md).
