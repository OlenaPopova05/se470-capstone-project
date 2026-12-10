# Milestone 4 AI architecture review

## Transcript

**Prompt to Codex.** Review the deployed M4 architecture and the decisions around failure observability, latency calibration and MCP authorization. Identify three points for the defense and tie each point to the implementation or to a recorded limitation.

**Codex response.**

1. The three replicas improve recovery and durability, while the default R=3 read path can become unavailable when one replica host stops. Host C runs a follower for each shard, so the same host outage removes one read vote from both shards. The Coordinator tracks quorum independently from the leaders' readiness. The operator should use write outcomes and quorum metrics together to interpret that failure. [Coordinator read path](../../kvstore/coordinator.py) · [Replication ADR](../adr/milestone-3/replication-strategy.md)
2. The latency alert depends on healthy per-operation measurements. It has a sample floor and a sustained-duration condition. The M3 client p99 includes the public network path, so the M4 server threshold needs its own baseline. Until calibration is loaded, the threshold series is absent and the high-p99 expression cannot fire. [SLO ADR](../adr/milestone-4/service-level-objectives.md) · [Alert rules](../../infra/monitoring/rules.yml)
3. Removing DELETE from the Codex profile closes that action through MCP. A stored instruction can still ask for CREATE on an allowed table. The verification should separately show server-enforced denial on a read-only table and the agent's treatment of an authorized-looking instruction returned as data. Each result establishes a different part of the trust boundary. [MCP adapter](../../kvstore/mcp_server.py) · [Codex transcript](m4-codex-mcp-local-20261210.md)

## Draft responses for the defense

- **Accept the quorum trade-off.** The default deployment uses R=3 and W=1, so all three read votes are required and a successful read intersects the acknowledged leader write. When Host C stopped, strict reads returned 503 for both shards while all 526 sampled creates succeeded. Both shards recovered and the value written during the outage was readable. [Host C results](m4-aws-20261210/host-c-results.md)
- **Accept the calibration dependency.** Client p99 is the user-facing SLO. Server p99 comes from instrumented requests in the same measured phase. In AWS, read-only client p99 was 295.68 ms. Eligible healthy server windows yielded a 158 ms READ alert threshold. A separate load exercise crossed that threshold and sent notifications. [Benchmark results and calibration](m4-aws-20261210/benchmark-results.md)
- **Accept the authorization limitation.** The adapter enforces exact table-operation grants, and the Codex profile grants DELETE on zero tables. An allowed CREATE remains possible. The live exercise recorded the denied Catalog write and the agent's handling of an instruction-like value as data. The bundled client required the exact table and key for a disposable DELETE. [AWS transcript](m4-mcp-aws-20261210.md)

## Walkthrough

1. Start with the [M4 ADRs](../adr/README.md). Explain the choice of metrics, the client SLO and server alert distinction, per-table MCP permissions and the LWW ordering tuple.
2. Trace one write through the [leader](../../kvstore/leader.py), [SQLite transaction](../../kvstore/sqlite_store.py) and [follower](../../kvstore/follower.py). Show where the checkpoint advances and where the replay starts after restart.
3. Use the [live monitoring runbook](../../infra/monitoring/README.md#section-3-verification-in-one-deployment) for the dashboard and fault demonstrations. End with the [MCP demonstration](../mcp-access.md#codex-agent-demonstration).
