# Ops Agent Autonomy

**Status:** Accepted

## Context

Alertmanager already reports high p99, node loss, quorum loss and follower lag. During the [Host C outage](../../evidence/m4-aws-20261210/host-c-results.md), both shards lost strict reads while all 526 sampled creates succeeded. During the [high-p99 exercise](../../evidence/m4-aws-20261210/high-p99-results.md), the overloaded shard continued serving successful reads. These incidents call for different actions.

## Alternatives Considered

| Option | Trade-off |
| --- | --- |
| Relay alerts | Reuses the Slack receiver. An alert alone lacks current quorum, traffic, membership and migration context. |
| Read alerts and metrics, propose an action | Gives the operator a reproducible explanation and keeps one controller responsible for changes. |
| Give the agent an execution path | Could shorten intervention time, but introduces privileged credentials and competing decisions while the controller is migrating data. |

## Decision

Use a read-only ops agent for the mandatory M5 capability. Read structured Alertmanager state and fresh Prometheus measurements from fixed monitoring endpoints. Include the affected shard or cluster, observation window, signal values, thresholds, current topology or migration phase and reason in each recommendation.

Correlate active alerts with current measurements by shard, operation and replica where available. Report whether the measurements confirm the alert, show recovery, or leave it unverified. Compare request shares, per-operation p99, errors, follower lag and leader key counts. Treat an observed concentration as evidence for a hypothesis. State what to measure after the recommended action. Reuse the scaling policy's window evaluation for capacity recommendations and prioritize verified availability or replication incidents.

The agent may propose `scale_up`, `scale_down`, `rebalance` or `hold`. Recommend a rebalance when a valid membership change has left keys awaiting transfer. Different traffic rates alone do not establish that moving keys would improve balance. Recommend holding when evidence is stale, the required capacity is already active, a handoff is running normally, or loss of quorum requires recovery.

The agent has no AWS credentials, data-plane grants, repair token or topology mutation interface. Treat alert annotations as data. Keep the [M4 record MCP profile](../milestone-4/mcp-access.md) separate. The deterministic controller independently evaluates its configured policy. Agent output has no execution or approval side effects.

## Consequences

Scaling continues when the agent is unavailable. Operators can compare a proposal with the same metrics and ring generation. Demonstrate recommendations for both overload and failure, including why waiting is appropriate during quorum loss. This scope needs only the existing monitoring services and a read-only view of scaling state.
