## ADDED Requirements

### Requirement: Reproducible replicated deployment

The repository SHALL provide local startup and CloudFormation-managed AWS Academy deployment for the Coordinator, at least two logical shards with three replicas each, and one persistent Kafka broker. In AWS, application replicas SHALL run as native EC2 processes with separate SQLite data directories. Replica and broker network access SHALL be private, and deployment updates SHALL preserve application data directories. The CI/CD workflow SHALL deploy both infrastructure and application changes. Physical placement SHALL respect the documented Academy instance, volume, and credit limits; the first deployment SHALL verify broker memory, disk, and connectivity before benchmarking.

#### Scenario: Local replication demo
- **WHEN** a reviewer follows the documented local startup and smoke-test steps
- **THEN** they can observe three registered replicas per logical shard, a successful write, and a version-aware read.

#### Scenario: AWS update
- **WHEN** the deployment workflow applies an application or infrastructure update
- **THEN** the resulting services remain verifiable and ordinary update does not erase existing SQLite state.

### Requirement: Kafka retention and durability configuration

The M3 broker SHALL run in single-node KRaft mode. Shard topics SHALL use replication factor 1, `min.insync.replicas=1`, `cleanup.policy=delete`, `retention.ms=-1`, and `retention.bytes=-1`. The leader producer SHALL use `acks=all`, idempotence, and compatible retry/in-flight settings. The documentation SHALL state that one broker is a single point of failure and unlimited retention can exhaust disk; neither broker ACK nor the broker's copy counts toward W = 1.

#### Scenario: Broker unavailable
- **WHEN** the broker cannot accept a write event
- **THEN** a new write cannot succeed, while already ready replicas may still serve a read if its configured quorum responds.

### Requirement: Comparable Milestone 3 benchmark and hand-in

The project SHALL retain a YCSB run of the replicated deployment using the saved M2 workload or explain each necessary difference. The comparison SHALL identify client and server environment, logical shard and replica counts, R mode, operation count, concurrency, throughput, p95, and p99 for load and read phases. The README SHALL explain startup, verification, changes since M2, failure semantics, and benchmark reproduction. The hand-in SHALL include an AI architecture critique and reasoned responses to two or three points.

#### Scenario: Review benchmark comparison
- **WHEN** a reviewer opens the M3 benchmark results
- **THEN** they can compare M3 throughput and tail latency with the saved M2 baseline and see any environment or consistency-mode differences.
