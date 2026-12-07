## ADDED Requirements

### Requirement: Operation metrics and shard distribution

The system SHALL expose request counts, outcomes, throughput and duration histograms for the Coordinator and each shard replica. Grafana SHALL show p50, p95 and p99 by operation, external load per logical shard, active key and tombstone counts from one leader per shard, expected and ready replicas, leader and broker health, quorum, replay lag and repair outcomes.

#### Scenario: One strict read

- **WHEN** one external READ succeeds with R=3
- **THEN** the Coordinator counts one READ and the owning shard records three internal replica reads. Each layer reports its own latency and error rate.

#### Scenario: One leader is unreachable

- **WHEN** the leader cannot supply its active key and tombstone counts
- **THEN** the dashboard identifies the affected shard and displays its size as unknown. Healthy shard sizes remain available.

### Requirement: Traceable requests

Structured logs SHALL correlate MCP/REST ingress, HTTP requests to replicas, background repair and asynchronous log application. Logs SHALL carry bounded operational context, trace or linked event identity and outcome. Record values and secrets SHALL be excluded.

#### Scenario: Follow a write through replay

- **WHEN** a CREATE is accepted and its event is later applied on a follower
- **THEN** the operator can follow the request trace to the leader's event ID and locate that event's shard, partition, offset and follower outcome after replay.

### Requirement: Failure and lag alerts

Prometheus SHALL evaluate expected target availability, quorum state, high server p99 and replication lag. Alertmanager SHALL route all three alert types to a configured receiver. The operator SHALL verify receipt of firing and resolved notifications for each rule. Scrape targets every 5 seconds and require 10 seconds of continuous target loss for a node-down alert. The high-latency rule SHALL use the measured server threshold, window and minimum sample count specified by the calibration procedure.

#### Scenario: Shared replica host fails

- **WHEN** host C stops during strict reads and both leaders and Kafka remain available
- **THEN** monitoring identifies the lost replicas and read-quorum impact on both shards, shows write results separately and records the actual detection and notification times. Recovery clears the condition.

#### Scenario: Delayed follower and idle follower

- **WHEN** a follower has positive backlog and its oldest unapplied event exceeds 10 seconds of age continuously for 15 seconds
- **THEN** an alert identifies the shard and follower. A caught-up idle follower reports zero seconds. Unavailable observations show unknown.

#### Scenario: Sustained server latency

- **WHEN** server p99 exceeds the calibrated threshold over a sufficiently populated evaluation window and later returns to normal
- **THEN** the operator receives a firing and recovery notification identifying the operation and affected scope. Sparse traffic alone does not trigger the percentile alarm.
