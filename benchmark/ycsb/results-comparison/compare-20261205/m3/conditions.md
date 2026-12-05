# M3 comparison run conditions

This is the M3 half of fresh experiment `compare-20261205`; historical
`benchmark/ycsb/results/` runs are excluded. Exactly one run of each of the
four scenarios is selected, in the same order as M2.

## Deployment checked before benchmark

- Region `us-east-1`; CloudFormation `capstone-application` status
  `CREATE_COMPLETE` on 2026-12-05. Artifact revision
  `513573a269a2b2b983cf063bc1d4073bd44260ea-47491464399-1`.
- AMI `ami-03131b864b200af53`, root device `/dev/xvda`.
- Coordinator `i-01462a0ac2ee8773e`: `t3.micro`, `us-east-1a`, public
  API `http://3.85.103.217:8080` at deployment check.
- Replica hosts A `i-06de18cf76efbad47` (`us-east-1a`), B
  `i-0c0216ed9c9e815d2` (`us-east-1b`), C `i-07fb899ea657cc042`
  (`us-east-1a`): all `t3.small`. Kafka broker `i-00cc8d14a02c95a30`:
  `t3.small`, `us-east-1a`.
- All five instances were `running`, with EC2 system and instance checks
  `ok`. All used `standard` CPU-credit mode. Coordinator returned both
  `{"status":"healthy"}` and `{"status":"ready"}` from the benchmark
  laptop; the laptop's current public IPv4 matched `ClientCidr`.
- Three replicas per logical shard, `ReadQuorum=3`; write acknowledgement
  uses the leader (`W=1`) per the M3 ADR. This preserves `N=3,W=1,R=3`.

## Client and workload

- Same macOS arm64 laptop, Java 21, YCSB 0.17.0 HTTP binding, public API access,
  four threads, and `run_comparison.py`/binding SHA-256 as the M2 runs.
- Each measured run uses 10,000 operations and ten 100-byte fields. Reads
  select keys with Zipfian distribution. Insert-only begins from an empty
  table; the other scenarios preload 10,000 records. Every run first warms
  a separate table with 1,000 inserts and 1,000 reads. Warm-up and preload
  are excluded from measured metrics. Tables and mixed inserts use unique
  keys. The deployment-wide database is not reset between runs.
- Planned scenario order: `insert-only`, `read-only`, `read-heavy`, `balanced`.
  The command is:

```sh
python3 benchmark/ycsb/run_comparison_suite.py \
  --milestone 3 --url http://3.85.103.217:8080 \
  --experiment-id compare-20261205
```

## CPU credits

New instances launched near 06:59 UTC. At the 07:05 UTC CloudWatch sample,
Coordinator balance was only 0.21 credits, so the benchmark was held until
credits recovered. At the 07:30 UTC sample, immediately before the suite,
Coordinator balance was 4.93 credits (M2's first run started near 4.94).
Replica hosts A/B/C had 9.50/9.10/9.59 credits, and the broker 8.10, at
07:25 UTC. At the 08:15 UTC sample, near suite completion, balances had
risen to 8.19 on Coordinator, 23.83/23.97/27.07 on replica hosts A/B/C,
and 23.40 on the broker. Coordinator credits increased at every observed
5-minute sample during the suite; its 5-minute average CPU during the
Read-only phase was 8.57% at 07:45 and 7.75% at 07:50 UTC. No CPU-credit
depletion was observed. CloudWatch samples have 5-minute granularity.

## Selected results

Each of the four measured phases completed 10,000/10,000 operations with
zero errors. Throughput was 28.49 ops/s for insert-only, 30.99 for read-only,
31.16 for read-heavy, and 29.79 for balanced. The mixed phases actually
performed 9,514 READ / 486 INSERT and 5,072 READ / 4,928 INSERT,
respectively. Full per-operation latency metrics are in `summary.md`; raw
YCSB output and environment metadata are in the scenario `run-1` directories.

## Interpretation limit

M3 replicas and broker are `t3.small`, whereas M2's two shards were
`t3.micro`. The systems also have different host counts, storage paths, and
replication. Throughput/latency differences cannot be attributed solely to
replication or quorum settings. One run per scenario does not measure
run-to-run variability.
