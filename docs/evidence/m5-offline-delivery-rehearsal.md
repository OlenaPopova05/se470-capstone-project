# Milestone 5 Offline Delivery Rehearsal

## Delivery checks

- `cfn-lint` accepted the network, artifact and replicated application templates. Bash syntax checks passed for the application scripts and all embedded workflow shell steps.
- The prebuilt Linux archive contains the M5 topology, the scoped executor, and the replica, broker and monitoring bootstrap inputs. Its application files matched the source after extraction. The Maven binding was built from the offline cache.
- The offline delivery tests covered all nine scrape identities, private host D placement, the settled baseline gate, and the exact scoped EC2 CLI calls with a mock. The Coordinator control test verified that requests from the monitoring subnet need the shared token and cannot register replicas.

## YCSB rehearsal

YCSB 0.17.0 exercised the HTTP/1.1 binding on local Coordinator and replica processes using Kafka 4.3.2 and Prometheus. The baseline reused the exact M2 workload. Both paced runs used the same table and 128-record fixture and matched the shortened load profile. Recorded overload and controlled cooling signals drove the migration decisions. This run verifies the tooling and evidence collection for the final Academy comparison.

| Run | Contract-correct attempts | Sustained-phase throughput |
| --- | ---: | ---: |
| M2 workload on local M5 | 1,000/1,000 INSERT and 5,000/5,000 READ | Two separate phases |
| Fixed two-shard control | 1,462/1,462 READ | 38.94 ops/s |
| Rehearsed scaling cycle | 1,461/1,461 READ | 38.84 ops/s |

The sustained phase occurred after the forced reverse handoff in the rehearsal. These local rates exercise collection at comparable offered load. The final run measures the performance effect of actual scaling during sustained pressure.

| Settled ring generation | Observed at (UTC, 2026-12-10) | Active keys, shard-1 / shard-2 / shard-3 | Tombstones | Shard traffic share |
| --- | --- | --- | --- | --- |
| 0 | 22:47:56.692 | 613 / 516 / — | 0 / 0 / — | 55.7% / 44.3% / — |
| 1 | 22:48:21.711 | 412 / 327 / 390 | 0 / 0 / 0 | 47.5% / 38.9% / 13.5% |
| 2 | 22:48:41.741 | 613 / 516 / — | 0 / 0 / — | 54.2% / 45.8% / — |

Prometheus first sampled a successful shard-3 request at 22:48:11.702 UTC and observed the reverse cutover at 22:48:31.721 UTC. The integration test checked that the staged build revision appeared on the Coordinator and all nine replicas, the third set stopped after cleanup, and the migrated value remained readable on the surviving ring. The [rehearsal procedure](../../benchmark/ycsb/README.md#local-rehearsal) reproduces the raw logs, phase timeline and monitoring timeline.
