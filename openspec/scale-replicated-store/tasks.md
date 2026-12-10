# Implementation Tasks — Milestone 5

## 1. Specification

- [x] Record the three accepted ADRs and define the M5 requirements and acceptance scenarios before implementation.

## 2. Implement and verify rebalancing locally

- [x] Persist active and target membership and transition progress in the Coordinator catalog. Separate registration, readiness and serving ownership.
- [x] Implement batched, owner-filtered snapshot transfer, journaled import and replay from the matching source checkpoint. Preserve LWW metadata and tombstones.
- [x] Serialize final write admission, reconcile uncertain writes, verify destination checkpoints and quorum, commit the new generation and retire source copies safely.
- [x] Exercise addition and removal under concurrent READ, EXISTS, CREATE and DELETE. Check active JSON null, recreation after delete, unchanged keys and restart before and after cutover. Rebuild a follower from history and repeat a scale cycle to verify cleanup. The [local integration test](../../tests/test_rebalance.py) passed with both the test log and Kafka 4.3.2.

## 3. Verify scaling, monitoring and the ops agent locally

- [x] Load the saved M4 calibration. Implement the scale-out and scale-in windows, sample and health checks, capacity limits and single active transition. Exercise both windows with recorded and controlled observations.
- [x] Use local replica processes to exercise the third-shard start, join, first served request, drain and stop. Check the controller's requested host actions locally. Verify that a short spike, missing measurements or quorum loss cannot trigger an unsafe transition and that sparse traffic requires fresh counters.
- [x] Reuse health and readiness probes, expose the artifact build revision, and verify the dashboard series for active nodes, shards, ready replicas and migration phases.
- [x] Implement and demonstrate the read-only agent using alerts and metrics. Capture its reasoned proposals for scale-up, scale-down, rebalance and hold, including contrasting M4 overload and Host C evidence. See the [local verification record](../../docs/evidence/m5-local-scaling.md).

## 4. Prepare delivery and the benchmark offline

- [x] Prepare and check the CloudFormation templates, private network rules, bootstrap scripts, monitoring targets and CI workflow in the repository. Cover all three replica sets and the executor's start/stop calls for D.
- [x] Prepare the M2 HTTP/1.1 baseline workload, the fixed two-shard M5 control and the autoscaling workload. Rehearse the load phases and evidence capture locally, including settled shard sizes, tombstones, traffic shares and transition timestamps. See the [offline rehearsal evidence](../../docs/evidence/m5-offline-delivery-rehearsal.md).
- [x] Prepare the README startup and verification instructions, changes since M4, demo and walkthroughs. Record the [AI design critique and responses](../../docs/evidence/m5-design-review.md).

## 5. Run the final AWS Academy session

- [ ] Confirm the course interpretation of starting prepared capacity. Open the Academy session, refresh temporary credentials and check inventory, quotas, remaining credits and executor permissions for D.
- [ ] Upload the prepared artifacts and deploy through the existing workflow. Verify the two-shard baseline with six running EC2 instances and D stopped. Check deployed build revisions, health, quorum and monitoring targets.
- [ ] Reproduce the M2 workload and run the fixed two-shard M5 control. Measure the healthy two-shard request rate for the chosen mix before enabling scale-in.
- [ ] Run YCSB with autoscaling enabled through gradual increase, a sudden spike, sustained high load and cooling. Observe D start automatically, three shard-3 replicas become ready and the new owner serve traffic. Verify the reverse handoff completes before D stops.
- [ ] Capture settled per-shard sizes, tombstones and traffic shares before addition, after cutover and after removal. Verify expected owners. Export raw YCSB results, latency, throughput, errors, node counts and transition timestamps.
- [ ] Verify the exported evidence is readable, then tear down the session resources using the existing runbook.
- [ ] Use the exported evidence to evaluate M4 SLOs and availability, report gains and losses against M2, and explain differences from the fixed M5 control. Add the observed results to the hand-in.
