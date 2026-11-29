## ADDED Requirements

### Requirement: Independent durable replica state

Each leader and follower SHALL own an independent SQLite database containing record identity, JSON value, version, current event ID, deletion state, and a local Kafka checkpoint consisting of topic, partition, and next offset. Writer connections SHALL use WAL mode with `synchronous=FULL`. An event's record update and checkpoint advancement SHALL commit in one SQLite transaction. Kafka committed consumer-group offsets SHALL NOT override the local checkpoint.

#### Scenario: Event application crashes before commit
- **WHEN** a replica stops before its SQLite transaction commits
- **THEN** neither its record change nor its local checkpoint advancement is considered durable, and restart reprocesses the event.

#### Scenario: Duplicate event reaches the checkpoint
- **WHEN** a valid duplicate or outdated event is consumed
- **THEN** the record remains unchanged while the local checkpoint advances atomically past that log entry.

#### Scenario: Invalid event blocks progress
- **WHEN** an invalid event or same-version conflict is encountered
- **THEN** the replica leaves its checkpoint at the unprocessed event and becomes unavailable for normal routing until resolved.

### Requirement: Permanent versioned deletion

DELETE SHALL persist a versioned tombstone rather than erase all state. A repeated DELETE against an already absent key in a registered table SHALL preserve the external 204 response and publish a new tombstone version. A later CREATE SHALL receive a higher version and may replace the tombstone. A lower-version active value SHALL NOT resurrect a deleted record.

#### Scenario: Delete and recreate
- **WHEN** a key is created, deleted, and created again
- **THEN** the new active value has a version higher than the tombstone and is returned by version-aware reads.

#### Scenario: Old value arrives after deletion
- **WHEN** a replica receives an older active event after storing a newer tombstone
- **THEN** it keeps the tombstone and does not expose the old value.

### Requirement: Checkpoint-based restart and full replay

On startup a replica SHALL validate its local SQLite state, capture a fixed Kafka end-offset catch-up target, and replay from its local next-offset checkpoint until it reaches that target before becoming READY. A follower MAY continue to lag behind events published after that target while serving reads; continuous zero lag is not a readiness condition. The leader SHALL also reconcile uncertain publications and published-but-unapplied events before accepting writes. If local state is lost or unusable, the replica SHALL rebuild from the beginning of the required retained Kafka history and SHALL NOT start from an old consumer-group offset. A required event or offset that Kafka cannot supply SHALL cause an explicit recovery failure; complete broker data loss is outside automatic recovery.

#### Scenario: Follower restarts with intact database
- **WHEN** its local checkpoint precedes Kafka's captured end offset
- **THEN** it consumes only the missing range, reaches the target, and becomes eligible for reads.

#### Scenario: Replica loses its local database
- **WHEN** Kafka retains the complete required shard history
- **THEN** the replica reconstructs values, tombstones, versions, and checkpoint by replay before becoming ready.

#### Scenario: Required history has been lost
- **WHEN** full replay cannot retrieve events needed to rebuild state
- **THEN** the replica remains unready and reports an explicit recovery failure instead of serving an empty store.
