## ADDED Requirements

### Requirement: Deterministic per-key LWW

All M4 participants SHALL order distinct mutations of a key by (leader-assigned integer version, original UTC instant, canonical event UUID), taking the maximum. A known state outranks unknown. Timestamp and event ID SHALL travel with active values and permanent tombstones through SQLite, internal reads and repair. Reuse of the same event identity with inconsistent immutable fields in states being compared SHALL surface an integrity error.

#### Scenario: Two competing mutations arrive in opposite orders

- **WHEN** replicas receive distinct same-version mutations at different instants in opposite orders
- **THEN** both select the later instant. If the instants are equal, both select the larger canonical UUID. A higher version wins even if its clock timestamp is earlier.

#### Scenario: Delete competes with an active value

- **WHEN** a DELETE wins the ordering comparison against a PUT, including a PUT of JSON null
- **THEN** every read of the winning state sees absence and replay of the losing PUT leaves the tombstone in place. A later CREATE with a higher version can recreate the record.

### Requirement: Consistent replay, reads and repair

Leader and follower replay, quorum selection and follower repair SHALL use the same comparison. A valid applied, losing or duplicate Kafka entry SHALL advance the next-offset checkpoint atomically with its outcome. An integrity conflict SHALL stop that replay before checkpoint advancement. Direct repair SHALL preserve event metadata and leave the checkpoint unchanged.

#### Scenario: Equal-version follower loses a tie

- **WHEN** a successful multi-replica read finds a responding follower with the same version but a lower LWW tuple
- **THEN** the Coordinator selects the winner and can enqueue its state to that follower without waiting for repair. Concurrent replay and repair converge to the larger tuple in either order.

#### Scenario: Corrupt duplicate

- **WHEN** two compared states claim the same event ID but different content
- **THEN** quorum selection reports an integrity failure, replay rejects that entry, and repair cannot overwrite the stored state with the conflicting payload.

### Requirement: Persistence and recovery within the M4 deployment

A fresh deployment SHALL initialize empty SQLite databases and Kafka logs. During its lifetime, the Coordinator SHALL persist table definitions and replicas SHALL persist their record state, tombstones and replay checkpoints. Leader recovery SHALL reconcile pending publications using the original mutation identity before accepting writes.

#### Scenario: Follower restarts after missing writes

- **WHEN** a follower stops, the leader accepts a CREATE and a DELETE, and the follower restarts in the same deployment
- **THEN** the follower reopens its database and replays from its saved next offset to the captured startup end offset before becoming ready. Its local state includes the created value and the winning tombstone with their original LWW metadata.

#### Scenario: Follower loses local state

- **WHEN** a follower starts with an empty database in an existing M4 deployment
- **THEN** it rebuilds from the complete retained shard log before becoming ready. If required history is missing, it reports a recovery failure and remains unavailable.
