## ADDED Requirements

### Requirement: Per-shard ordered mutation log

Each logical shard SHALL have one Kafka topic named `{shard_id}.events` with one partition. The message key SHALL be the existing unambiguous length-prefixed UTF-8 encoding of `(table_name, key)`. The log SHALL order mutations within a logical shard but SHALL NOT claim a total order across different shards. Each follower SHALL consume the complete topic through its own stable consumer group.

#### Scenario: Two followers consume one mutation
- **WHEN** the leader publishes one valid mutation
- **THEN** both followers can consume it independently instead of sharing one consumer-group delivery.

### Requirement: Replayable versioned event

Each mutation event SHALL be JSON containing `schema_version`, UUID `event_id`, `shard_id`, `operation`, `table_name`, `key`, `value`, per-key integer `version`, and diagnostic UTC `timestamp`. A PUT SHALL carry the full resulting JSON value, including JSON `null` when supplied by the client. A DELETE SHALL carry `operation=DELETE` and a versioned deletion marker as a normal Kafka message. The operation SHALL determine deletion; the timestamp and Kafka offset SHALL NOT determine record version. Table registrations, reads, and replica membership SHALL NOT be published to shard topics.

#### Scenario: JSON null is stored
- **WHEN** a client creates a record with JSON `null`
- **THEN** the leader publishes a PUT event and followers retain an active record whose value is `null`.

#### Scenario: A deletion is published
- **WHEN** the leader accepts DELETE for a registered table
- **THEN** it publishes a versioned DELETE event rather than a Kafka-native null-valued compaction tombstone.

### Requirement: Kafka-first W = 1 write acknowledgement

For each logical shard, one active leader writer SHALL serialize validation, per-key version allocation, Kafka publication, durable local SQLite application, and checkpoint advancement. The first mutation of a key SHALL have version 1; every later distinct mutation, including DELETE and recreation, SHALL increment its version by one. Internal retries of the same mutation SHALL reuse its event ID, version, and payload. The leader SHALL return successful CREATE or DELETE only after confirmed Kafka publication and its own durable SQLite commit. It SHALL NOT wait for a follower acknowledgement or count a Kafka broker ACK as an application replica vote.

The leader SHALL durably retain the identity and payload of its single unresolved publication before sending it to Kafka. It SHALL clear this local recovery entry atomically when applying the event and advancing its checkpoint. On recovery, it SHALL replay available Kafka history first; if the event remains unresolved, it SHALL republish that same event and replay through its confirmed offset before allocating a new version. This recovery entry is not visible record state or a general mutation queue.

#### Scenario: Kafka publication fails
- **WHEN** Kafka cannot confirm a mutation before the write deadline
- **THEN** the write returns `503` with an error indicating that its outcome may be uncertain; no lower write condition is substituted.

#### Scenario: Event published but leader commit fails
- **WHEN** Kafka accepts an event and the leader cannot complete local persistence
- **THEN** the write does not report success and the leader replays that event before accepting another write or allocating a conflicting version.

#### Scenario: Uncertain publication outcome
- **WHEN** a producer request times out without a confirmed result
- **THEN** the leader preserves the mutation identity, blocks conflicting version allocation until reconciliation, and returns `503` without assuming rollback.

### Requirement: At-least-once idempotent application

Replicas SHALL compare each incoming event with the stored version, event ID, and logical content. A higher version SHALL replace older state; a valid duplicate or lower version SHALL not change newer state. A same-version event with conflicting identity or content SHALL raise an invariant error and stop normal processing of the affected stream. Client retries after a timeout SHALL NOT be promised exactly-once execution.

#### Scenario: Kafka redelivers an event
- **WHEN** the same valid event is consumed again
- **THEN** record state is unchanged and the replica can continue processing.

#### Scenario: Conflicting version arrives
- **WHEN** the same record version arrives with a different mutation identity or content
- **THEN** the replica does not choose one arbitrarily and exposes a processing error.
