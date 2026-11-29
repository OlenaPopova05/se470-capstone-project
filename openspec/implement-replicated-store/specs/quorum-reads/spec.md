## ADDED Requirements

### Requirement: Version-aware quorum result

The default read configuration SHALL be N = 3, W = 1, R = 3. For GET and HEAD, the Coordinator SHALL request versioned state from all three replicas of the owning logical shard in parallel and wait for three valid responses. Internal responses SHALL distinguish an active record, a versioned tombstone, and no known state. The Coordinator SHALL return the highest valid version regardless of replica role. A highest-version tombstone or three no-state responses SHALL produce the existing external not-found behavior; an active JSON `null` SHALL remain an existing record. Equal-version conflicting states SHALL produce an explicit error rather than an arbitrary winner.

#### Scenario: Follower is ahead of leader
- **WHEN** a follower has applied a Kafka event that the leader has published but not yet applied locally
- **THEN** a successful strict read may return the follower's newer version.

#### Scenario: Tombstone outranks stale value
- **WHEN** one replica returns a newer tombstone and others return older active values
- **THEN** GET and HEAD report the record absent.

#### Scenario: One replica is unavailable
- **WHEN** the requested R = 3 read cannot obtain three valid responses by its deadline
- **THEN** the Coordinator returns `503` and does not silently use R = 2.

### Requirement: Configurable weaker read modes and balanced selection

The deployment SHALL allow R = 1 and R = 2 as explicitly weaker read modes while keeping W = 1 and the same logical shard owner. For R = 1 the Coordinator SHALL rotate eligible replica selection; for R = 2 it SHALL rotate eligible replica pairs. R = 3 SHALL query all three. A request SHALL receive the configured number of valid responses or fail explicitly. R = 1 and R = 2 MAY return stale state, and R = 1 SHALL NOT trigger divergence-based repair because it has no comparison evidence.

#### Scenario: Rotate R = 2 reads
- **WHEN** three replicas are ready and multiple R = 2 reads target the same logical shard
- **THEN** the selected pairs rotate so no replica is permanently excluded.

#### Scenario: R = 2 with one unavailable replica
- **WHEN** exactly two replicas are ready
- **THEN** an R = 2 read may use those two without lowering the configured quorum.

### Requirement: Best-effort asynchronous Read Repair

After a successful R = 2 or R = 3 read, the Coordinator SHALL attempt to enqueue a repair for a responding, ready follower with an older version or no known state. It SHALL return the selected client result without waiting for repair. Only followers SHALL accept a direct internal repair, and the endpoint SHALL accept only Coordinator-authorized requests. The copied state SHALL retain version, event ID, value, and deletion flag; the follower SHALL compare and apply it atomically with local writes. A repair SHALL publish no Kafka event and SHALL NOT advance the Kafka checkpoint. The queue SHALL be bounded; a dropped or failed task SHALL not turn a successful read into a failure.

#### Scenario: Repair followed by ordinary replay
- **WHEN** a follower is directly repaired to a newer version before consuming its corresponding Kafka event
- **THEN** the later event is treated idempotently and its normal log processing advances the local checkpoint.

#### Scenario: Repair queue is full
- **WHEN** a successful read detects a stale follower but the repair queue has no capacity
- **THEN** the read still returns its selected result and the dropped repair is observable for diagnosis.

#### Scenario: Leader appears stale
- **WHEN** a follower supplies the highest version and the leader returns an older version
- **THEN** the Coordinator does not directly repair the leader; leader reconciliation uses Kafka.
