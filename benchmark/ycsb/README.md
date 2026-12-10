# YCSB benchmarks

This binding runs YCSB 0.17.0 against the public Coordinator API. It uses the
standard YCSB `CoreWorkload` generator, but maps YCSB `INSERT` to this project's
create-only `PUT` and `READ` to `GET`. The bundled YCSB REST binding expects
pre-existing URL traces and is not suitable for loading our store. `UPDATE` and
`SCAN` return `NOT_IMPLEMENTED`, so the workload sets their proportions to zero.

## Run against the two-shard AWS deployment

Install Java 11 or newer, Maven 3, and `curl` on the client. The client must be
allowed by the Coordinator security group's `ClientCidr`. On macOS, Maven can be
installed with `brew install maven`. Run from the repository root while the AWS
Academy lab is active:

```sh
bash benchmark/ycsb/run.sh http://CURRENT_COORDINATOR_PUBLIC_IP:8080
```

Set `INSTANCE_TYPE` to the deployed application stack parameter when running
the script, for example `INSTANCE_TYPE=t3.micro bash ...`. If omitted, the
result metadata marks the instance type as unverified.

The script checks `/health`, builds the Java adapter, creates a unique logical
table, loads 1,000 records with four YCSB threads, then performs 5,000 reads
with four threads. Records have ten 100-byte fields. Reads use a Zipfian key
distribution. Both phases must report exactly the requested number of
`Return=OK` operations; otherwise the script fails. Each HTTP operation has a
10-second deadline.

Raw YCSB outputs, a copy of the workload configuration, and environment
metadata are written to `benchmark/ycsb/results/<UTC timestamp>-<PID>/`. Commit
the successful result directory so that Milestones 3 and 5 can use the same
parameters. Report the `Throughput(ops/sec)`, `AverageLatency(us)`, and 95th and
99th percentile latency for `INSERT` and `READ` separately. The measurements
include the network path from the client machine to the public Coordinator;
rerun later milestones from the same kind of client and network location.

## Captured AWS baseline

The comparison baseline is in
[`results/20261120T001527Z-81647/`](results/20261120T001527Z-81647/).
See its [`summary.md`](results/20261120T001527Z-81647/summary.md) for the
measured throughput and latency, and `load.txt` and `read.txt` for the full
YCSB output.

The store uses in-memory data. Running the deployment workflow again restarts
the EC2 processes and clears benchmark records and table metadata. The script
creates a new table on every run, avoiding duplicate-record conflicts.

## Milestone 3 run and comparison

The same script defaults to M2 naming. Set `MILESTONE=3` when running it against
the replicated deployment so the new table and environment metadata identify
M3. For a comparable run from the same Mac client, use the current
`CoordinatorUrl` from the `capstone-application` CloudFormation stack:

```sh
JAVA_HOME=/opt/homebrew/opt/openjdk@21 \
MAVEN_REPO_LOCAL=/private/tmp/kvstore-m3-maven-repo \
MILESTONE=3 INSTANCE_TYPE=t3.micro REPLICA_INSTANCE_TYPE=t3.small \
BROKER_INSTANCE_TYPE=t3.small READ_QUORUM=3 \
bash benchmark/ycsb/run.sh http://CURRENT_COORDINATOR_PUBLIC_IP:8080
```

Adjust the EC2 type and quorum variables if the deployment differs. Maven
downloads dependencies to the temporary directory named by `MAVEN_REPO_LOCAL`;
the runner writes raw output and environment metadata under `results/`.

The captured [M3 result and comparison](results/20261203T225652Z-96178/summary.md)
used the same workload, binding code, client OS, Java version, and thread count
as the [M2 baseline](results/20261120T001527Z-81647/summary.md). Its summary
explains the remaining server and network differences.

## New four-scenario M2/M3 comparison

The completed single-run experiment is recorded in the
[fresh M2/M3 comparison](results-comparison/compare-20261205/comparison.md),
with separate [M2](results-comparison/compare-20261205/m2/summary.md) and
[M3](results-comparison/compare-20261205/m3/summary.md) reports.

Use `run_comparison.py` for the new experiment. It does not use the historical
M2 or M3 result as a baseline. Run the same four scenarios once against each
milestone, from the same client and network. Do not call the custom
mixed scenarios YCSB Workload A or B: those standard workloads use UPDATE,
which this API does not support.

| Scenario | Measured READ | Measured INSERT | Initial records in measured table |
| --- | ---: | ---: | ---: |
| `insert-only` | 0% | 100% | 0 |
| `read-only` | 100% | 0% | 10,000 |
| `read-heavy` | 95% | 5% | 10,000 |
| `balanced` | 50% | 50% | 10,000 |

Every measured phase uses four YCSB threads, 10,000 operations, ten 100-byte
fields, and Zipfian key selection for reads. The proportions are probabilities;
the exact READ and INSERT counts are recorded in each result. YCSB assigns new
keys to mixed-workload INSERTs, beginning after the 10,000 preloaded keys. The
runner verifies that every requested operation returned `OK` and reports
throughput, average latency, p50, p95, p99, and error rate. It uses the YCSB
HDR histogram measurement type for the three percentiles.

Each repetition first warms the server with 1,000 inserts and 1,000 reads on a
separate table. The measured table is then created fresh. For `insert-only`, its
10,000 inserts are the measured phase. For the other scenarios, the runner first
loads 10,000 records into the measured table; that preload is excluded from the
reported phase. Tables are unique per repetition, so logical initial table
contents match, but the deployment-wide database is not reset between runs.

After deploying M2 and obtaining the current Coordinator URL, run or resume the
entire suite with one command:

```sh
python3 benchmark/ycsb/run_comparison_suite.py \
  --milestone 2 --url http://CURRENT_COORDINATOR_PUBLIC_IP:8080 \
  --experiment-id compare-20261205
```

The suite defaults to one run per scenario, skips successful runs, and stops at
an incomplete result for inspection. Use `--repeats 3` only for a separate
repeatability experiment. To run just one scenario instead:

```sh
python3 benchmark/ycsb/run_comparison.py \
  --milestone 2 --url http://CURRENT_COORDINATOR_PUBLIC_IP:8080 \
  --scenario insert-only --repeat 1 --experiment-id compare-20261205
```

After M2 is complete, deploy M3 with strict `N=3, W=1, R=3` and run the suite
with `--milestone 3` and its current
Coordinator URL. Keep the `--experiment-id` unchanged so both sets are grouped
under `results-comparison/<experiment-id>/m2/` and `m3/`. The runner saves raw
warm-up, preload, and measurement output, the workload file, environment
metadata, and a machine-readable summary for every run. Save the actual EC2
types and CPU credit mode from CloudFormation, and CloudWatch `CPUCreditBalance`
and `CPUUtilization` over each measurement window. If credits deplete and CPU is
throttled, label that run diagnostic and repeat it under controlled conditions.
Compare only the fresh runs. One run per scenario does not measure variability,
so do not infer a stable performance difference from a small observed gap.

After all four runs for a milestone finish, generate its Markdown summary with:

```sh
python3 benchmark/ycsb/summarize_comparison.py \
  --experiment-id compare-20261205 --milestone 2
```

Use `--milestone 3` after the M3 suite. The report treats each scenario as one
observation. Add `--repeats 3` only if both milestones use three repeats.
## Milestone 5 benchmark

Run the three comparisons against a settled two-shard M5 deployment. Use the same client placement, binding and JVM throughout. The baseline uses the checked-in M2 workload and four threads with 1,000 creates followed by 5,000 Zipfian reads. The dynamic profile holds a read-only Zipfian fixture constant. It includes three ramp steps, a short spike, recovery, sustained pressure and a cooling window longer than the scale-in hold.

```sh
python3 benchmark/ycsb/run_m5.py --mode baseline --url "$coordinator" \
  --prometheus "$prometheus" --output "$results/m2-workload"
python3 benchmark/ycsb/run_m5.py --mode fixed --url "$coordinator" --table M5Compare \
  --prometheus "$prometheus" --output "$results/m5-fixed"
# Start the executor with the low-load budget measured on the fixed control.
python3 benchmark/ycsb/run_m5.py --mode autoscaling --url "$coordinator" --table M5Compare --reuse-table \
  --prometheus "$prometheus" --output "$results/m5-autoscaling"
```

Pass the same `--records` and `--profile` to both paced runs if overriding the defaults. The fixed run creates and loads the table once. The autoscaling run reuses it. Keep the executor stopped during the baseline and fixed runs. The [default load profile](m5-load-profile.json) gives initial offered rates. Use the measured throughput and p99 to judge whether the sustained phase qualified. If changing rates, repeat both paced runs with the same edited profile and a fresh comparison table. The short spike tests the effect of the moving histogram window, which can outlast the spike itself.

Each output directory stores the workload, raw YCSB logs, binding and build metadata, and two UTC timelines. `phases.jsonl` records phase boundaries, offered rates, achieved throughput, outcome counts and client p99 against the M4 limits. `monitoring.jsonl` samples server p99, traffic by shard and outcome, ring generation, phase, ready replicas and reachable processes. It includes observed membership transitions, initial observed successful requests on each shard, and settled leader key and tombstone counts once per generation. The first observed request is bounded by the scrape and sampling cadence. Compare the largest shard's settled key share and traffic share separately. The metrics count keys across registered tables.

For the final AWS run, pass `--aws-profile "$academy_profile" --ec2-ids ...` with the seven provisioned EC2 IDs taken from the application stack. This adds actual running EC2 counts from DescribeInstances. Capture EC2 and application scope separately from the one Coordinator, broker and six or nine replica processes.

### Local rehearsal

Use the [local Milestone 5 monitoring setup](../../infra/monitoring/README.md#local-milestone-5-scaling) with fresh Kafka topics. Leave the Coordinator and replica ports available for the test harness. Build the binding and classpath with the existing Maven steps. Then run:

```sh
M5_LIVE_SCALING=1 M5_REHEARSAL_DIR="$results" \
  .venv/bin/python -m unittest discover -s tests -p test_scaling.py
```

The rehearsal uses real YCSB HTTP traffic, local Kafka, SQLite and Prometheus. It runs the exact M2 workload and shortened fixed and autoscaling phases. Recorded and controlled signals drive the two scaling transitions so the rehearsal can exercise evidence capture independently of the local machine's load capacity. The final session uses actual load measurements to drive the policy.
