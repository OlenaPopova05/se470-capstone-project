# Implementation Tasks — Milestone 3

Complete these groups in order. Each group should leave a reviewable behavior before moving to the next; check a task only after its implementation and verification exist.

## 1. Specification and feasibility, before code

- [x] Review this OpenSpec change against all accepted M3 ADRs and the M2 external API; resolve the internal registration access gap in the documents before implementing it.
- [x] Update `openapi.yaml` for versioned internal replica reads, registration/readiness, internal repair, configurable read-mode documentation, and explicit write/quorum failure responses. Keep external CRUD success semantics.
- [x] Review documented AWS Academy limits, user-reported balance, M2 delivery evidence, root-volume behavior, network paths, and estimated cost; record the initial physical placement and open risks in `feasibility.md`.
- [x] Commit the M3 OpenSpec and ADRs before M3 application code so the specification-first order is visible in Git history.

## 2. Durable local state and stable ownership

- [x] Add independent SQLite record stores for leaders and followers with WAL, FULL synchronization, versions, event IDs, tombstones, and atomic local checkpoints.
- [x] Persist Coordinator table definitions in SQLite before acknowledging registration; reload them on restart and fail readiness on an unusable expected catalog.
- [x] Load static topology with one leader and two followers for each logical shard from deployment configuration; reconstruct the unchanged M2 ring from logical shard IDs.
- [x] Add validated periodic replica registration and separate liveness/readiness checks without remapping keys when a replica is unavailable.
- [x] Verify the M2 external API still handles create-only PUT, JSON `null`, missing tables and records, HEAD, and idempotent DELETE correctly.

## 3. Kafka log and leader write path

- [x] Provide a reproducible local single-broker Kafka setup and create one single-partition `{shard_id}.events` topic per logical shard with the accepted retention and producer settings.
- [x] Implement and validate the versioned JSON event schema and length-prefixed record message key.
- [x] Serialize leader writes per logical shard, publish Kafka first, then durably apply and checkpoint in SQLite before returning success; do not wait for followers.
- [x] Handle publication timeouts and uncertain outcomes without reusing an event ID or version; replay published but locally unapplied events before accepting further writes.
- [x] Verify duplicate internal sends, concurrent client requests, Kafka unavailability, and the point at which success is returned.

## 4. Follower consumption and recovery

- [x] Give each follower a stable independent consumer group and sequentially apply only its logical shard's log with version and event-ID checks.
- [x] Atomically advance local checkpoints for valid applied, duplicate, and outdated events; stop and surface an invalid event or same-version conflict without advancing the checkpoint.
- [x] Implement startup validation and a fixed end-offset catch-up target before READY; make the leader reconcile before writes.
- [x] Verify restart resumes from the local checkpoint and replays only the missing offset range; also verify full replay after local database loss, explicit failure when required Kafka history is missing, and correct behavior when a follower lags.
- [x] Verify permanent tombstones, repeated DELETE, recreation, and no resurrection by an older event.

## 5. Quorum reads and Read Repair

- [x] Add internal versioned read and EXISTS responses that distinguish active state, tombstone, and no known state.
- [x] Implement default parallel R = 3 reads from all three replicas, highest-version selection, equal-version conflict detection, and explicit failure when fewer than three valid responses arrive; verify R + W > N for N = 3, W = 1, R = 3.
- [x] Add configurable R = 1 and R = 2 modes with round-robin replica or pair selection and clear weaker-consistency documentation; verify repeated reads distribute evenly across all eligible replicas.
- [x] Add a bounded asynchronous repair queue and internal follower-only repair endpoint with atomic version checks and no Kafka checkpoint change.
- [x] Verify reads during follower lag and outage, an ahead-of-leader follower, `null` values, tombstones, queue overflow, and repair followed by ordinary Kafka replay.

## 6. AWS delivery and hand-in

- [ ] Extend CloudFormation and the CI/CD workflow for the chosen replica placement, private Kafka connectivity, native process services, persistent application directories across updates, and appropriate health checks.
- [ ] Deploy in AWS Academy and demonstrate two logical shards with three ready replicas each, write routing, read distribution, follower restart and offset replay, and explicit quorum failure.
- [ ] Run YCSB with the saved M2 workload under comparable conditions; retain raw output, environment details, throughput, p95, p99, and an explained M2/M3 comparison.
- [ ] Update README with local and AWS startup, verification commands, what changed since M2, failure semantics, and benchmark reproduction.
- [ ] Record an AI architecture critique, accept or reject two or three points with reasons, and prepare the ADR/implementation/benchmark defense walkthrough.
