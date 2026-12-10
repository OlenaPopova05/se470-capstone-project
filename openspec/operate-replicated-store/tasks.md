# Implementation Tasks — Milestone 4

## 1. Specification and delivery preparation

- [x] Review the four accepted ADRs and this OpenSpec before application work.
- [x] Before changing handlers, update the internal OpenAPI read/repair contract for the original timestamp and integrity failures. Verify the existing external record contract.
- [x] Prepare local startup and the CloudFormation/CI delivery path for the monitoring host, private scrape endpoints, dashboard, rules and alert receiver.
- [x] Verify monitoring containers start locally and load their provisioned configuration.
- [x] Check Academy access, resource offerings and supported authorization checks without deploying. See the [Academy verification evidence](academy-verification.md).

## 2. Record conflict resolution

- [x] Initialize a fresh M4 schema. Persist the original leader timestamp with active values (including JSON null) and tombstones.
- [x] Verify locally within one deployment that the Coordinator catalog persists after restart, the leader reconciles an uncertain publication, and a follower catches up from its saved checkpoint after writes during its outage. Verify full replay after follower database loss and explicit failure if required history is missing.
- [x] Apply the common LWW comparison to replay, quorum reads, repair scheduling and conditional repair. Preserve the original event across retries.
- [x] Exercise both arrival orders, timestamp/UUID ties, clock rollback, corrupt identities, deletion and recreation. Verify atomic checkpoint advancement and repair followed by replay.

## 3. Observability, SLOs and alerts

- [x] Instrument Coordinator REST requests and replica operations, including failures, and add trace-linked JSON logs for fan-out, repair, Kafka publication and consumption. Verify request correlation and metric label bounds locally. MCP trace propagation is verified with the adapter in Section 4.
- [x] Provision the dashboard for cluster health, quorum, p50/p95/p99, ops/s, error rates, lag in events and seconds, shard size/traffic and repair outcomes. Check sparse, missing and idle observations locally.
- [x] Smoke-test the benchmark capture and recovery paths in one local deployment. See the [local observability evidence](../../docs/evidence/m4-observability-local-20261208.md).
- [x] Create and preload fresh YCSB tables as required by each scenario. Run the four M3 workloads on M4 under comparable conditions and capture client and server measurements simultaneously. Evaluate READ/CREATE targets per measured phase and availability by operation group over the active session. Retain counts, raw evidence and environment differences. See the [YCSB results](../../docs/evidence/m4-aws-20261210/benchmark-results.md) and [availability evidence](../../docs/evidence/m4-aws-20261210/host-c-results.md).
- [x] Calibrate the server p99 rule and demonstrate firing and recovery under load. Stop host C and record node/quorum detection times and continued write behavior, then restart C and verify catch-up and strict reads before teardown. Pause a follower under writes and verify the lag alert and catch-up. Record timings from injection through notification. See the [experiment evidence](../../docs/evidence/m4-aws-20261210/README.md).

- [x] Route node-down, high-p99 and replication-lag alerts to the configured receiver. Verify receipt of firing and resolved notifications for each rule. See the [Slack and Prometheus captures](../../docs/evidence/m4-aws-20261210/README.md#visual-evidence-checklist).

## 4. MCP access

- [x] Publish the four tool schemas, structured outcomes, payload limit and operator-owned per-table policy. Reuse Coordinator REST semantics and implement fail-closed checks before dispatch.
- [x] Propagate a valid trace ID from each dispatched MCP call to the Coordinator and correlate its outcome with the existing REST trace.
- [x] Verify table/key-specific DELETE confirmation in the bundled MCP client. Test forbidden access without upstream calls, ambiguous HEAD 404, active null, duplicate CREATE, uncertain writes and untrusted instructions in stored values. See the [local transcript](../../docs/evidence/m4-mcp-local-20261210.md).
- [x] Verify native Codex stdio discovery, EXISTS, CREATE, READ, per-table denial and trace correlation with its dedicated profile. Confirm DELETE is filtered in Codex and denied by the server for that profile. See the [Codex transcript](../../docs/evidence/m4-codex-mcp-local-20261210.md).
- [x] After deployment, register at least two demo tables through the Coordinator and seed the required test data. Demonstrate all four tools with a real client using different grants on those tables. Retain the [redacted AWS transcript](../../docs/evidence/m4-mcp-aws-20261210.md).

## 5. Hand-in

- [x] Deploy the full M4 stack in one AWS Academy session. Verify the live instance count, session cost when available, S3 artifact retrieval, private metrics and broker-health scrapes, and delivery to the alert receiver. Record the [live verification evidence](academy-verification.md).

- [x] Update the README with local/AWS startup, permissions, verification, recovery boundaries, teardown and changes since M3.
- [x] Save dashboard, alert delivery, MCP and benchmark evidence before tearing down the deployment at the end of the session. See the [verified evidence checklist](../../docs/evidence/m4-aws-20261210/README.md).
- [x] Prepare the ADR and implementation walkthroughs and working demo. Record the [AI architecture critique transcript and draft responses](../../docs/evidence/m4-design-review.md).
