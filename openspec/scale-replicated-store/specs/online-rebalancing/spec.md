## ADDED Requirements

### Requirement: Explicit generation and ownership

The Coordinator SHALL persist the active generation, target membership and progress of at most one change in its SQLite catalog. It SHALL reconstruct both rings with the existing hash, encoding and 100 virtual nodes per shard. Only configured, validated identities SHALL register. Client routing SHALL follow the committed ring until cutover.

#### Scenario: A staged replica becomes reachable

- **WHEN** a configured shard-3 replica registers while the target ring is being prepared
- **THEN** the Coordinator tracks its readiness. Requests for future shard-3 keys still go to their current owners. Loss of a heartbeat alone causes no remapping.

### Requirement: Selective transfer with replayable state

The migration job SHALL scan consistent source snapshots in bounded batches, transfer only keys with different old and target owners and replay their changes from each snapshot's matching next source offset. It SHALL journal imports on the destination using destination offsets, preserving the key, active value or tombstone, version, original UTC timestamp and event ID. Repeated delivery SHALL use the M4 ordering and integrity checks.

#### Scenario: Copy overlaps deletion and recreation

- **WHEN** a moving key is deleted and recreated after the snapshot and another moving key stays deleted
- **THEN** the destination retains the recreated value at its new version and the other key's winning tombstone. Replaying the snapshot or a duplicate change cannot overwrite either winner. Keys with unchanged owners generate no transfer.

#### Scenario: Conflicting identity or missing history

- **WHEN** the job encounters conflicting contents for the same event ID or cannot read the required source history
- **THEN** it reports the failure and does not commit the proposed generation or advance progress past an unverified change.

### Requirement: Single-writer cutover and continued reads

The old shard SHALL serve quorum READ and EXISTS and remain the sole client writer until cutover. The Coordinator SHALL queue new mutations for moving keys at the final barrier, drain earlier writes, reconcile uncertainties, and verify replay through a fixed boundary on all three destination replicas. It SHALL durably commit the target generation before dispatching queued writes to the new leader. Unaffected keys SHALL remain available throughout a healthy handoff.

#### Scenario: CREATE races with the final handoff

- **WHEN** a client creates a moving key during the write barrier and a concurrent read probes an existing moving key
- **THEN** the read can complete on the old quorum, the create is dispatched against only one authoritative leader, and subsequent operations preserve create-only and per-key version semantics.

#### Scenario: A destination follower falls behind

- **WHEN** any destination replica has not reached the verified import boundary or a source publication is unresolved
- **THEN** cutover waits, old-ring reads continue while their quorum is healthy, and queued writes receive a bounded wait with an outcome consistent with whether they were dispatched.

### Requirement: Restart and reverse handoff

On restart the Coordinator SHALL resume the durable generation and reconcile progress before accepting conflicting work. Removal SHALL perform the same selective handoff to surviving owners. Source retirement SHALL wait for old-generation reads to drain, remain safe under retries, recovery and later ownership changes, and preserve logical deletion history at the destination.

#### Scenario: Restart on either side of the commit

- **WHEN** the Coordinator restarts before cutover or after cutover but before cleanup
- **THEN** it resumes respectively with the old or new ring. Repeated import or cleanup preserves acknowledged values and tombstones. An uncertain write must be reconciled before the affected range changes owner.

#### Scenario: Remove then re-add shard 3

- **WHEN** shard-3 drains to the two surviving owners and is later added again, including after follower replay
- **THEN** retired copies do not reappear as owned records, delayed cleanup cannot remove newly owned data, and recreated keys continue from the preserved version. D stops only after reverse handoff and retirement.
