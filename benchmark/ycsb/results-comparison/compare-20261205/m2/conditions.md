# M2 comparison run conditions

This is a new experiment. Historical results under `benchmark/ycsb/results/`
are excluded from its baseline and future M2/M3 comparison.

## Deployment checked before the suite

- AWS Region: `us-east-1`; CloudFormation `capstone-application`,
  `capstone-network`, and `capstone-artifacts` were `CREATE_COMPLETE`.
- Application artifact revision: Git `513573a269a2b2b983cf063bc1d4073bd44260ea`,
  GitHub Actions run `47431928250`, attempt `1`.
- AMI: `ami-03131b864b200af53` on all three hosts. Coordinator and both
  shards: `t3.micro`, `CPUCredits: standard` in the CloudFormation template.
- Coordinator: `us-east-1a`, public API `http://18.208.165.147:8080`.
  Shard 1: private `us-east-1a`; shard 2: private `us-east-1b`.
- All three instances were `running`, with `ok` EC2 system and instance status
  checks. The Coordinator returned `{"status":"healthy"}` from this client.
  The client's current public IPv4 matched the deployed `ClientCidr`.
- The deployment checked here is M2 with two logical shards. No M3 resources
  or read quorum were used in these measurements.

## Client and workload

- The client is the same macOS arm64 laptop for all M2 measurements, running
  Java 21 and YCSB 0.17.0 over HTTP/1.1 through the public Coordinator API.
- Four YCSB threads; 10,000 measured operations per run; ten 100-byte fields;
  Zipfian read-key distribution. The insert-only run starts with an empty
  table. Read-only and mixed runs preload 10,000 records into a new table.
- Every run warms the system on a separate table using 1,000 inserts and 1,000
  reads. Warm-up and preload are not included in measured metrics.
- The `run_comparison.py` runner records its SHA-256, the binding SHA-256,
  exact generated workload, Git revision, timestamps, and raw YCSB output in
  each run directory. Mixed INSERTs use new keys after the preloaded key range.
- Each run uses a unique table, giving the same logical initial table contents
  for the corresponding M3 scenario. The overall deployment is not reset
  between runs; global table and record counts accumulate. The selected
  comparison uses run 1 of insert-only, read-only, read-heavy, and balanced,
  in that order. Two additional insert-only repeats were completed before the
  protocol changed; they are diagnostic only and excluded from the comparison.
  M3 must use the same four-scenario order and one run per scenario.

The selected runs were invoked from the repository root with this command,
substituting each scenario in the stated order:

```sh
python3 benchmark/ycsb/run_comparison.py \
  --milestone 2 --url http://18.208.165.147:8080 \
  --scenario insert-only --repeat 1 --experiment-id compare-20261205
```

The other three `--scenario` values were `read-only`, `read-heavy`, and
`balanced`. The URL is the M2 Coordinator address at test time; obtain the
current address before reusing a command.

## CPU-credit observation

All T3 hosts use `standard` credit mode. After bootstrap, the Coordinator's
balance was zero at 21:50 UTC and about 3.13 credits at 22:10 UTC while idle.
The first insert-only run began at 22:19 UTC. Coordinator balance increased
from about 4.94 credits at 22:20 UTC to 5.34 at 22:25 UTC, while its 5-minute
average CPU utilization was about 5.65% and 6.20%, respectively. During the
second run the Coordinator, shard 1, and shard 2 balances continued to rise
through the 22:35 UTC sample. For the read-only, read-heavy, and balanced
windows, credits also increased on all three hosts. From the 22:55 to 23:20
UTC samples, the Coordinator rose from 8.55 to 11.10 credits, shard 1 from
10.36 to 14.11, and shard 2 from 10.76 to 14.79. During the final balanced
window, the Coordinator's 5-minute average CPU utilization was 5.03% at
23:10, 5.73% at 23:15, and 5.21% at 23:20 UTC. CloudWatch samples have
5-minute granularity. No CPU-credit depletion was observed in the selected
four M2 measurement runs; resizing the Coordinator is not indicated by these
measurements.

## Selected results

Exactly one completed run per scenario forms the M2 baseline. Each measured
phase completed 10,000/10,000 operations with zero errors. Throughput was
31.54 ops/s for insert-only, 30.56 for read-only, 30.44 for read-heavy, and
31.19 for balanced. The mixed runs actually performed 9,485 READ / 515 INSERT
and 5,019 READ / 4,981 INSERT, respectively. Full latency metrics are in
`summary.md`; the per-run raw logs are in the scenario directories.

## Interpretation limit

These are end-to-end client-to-API measurements, including the public network
path. M2 and M3 use different total server resources and storage designs, so
their difference cannot be attributed solely to replication.
