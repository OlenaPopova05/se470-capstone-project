## ADDED Requirements

### Requirement: Client latency by operation

The M4 evaluation SHALL reproduce the [M3 comparison workload](../../../../benchmark/ycsb/results-comparison/compare-20261205/comparison.md) with four threads, comparable client placement and R=3. Over each complete measured phase the objective SHALL be at least 99% of successful READs within 200 ms and at least 99% of successful CREATEs within 250 ms, evaluated separately.

#### Scenario: Balanced workload

- **WHEN** YCSB measures READ and INSERT in the same phase
- **THEN** the report gives each operation's sample count, client p99 and pass/fail against its target, excluding warm-up and preload. It reports errors separately and identifies an empty sample as unevaluated.

### Requirement: Session availability and calibration

An independent client or probe SHALL count contract-correct responses divided by valid attempts, separately for reads and writes. Each group has a 99% objective over the declared active test session. Client timeouts, connection failures and 5xx SHALL count against the objective. System-side percentiles SHALL be calibrated from simultaneous server histograms before the high-p99 alert is accepted.

#### Scenario: Coordinator stops during a session

- **WHEN** external requests cannot connect to the Coordinator
- **THEN** those attempts count as failures. The report gives both denominators and marks fault-injection intervals. Planned lab-off time is outside the session.

#### Scenario: Client and server observe different tails

- **WHEN** YCSB and Coordinator histograms measure the same run
- **THEN** the evidence records both boundaries and justifies a server alert threshold, window and minimum count by operation. The client targets remain independently evaluable.
