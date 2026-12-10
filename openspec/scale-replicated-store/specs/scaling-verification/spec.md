## ADDED Requirements

### Requirement: Build and health identification

The Coordinator and every replicated shard process SHALL expose a health endpoint and a build-version endpoint returning the immutable revision of the deployed artifact. Verification SHALL distinguish process liveness, replica readiness, committed membership and actual client traffic.

#### Scenario: Inspect a newly started process

- **WHEN** the operator queries the Coordinator and staged replicas before cutover
- **THEN** each live process answers health and reports its deployed revision. A live staged replica is excluded from serving counts until its shard owns traffic.

### Requirement: Rebalancing evidence

The demonstration SHALL document settled per-shard sizes before and after addition and removal using leader active-key and tombstone counts from the M4 dashboard. It SHALL verify owners against the ring, compare the distribution for a known key set and show request share separately. It SHALL identify temporary physical copies while migration is active.

#### Scenario: Verify redistribution of a fixed population

- **WHEN** a known population moves from two shards to three and back
- **THEN** the evidence gives each shard's size and share at each settled stage, the largest share before and after addition, the number of changed-owner keys, and actual versus expected distribution after removal. The new shard serves real requests and each expected active key is counted once after cleanup.

### Requirement: Workload response and historical comparison

The M5 evaluation SHALL use YCSB with autoscaling enabled under gradual increase, a sudden spike, sustained high load and cooling long enough to observe scale-in. It SHALL preserve time-aligned throughput, client and server latency by operation, errors, running EC2 counts, serving shard counts and ready replica counts. It SHALL compare against the primary M2 baseline and a comparable fixed two-shard M5 run.

#### Scenario: Observe a full scale cycle

- **WHEN** the workload ramps, spikes, sustains pressure long enough to trigger a join and later cools
- **THEN** the report shows offered and achieved load, policy trigger, host start, readiness, cutover, first served request on shard-3, drain and host stop on one timeline. It evaluates client SLOs and reports timeouts or errors as well as migration-period latency.

#### Scenario: Compare with the M2 baseline

- **WHEN** the primary M2 workload is repeated with the same binding and comparable client placement, four threads, 1,000 inserts and 5,000 Zipfian reads
- **THEN** the report compares phase throughput and per-operation p99, records conditions and explains gains, losses and limits on attribution. The matched M5 fixed-capacity run provides a separate comparison for the scaling policy.
