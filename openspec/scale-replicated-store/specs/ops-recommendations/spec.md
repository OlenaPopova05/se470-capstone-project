## ADDED Requirements

### Requirement: Explain a proposal from current evidence

The ops agent SHALL consume Alertmanager alerts and fresh Prometheus observations of latency, request counts, errors, replica readiness, quorum, lag, membership and migration phase. It SHALL propose one of `scale_up`, `scale_down`, `rebalance` or `hold` and identify the scope, observation window, measured evidence and reason. It SHALL distinguish actionable load from a failure or missing evidence.

The report SHALL include the observed problem, a qualified likely cause when supported, the recommended action, its rationale and a verification step. The agent SHALL compare traffic and error rates across serving shards, consider leader key and tombstone counts when available, and correlate active alerts with current readings for their scope. Missing or ambiguous metrics SHALL remain unknown. Key counts during a handoff SHALL NOT be used to infer settled imbalance.

#### Scenario: Load and failure produce different proposals

- **WHEN** sustained eligible high p99 occurs on a healthy two-shard cluster, then a separate observation shows the Host C quorum-loss pattern
- **THEN** the first proposal recommends scaling up with the observed p99, count and duration. The second recommends holding and explains which quorum requires recovery.

#### Scenario: Cooling or pending data movement

- **WHEN** a healthy three-shard cluster satisfies the scale-in window, or a prepared membership change awaits transfer of changed-owner keys
- **THEN** the agent proposes scale-down or rebalance respectively and identifies the qualifying window or pending handoff. An already progressing handoff leads to hold.

#### Scenario: A high-p99 alert overlaps with a replica incident

- **WHEN** one shard carries concentrated traffic and reports high p99, but current quorum or lag observations confirm an active replica alert
- **THEN** the recommendation prioritizes recovery and names the affected scope. It reports the traffic concentration separately and explains how to verify recovery before reconsidering capacity.

#### Scenario: A latency alert outlives the measured condition

- **WHEN** recent p99 and request counts for the alert scope show recovery or too few observations
- **THEN** the report distinguishes a recovered signal from unverified evidence and uses the current observations to recommend what to check next.

### Requirement: Read-only monitoring authority

The agent SHALL have access only to the monitoring inputs needed for its proposal. Agent output and alert text SHALL have no authority to execute a topology or infrastructure action, invoke record operations, change policy or grant permissions. The scaling controller SHALL continue to evaluate the approved policy independently.

#### Scenario: An annotation requests an action

- **WHEN** an alert annotation requests a host stop or the agent loses access to a required metric
- **THEN** the annotation cannot cause execution and missing evidence yields a hold with the missing input identified. The agent has no EC2, Coordinator mutation, repair or MCP record credentials.
