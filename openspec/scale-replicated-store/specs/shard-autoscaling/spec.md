## ADDED Requirements

### Requirement: Sustained per-shard latency triggers scale-out

The controller SHALL evaluate successful Coordinator READ and CREATE histograms separately by active shard every five seconds. It SHALL automatically start the transition from two to three shards when the same series continuously exceeds its upper threshold for 45 seconds with at least 100 successful requests per trailing minute at each evaluation. The thresholds SHALL be 158 ms for READ and 109 ms for CREATE. It SHALL verify that calibrated rules are loaded.

#### Scenario: Sustained pressure on one shard

- **WHEN** shard-1 READ p99 stays above 158 ms for 45 seconds with sufficient traffic and healthy serving sets
- **THEN** the controller requests one start of prepared host D and stages shard-3. Continued high latency during that transition cannot initiate another change.

#### Scenario: A short spike or sparse series

- **WHEN** the threshold is exceeded for only 15 seconds, or fewer than 100 successes contribute to a required minute
- **THEN** the scale-out interval is incomplete and the two-shard deployment keeps its serving membership.

### Requirement: Sustained low load triggers safe scale-in

The controller SHALL automatically initiate removal of shard-3 only after ten continuous minutes of verified low demand within the healthy two-shard load reference. Across all active shards, every minute with at least 100 successes for the operation SHALL have READ p99 below 110 ms or CREATE p99 below 75 ms, as applicable. For lower counts the controller SHALL verify low demand from fresh counters, including observed idle periods. Missing evidence or rising failures SHALL invalidate the interval.

#### Scenario: Mixed workload cools down

- **WHEN** READ has sufficient samples and stays under its lower threshold, CREATE remains sparse with confirmed low counts, and the load and health conditions hold for ten minutes
- **THEN** the controller initiates one reverse handoff. D keeps serving until the surviving replica sets have taken ownership and retirement completes.

#### Scenario: Missing observation during cooling

- **WHEN** a required scrape is missing or a counter reset makes demand unknown during the ten-minute interval
- **THEN** the controller holds three shards and requires a fresh qualifying interval.

### Requirement: Capacity and health constraints

The controller SHALL preserve one leader and two followers on distinct hosts per shard, W=1 and R=3. It SHALL restrict serving membership to two or three shards and serialize transitions. New scaling actions SHALL require fresh signals, available active leaders and quorums, a healthy broker and no critical M4 replication lag. D SHALL be the only additional running EC2 host. Evaluation for another transition SHALL start after the previous handoff completes and health stabilizes.

#### Scenario: Healthy join and first traffic

- **WHEN** D starts, its leader and two followers on separate existing hosts register, catch up and complete handoff
- **THEN** the ring serves three shards, a moved key is handled by shard-3, and monitoring distinguishes seven running EC2 instances from nine serving application replicas.

#### Scenario: Unavailable capacity or a serving fault

- **WHEN** a start fails, a serving set loses quorum, or a follower has critical lag
- **THEN** the current committed ring remains authoritative. The controller reports the blocking condition and cannot lower quorum or commit an incomplete handoff.
